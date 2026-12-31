"""Pruebas del chat sin acceso a los equipos ni a una cuenta real."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent/'pi-service'), str(WEB.parents[1])]
from fastapi.testclient import TestClient
from fastapi import HTTPException

import assistant_api as ai
from buffer import GatewayBuffer
import identity
import lirki_agent as agent
import lirki_api
import lirki_reports
import lirki_controls as controls
import lirki_data as data
from lirki_emulator import application
from lirki_fixture import DemoGateway, simulated_response
from user_permissions import authorize

ORIGIN = 'http://127.0.0.1:58644'
BASE = '/api/ai/chat'
HEADERS = {'x-modulinkr-command': '1', 'x-modulinkr-csrf': 'workspace-fixture'}
ASK = dict(locale='es', timezone='Europe/Madrid')
CHANGE = 'Cambia la consigna del laboratorio a 26 °C'


class ConcurrentChatTests(unittest.TestCase):
    def test_session_cleanup_skips_empty_delete(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'sessions.sqlite'
        sessions = ai.Sessions(path)
        writer = sqlite3.connect(path)
        self.addCleanup(writer.close)
        writer.execute('BEGIN IMMEDIATE')
        sessions.purge()

    def test_reads_and_idle_report_check_do_not_reserve_the_writer(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(directory) / 'lirki.sqlite3'
        store = lirki_api.Conversations(path)
        actor = lirki_reports.issuer_prefix('test') + 'user'
        answer = dict(_workflow=dict(created=time.time()), _signature='fixture')
        chat = store.append(actor, 1, b'session', None, 0, dict(question='Consulta', answer=answer))['id']
        writer = sqlite3.connect(path)
        self.addCleanup(writer.close)
        writer.execute('BEGIN IMMEDIATE')
        writer.execute("UPDATE chats SET title='Pendiente'")
        self.assertEqual(store.history(actor, 1)[0]['title'], 'Consulta')
        self.assertEqual(store.read(actor, 1, chat)['revision'], 1)
        self.assertEqual(store.draft(actor, 1, b'session', chat, 1)['signature'], 'fixture')
        self.assertEqual(lirki_reports.summaries(store, actor), [])
        self.assertFalse(lirki_reports.generate_one(store, None, time.time(), issuer='test'))
        self.assertFalse(store.history('other', 1))


class ChatCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        assets = self.directory/'assets'
        assets.mkdir()
        for locale in agent.LANGUAGES:
            manual = WEB.parents[1]/'docs/help/manual'/(locale+'.md')
            (assets/(locale+'-test0001.md')).write_bytes(manual.read_bytes())
        (assets/'help-manuals.json').write_text(json.dumps({key: key+'-test0001.md' for key in agent.LANGUAGES}))
        self.enterContext(patch.object(agent.gui_v2, 'dist', return_value=self.directory))
        self.addCleanup(agent._manual.cache_clear)
        self.gateway = DemoGateway()
        self.enterContext(patch.dict(os.environ, {'MODULINKR_AI_ALLOW_INSECURE_DEV':'1'}))
        self.enterContext(patch.object(ai, 'provider', ai.Provider()))
        ai.provider.state.update({'provider':'openai', 'model':'fixture', 'base_url':'https://api.openai.com/v1'}, 'fake')
        self.transport = self.enterContext(patch.object(agent.transport, 'post_responses', side_effect=simulated_response))
        self.user, self.client = self.connect()
        self.enterContext(patch('lirki_fixture.time.sleep'))

    def connect(self, name='test', admin=True, permissions=None):
        access = ai.AssistantAccess(name, secrets.token_hex(16))
        app = application(self.gateway, access, self.directory, ORIGIN, admin, permissions)
        return access, self.enterContext(TestClient(app))

    def ask(self, question, previous=None, client=None, **extra):
        body = dict(ASK, question=question, **extra)
        if previous:
            body.update(chat=previous['id'], revision=previous['revision'])
        response = (client or self.client).post(BASE+'/ask', json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def decide(self, response, decision='apply', client=None, headers=None, **extra):
        return (client or self.client).post(BASE+'/decision', json=dict(
            chat=response['id'], revision=response['revision'], decision=decision,
            confirmation=response['confirmation'], **extra), headers=HEADERS if headers is None else headers)


class HealthTests(ChatCase):
    def test_network_summary_and_no_diagnostics_in_provider_input(self):
        _, viewer = self.connect('viewer', admin=False)
        reply = self.ask('hay algun nodo con salud degradada?', node=7, client=viewer)
        result = reply['turn']['answer']
        self.assertEqual((result['kind'], result['total'], result['online_count'], result['offline_count'],
                          result['missing_reports'], result['no_fault_count']), ('health', 7, 7, 0, 0, 6))
        self.assertEqual(len(result['rows']), 1)
        row = result['rows'][0]
        self.assertEqual((row['origin'], row['node'], row['online']), (9, 'Depósito de agua', True))
        self.assertEqual(set(row), {'origin', 'node', 'type', 'online', 'report'})
        report = row['report']
        self.assertEqual((report['radio_boots_observed'], report['fault'], report['reboots']), (3, 2, 0))
        self.assertLess(report['radio_boots_since'], report['attempted_at'])
        self.assertLess(report['attempted_at'], report['radio_link_recovered_at'])
        self.assertLess(report['radio_link_recovered_at'], report['reported_at'])
        self.assertNotIn('confirmation', reply)
        self.assertNotIn('targets', result)
        self.assertEqual(viewer.get(BASE+'/'+reply['id']).json()['turns'][0]['answer'], result)
        self.ask('¿Y la señal LoRa?', reply, client=viewer)
        payload = self.transport.call_args.args[2]
        message = json.loads(payload['input'][0]['content'][0]['text'])
        self.assertEqual([message['points'][str(i)]['origin'] for i in message['previous_points']], [9])
        self.assertNotIn('radio_boots_observed', json.dumps(message))
        self.assertNotIn('recovered_at', json.dumps(message))
        self.assertFalse(self.gateway.sent)

    def test_single_node_and_permissions(self):
        for question, origin, count in (
            ('Salud del nodo 7', 7, 0),
            ('Salud de Depósito de agua', 9, 3),
            ('What is the health of node 9?', 9, 3),
        ):
            with self.subTest(question=question):
                answer = self.ask(question)['turn']['answer']
                self.assertEqual(answer['total'], 1)
                row = answer['rows'][0]
                self.assertEqual((row['origin'], row['report']['radio_boots_observed']), (origin, count))
        self.assertEqual(self.ask('Salud del nodo 241')['turn']['answer']['kind'], 'missing')
        _, restricted = self.connect('docs', admin=False, permissions=set())
        self.assertEqual(self.ask('Salud de los nodos', client=restricted)['turn']['answer'], {'kind':'forbidden'})
        self.assertFalse(self.gateway.sent)

    def test_generic_list_route_for_an_explicit_health_question(self):
        def generic(*args, **kwargs):
            result = simulated_response(*args, **kwargs)
            plan = json.loads(result['output_text'])
            result['output_text'] = json.dumps(dict(plan, intent='nodes', targets=[]))
            return result
        self.transport.side_effect = generic
        self.assertEqual(self.ask('¿Hay algún nodo con salud degradada?')['turn']['answer']['kind'], 'health')
        self.assertEqual(self.ask('Salud del nodo 9')['turn']['answer']['total'], 1)
        self.assertEqual(self.ask('Salud del nodo 251')['turn']['answer']['kind'], 'missing')
        self.assertEqual(self.ask('Estado de los nodos')['turn']['answer']['kind'], 'nodes')

    def test_connection_and_last_report_are_independent(self):
        snapshot = self.gateway.snapshot()
        nodes = snapshot['state']['nodes']
        now = snapshot['state']['generated_at']
        nodes[0].pop('health')
        nodes[1]['health']['ago_s'] = 3601
        nodes[3]['delivery_online'] = False
        nodes[4]['identity_blocked'] = True
        with patch.object(self.gateway, 'snapshot', return_value=snapshot):
            answer = self.ask('Salud de los nodos')['turn']['answer']
            self.assertEqual((answer['total'], answer['online_count'], answer['offline_count'],
                              answer['missing_reports']), (6, 5, 1, 1))
            self.assertEqual([(r['origin'], r['online']) for r in answer['rows']], [(9, True), (10, False)])
            self.assertIsNone(self.ask('Salud del nodo 7')['turn']['answer']['rows'][0]['report'])
            old = self.ask('Salud del nodo 8')['turn']['answer']['rows'][0]
            self.assertEqual(old['report']['reported_at'], now - 3601)
            self.assertEqual(old['report']['fault'], 0)
            snapshot['state']['service_online'] = False
            answer = self.ask('Salud de los nodos')['turn']['answer']
            self.assertEqual((answer['online_count'], answer['offline_count']), (0, 0))
            self.assertIsNone(answer['rows'][0]['online'])
            self.assertEqual(answer['rows'][0]['report']['fault'], 2)

    def test_missing_and_partial_reports_are_not_evidence_of_no_faults(self):
        with patch.object(self.gateway, 'snapshot', side_effect=OSError):
            self.assertEqual(self.ask('Salud de los nodos')['turn']['answer'], data.health([]))
        snapshot = self.gateway.snapshot()
        node = snapshot['state']['nodes'][2]
        node['health'] = deepcopy(snapshot['state']['nodes'][0]['health'])
        with patch.object(self.gateway, 'snapshot', return_value=snapshot):
            answer = self.ask('Salud de los nodos')['turn']['answer']
            self.assertEqual((answer['no_fault_count'], answer['missing_reports'], answer['rows']), (7, 0, []))
            node['health'] = dict(ago_s=60, resets=0)
            self.assertEqual(self.ask('Salud de los nodos')['turn']['answer']['no_fault_count'], 6)
            for report in (None, {}, dict(ago_s=1), dict(fault=False, reboots=-1)):
                node['health'] = report
                answer = self.ask('Salud de los nodos')['turn']['answer']
                self.assertEqual((answer['no_fault_count'], answer['missing_reports'], answer['rows']), (6, 1, []))

    def test_counts_are_preserved_without_thresholds_or_assumed_windows(self):
        points = [p for p in data.inventory(self.gateway) if p['label']['type'] == 'node']
        point = next(p for p in points if p['origin'] == 9)
        now = int(point['observed_at'])
        report = point['node']['health'] = dict(ago_s=60, reboots=2, counters_since=now-86400)
        for count in (1, 2, 3):
            for since in (0, None, now-15, now+1, now-3599, now-3600, now-3601, now-86400):
                with self.subTest(count=count, since=since):
                    report.update(radio_boots_observed=count, radio_boots_since=since)
                    rows = data.health(points)['rows']
                    self.assertEqual([r['origin'] for r in rows], [9])
                    expected = dict(reported_at=point['observed_at']-60, radio_boots_observed=count,
                                    reboots=2, counters_since=now-86400)
                    if since and since <= now-60:
                        expected['radio_boots_since'] = since
                    self.assertEqual(rows[0]['report'], expected)
        point['node']['health'] = dict(ago_s=-5, radio_boots_observed=1)
        self.assertEqual(data.health(points)['rows'][0]['report'], {'radio_boots_observed': 1})
        point['node']['identity_verified'] = False
        self.assertIsNone(data.health([point])['rows'][0]['report'])

    def test_attempts_and_local_verification_do_not_prove_a_restart_or_link_recovery(self):
        points = [p for p in data.inventory(self.gateway) if p['label']['type'] == 'node']
        point = next(p for p in points if p['origin'] == 9)
        now = int(point['observed_at'])
        point['node']['health'] = dict(resets=8, radio_recovery=dict(attempted_at=now-300, verified_at=now-290))
        self.assertEqual(data.health(points)['rows'][0]['report'], dict(resets=8, attempted_at=now-300))
        point['node']['health']['radio_link_recovered_at'] = now-301
        self.assertEqual(data.health(points)['rows'][0]['report']['radio_link_recovered_at'], now-301)
        for key in ('radio_boots_observed', 'reboots', 'probes', 'reinits', 'resets', 'fault'):
            point['node']['health'] = {key: 1}
            self.assertEqual(data.health(points)['rows'][0]['report'], {key: 1})

    def test_simulator_does_not_move_the_counter_start_or_recovery(self):
        start = int(self.gateway.data.started)
        first = self.gateway.data.node_health(9, start)
        later = self.gateway.data.node_health(9, start + 7200)
        self.assertEqual(later.pop('ago_s'), first.pop('ago_s') + 7200)
        self.assertEqual(first, later)

    def test_reopening_a_chat_does_not_publish_stored_ratings(self):
        row = dict(origin=9, type='node', node='Depósito de agua', online=True)
        old = dict(kind='health', total=7, unknown_count=1,
                   rows=[dict(row, health='degraded', reason='radioRestarts', restarts=3)])
        public = lirki_api.safe_turn(dict(answer=old))
        self.assertEqual(public['answer'], dict(kind='health', total=7, rows=[row]))
        self.assertEqual(old['rows'][0]['health'], 'degraded')

    def test_real_gateway_health_in_temporary_database(self):
        path = str(self.directory/'health.db')
        buf = GatewayBuffer(path)
        self.addCleanup(buf.close)
        self.enterContext(patch.object(data.netstatus, 'DB_PATH', path))
        uid = '010101010101'
        now = int(time.time())
        identity.observe(buf.conn, 255, 'ffffffffffff', 1)
        identity.observe(buf.conn, 9, uid, 1)
        buf.conn.commit()
        buf.status_heartbeat(True, False, False)
        buf.status_update(9, 'NODE_HEALTH', -80, 6.0, parent_id=255, hop_count=1)
        wire = dict(device_uid=uid, boot_id=1, seq=56, hl_radio_boots_observed=3, hl_radio_boots_since=now-1800,
                    hl_radio_link_recovered_at=now-70, hl_radio_recovery=dict(attempted_at=now-75, verified_at=now-73,
                    cause='rx_silent', reset='boot_observed'))
        self.assertTrue(buf.set_health(9, 2, 1, 1, 5, 3, 3, 0, now-1800, wire=wire))
        with patch.object(self.client.app.state, 'lirki_gateway', data.Gateway()):
            row = self.ask('Salud del nodo 9')['turn']['answer']['rows'][0]
            self.assertTrue(row['online'])
            report = row['report']
            self.assertEqual((report['radio_boots_observed'], report['radio_boots_since']), (3, now-1800))
            self.assertEqual((report['fault'], report['attempted_at'], report['radio_link_recovered_at']),
                             (2, now-75, now-70))


class ChatTests(ChatCase):
    def test_latest_ambiguity_context_and_aggregates(self):
        one = self.ask('¿Cuál es la temperatura del laboratorio?')
        item = one['turn']['answer']['rows'][0]
        self.assertTrue(item['value'] and item['captured'])
        self.assertEqual(item['origin'], 7)
        follow = self.ask('¿Y la máxima de hoy?', one)
        self.assertEqual(follow['turn']['answer']['channels'], [81])
        self.assertIn('maximum_at', follow['turn']['answer']['rows'][0])
        first = self.ask('¿Cuál es la temperatura?')
        self.assertEqual(first['turn']['answer']['kind'], 'choice')
        both = self.ask('Comparar ambos sensores', first, choice=0)
        self.assertEqual(set(both['turn']['answer']['channels']), {81,93})
        self.assertTrue(both['turn']['answer']['graph'])
        self.assertEqual(self.transport.call_count, 3)
        question = self.ask('Temperatura')
        selected = self.ask('Exterior', question, choice=2)
        self.assertEqual(selected['turn']['answer']['rows'][0]['origin'], 8)

    def test_mismatched_catalog_unit_or_identity_never_yields_a_value(self):
        for key in ('catalog_tag', 'unit', 'device_uid'):
            with self.subTest(key=key):
                snapshot = self.gateway.snapshot()
                current = snapshot['latest']['nodes'][0]
                if key == 'unit':
                    current['channels'][0]['unit'] = '°F'
                elif key == 'device_uid':
                    snapshot['catalogs'][0][key] = 'other'
                else:
                    current[key] = 'previous'
                with patch.object(self.gateway, 'snapshot', return_value=snapshot):
                    points = [p for p in data.inventory(self.gateway)
                              if p['origin'] == 7 and p['label']['type'] == 'read']
                if key == 'device_uid':
                    self.assertFalse(points)
                else:
                    self.assertIsNone(data.reading(points[0],time.time())['value'])

    def test_incomplete_provider_selection_as_genuine_ambiguity(self):
        def single(*args, **kwargs):
            reply = simulated_response(*args, **kwargs)
            plan = json.loads(reply['output_text'])
            plan['targets'] = plan['targets'][:1]
            reply['output_text'] = json.dumps(plan)
            return reply
        self.transport.side_effect = single
        reply = self.ask('¿Cuál es la temperatura?')
        self.assertEqual(reply['turn']['answer']['kind'], 'choice')
        reply = self.ask('Temperatura', node=7)
        self.assertEqual(reply['turn']['answer']['kind'], 'latest')
        self.assertEqual(reply['turn']['answer']['rows'][0]['origin'], 7)
        reply = self.ask('¿Cuál es la temperatura del nodo 241?')
        self.assertEqual(reply['turn']['answer']['kind'], 'missing')

    def test_lirki_uses_the_built_help_index_when_multiple_editions_exist(self):
        assets = self.directory/'assets'
        current = (assets/'es-test0001.md').read_text()
        (assets/'es-00000000.md').write_text(current.replace('Ajustar control', 'Control anterior'))
        chapters, passages, _ = agent._manual(assets, 'es')
        self.assertEqual(len(chapters), 21)
        body = ' '.join(text for chapter, text, *_ in passages.values() if chapter == 8)
        self.assertIn('Ajustar control', body)
        self.assertNotIn('Control anterior', body)
        for value in ('es-notfound.md', '../es-test0001.md', 'eu-test0001.md', None):
            agent._manual.cache_clear()
            (assets/'help-manuals.json').write_text(json.dumps({'es': value}))
            self.assertEqual(agent._manual(assets, 'es'), ({}, {}, {}))

    def test_manual_uses_matching_local_text_when_the_model_only_finds_the_chapter(self):
        examples = [(11, '¿Cómo creo una alarma para una velocidad del viento de 6 m/s?', 'Crear regla'),
                    (12, '¿Cómo configuro MQTT externo?', 'MQTT'),
                    (6, '¿Qué indica el color del LED?', 'LED')]
        for chapter, question, expected in examples:
            with self.subTest(chapter=chapter):
                titles, excerpts = agent.references('es', question)
                self.assertTrue(any(num == chapter for num, _ in excerpts.values()))
                message = dict(locale='es', chapters=titles, passages={}, question=question)
                answer = agent.help_result(dict(chapter=chapter, passages=[]), message)
                self.assertIn(expected, ' '.join(answer['texts']))
                self.assertLessEqual(len(answer['texts']), 2)
        self.assertFalse(self.gateway.sent)

    def test_manual_locales_and_private_input(self):
        for locale in agent.LANGUAGES:
            chapters, excerpts = agent.references(locale, 'Modbus')
            self.assertEqual(len(chapters), 21)
            self.assertTrue(any(num == 8 for num, _ in excerpts.values()))
        reply = self.ask('¿Cómo añado un dispositivo Modbus?')['turn']['answer']
        self.assertEqual((reply['kind'],reply['chapter']), ('manual',8))
        self.assertTrue(reply['texts'])
        payload = self.transport.call_args.args[2]
        self.assertFalse(payload['store'])
        self.assertNotIn('tools', payload)
        self.assertNotIn('device_uid', str(payload))
        self.assertNotIn('access_token', str(payload))
        self.assertNotIn('read_signature', str(payload))
        self.assertNotIn('captured_ts', str(payload))
        self.assertEqual(self.ask('Dame una receta de pollo')['turn']['answer']['kind'], 'other')
        self.assertEqual(self.client.post(BASE+'/ask', json=dict(ASK, question='password=' + secrets.token_hex())).status_code,422)
        self.assertEqual(self.transport.call_count, 2)

    def test_suggestions_follow_effective_permissions(self):
        for admin, grants, can_write, can_configure in (
            (True, set(), True, True),
            (False, set(), False, False),
            (False, {'readings.view'}, False, False),
            (False, {'readings.view', 'controls.write'}, True, False),
            (False, {'readings.view', 'nodes.configure'}, False, True),
            (False, {'controls.write', 'nodes.configure'}, False, False),
        ):
            with self.subTest(admin=admin, permissions=grants):
                _, client = self.connect(admin=admin, permissions=grants)
                home = client.get(BASE).json()
                self.assertEqual(home['admin'], admin)
                self.assertEqual(bool(home['suggestions']['action']), can_write)
                self.assertEqual(home['can_configure_nodes'], can_configure)
                self.assertEqual(bool(home['suggestions']['reading']), admin or 'readings.view' in grants)
                if not admin:
                    for path in ('/api/alarms', '/api/smtp', '/api/integrations/mqtt'):
                        self.assertEqual(client.get(path).status_code, 403, path)

    def test_manual_only_permissions(self):
        for method, path in [('GET',BASE), ('POST',BASE+'/ask')]:
            authorize(method, path, {'permissions':[]})
        for method, path in [('GET', BASE+'/debug'), ('POST', BASE+'/decision'), ('POST',BASE+'/unsafe')]:
            with self.assertRaises(HTTPException):
                authorize(method,path,{'permissions':[]})
        authorize('POST',BASE+'/decision', {'permissions':['readings.view','controls.write']})
        with self.assertRaises(HTTPException):
            authorize('POST',BASE+'/decision', {'permissions':['controls.write']})

    def test_stale_data_alarms_and_permissions(self):
        self.gateway.stale = True
        result = self.ask('Temperatura del laboratorio')
        answer = result['turn']['answer']
        self.assertTrue(answer['rows'][0]['stale'])
        self.assertEqual(len(answer['alarms']),1)
        _, viewer = self.connect(admin=False)
        self.assertEqual(viewer.get(BASE+'/'+result['id']).status_code,404)
        self.assertEqual(viewer.get(BASE).json()['history'], [])
        self.assertEqual(self.ask('Temperatura del laboratorio',client=viewer)['turn']['answer']['alarms'], [])
        self.assertEqual(self.ask('Alarmas',client=viewer)['turn']['answer']['kind'], 'forbidden')
        _, granted = self.connect('alarms',admin=False,permissions={'readings.view','alarms.view'})
        self.assertEqual(self.ask('Alarmas',client=granted)['turn']['answer']['kind'], 'alarms')
        self.assertTrue(self.ask('Temperatura del laboratorio',client=granted)['turn']['answer']['alarms'])
        self.assertEqual(self.ask(CHANGE,client=viewer)['turn']['answer']['kind'], 'forbidden')
        self.assertEqual(self.ask(CHANGE)['turn']['answer']['kind'], 'blocked')
        self.assertFalse(self.gateway.sent)

    def test_private_history_cannot_send_or_disclose_targets(self):
        result = self.ask(CHANGE)
        self.assertEqual(result['turn']['answer']['kind'], 'preview')
        own = BASE+'/'+result['id']
        _, foreign = self.connect('other')
        _, other_session = self.connect()
        self.assertEqual(foreign.get(own).status_code,404)
        self.assertEqual(foreign.get(BASE).json()['history'],[])
        history = other_session.get(own)
        self.assertEqual(history.status_code,200)
        for word in ('confirmation','device-uid','signature',result['confirmation']):
            self.assertNotIn(word,history.text)
        self.assertEqual(self.decide(result,client=other_session).status_code,409)
        self.assertEqual(self.decide(result,headers={}).status_code,403)
        self.assertEqual(self.decide(result,headers={'x-modulinkr-command':'1'}).status_code,403)
        self.assertEqual(self.decide(result,value=10).status_code,422)
        self.assertEqual(self.decide(result,'cancel').json()['answer']['kind'],'cancelled')
        self.assertEqual(self.decide(result).status_code,409)
        self.assertFalse(self.gateway.sent)

    def test_confirm_revalidate_accept_and_verify(self):
        reply = self.ask(CHANGE)
        self.assertFalse(self.gateway.sent)
        self.assertEqual(self.decide(reply).json()['answer']['kind'],'sent')
        self.assertEqual(self.decide(reply).status_code,409)
        self.assertEqual(len(self.gateway.sent),1)
        self.assertEqual(self.ask(CHANGE)['turn']['answer']['kind'], 'blocked')
        def status():
            return self.client.get(BASE+'/'+reply['id']).json()['turns'][-1]['answer']
        self.gateway.sent[0]['created'] -= 2
        self.assertEqual(status()['kind'],'waiting')
        self.gateway.sent[0]['created'] -= 3
        self.assertEqual(status()['kind'],'verified')
        self.assertGreater(status()['measured'],status()['accepted'])
        self.assertEqual(len(self.gateway.sent),1)

    def test_gateway_reads_and_enqueues_in_an_isolated_sqlite_database(self):
        path = str(self.directory/'test.db')
        buf = GatewayBuffer(path)
        self.addCleanup(buf.close)
        uid, tag = '010101010101', self.gateway.tag
        identity.observe(buf.conn, 255, 'ffffffffffff', 1)
        identity.observe(buf.conn, 7, uid, 1)
        buf.conn.commit()
        action = dict(self.gateway.action, device=0, read_channels=[0], offset=0)
        read = dict(id='setpoint', device=0, device_name='Control', name='Consigna', unit='°C')
        buf.catalog_upsert(7, dict(device_uid=uid, node_name='Laboratorio', catalog_tag=tag,
                                   write_capable=True, writes=[action], reads=[read]))
        state = dict(service_online=True, nodes=[dict(origin=7, device_uid=uid, delivery_online=True, datos_s=30)])
        self.enterContext(patch.object(data.netstatus,'DB_PATH',path))
        self.enterContext(patch.object(data.netstatus,'network_state',return_value=state))
        self.enterContext(patch.object(data.commandapi.maintenanceapi,'check_operations'))
        def sample(ts, value):
            payload = json.dumps(dict(v=[value], st=[0], device_uid=uid, catalog_tag=tag))
            buf.conn.execute('INSERT INTO buffer(origin_id,device_uid,catalog_tag,ts,seq,t_recv,reads_json)'
                             ' VALUES(7,?,?,?,?,?,?)', (uid, tag, ts, ts, ts, payload))
            buf.conn.commit()
        sample(int(time.time())-9,24)
        gateway = data.Gateway()
        points = data.inventory(gateway)
        self.assertEqual(data.reading(points[1], time.time())['value'], 24)
        answer, target = controls.prepare(gateway, points[2], CHANGE, '26', True, True)
        self.assertEqual(answer['kind'],'preview')
        self.assertFalse(buf.conn.execute('SELECT id FROM modbus_commands').fetchall())
        controls.confirm(gateway, target, answer, lambda: None)
        self.assertEqual(answer['kind'],'sent')
        row = buf.conn.execute('SELECT id,state FROM modbus_commands').fetchone()
        self.assertEqual(tuple(row), (answer['operation'],'queued'))
        buf.conn.execute("UPDATE modbus_commands SET state='confirmed',created=?,updated=?",
                         (time.time()-7,time.time()-5))
        buf.conn.commit()
        sample(int(time.time())-1,26)
        controls.refresh(gateway,answer,time.time())
        self.assertEqual(answer['kind'],'verified')
        self.assertEqual(answer['observed'],26)

    def test_expired_superseded_or_changed_order_cannot_send(self):
        reply = self.ask(CHANGE)
        with patch('lirki_store.time.time',return_value=time.time()+91):
            self.assertEqual(self.decide(reply).status_code,409)
        reply = self.ask(CHANGE)
        self.gateway.tag = 'changed'
        self.assertEqual(self.decide(reply).json()['answer']['kind'],'blocked')
        reply = self.ask(CHANGE)
        self.gateway.action['ui']['max'] = 27
        self.assertEqual(self.decide(reply).json()['answer']['kind'],'blocked')
        reply = self.ask(CHANGE)
        self.ask('¿Qué hace la consigna?',reply)
        self.assertEqual(self.decide(reply).status_code,409)
        self.assertFalse(self.gateway.sent)

    def test_only_explicit_values_with_valid_step(self):
        for literal in ('61', '26,3', '-1', '22 °F'):
            result = self.ask('Cambia la consigna a '+literal)
            self.assertEqual(result['turn']['answer']['kind'],'invalid_value',literal)
            self.assertNotIn('confirmation',result)
        self.assertEqual(self.ask('¿Qué hace la consigna?')['turn']['answer']['kind'], 'write_info')
        self.assertEqual(self.ask('Pon la consigna a 22,5 °C')['turn']['answer']['requested'], 22.5)
        for question, literal in (('Ajusta a 123','23'),('Ajusta a -23','23'),('Ajusta a 0.23','23'),
                                  ('Ajusta en nodo 7','7'), ('Ajusta a 10','11')):
            with self.assertRaises(ValueError):
                controls.requested_value(self.gateway.action, literal, question)
        self.assertFalse(self.gateway.sent)

    def test_missing_acknowledgment_and_missing_readback(self):
        for result in ('unconfirmed', 'unverified', 'rejected'):
            self.gateway.result = result
            reply = self.ask(CHANGE)
            self.decide(reply)
            self.gateway.sent[-1]['created'] -= 20
            status = self.client.get(BASE+'/'+reply['id']).json()['turns'][-1]['answer']
            self.assertEqual(status['kind'],result)

    def test_readback_reports_a_different_value_without_repeating_the_write(self):
        reply = self.ask(CHANGE)
        self.decide(reply)
        state = self.gateway.control(7)
        op = state['operations'][0]
        now = time.time()
        op.update(state='confirmed', created=now-4, updated=now-3, verification='different',
                  observed_at=now-1, observed=23)
        with patch.object(self.gateway, 'control', return_value=state):
            answer = self.client.get(BASE+'/'+reply['id']).json()['turns'][-1]['answer']
        self.assertEqual(answer['kind'], 'different')
        self.assertEqual(answer['control']['observed'], 23)
        self.assertEqual(len(self.gateway.sent), 1)

    def test_action_without_readback_finishes_at_confirmation(self):
        op = dict(state='confirmed', created=91, updated=92, verification='unavailable',
                  device_uid='000000000007', device='fan', action='reset', value=True, id=1)
        answer = dict(kind='sent', control=dict(mode='action', origin=7), operation=op['id'],
                      requested=True, receipt=data.key_for(op['device_uid'], op['device'], op['action']))
        with patch.object(self.gateway, 'control', return_value=dict(operations=[op])):
            controls.refresh(self.gateway, answer, 93)
        self.assertEqual(answer['kind'], 'executed')
        self.assertNotIn('observed', answer)

    def test_bad_output_cannot_introduce_a_command(self):
        for value in ('{"intent":"propose","url":"https://example.test/"}', '{"text":"go"}', 'not json'):
            self.transport.side_effect = None
            self.transport.return_value = dict(status='completed',output_text=value)
            result = self.client.post(BASE+'/ask', json=dict(ASK, question='Temperatura'))
            self.assertEqual(result.status_code,503)
        self.assertFalse(self.gateway.sent)

    def test_signal_resources_context_and_history(self):
        self.assertTrue(self.ask('Estado de los nodos')['turn']['answer']['rows'])
        self.assertIn('cpu',self.ask('CPU del Gateway')['turn']['answer']['values'])
        self.assertTrue(self.ask('Señal LoRa')['turn']['answer']['rows'][0]['rssi'])
        self.assertEqual(len(self.client.get(BASE).json()['history']),3)
        self.assertEqual(data.resources({'resources':dict(measured_at=10,cpu_pct=9)},101),{})

    def test_server_readings_are_isolated_and_stale_cloud_observations_are_omitted(self):
        now = time.time()
        local = dict(resources=dict(measured_at=now,cpu_pct=9))
        cloud = dict(current=True, connected=True, measured_at=now, checked_at=now,
                     resources=dict(measured_at=now,cpu_pct=42,memory_used=4,memory_total=16),
                     disk=dict(current=True,checked_at=now,used=40,total=100))
        with patch.object(self.gateway, 'resources', return_value={'local':local, 'cloud':cloud}):
            def read():
                return self.ask('CPU del Servidor')['turn']['answer']
            answer = read()
            self.assertEqual(answer['values'], {'cpu':9})
            self.assertEqual(answer['server_values'], {'cpu':42, 'memory':25, 'storage':40})
            cloud['connected'] = False
            self.assertEqual(read()['server_values'], {})
            cloud.update(connected=True, measured_at=now-91)
            self.assertEqual(read()['server_values'], {})

    def test_time_zones_and_range(self):
        zone = 'Europe/Madrid'
        now = datetime(2026,12,15,12,tzinfo=ZoneInfo(zone)).timestamp()
        for day, expected in [('2026-03-29',23),('2026-10-25',25)]:
            start,end = agent.period(dict(period='custom',start=day,end=day),zone,now,None)
            self.assertEqual(end-start, expected*3600)
        with self.assertRaises(ai.SessionError):
            agent.period(dict(period='custom',start='2026-01-01',end='2026-03-02'),zone,now,None)
        self.assertEqual(agent.period(dict(period='previous'), zone, now, [2,3]),[2,3])

    def test_loss_of_device_identity_is_detected(self):
        initial = self.gateway.snapshot()
        replaced = deepcopy(initial)
        replaced['state']['nodes'][0]['device_uid'] = 'another'
        with patch.object(self.gateway, 'snapshot', side_effect=[initial,replaced]):
            result = self.client.post(BASE+'/ask', json=dict(ASK, question=CHANGE))
        self.assertEqual(result.status_code,409)
        self.assertFalse(self.gateway.sent)
