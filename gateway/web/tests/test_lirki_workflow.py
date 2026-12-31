"""Recorridos de gestión por el mismo hilo. Solo se utilizan servicios de prueba locales."""
from copy import deepcopy
from datetime import datetime
import json
import secrets
import time
from unittest.mock import patch
from zoneinfo import ZoneInfo

from test_lirki import ASK, BASE, HEADERS, ChatCase
import lirki_reports as reports

WIND = 'Crea una alarma si la velocidad del viento supera 6 m/s'


class WorkflowCase(ChatCase):
    def plan(self, action, literal='', target=None):
        def respond(base, key, payload, **kwargs):
            message = json.loads(payload['input'][0]['content'][0]['text'])
            targets = [int(i) for i, p in message['points'].items() if target and target(p)]
            output = dict(intent=action, targets=targets, literal=literal, period='24h', start='', end='',
                          chapter=0, passages=[])
            return dict(status='completed', output_text=json.dumps(output))
        self.transport.side_effect = respond

    def fields(self, response):
        return {f['key']:f for f in response['form']['fields']}

    def prepare(self, reply, *, client=None, status=200, cancel=False, backup_access=None, **changes):
        values = {k:f['initial'] for k, f in self.fields(reply).items()}
        values.update(changes)
        result = (client or self.client).post(BASE+'/prepare', json=dict(
            chat=reply['id'], revision=reply['revision'], values=values, cancel=cancel, backup_access=backup_access), headers=HEADERS)
        self.assertEqual(result.status_code, status, result.text)
        return result.json()

    def execute(self, reply, *, client=None, status=200, cancel=False, headers=HEADERS, **credentials):
        session = client or self.client
        request = dict(chat=reply['id'], revision=reply['revision'], decision='cancel' if cancel else 'apply',
                       credentials=credentials, confirmation=reply['confirmation'])
        response = session.post(BASE+'/execute', json=request, headers=headers)
        self.assertEqual(response.status_code, status, response.text)
        if status == 200:
            # Una respuesta interrumpida puede provocar un segundo envío de la misma decisión.
            repeated = session.post(BASE+'/execute', json=request, headers=headers)
            self.assertEqual(repeated.status_code, 409, response.json()['turn']['answer']['kind'])
        return response.json()

    def rules(self):
        return self.client.get('/api/alarms').json()['rules']

    def assert_reader_denied(self, question):
        _, reader = self.connect('reader', admin=False)
        response = reader.post(BASE+'/ask', json=dict(ASK, question=question))
        self.assertEqual(response.status_code, 403)


class WorkspaceTests(WorkflowCase):
    def test_device_configuration_uses_requested_node_and_effective_radio_permission(self):
        self.plan('device_config', target=lambda p: p['type'] == 'node' and p['origin'] == 7)
        question = 'Configura Modbus del nodo 7'
        self.assert_reader_denied(question)
        for radio in (False, True):
            with self.subTest(radio=radio):
                permissions = {'readings.view', 'nodes.configure'}
                if radio:
                    permissions.add('lora.configure')
                _, operator = self.connect('operator', admin=False, permissions=permissions)
                reply = self.ask(question, client=operator, node=8)
                answer = reply['turn']['answer']
                self.assertEqual((answer['kind'], answer['action']), ('editor', 'device_config'))
                self.assertEqual(reply['form']['origin'], 7)
                self.assertEqual(reply['form']['identity'], '000000000007')
                self.assertIs(reply['form']['radio'], radio)
                self.assertNotIn('identity', answer)
        self.assertFalse(self.gateway.sent)

    def test_direct_update_download_requires_review_without_installation(self):
        self.plan('update_prepare')
        question = 'Descarga la actualización'
        self.assert_reader_denied(question)
        draft = self.ask(question)
        components = {item['value'] for item in self.fields(draft)['component']['options']}
        self.assertIn('gateway', components)
        review = self.prepare(draft, component='gateway')
        answer = review['turn']['answer']
        self.assertEqual((answer['kind'], answer['action']), ('review', 'update_prepare'))
        self.assertIn(dict(key='component', code='gateway'), answer['facts'])
        self.assertIn(dict(key='downloaded', value=False), answer['facts'])
        self.assertEqual(self.execute(review, cancel=True)['turn']['answer']['kind'], 'cancelled')
        self.execute(review, status=409)

    def test_effective_mqtt_toggle_does_not_allow_other_services_or_clients(self):
        permissions = {'readings.view', 'integrations.mqtt.view','integrations.mqtt.toggle'}
        _, operator = self.connect('vega',admin=False,permissions=permissions)
        request = 'Activa el MQTT externo'
        self.assert_reader_denied(request)
        selected = self.ask(request,client=operator)
        self.assertEqual([o['value'] for o in self.fields(selected)['integration']['options']], ['mqtt'])
        toggle = self.prepare(selected,client=operator,integration='mqtt')
        review = self.prepare(toggle,client=operator,enabled=True)
        self.assertEqual(self.execute(review,client=operator)['turn']['answer']['kind'],'completed')
        for action, question in [('integration_settings', 'Activa BACnet'), ('access_create', 'Crea un acceso MQTT')]:
            self.plan(action)
            result = operator.post(BASE+'/ask',json=dict(ASK,question=question))
            self.assertEqual(result.status_code,403, result.text)

    def test_external_mqtt_and_updates_after_cancellation(self):
        def mqtt():
            return self.client.get('/api/integrations/mqtt').json()['enabled']

        selected = self.ask('activa el MQTT externo')
        self.assertEqual(self.fields(selected)['integration']['initial'], 'mqtt')
        toggle = self.prepare(selected, integration='mqtt')
        self.assertTrue(self.fields(toggle)['enabled']['initial'])
        cancelled = self.prepare(toggle, cancel=True)
        self.assertFalse(mqtt())
        query = self.ask('hay actualizaciones pendientes?', previous=cancelled)
        answer = query['turn']['answer']
        self.assertEqual((answer['kind'], answer['action']), ('details', 'updates'))
        status = self.client.get('/api/updates').json()['components']
        self.assertEqual([group[0]['code'] for group in answer['groups']], [row['component'] for row in status])
        self.assertEqual([group[3]['value'] for group in answer['groups']], [row['newer'] for row in status])
        toggle = self.prepare(self.ask('activa el MQTT externo'), integration='mqtt')
        review = self.prepare(toggle)
        self.assertFalse(mqtt())
        self.assertEqual(self.execute(review)['turn']['answer']['kind'], 'completed')
        self.assertTrue(mqtt())
        disable = self.prepare(self.ask('Desactiva el MQTT externo'), integration='mqtt')
        self.assertFalse(self.fields(disable)['enabled']['initial'])
        changed = self.prepare(disable, enabled=True)
        self.assertTrue(changed['turn']['answer']['facts'][-1]['value'])
        self.execute(changed, cancel=True)
        self.assertTrue(mqtt())

    def test_integration_default_is_bound_to_clear_request_and_selected_service(self):
        from lirki_admin import integration_request
        for request, service, enabled in (
            ('Activa el MQTT externo', 'mqtt', True),
            ('Please disable external MQTT.', 'mqtt', False),
            ('Activa l’MQTT extern', 'mqtt', True),
            ('Desactiva la integració MCP', 'mcp', False),
            ('Kanpoko MQTTa aktibatu', 'mqtt', True),
            ('Desactiva o MQTT externo', 'mqtt', False),
            ('Activa er MQTT extèrn', 'mqtt', True),
            ('Activa BACnet/IP', 'bacnet', True),
        ):
            with self.subTest(question=request):
                self.assertEqual(integration_request(request), (service, enabled))
        for question in ('Configura MQTT', 'No actives MQTT', 'Activa MQTT y desactiva MCP', '¿Activa MQTT?',
                         '¿Cómo activo MQTT?', 'Activa MQTT si hay un cliente', 'Activa el MQTT interno'):
            self.assertEqual(integration_request(question), (None, None))
        switched = self.prepare(self.ask('activa el MQTT externo'), integration='mcp')
        self.assertEqual(self.fields(switched)['enabled']['initial'],
                         self.client.get('/api/integrations/mcp').json()['enabled'])

    def test_missing_service_does_not_report_invalid_user_input(self):
        import httpx

        original = httpx.ASGITransport.handle_async_request

        async def missing(transport, request):
            if request.url.path in ('/api/updates', '/api/integrations/mqtt'):
                return httpx.Response(404, json={'detail': 'Not Found'})
            return await original(transport, request)

        with patch.object(httpx.ASGITransport, 'handle_async_request', missing):
            initial = self.ask('activa el MQTT externo')
            error = self.prepare(initial, status=503, integration='mqtt')
            self.assertIn('chat_data_unavailable', error.values())
            response = self.ask('hay actualizaciones pendientes?')
        self.assertEqual(response['turn']['answer'], dict(kind='failed', notice='chat_data_unavailable'))
        self.assertNotIn('confirmation', response)
        retry = self.ask('hay actualizaciones pendientes?', previous=response)
        self.assertEqual(retry['turn']['answer']['kind'], 'details')
        self.assertEqual(retry['revision'], 2)


class AlarmTests(WorkflowCase):
    def test_resource_alarms_preserve_the_host_unit_and_threshold(self):
        question = 'Crea una alarma de uso de recursos'
        self.plan('alarm_create')
        self.assert_reader_denied(question)
        draft = self.ask(question)
        self.assertIn('resource_high', {item['value'] for item in self.fields(draft)['kind']['options']})
        form = self.prepare(draft, kind='resource_high')
        fields = self.fields(form)
        self.assertEqual(len(self.fields(form)['component']['options']), 6)
        self.assertEqual(fields['threshold']['unit'], '%')
        values = dict(rule='CPU', component='server_cpu', threshold='80', hysteresis='5',
                      recipients=['team'], pending_seconds='90')
        for invalid in (dict(threshold='100'), dict(threshold='-1'), dict(hysteresis='81')):
            self.prepare(form, status=422, **{**values, **invalid})
        review = self.prepare(form, **values)
        self.assertFalse(self.rules())
        facts = {item['key']:item for item in review['turn']['answer']['facts']}
        self.assertEqual(facts['threshold']['unit'], '%')
        self.assertEqual(facts['hysteresis']['unit'], 'percentage_points')
        self.assertEqual(facts['component']['code'], 'server_cpu')
        self.execute(review)
        self.execute(review, status=409)
        rule, = self.rules()
        self.assertEqual(rule['pending_seconds'], 90)
        self.plan('alarm_edit')
        edit = self.prepare(self.ask('Edita la alarma'), rule=rule['id'])
        self.assertEqual(self.fields(edit)['kind']['initial'], 'resource_high')
        update = self.prepare(edit)
        self.assertEqual(self.fields(update)['component']['initial'], 'server_cpu')
        change = self.prepare(update, component='gateway_memory', threshold='75')
        self.execute(change)
        self.assertEqual(self.rules()[0]['condition'], dict(kind='resource_high', component='gateway_memory',
                                                            threshold=75, hysteresis=5))

    def test_generic_alarm_requires_condition_and_channel_before_creation(self):
        self.plan('alarm_create')
        question = 'Crea una alarma'
        self.assert_reader_denied(question)
        draft = self.ask(question)
        kinds = {item['value'] for item in self.fields(draft)['kind']['options']}
        self.assertTrue({'measurement_high', 'measurement_low', 'measurement_missing'} <= kinds)
        selection = self.prepare(draft, kind='measurement_missing')
        self.assertIn('channel_id', self.fields(selection))
        self.assertNotIn('confirmation', selection)
        self.assertFalse(self.rules())

    def test_low_temperature_alarm_applies_once_to_the_selected_channel(self):
        self.plan('alarm_low', '27', lambda p: p['type'] == 'read' and p['name'] == 'Temperatura' and p['origin'] == 7)
        question = 'Crea una alarma si la temperatura del nodo 7 es menor que 27 °C'
        self.assert_reader_denied(question)
        draft = self.ask(question)
        threshold = self.fields(draft)['threshold']
        self.assertEqual((threshold['initial'], threshold['unit']), ('27', '°C'))
        review = self.prepare(draft, recipients=['team'])
        self.assertEqual(review['turn']['answer']['kind'], 'review')
        self.assertFalse(self.rules())
        self.assertEqual(self.execute(review)['turn']['answer']['kind'], 'completed')
        self.execute(review, status=409)
        rule, = self.rules()
        condition = rule['condition']
        self.assertEqual((condition['kind'], condition['channel_id'], condition['threshold']),
                         ('measurement_low', 81, 27))
        self.assertEqual(rule['recipient_ids'], ['team'])

    def test_direct_mail_configuration_cancellation_preserves_settings(self):
        self.plan('mail_settings')
        question = 'Configura el correo electrónico'
        self.assert_reader_denied(question)
        before = self.client.get('/api/smtp').json()
        draft = self.ask(question)
        review = self.prepare(draft, host='smtp.example.org', sender_address='alarmas@example.org',
                              username='alarmas')
        answer = review['turn']['answer']
        self.assertEqual((answer['kind'], answer['action']), ('review', 'mail_settings'))
        self.assertEqual(answer['secrets'], ['password'])
        self.assertEqual(self.execute(review, cancel=True)['turn']['answer']['kind'], 'cancelled')
        self.assertEqual(self.client.get('/api/smtp').json(), before)
        self.assertFalse(self.gateway.mail_tests)

    def test_alarm_lifecycle_and_replay(self):
        start = self.ask(WIND)
        fields = self.fields(start)
        self.assertEqual(fields['threshold']['initial'], '6')
        self.assertEqual(fields['threshold']['unit'], 'm/s')
        self.assertEqual(fields['recipients']['initial'], [])
        self.assertEqual(fields['recipients']['suggestion'], dict(value='test', reason='ownEmail'))
        self.prepare(start, status=422)
        review = self.prepare(start, recipients=['team'])
        self.assertEqual(review['turn']['answer']['kind'], 'review')
        self.assertEqual(review['expires_in'], 90)
        self.assertFalse(self.rules())
        self.assertEqual(self.decide(review).status_code, 409)
        with self.assertLogs('modulinkr.lirki.actions', level='INFO') as captured:
            created = self.execute(review)['turn']['answer']
            self.execute(review, status=409)
        self.assertEqual(created['kind'], 'completed')
        self.assertEqual(created['facts'], review['turn']['answer']['facts'])
        self.assertEqual([entry.getMessage() for entry in captured.records],
                         [f'event=lirki.action action=alarm_high result=completed actor={self.user.log_actor}'])
        rule, = self.rules()
        duplicate = self.prepare(self.ask(WIND),recipients=['team'])
        self.assertEqual(duplicate['turn']['answer']['kind'],'existing')
        self.assertNotIn('confirmation',duplicate)
        self.assertEqual(len(self.rules()),1)
        self.assertEqual(rule['recipient_ids'], ['team'])
        self.assertEqual(rule['condition']['kind'], 'measurement_high')
        self.assertEqual(rule['condition']['channel_id'], 91)
        self.assertEqual(rule['condition']['threshold'], 6)
        for enabled, question in ((False,'Desactiva la alarma'), (True,'Activa la alarma')):
            proposal = self.prepare(self.ask(question),rule=rule['id'])
            self.assertEqual(self.execute(proposal)['turn']['answer']['kind'], 'completed')
            self.assertIs(self.rules()[0]['enabled'],enabled)
        edit = self.prepare(self.ask('Edita la alarma'),rule=rule['id'])
        condition = self.prepare(edit)
        values = self.prepare(condition)
        proposal = self.prepare(values, threshold='7,5', hysteresis='0,25', rule='Viento norte')
        self.assertEqual(self.execute(proposal)['turn']['answer']['kind'], 'completed')
        self.assertEqual(self.rules()[0]['condition']['threshold'],7.5)
        self.assertEqual(self.rules()[0]['condition']['hysteresis'],.25)
        self.assertIn('Viento norte', str(self.ask('Reglas de alarma')))
        delete = self.prepare(self.ask('Elimina la alarma'),rule=rule['id'])
        self.assertTrue(delete['turn']['answer']['danger'])
        self.assertEqual(self.execute(delete)['turn']['answer']['kind'], 'completed')
        self.assertFalse(self.rules())

    def test_implicit_threshold_units_and_change_of_recipient(self):
        for question in ('Crea una alarma de viento', 'Crea alarma de viento a 6 km/h',
                         'Crea alarma de viento en nodo 8', 'Crea alarma de viento si supera 6 mph'):
            initial = self.ask(question)
            self.assertEqual(self.fields(initial)['threshold']['initial'], '', question)
        self.assertEqual(self.fields(self.ask('Crea alarma de viento a 6 metros por segundo'))['threshold']['initial'],'6')
        review = self.prepare(self.ask(WIND), recipients=['team'])
        self.gateway.recipients.pop()
        self.assertEqual(self.execute(review)['turn']['answer']['kind'], 'not_applied')
        self.assertFalse(self.rules())

    def test_suggest_visible_node_without_selecting_it(self):
        self.plan('alarm_high', '27', lambda p: p.get('name') == 'Temperatura' and p['origin'] == 7)
        start = self.ask('Crea una alarma de temperatura por encima de 27 °C', node=8)
        f = self.fields(start)['channel_id']
        self.assertEqual(f['initial'],'')
        self.assertEqual(f['suggestion'],dict(value='93',reason='currentNode'))
        self.assertEqual({o['value'] for o in f['options']}, {'81','93'})
        other = self.prepare(start,channel_id='81')
        self.assertIn('7 ·', str(other['turn']['answer']['facts']))
        self.assertNotIn('suggestion', self.fields(self.ask('Crea una alarma de temperatura'))['channel_id'])
        self.assertFalse(self.rules())

    def test_neither_negation_nor_howto_proposes_a_change(self):
        self.plan('alarm_high', '6')
        for question in ('¿Cómo creo una alarma a 6 m/s?',  'No crees una alarma de viento a 6 m/s',
                         'Por favor, no crees ninguna alarma', '¿Qué pasaría si creo una alarma?',
                         'Please don’t create that alarm'):
            reply = self.ask(question)
            self.assertNotIn('confirmation', reply)
            self.assertNotIn('form', reply)
        self.assertFalse(self.rules())

    def test_cross_session_expiry_revocation_and_cancel(self):
        first = self.ask(WIND)
        _, other = self.connect()
        _, viewer = self.connect(admin=False)
        self.prepare(first,client=other,status=409,recipients=['team'])
        self.prepare(first,client=viewer,status=404,recipients=['team'])
        review = self.prepare(first,recipients=['test'])
        self.execute(review,headers={},status=403)
        self.execute(review,client=other,status=409)
        self.execute(review,client=viewer,status=404)
        self.assertEqual(self.execute(review,cancel=True)['turn']['answer']['kind'],'cancelled')
        self.execute(review,status=409)
        review = self.prepare(self.ask(WIND),recipients=['test'])
        with patch('lirki_store.time.time',return_value=time.time()+91):
            self.execute(review,status=409)
        first = self.ask(WIND)
        self.assertEqual(self.prepare(first,cancel=True)['turn']['answer']['kind'],'cancelled')
        self.assertFalse(self.rules())

    def mail_review(self, choice):
        setup = self.prepare(choice, **{next(iter(self.fields(choice))): 'mail_settings'})
        review = self.prepare(setup,host='smtp.example.org', sender_address='alarmas@example.org', username='alarmas')
        self.assertEqual(review['turn']['answer']['action'],'mail_settings')
        self.assertEqual(review['turn']['answer']['secrets'],['password'])
        self.assertIn(dict(key='security', code='starttls'), review['turn']['answer']['facts'])
        return review

    def test_configure_mail_then_review_same_rule_without_ever_sending_password_to_provider(self):
        self.gateway.smtp_state = 'unconfigured'
        choice = self.prepare(self.ask(WIND), recipients=['team'], rule='Alerta de viento')
        self.assertFalse(self.fields(choice)['alarmMail']['initial'])
        mail = self.mail_review(choice)
        secret = secrets.token_hex(24)
        resumed = self.execute(mail,password=secret)
        self.assertEqual(resumed['turn']['prerequisite'],'mail_settings')
        self.assertEqual(resumed['turn']['answer']['action'],'alarm_high')
        self.assertNotEqual(mail['confirmation'],resumed['confirmation'])
        self.assertFalse(self.rules())
        self.execute(mail,status=409,password=secret)
        self.assertEqual(self.execute(resumed)['turn']['answer']['kind'],'completed')
        rule, = self.rules()
        self.assertEqual(rule['name'],'Alerta de viento')
        self.assertEqual(rule['recipient_ids'],['team'])
        self.assertEqual(rule['condition']['threshold'],6)
        self.assertEqual(self.transport.call_count,1)
        self.assertNotIn(secret, str(self.transport.call_args_list))
        self.assertNotIn(secret, self.client.get(BASE+'/'+resumed['id']).text)
        self.assertNotIn(secret.encode(), (self.directory/'lirki.sqlite3').read_bytes())

    def test_continue_without_smtp_and_unknown_state(self):
        self.gateway.smtp_state = 'unconfigured'
        first = self.prepare(self.ask(WIND),recipients=['test'])
        review = self.prepare(first,alarmMail='withoutMail')
        self.assertEqual(review['turn']['answer']['notice'],'noMail')
        self.assertEqual(self.execute(review)['turn']['answer']['kind'],'completed')
        self.assertEqual(self.gateway.smtp_state, 'unconfigured')
        self.gateway.smtp_state = 'unavailable'
        review = self.prepare(self.ask(WIND),recipients=['team'])
        self.assertEqual(review['turn']['answer']['notice'],'mailUnknown')
        self.execute(review,cancel=True)
        self.assertEqual(len(self.rules()),1)

    def test_configuration_cancel_and_changed_rule_preserve_separate_effects(self):
        self.gateway.smtp_state = 'unconfigured'
        first = self.prepare(self.ask(WIND),recipients=['team'])
        self.execute(self.mail_review(first),cancel=True)
        self.assertEqual(self.gateway.smtp_state,'unconfigured')
        review = self.mail_review(self.prepare(self.ask(WIND),recipients=['team']))
        self.gateway.recipients.pop()
        reply = self.execute(review,password=secrets.token_hex())
        self.assertTrue(reply['turn']['answer']['resume_failed'])
        self.assertEqual(reply['turn']['answer']['kind'], 'completed')
        self.assertNotIn('confirmation',reply)
        self.assertFalse(self.rules())

    def test_recovered_alarm_and_delivery_details_in_same_thread(self):
        from lirki_management_fixture import DEPLOYMENT
        from api.alarm_store import AlarmObservation
        self.execute(self.prepare(self.ask(WIND),recipients=['team']))
        rule, = self.rules()
        now = int(time.time())
        for offset, above, reason, value in ((1,True,'threshold_above',7),(2,False,'threshold_normal',4)):
            self.gateway.alarm_store.record(DEPLOYMENT,rule['id'],rule['revision'],
                AlarmObservation(above, reason, now+offset, value),now+offset)
        self.plan('alarm_history')
        history = self.ask('Historial de alarmas')
        group, = history['turn']['answer']['groups']
        self.assertEqual(group[0]['value'],rule['name'])
        self.plan('deliveries')
        options = self.ask('Avisos de la alarma',previous=history)
        key = self.fields(options)['episode']['options'][0]['value']
        details = self.prepare(options,episode=key)['turn']['answer']
        self.assertEqual(details['action'],'deliveries')
        self.assertEqual({row[1]['code'] for row in details['groups']},{'opened','recovered'})
        self.assertIn('Turno de tarde',str(details['groups']))
        self.assertNotIn('Turno de tarde',str(self.transport.call_args_list))

    def test_mail_test_needs_its_own_confirmation(self):
        self.plan('mail_test')
        mail = self.mail_review(self.ask('Envía un correo de prueba'))
        first = self.execute(mail,password=secrets.token_hex())
        test = self.prepare(first,recipient='equipo@example.org')
        self.assertFalse(self.gateway.mail_tests)
        self.assertEqual(self.execute(test)['turn']['answer']['kind'],'mail_accepted')
        self.assertEqual(self.gateway.mail_tests,['equipo@example.org'])


class ReadingTests(WorkflowCase):
    def test_direct_comparison_keeps_both_channels_and_the_requested_interval(self):
        self.plan('compare', target=lambda p: p['type'] == 'read' and p['name'] == 'Temperatura')
        _, reader = self.connect('reader', admin=False)
        reply = self.ask('Compara las dos temperaturas de las últimas 24 horas', client=reader)
        answer = reply['turn']['answer']
        self.assertEqual(answer['kind'], 'statistics')
        self.assertTrue(answer['graph'])
        self.assertEqual(answer['period'][1] - answer['period'][0], 24 * 3600)
        self.assertCountEqual([(row['origin'], row['channel_id'], row['unit']) for row in answer['rows']],
                              [(7, 81, '°C'), (8, 93, '°C')])
        self.assertCountEqual(answer['channels'], [81, 93])
        self.assertNotIn('confirmation', reply)

    def test_fill_write_without_asking_model_again(self):
        step = self.ask('Cambia la consigna del laboratorio')
        field = self.fields(step)['requested']
        self.assertEqual((field['initial'],field['min'],field['max'],field['unit']),('',0,60,'°C'))
        self.prepare(step, status=422,requested='90')
        proposal = self.prepare(step,requested='22,5')
        self.assertEqual(proposal['turn']['answer']['requested'], 22.5)
        self.assertNotIn('_control_target',str(proposal))
        self.assertFalse(self.gateway.sent)
        self.assertEqual(self.transport.call_count,1)
        self.execute(proposal,status=409)
        self.assertEqual(self.decide(proposal).json()['answer']['kind'],'sent')
        self.assertEqual(self.gateway.sent[0]['value'],22.5)

    def test_write_needs_user_choice_even_when_viewing_a_matching_node(self):
        snapshot = self.gateway.snapshot()
        snapshot['catalogs'][1]['writes'] = [deepcopy(self.gateway.action)]
        self.enterContext(patch.object(self.gateway, 'snapshot', return_value=snapshot))
        self.plan('propose','20',lambda p: p['type']=='write' and p['origin']==7)
        request = self.ask('Cambia la consigna a 20 °C',node=7)
        field = self.fields(request)['write']
        self.assertEqual(field['initial'],'')
        self.assertEqual(len(field['options']),2)
        self.assertEqual(field['suggestion']['reason'],'currentNode')
        reply = self.prepare(request,write=field['suggestion']['value'])
        self.assertEqual(reply['turn']['answer']['requested'],20)
        self.assertFalse(self.gateway.sent)
        self.assertEqual(self.decide(reply,'cancel').status_code,200)

    def test_write_typed_select_and_switch(self):
        self.gateway.action.update(ui=dict(kind='select',options=[dict(label='Eco',value=18),dict(label='Normal',value=22)]))
        first = self.ask('Cambia la consigna del laboratorio')
        self.assertEqual(self.fields(first)['requested']['options'][1]['label'],'Normal')
        self.assertEqual(self.prepare(first,requested='1')['turn']['answer']['requested'],22)
        self.gateway.action.update(ui={}, function='write_single_coil')
        second = self.ask('Cambia la consigna del laboratorio')
        self.assertIs(self.prepare(second,requested='off')['turn']['answer']['requested'],False)
        self.assertFalse(self.gateway.sent)

    def test_coils_require_all_states_even_if_the_model_offers_a_number(self):
        self.gateway.action.update(ui={}, function='write_multiple_coils',count=3)
        step = self.ask('Cambia la consigna del laboratorio a 1')
        self.assertIn('coils',self.fields(step))
        self.prepare(step,status=422,coils='1 0')
        self.prepare(step,status=422,coils='1 2 0')
        proposal = self.prepare(step,coils='1 0 0')
        self.assertEqual(proposal['turn']['answer']['requested'],[True,False,False])
        self.assertFalse(self.gateway.sent)
        self.assertEqual(self.decide(proposal,'cancel').status_code,200)
        self.assertFalse(self.gateway.sent)

    def test_multiple_coil_verification_requires_every_boolean_in_order(self):
        self.gateway.action.update(ui={}, function='write_multiple_coils', count=3, type=None)
        for observed, expected in (([True, False, False], 'verified'),
                                   ([False, True, False], 'unverified'),
                                   ([True, False], 'unverified'),
                                   ([1, 0, 0], 'unverified')):
            with self.subTest(observed=observed):
                step = self.ask('Cambia la consigna del laboratorio')
                proposal = self.prepare(step, coils='1 0 0')
                self.assertEqual(self.decide(proposal).json()['answer']['kind'], 'sent')
                self.assertEqual(self.decide(proposal).status_code, 409)
                self.gateway.sent[-1]['created'] -= 5
                state = self.gateway.control(7)
                state['operations'][0]['observed'] = observed
                with patch.object(self.gateway, 'control', return_value=state):
                    result = self.client.get(BASE+'/'+proposal['id']).json()['turns'][-1]['answer']
                self.assertEqual(result['kind'], expected)
                if expected == 'verified':
                    self.assertEqual(result['observed'], observed)
                    self.assertGreater(result['measured'], result['accepted'])
        self.assertEqual(len(self.gateway.sent), 4)

    def test_sample_quality_pagination_and_stale_catalogue(self):
        page = self.ask('Muestras de temperatura del laboratorio')
        result = page['turn']['answer']
        self.assertTrue(result['more'])
        self.assertNotIn('next_before',result)
        self.assertIsNone(result['samples'][0]['value'])
        self.assertEqual(result['samples'][0]['quality'],'error')
        more = self.ask('Ver más', page, more=True)
        self.assertEqual(self.transport.call_count, 1)
        self.assertNotIn('more',more['turn']['answer'])
        self.assertEqual(more['turn']['answer']['period'],result['period'])
        self.assertLess(more['turn']['answer']['samples'][0]['captured'],result['samples'][-1]['captured'])
        page = self.ask('Muestras de temperatura del laboratorio')
        self.gateway.tag='new-catalog'
        response = self.client.post(BASE+'/ask',json=dict(ASK,chat=page['id'],revision=page['revision'],
                                                             more=True,question='Ver más'))
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.transport.call_count,2)

    def test_catalogue_topology_export_analysis_and_context(self):
        answer = self.ask('Catálogo',screen='settings',field='smtp-password')['turn']['answer']
        self.assertNotIn('smtp-password',str(self.transport.call_args))
        self.assertEqual(answer['kind'],'catalog')
        command = next(r for r in answer['rows'] if r['type']=='write')
        self.assertEqual((command['minimum'],command['maximum'],command['step']),(0,60,.5))
        self.assertEqual(self.ask('Topología')['turn']['answer']['kind'],'topology')
        self.assertEqual(self.ask('CSV de temperatura del laboratorio')['turn']['answer']['channels'],[81])
        trend = self.ask('Tendencia de temperatura del laboratorio')['turn']['answer']['analysis']
        self.assertEqual(trend['outliers'],1)
        self.assertLess(trend['slope_per_hour'],0)
        self.plan('signal_history',target=lambda p: p['type']=='node' and p['origin']==7)
        points = self.ask('Señal LoRa anterior en el nodo 7')['turn']['answer']['samples']
        self.assertEqual(points[0]['snr'],0)

    def test_signal_history_scopes_uid_and_does_not_repeat_receipts_on_pagination(self):
        import sqlite3
        import lirki_data as data
        from gateway_metrics import initialize_observations
        path = self.directory/'observations.db'
        node = dict(origin=7,device_uid='000000000007')
        point = dict(origin=7,node=node)
        with sqlite3.connect(path) as db:
            initialize_observations(db)
            def record(ts,signal):
                db.execute('INSERT INTO gateway_observations(sample_id,ts,valid_until,resources,nodes) '
                           'VALUES(?,?,?,?,?)',(str(ts),ts,ts+35,'{}',json.dumps([signal])))
            for t in range(1000,1900,60):
                for at in (t,t+30):
                    record(at,node | dict(signal_at=t,rssi=-80,snr=0))
            record(1900,node | dict(device_uid='000000000008',signal_at=1899,snr=2))
            record(1930,node | dict(origin=8,signal_at=1929,snr=-1))
            record(1960,node)
        db.close()
        gateway = data.Gateway()
        with patch.object(data.netstatus,'DB_PATH',path):
            first = gateway.signal_history(point,[1000,2000],None)
            self.assertEqual(len(first['samples']),12)
            self.assertEqual(first['samples'][0],dict(captured=1840,rssi=-80,snr=0))
            second = gateway.signal_history(point,[1000,2000],first['next_before'])
            self.assertIsNone(second['next_before'])
            self.assertEqual([row['captured'] for row in first['samples']+second['samples']],list(range(1840,999,-60)))
            self.assertEqual(gateway.signal_history(point,[1900,2000],None)['samples'],[])

    def test_schedule_scope_retention_and_removal(self):
        self.enterContext(patch.object(reports, 'report_allowed', return_value=True))
        draft = self.ask('Programa un informe de temperatura del laboratorio')
        proposal = self.prepare(draft,hour='9',frequency='daily')
        result = self.execute(proposal)['turn']['answer']
        self.assertEqual(result['kind'],'scheduled')
        self.assertEqual(result['action'],'schedule_report')
        self.assertEqual(next(row['value'] for row in result['facts'] if row['key']=='hour'),'09:00')
        again = self.prepare(self.ask('Informe de temperatura del laboratorio'),hour='9',frequency='daily')
        self.assertEqual(again['turn']['answer']['kind'],'existing')
        self.assertNotIn('confirmation',again)
        store = self.client.app.state.conversations
        _, viewer = self.connect('nobody')
        self.assertEqual(self.ask('Informes',client=viewer)['turn']['answer']['reports'],[])
        count = self.transport.call_count
        due = result['due']
        self.assertFalse(reports.generate_one(store,self.gateway,due-1))
        for index in range(6):
            with patch.object(self.gateway, 'statistics',return_value=[dict(channel_id=81, node_id=7,
                    read_id='temp', unit='°C', valid_count=2, minimum=20, maximum=24,
                    minimum_at=due-100, maximum_at=due-10, average=22)]):
                self.assertTrue(reports.generate_one(store,self.gateway,due))
                self.assertFalse(reports.generate_one(store,self.gateway,due))
            due = reports.summaries(store,self.user.actor)[0]['due']
        self.assertEqual(count,self.transport.call_count)
        row, = self.ask('Informes')['turn']['answer']['reports']
        self.assertEqual(len(row['runs']),5)
        self.assertEqual(row['runs'][0]['row']['average'],22)
        self.assertNotIn('id',row)
        self.gateway.tag = 'obsolete'
        self.assertTrue(reports.generate_one(store,self.gateway,due))
        self.assertIsNone(reports.summaries(store,self.user.actor)[0]['runs'][0]['row'])
        self.plan('report_remove')
        selection = self.ask('Elimina mi informe')
        key = self.fields(selection)['report']['options'][0]['value']
        remove = self.prepare(selection,report=key)
        removed=self.execute(remove)['turn']['answer']
        self.assertEqual((removed['kind'],removed['action']),('completed','report_remove'))
        self.assertFalse(reports.summaries(store,self.user.actor))

    def test_dst_local_reports_and_weekly_boundary(self):
        zone = 'Europe/Madrid'
        def local(when):
            return datetime.fromisoformat(when).replace(tzinfo=ZoneInfo(zone)).timestamp()
        for when,hours in (('2026-03-29T08:00',23),('2026-10-25T08:00',25)):
            due = local(when)
            previous = reports.due_at(due,zone,'daily',8,True)
            self.assertEqual(due-previous,hours*3600)
        due = reports.due_at(local('2026-12-15T07:00'),zone,'weekly',6)
        self.assertEqual(due,local('2026-12-21T06:00'))

    def test_target_cannot_contradict_an_explicit_node_or_default_to_the_open_screen(self):
        for question in ('Cambia la consigna del nodo 8 a 22','Crea una alarma de viento en el nodo 7 a 6 m/s'):
            reply = self.ask(question)
            self.assertEqual(reply['turn']['answer']['kind'],'missing')
            self.assertNotIn('confirmation',reply)
        self.plan('node_edit',target=lambda row:row['type']=='node' and row['origin']==7)
        form = self.ask('Modifica el nodo',node=8)
        field = self.fields(form)['device_uid']
        self.assertFalse(field['initial'])
        self.assertEqual(field['suggestion']['reason'],'currentNode')
        self.assertEqual(self.prepare(form,device_uid=field['suggestion']['value'])['form']['origin'],8)
        self.assertEqual(self.ask('Modifica el nodo 7',node=8)['form']['origin'],7)
        self.assertEqual(self.ask('Modifica el nodo 8',node=8)['turn']['answer']['kind'],'missing')
        self.assertFalse(self.gateway.sent)

    def test_secrets_are_rejected_before_provider_and_history(self):
        for label in ('Mi contraseña es ', 'My password is ', 'Mi clave de API es ', 'Contrasinal: '):
            secret = secrets.token_hex()
            response = self.client.post(BASE+'/ask',json=dict(ASK,question=label+secret))
            self.assertEqual(response.status_code,422)
            self.assertEqual(response.json()['detail'],'chat_secret')
            self.assertNotIn(secret, response.text)
        self.assertEqual(self.transport.call_count,0)

    def test_native_step_is_one_use_and_cannot_switch_operation(self):
        draft = self.ask('Añade un nodo')
        self.assertEqual(draft['turn']['answer']['kind'],'editor')
        def claim(op):
            return self.client.post(BASE+'/equipment',json=dict(chat=draft['id'],revision=draft['revision'],
                                                                 operation=op),headers=HEADERS)
        with self.assertLogs('modulinkr.lirki.actions', level='INFO') as captured:
            self.assertEqual(claim('restore').status_code,409)
            self.assertEqual(claim('lora').status_code,409)
            self.assertEqual(claim('usb').status_code,200)
            self.assertEqual(claim('usb').status_code,409)
        self.assertEqual([entry.getMessage() for entry in captured.records],
                         [f'event=lirki.equipment action=node_create operation=usb actor={self.user.log_actor}'])
        self.assertEqual(self.client.get(BASE+'/'+draft['id']).json()['turns'][-1]['answer']['kind'],'native')
        other = self.ask('Añade un nodo')
        cancelled = self.client.post(BASE+'/prepare',json=dict(chat=other['id'],revision=other['revision'],
                                                                cancel=True),headers=HEADERS)
        self.assertEqual(cancelled.json()['turn']['answer']['kind'],'cancelled')
        self.assertEqual(self.client.post(BASE+'/equipment',json=dict(chat=other['id'],revision=other['revision'],
                                                                    operation='usb'),headers=HEADERS).status_code,409)
        self.assertFalse(self.gateway.sent)


class ManagementTests(WorkflowCase):
    def setUp(self):
        super().setUp()
        self.gateway.service = self
        self.states, self.writes, self.accept = {}, [], None

    def call(self, method, path, body, headers):
        if method=='GET':
            return deepcopy(self.states[path])
        self.assertEqual(method,'POST')
        self.writes.append(path)
        self.assertIsNotNone(self.accept,path)
        return deepcopy(self.accept(path, body, headers))

    def test_users_lists_profile_and_status_without_changes(self):
        self.states['/api/identity/users'] = dict(
            revision=1, profiles=[dict(id='limited', label='Consulta')],
            accounts=[dict(id='person', username='operacion', profileId='limited', enabled=False)])
        self.plan('users')
        question = 'Lista los usuarios'
        self.assert_reader_denied(question)
        reply = self.ask(question)
        answer = reply['turn']['answer']
        self.assertEqual((answer['kind'], answer['action']), ('details', 'users'))
        group, = answer['groups']
        facts = {item['key']: item['value'] for item in group}
        self.assertEqual(facts, dict(username='operacion', profile='Consulta', enabled=False))
        self.assertNotIn('confirmation', reply)
        self.assertFalse(self.writes)

    def test_backups_lists_gateway_and_server_without_starting_a_job(self):
        rows = [dict(backup_id=key * 32, component=name, size_bytes=size, encrypted=True)
                for key, name, size in [('a', 'gateway', 100), ('b', 'server', 200)]]
        self.states['/api/backups'] = dict(backups=rows)
        self.plan('backups')
        question = 'Lista las copias de seguridad'
        self.assert_reader_denied(question)
        reply = self.ask(question)
        answer = reply['turn']['answer']
        self.assertEqual(answer['kind'], 'backups')
        self.assertCountEqual([(row['component'], row['size_bytes']) for row in answer['backups']],
                              [('gateway', 100), ('server', 200)])
        self.assertNotIn('confirmation', reply)
        self.assertFalse(self.writes)

    def test_integration_disabled_service_before_access_and_one_time_credential(self):
        base = '/api/integrations/mqtt'
        read, write = 'a'*32, 'b'*32
        points = [dict(key=key,direction=d,origin=7,node_name='Sala',device_name='Medidor',
                       name=d,unit='V',entry_id='volts') for key,d in ((read,'read'),(write,'write'))]
        self.states[base] = dict(available=True,enabled=False,points=points,clients=[dict(client_id='old',name='Cuenta')])
        self.plan('access_create','MQTT')
        service = self.ask('Crea un acceso MQTT')
        self.assertEqual(self.fields(service)['integration']['initial'],'mqtt')
        points = self.prepare(service)
        self.assertEqual(self.fields(points)['write_points']['initial'],[])
        draft = self.prepare(points,name='Consulta',read_points=[read])
        self.assertFalse(self.writes)
        enable = self.prepare(draft,disabledService='integration_settings')
        self.assertEqual(enable['turn']['answer']['notice'],'enableExisting')
        password = secrets.token_hex()
        def accept(path,body,headers):
            if path==base+'/settings':
                self.assertEqual(body,dict(enabled=True))
                self.states[base]['enabled'] = True
                return dict(enabled=True)
            self.assertEqual(path,base+'/clients')
            self.assertEqual(body,dict(name='Consulta',read_points=[read],write_points=[]))
            self.states[base]['clients'].append(dict(client_id='new_client',name=body['name']))
            return dict(client_id='new_client',password=password,status=self.states[base])
        self.accept = accept
        pending = self.execute(enable)
        self.assertEqual(pending['turn']['prerequisite'],'integration_settings')
        self.assertEqual(self.writes,[base+'/settings'])
        created = self.execute(pending)
        self.assertEqual(created['disclosure']['password'],password)
        self.assertEqual(created['turn']['answer']['kind'],'completed')
        self.assertNotIn(password,str(self.transport.call_args_list))
        self.assertNotIn(password,self.client.get(BASE+'/'+pending['id']).text)
        self.assertNotIn(password.encode(),(self.directory/'lirki.sqlite3').read_bytes())
        self.plan('access_revoke')
        account = self.prepare(self.ask('Revoca el acceso'),integration='mqtt')
        review = self.prepare(account,access='new_client')
        self.accept = lambda path,body,headers:dict(clients=[])
        self.execute(review)
        self.assertEqual(self.writes[-1],base+'/clients/new_client/revoke')

    def test_mcp_scope_history_authorization_and_bound_account(self):
        base = '/api/integrations/mcp'
        read = 'd'*32
        self.states[base] = dict(installed=True,available=True,configured=True,enabled=False,points=[
            dict(key='a'*32,direction='write',origin=7,node_name='Sala',device_name='Medidor',name='Acción',unit=''),
            dict(key=read,direction='read',origin=7,node_name='Sala',device_name='Medidor',name='Tensión',unit='V')
        ],clients=[])
        self.states[base+'/directory'] = dict(applications=[dict(oauth_client_id='app',subject='test',
                                                              name='Local',allow_writes=False)],accounts=[])
        self.plan('access_create')
        service = self.prepare(self.ask('Configura el acceso'),integration='mcp')
        points = self.prepare(service,application='app')
        self.assertNotIn('write_points',self.fields(points))
        self.prepare(points,status=422,name='Invitado',allow_history=True)
        self.prepare(points,status=422,name='Invitado',read_points=[read],write_points=['a'*32])
        draft = self.prepare(points,name='Invitado',read_points=[read],allow_history=True)
        proposal = self.prepare(draft,disabledService='keepDisabled')
        self.assertEqual(proposal['turn']['answer']['notice'],'networkScope')
        def accept(path,body,headers):
            self.assertEqual(body,dict(oauth_client_id='app',subject='test',read_points=[read],write_points=[],
                                       name='Invitado',allow_history=True))
            return dict(client_id='mcp_client',status=dict(clients=[dict(client_id='mcp_client',**body)]))
        self.accept = accept
        self.assertIsNone(self.execute(proposal)['disclosure'])
        self.assertEqual(self.writes,[base+'/clients'])

    def test_changed_authorization_or_catalogue_withdraws_offer(self):
        self.plan('access_create')
        _, viewer = self.connect(admin=False)
        request = viewer.post(BASE+'/ask',json=dict(ASK,question='Crea un acceso'))
        self.assertEqual(request.status_code,403)
        self.states['/api/integrations/database'] = dict(available=True,enabled=True,clients=[])
        form = self.prepare(self.ask('Crea el acceso'),integration='database')
        review = self.prepare(form,name='Prueba',public_key='ssh-ed25519 '+secrets.token_urlsafe(34))
        self.states['/api/integrations/database']['available'] = False
        self.assertEqual(self.execute(review)['turn']['answer']['kind'],'not_applied')
        self.assertFalse(self.writes)

    def test_gateway_and_server_settings_with_revision_and_probe(self):
        self.plan('gateway_settings')
        gateway = '/api/ajustes'
        self.states[gateway] = dict(locale='es',timezone='auto')
        proposed = self.prepare(self.ask('Cambia los ajustes del Gateway'),timezone='Europe/Madrid')
        self.states[gateway]['locale']='en'
        self.assertEqual(self.execute(proposed)['turn']['answer']['kind'],'not_applied')
        self.assertFalse(self.writes)
        self.accept = lambda path,body,headers:dict(ok=True,**body)
        self.assertEqual(self.execute(self.prepare(self.ask('Cambia el idioma'),locale='ca'))['turn']['answer']['kind'],'completed')
        server = '/api/cloud/connection'
        self.states[server]=dict(config=dict(url='https://example.test/'),connection_id='id')
        self.plan('server_settings')
        form = self.ask('Cambia la URL del Servidor')
        for url in ('http://example.test', 'https://name@example.test','https://example.test/?x=42'):
            self.prepare(form,status=422,url=url)
        review = self.prepare(form,url='https://example.test/v2')
        def save(path,body,headers):
            if path==server:
                self.states[server]['config']=body
            return dict(ok=True)
        self.accept = save
        self.assertEqual(self.execute(review)['turn']['answer']['kind'],'completed')
        self.assertEqual(self.writes,[gateway,server+'/test',server])

    def test_user_management_password_not_sent_as_conversation_text(self):
        base = '/api/identity/users'
        state = self.states[base] = dict(accounts=[],actorId='test',revision=1,policy=dict(emailDelivery='available'),
            profiles=[dict(id='limited',label='Consulta',administrator=False)],
            permissionGroups=[dict(permissions=['readings.view','nodes.configure','users.manage'])])
        self.plan('user_create')
        first = self.ask('Crea una cuenta')
        proposal = self.prepare(first, username='operacion',name='Turno',email='turno@example.org',mobile='+34600000000',
                                profileId='limited',delivery='manual')
        password = secrets.token_hex(18)
        def save(path,body,headers):
            state['revision'] += 1
            if path.endswith('/create'):
                self.assertEqual(body['data'].pop('password'),password)
                state['accounts'].append(dict(id='person',enabled=True,**body['data']))
                return dict(state, createdAccountId='person')
            else:
                self.assertEqual(body['subject'],'person')
                state['accounts'][0].update(body['data'])
            return state
        self.accept = save
        self.assertEqual(self.execute(proposal,password=password)['turn']['answer']['kind'],'completed')
        self.assertNotIn(password,(self.directory/'lirki.sqlite3').read_bytes().decode('latin1'))
        self.assertNotIn(password,str(self.transport.call_args_list))
        for action,operation in [('user_permissions','edit'), ('user_edit','edit'),('user_disable','state'),
                                 ('user_enable','state'),('user_sessions','sessions'),('user_unlock','unlock')]:
            self.plan(action)
            reply = self.prepare(self.ask('Gestiona la cuenta'),account='person')
            if action=='user_permissions':
                self.assertNotIn('users.manage',str(reply))
                self.prepare(reply,allow=['readings.view'],deny=['readings.view'],status=422)
                reply = self.prepare(reply,allow=['readings.view'],deny=['nodes.configure'])
            elif action=='user_edit':
                reply = self.prepare(reply,mobile='+34600000001')
            self.assertEqual(self.execute(reply)['turn']['answer']['kind'],'completed')
            self.assertEqual(self.writes[-1],'/api/identity/operations/'+operation)

    def test_creating_an_account_distinguishes_invitation_failure_from_creation(self):
        base = '/api/identity/users'
        state = self.states[base] = dict(accounts=[], actorId='test', revision=1, policy=dict(emailDelivery='available'),
            profiles=[dict(id='limited', label='Consulta', administrator=False)], permissionGroups=[])
        self.plan('user_create')
        for delivery in ('failed', 'sent'):
            account = self.prepare(self.ask('Crea un usuario'), username='operacion_' + delivery, name='Turno',
                                   email='turno@example.org', mobile='+34600000000', profileId='limited', delivery='email')
            self.assertFalse(account['turn']['answer']['secrets'])
            def create(path, body, headers):
                self.assertEqual(body['data']['delivery'], 'email')
                self.assertNotIn('password', body['data'])
                state['revision'] += 1
                state['accounts'].append(dict(id=delivery, enabled=True, initialDelivery=delivery, **body['data']))
                return dict(state, createdAccountId=delivery)
            self.accept = create
            reply = self.execute(account)['turn']['answer']
            self.assertEqual((reply['kind'],reply['invitation']), ('completed',delivery))
            self.execute(account, status=409)
        self.assertEqual(len(self.writes), 2)

    def test_backup_creation_never_exposes_passphrase(self):
        base = '/api/backups'
        self.states[base] = dict(backups=[],server=dict(source_available=True,address='server.example.org'))
        self.plan('backup_create')
        for component in ('gateway','server'):
            review = self.prepare(self.ask('Crea una copia'),component=component)
            self.assertEqual(review['turn']['answer']['secrets'],['passphrase'])
            secret = secrets.token_hex(20)
            fingerprint = secrets.token_hex(32)
            def capture(path,body,headers):
                self.assertEqual(body['passphrase'],secret)
                self.assertIsNone(body['access_id'])
                row = dict(component=component,backup_id=secrets.token_hex(16),encrypted=True,size_bytes=10)
                if component == 'server':
                    row['backup_fingerprint'] = fingerprint
                self.states[base]['backups'].append(row)
                return row
            self.accept = capture
            result = self.execute(review,passphrase=secret)
            self.assertEqual(result['turn']['answer']['backups'][0]['component'],component)
            self.assertNotIn(secret,str(result))
            self.assertNotIn(secret.encode(),(self.directory/'lirki.sqlite3').read_bytes())
            if component == 'server':
                self.assertEqual(result['disclosure'],dict(backup_fingerprint=fingerprint))
                self.assertNotIn(fingerprint,self.client.get(BASE+'/'+review['id']).text)
        self.plan('backup_restore')
        restore = self.ask('Restaura la copia')
        self.assertEqual(restore['turn']['answer']['kind'],'restore')
        self.assertEqual(restore['form']['server']['address'],'server.example.org')
        self.assertNotIn('server.example.org',self.client.get(BASE+'/'+restore['id']).text)

    def test_temporary_server_access_is_bound_to_the_backup_confirmation(self):
        base = '/api/backups'
        state = self.states[base] = dict(backups=[], server=dict(source_available=False, address='server.example.org'))
        self.plan('backup_create')
        secret, access = secrets.token_hex(20), secrets.token_hex(16)
        def capture(path, body, headers):
            self.assertEqual(body, dict(component='server', access_id=access, passphrase=secret))
            row = dict(component='server', backup_id=secrets.token_hex(16), encrypted=True,
                       backup_fingerprint=secrets.token_hex(32))
            state['backups'].append(row)
            return row
        self.accept = capture
        for match in (False, True):
            pending = self.prepare(self.ask('Crea una copia del Servidor'), component='server')
            self.assertEqual(self.fields(pending)['host']['type'], 'ssh')
            self.prepare(pending, host='server.example.org', status=422)
            review = self.prepare(pending, host='server.example.org', backup_access=access)
            self.assertIn('server.example.org', str(review['turn']['answer']['facts']))
            self.assertNotIn(access, str(review))
            result = self.execute(review, passphrase=secret, access_id=access if match else secrets.token_hex(16))
            self.assertEqual(result['turn']['answer']['kind'], 'backups' if match else 'not_applied')
            self.assertNotIn(access.encode(), (self.directory/'lirki.sqlite3').read_bytes())
            self.assertEqual(len(self.writes), int(match))

    def test_download_is_separate_from_install_and_bound_to_hash(self):
        base = '/api/updates'
        row = dict(component='gateway',installed=['1.0.0'],available='1.1.0',newer=True,sha256='a'*64,downloaded=False,blocked_by=[])
        state = self.states[base] = dict(components=[row])
        def run(path,body,headers):
            self.assertEqual(body['sha256'],row['sha256'])
            if path==base+'/prepare/gateway':
                row['downloaded']=True
            return state
        self.accept = run
        self.plan('update_install')
        first = self.prepare(self.ask('Instala la versión nueva'),component='gateway')
        download = self.prepare(first,downloadFirst='update_prepare')
        self.assertEqual(download['turn']['answer']['action'],'update_prepare')
        self.assertFalse(self.writes)
        install = self.execute(download)
        self.assertEqual(install['turn']['prerequisite'],'update_prepare')
        self.assertEqual(self.writes,[base+'/prepare/gateway'])
        row['sha256']='b'*64
        self.assertEqual(self.execute(install)['turn']['answer']['kind'],'not_applied')
        self.assertEqual(self.writes,[base+'/prepare/gateway'])
        second = self.prepare(self.ask('Instala la versión nueva'),component='gateway')
        self.assertEqual(self.execute(second)['turn']['answer']['kind'],'queued')
        self.assertEqual(self.writes[-1],base+'/install/gateway')

    def test_gateway_communications_require_identity_and_explicit_review(self):
        radio = '/api/radio'
        mqtt = '/api/mqtt'
        self.states[radio+'/estado'] = dict(port='/dev/old', ports=[dict(port='/dev/test')])
        self.states[mqtt+'/estado'] = dict(config=dict(host='old.example.org',port=8883),
                                           identity=dict(fingerprint='a'*64))
        self.plan('radio_settings')
        radio_choice = self.ask('Cambia el puerto de la radio')
        self.prepare(radio_choice,radioPort='/dev/missing',status=409)
        review = self.prepare(radio_choice,radioPort='/dev/test')
        self.assertEqual(review['turn']['answer']['notice'],'restart_communications')
        self.assertFalse(self.writes)
        self.accept = lambda path,body,headers:dict(ok=True,**body)
        self.assertEqual(self.execute(review)['turn']['answer']['kind'],'completed')
        self.assertEqual(self.writes,[radio+'/puerto'])
        self.plan('mqtt_settings')
        def arrange():
            return self.prepare(self.ask('Configura el broker MQTT interno'),broker='new.example.org')
        self.accept = lambda *args:dict(ok=True,state='verified',fingerprint='b'*64)
        self.assertEqual(self.execute(arrange())['turn']['answer']['kind'],'not_applied')
        self.assertEqual(self.writes[1:],[mqtt+'/probar'])
        def apply(path,body,headers):
            if path==mqtt+'/probar':
                return dict(ok=True,state='verified',fingerprint='a'*64)
            self.states[mqtt+'/estado']['config'] = body
            return dict(ok=True)
        self.accept = apply
        self.assertEqual(self.execute(arrange())['turn']['answer']['kind'],'completed')
        self.assertEqual(self.writes[2:],[mqtt+'/probar',mqtt+'/guardar'])

    def test_proxy_verifies_revision_and_excludes_password_from_history(self):
        from proxy_settings import ProxySettings
        from proxy_api import proposed_settings
        base = '/api/conexiones/proxy'
        current = ProxySettings()
        self.states[base] = json.loads(json.dumps(current.public()))
        self.plan('proxy_settings')
        manual = self.prepare(self.ask('Configura el proxy'),proxyMode='manual')
        review = self.prepare(manual,proxyHost='proxy.example.org',port='3128',proxyUser='operador',
                              bypass='gateway.example.org, .internal.example')
        self.assertEqual(review['turn']['answer']['secrets'],['password'])
        self.assertFalse(self.writes)
        password = secrets.token_hex()
        def accept(path,body,headers):
            self.assertEqual(path,base)
            candidate = proposed_settings(body,current)
            self.assertEqual(candidate.password,password)
            return json.loads(json.dumps(candidate.public() | dict(revision=current.revision+1)))
        self.accept = accept
        self.assertEqual(self.execute(review,password=password)['turn']['answer']['kind'],'completed')
        self.assertNotIn(password,str(self.transport.call_args_list))
        self.assertNotIn(password,self.client.get(BASE+'/'+review['id']).text)
        self.assertNotIn(password.encode(),(self.directory/'lirki.sqlite3').read_bytes())

    def test_bacnet_reads_and_writes_are_separate_and_require_a_peer_when_restricted(self):
        path = '/api/bacnet'
        key = 'a'*32
        self.states[path] = dict(revision=1,settings=dict(enabled=False,name='Servidor',instance=1,
            udp_port=47808,restrict_write_peers=True,write_peers=[]),points=[
            dict(key=key,direction='write',origin=7,node_name='Sala',device_name='Medidor',
                 name='Escritura',unit='',selected=False)])
        self.plan('integration_settings')
        form = self.prepare(self.ask('Activa BACnet/IP'),integration='bacnet')
        self.assertTrue(self.fields(form)['enabled']['initial'])
        self.prepare(form,status=422,enabled=True,write_points=[key])
        review = self.prepare(form,enabled=True,write_points=[key],write_peers='192.0.2.1')
        self.assertTrue(review['turn']['answer']['danger'])
        self.assertFalse(self.writes)
        def accept(destination,body,headers):
            self.assertEqual(destination,path)
            self.assertEqual(body['selected'],[key])
            self.assertEqual(body['settings']['write_peers'],['192.0.2.1'])
            return dict(settings=body['settings'],points=[dict(key=key,selected=True)])
        self.accept = accept
        self.assertEqual(self.execute(review)['turn']['answer']['kind'],'completed')

    def test_radio_installation_requires_exact_verified_image_and_current_link(self):
        image = 'e'*64
        row = dict(component='radio', installed=['1.0.0'], available='1.1.0', newer=True, sha256=image,
                   downloaded=True, blocked_by=[])
        status = self.states['/api/updates'] = dict(components=[row])
        radio = self.states['/api/radio/estado'] = dict(connected=True, updating=False, update_available=True,
            available_version='1.1.0', available_image_id=image)
        def submit(path, body, headers):
            if path == '/api/updates/check':
                return status
            self.assertEqual(path, '/api/radio/firmware/update')
            self.assertEqual(body, dict(expected_version='1.1.0', expected_image_id=image, recovery=False))
            return dict(ok=True)
        self.accept = submit
        self.plan('update_check')
        check = self.ask('Comprueba si hay actualizaciones')
        self.assertFalse(self.writes)
        self.assertEqual(self.execute(check)['turn']['answer']['kind'], 'details')
        self.plan('update_install')
        for change in (dict(connected=False), dict(updating=True), dict(available_image_id='d'*64)):
            proposal = self.prepare(self.ask('Actualiza la radio'), component='radio')
            with patch.dict(radio, change):
                self.assertEqual(self.execute(proposal)['turn']['answer']['kind'], 'not_applied')
        self.assertEqual(self.writes, ['/api/updates/check'])
        proposal = self.prepare(self.ask('Actualiza la radio'), component='radio')
        self.assertEqual(proposal['turn']['answer']['notice'], 'update_radio')
        self.assertEqual(self.execute(proposal)['turn']['answer']['kind'], 'queued')
        self.assertEqual(self.writes[-1], '/api/radio/firmware/update')

    def test_node_transfer_and_installation_are_distinct_and_bound_to_receipt(self):
        base = '/api/config/lora/firmware'
        row = dict(node_id=7, installed_version='1.0.0', can_send=True, can_install=False)
        self.states[base+'/difusion'] = dict(nodos=[row])
        self.states[base] = dict(disponible=True, radio_available=True, sha256='d'*64, version='1.1.0')
        expected = []
        def submit(path, body, headers):
            self.assertEqual((path, body), expected.pop(0))
            return dict(ok=True)
        self.accept = submit
        def match(point):
            return point['type']=='node' and point['origin']==7
        self.plan('node_transfer', target=match)
        transfer = self.ask('Envía el firmware al nodo 7')
        self.assertEqual(transfer['turn']['answer']['notice'], 'transferOnly')
        self.assertFalse(self.writes)
        expected.append((base+'/enviar', dict(origin=7)))
        self.assertEqual(self.execute(transfer)['turn']['answer']['kind'], 'queued')
        self.plan('node_install', target=match)
        row.update(can_send=False, can_install=True, job_id=58, operation=dict(verified=True, version='1.1.0'))
        for change in (dict(job_id=59), dict(operation=dict(verified=False, version='1.1.0')), dict(can_install=False)):
            proposal = self.ask('Instala la imagen del nodo 7')
            with patch.dict(row, change):
                self.assertEqual(self.execute(proposal)['turn']['answer']['kind'], 'not_applied')
        self.assertEqual(self.writes, [base+'/enviar'])
        for broadcast in (False, True):
            row['broadcast'] = broadcast
            proposal = self.ask('Instala la imagen del nodo 7')
            self.assertEqual(proposal['turn']['answer']['notice'], 'update_node')
            expected.append((base+('/difusion' if broadcast else '')+'/instalar', dict(origin=7, id=58)))
            self.assertEqual(self.execute(proposal)['turn']['answer']['kind'], 'queued')
            self.execute(proposal, status=409)
        self.assertFalse(expected)
        self.assertEqual(len(self.writes), 3)

    def test_restart_unknown_does_not_repeat_and_permission_is_scoped(self):
        self.plan('restart')
        _, viewer = self.connect(admin=False)
        self.assertEqual(viewer.post(BASE+'/ask',json=dict(ASK,question='Reinicia el Gateway')).status_code,403)
        proposal = self.prepare(self.ask('Reinicia el Gateway'),component='gateway')
        self.assertEqual(proposal['turn']['answer']['notice'],'restart_gateway')
        def restart(path,body,headers):
            self.assertEqual(headers,{'X-Modulinkr-Maintenance':'1'})
            raise OSError()
        self.accept = restart
        with self.assertLogs('modulinkr.lirki.actions', level='INFO') as captured:
            self.assertEqual(self.execute(proposal)['turn']['answer']['kind'],'uncertain')
        self.assertEqual([entry.getMessage() for entry in captured.records],
                         [f'event=lirki.action action=restart result=uncertain type=OSError actor={self.user.log_actor}'])
        self.execute(proposal,status=409)
        self.assertEqual(len(self.writes),1)


class GatewayRouteTests(WorkflowCase):
    def gateway_routes(self, permissions, admin=False):
        from threading import Lock
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from fastapi import HTTPException
        from fastapi.testclient import TestClient
        import web_service as web

        origin = 'https://gateway.example'
        session = secrets.token_hex(16)
        item = SimpleNamespace(access=dict(permissions=permissions, canManage=admin), lock=Lock(),
                               adapter=SimpleNamespace(claims=dict(sub=self.user.owner[0]),
                                                       tokens=dict(access_token=secrets.token_hex(16))),
                               ai_access=self.user)
        def verify(current, csrf):
            if current is not item or csrf != HEADERS['x-modulinkr-csrf']:
                raise HTTPException(403)
        manager = SimpleNamespace(settings=SimpleNamespace(public_origin=origin),
                                  require_async=AsyncMock(return_value=item),
                                  run_identity=AsyncMock(side_effect=lambda callback, *args: callback(*args)),
                                  verify_csrf=verify, is_current=lambda sid, current: sid==session and current is item)
        self.enterContext(patch.object(web, 'IDENTITY', manager))
        self.enterContext(patch.object(web.app.state, 'conversations', self.client.app.state.conversations, create=True))
        self.enterContext(patch.object(web.app.state, 'lirki_gateway', self.gateway, create=True))
        self.enterContext(patch.object(web.radioapi, 'firmware_update_active', return_value=False))
        self.enterContext(patch.object(web.update_gateway, 'installation_pending', return_value=False))
        self.enterContext(patch.object(web.BackupJobs, 'active', return_value=False))
        self.enterContext(patch.object(web.maintenanceapi, 'pending', return_value=False))
        self.enterContext(patch.object(web.maintenanceapi, 'check_operations'))
        client = TestClient(web.app, base_url=origin, headers={'Origin': origin, 'Sec-Fetch-Site': 'same-origin'},
                            cookies={web.COOKIE:session})
        self.addCleanup(client.close)
        return web, client

    def test_gateway_mqtt_and_update_routes_without_external_services(self):
        web, client = self.gateway_routes([], admin=True)
        status = dict(enabled=False, available=True, host='mqtt.example.test', port=8885,
                      installed=True, server_ca='', connected=False, points=[], clients=[])
        def cloud(method, path, *, body, bearer, timeout):
            if method == 'PUT':
                self.assertEqual(path, 'external-mqtt/settings')
                self.assertEqual(body, {'enabled': True})
                status.update(body)
            else:
                self.assertEqual((method, path), ('GET', 'external-mqtt/status'))
            return status
        self.enterContext(patch.object(web.integration_api.cloud_runtime, 'request', side_effect=cloud))
        updates = web.update_gateway
        for method, result in [('server_management', {}), ('gateway_management', {}), ('value_at', {}),
                               ('current_catalog', None), ('installed_versions', dict(gateway='1.0.0', server=None, radio=None))]:
            self.enterContext(patch.object(updates, method, return_value=result))
        self.enterContext(patch.object(updates.netstatus, 'network_state', return_value={'nodes': []}))
        first = self.ask('activa el MQTT externo', client=client)
        toggle = self.prepare(first, integration='mqtt', client=client)
        self.assertTrue(self.fields(toggle)['enabled']['initial'])
        review = self.prepare(toggle, client=client)
        self.assertFalse(status['enabled'])
        self.assertEqual(self.execute(review, client=client)['turn']['answer']['kind'], 'completed')
        self.assertTrue(status['enabled'])
        answer = self.ask('hay actualizaciones pendientes?', client=client)['turn']['answer']
        self.assertEqual(answer['action'], 'updates')
        self.assertEqual(len(answer['groups']), len(updates.COMPONENTS))

    def test_confirmed_restart_reuses_origin_session_permissions_and_exclusive_guard(self):
        permissions = ['readings.view', 'gateway.restart']
        web, client = self.gateway_routes(permissions)
        def enqueue(target, privileged):
            self.assertTrue(privileged)
            self.assertTrue(web._exclusive_write)
            self.assertEqual(web._active_writes, 1)
            return dict(ok=True)
        requested = self.enterContext(patch.object(web.maintenanceapi, 'run', side_effect=enqueue))
        self.plan('restart')
        def proposal():
            reply = self.ask('Reinicia las comunicaciones', client=client)
            return self.prepare(reply, client=client, component='communications')
        first = proposal()
        self.assertFalse(requested.called)
        self.execute(first, client=client, headers={'x-modulinkr-command':'1'}, status=403)
        self.execute(first, client=client, headers={**HEADERS, 'Origin':'https://elsewhere.example'}, status=403)
        permissions.remove('gateway.restart')
        self.assertEqual(self.execute(first, client=client)['turn']['answer']['kind'], 'not_applied')
        self.assertFalse(requested.called)
        permissions.append('gateway.restart')
        confirmed = proposal()
        self.assertEqual(self.execute(confirmed, client=client)['turn']['answer']['kind'], 'queued')
        self.execute(confirmed, client=client, status=409)
        requested.assert_called_once_with('communications', privileged=True)
        self.assertEqual(web._active_writes, 0)
        self.assertFalse(web._exclusive_write)


class LocalNetworkTests(WorkflowCase):
    def test_network_operations_are_excluded_even_for_an_administrator(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from assistant_sessions import SessionError
        from lirki_workflow import Task

        session = SimpleNamespace(ai_recheck=lambda: None, identity_can_manage=True,
                                  ai_permissions={'gateway.configure'})
        self.gateway.service = Mock()
        task = Task(SimpleNamespace(state=session), self.gateway, None, self.user, dict(action='gateway_settings'))
        task.writing = True
        for path in ('/api/wifi/conectar', '/api/wifi-recovery', '/api/conexiones/red/perfil', '/api/conexiones/red/ntp',
                     '/api/conexiones/red/preparar', '/api/conexiones/red/activar', '/api/conexiones/red/conservar'):
            with self.assertRaises(SessionError) as error:
                task.post(path, {})
            self.assertEqual(error.exception.status, 403)
        self.gateway.service.call.assert_not_called()
        self.assertFalse(task.sent)

    def test_gateway_access_changes_need_neither_inventory_nor_provider(self):
        self.plan('server_settings')
        with patch.object(self.gateway, 'snapshot', side_effect=AssertionError('unexpected inventory read')):
            for locale, screen, question in (
                    ('es', 'home', 'Cámbiame la dirección del Gateway a 192.0.2.4'),
                    ('es', 'ethernet', 'Configura esta interfaz'),
                    ('es', 'home', 'Configura la VLAN 20'),
                    ('es', 'home', 'Configura el servidor NTP'),
                    ('es', 'home', 'Configura 802.1X PEAP'),
                    ('es', 'home', 'Cambia los parámetros de red'),
                    ('en', 'home', 'Set the Gateway address'),
                    ('gl', 'home', 'Cambia o enderezo do Gateway'),
                    ('eu', 'home', 'Aldatu Wi-Fia'),
                    ('ca', 'home', 'Canvia l’adreça del Gateway')):
                answer = self.ask(question, locale=locale, screen=screen)['turn']['answer']
                self.assertEqual(answer['notice'], 'networkOnly')
                self.assertNotIn('192.0.2.4', str(answer))
        self.transport.assert_not_called()

    def test_ip_and_wifi_are_local_manual_only_in_all_languages(self):
        self.plan('gateway_settings')
        for locale, question in (('es','Cambia la IP del Gateway'),('en','Set the Wi-Fi network'),
                                 ('ca','Canvia la xarxa Wi-Fi'),('ca-valencia','Configura la IP'),
                                 ('eu','Aldatu Wi-Fi sarea'),('gl','Cambia o enderezo IP'),
                                 ('oc-aranes','Configura eth Wi-Fi')):
            response = self.client.post(BASE+'/ask',json=dict(ASK | dict(locale=locale,question=question)))
            self.assertEqual(response.status_code,200)
            result=response.json()
            answer=result['turn']['answer']
            self.assertEqual((answer['kind'], answer['chapter'],answer['notice']),('manual',4,'networkOnly'))
            self.assertNotIn('form',result)
            self.assertNotIn('confirmation',result)
            self.assertIn('120',' '.join(answer['texts']))
        self.assertEqual(self.transport.call_count,0)
        self.plan('integrations')
        self.assertIn('form',self.ask('Consulta BACnet/IP'))
