"""Comprueba la continuidad del relevo MQTT desde el Gateway."""

import base64
from contextlib import closing, nullcontext
import hashlib
import json
import sqlite3
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from buffer import GatewayBuffer
from cloud_client import CloudError
import identity
from mqtt_publisher import MqttPublisher
import node_backup_api as api
import node_replacement_mqtt as mqtt
import test_node_backup_api as fixtures
from test_catalog_relay import catalog
from server.api.node_replacement_ticket import BootChallenge, Claims, Phase, sign


class GatewayMqttReplacementTests(unittest.TestCase):
    def setUp(self):
        fixtures.NodeBackupApiTests.setUp(self)

    def test_only_broker_evidence_and_applied_policy_enable_exactly_one_local_transfer(self):
        self._exercise_replacement(lost_response=False)

    def test_expired_permit_can_finish_original_checkpoint_after_the_server_response_was_lost(self):
        self._exercise_replacement(lost_response=True)

    def _exercise_replacement(self, *, lost_response):
        uid, old, deployment = fixtures.DEVICE, fixtures.OLD_DEVICE, fixtures.DEPLOYMENT
        base, headers = fixtures.PATH, fixtures.HEADERS
        self.manager.item.access = {'canManage': True}
        base_revision = fixtures.NodeBackupApiTests.receipt(self, revision=1, device_uid=old)
        self.cloud.return_value = {'revisions': [base_revision]}
        api.sync_queue().initialize()
        with sqlite3.connect(self.db) as conn:
            conn.execute('UPDATE identity_bindings SET uid=? WHERE origin=3', (old,))
        reservation = self.client.post(base + '/replacements', headers=headers,
                                       json={'device_uid': uid, 'previous_device_uid': old})
        self.assertEqual(reservation.status_code, 200, reservation.text)
        reserved = reservation.json()
        op = reserved['operation_id']
        route = f'{base}/replacements/{op}'
        profile = {**fixtures.CONFIG, 'node': {**fixtures.CONFIG['node'], 'type': 'super_node', 'device_uid': uid},
                   'transport': {**fixtures.CONFIG['transport'], 'mqtt': {
                       'tls': True, 'authentication': 'client_certificate', 'host': 'broker.test', 'port': 8883}}}
        selected = fixtures.NodeBackupApiTests.selected_backup(self, reserved['revision'])
        prepared = self.client.post(route + '/prepare', headers=headers,
                                    json={'device_uid': uid, 'configuration': json.dumps(profile), 'expected_backup': selected})
        self.assertEqual(prepared.status_code, 200, prepared.text)
        text = prepared.json()['config']
        digest = hashlib.sha256(text.encode()).hexdigest()
        fixtures.NodeBackupApiTests.store_usb_event(self, 'requested', text=text, uid=uid, operation=op)

        request_id, boot = '1c' * 16, 94
        raw_catalog = catalog(3, reads=[f'r{i}' for i in range(8)])
        tag = hashlib.sha256(raw_catalog).hexdigest()[:16]
        leaf = ec.generate_private_key(ec.SECP256R1())
        csr = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, 'supernode-mqtt-' + uid),
        ])).sign(leaf, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode('ascii')
        authority = ec.generate_private_key(ec.SECP256R1())
        public = authority.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint).hex()
        policy = False
        remote_state = 'unknown'
        remote_current = True
        response_fingerprint = None
        response_generation = 1
        now = int(time.time())
        nonce, nonce2, fingerprint = 'ae' * 32, 'bc' * 32, '42' * 32
        topic = f'modulinkr/v2/{deployment}/replacement-probe/{request_id}'
        permit, cutover, commit = [sign(authority, Claims(
            phase, bytes.fromhex(deployment), bytes.fromhex(deployment), 3, bytes.fromhex(old), bytes.fromhex(uid),
            bytes.fromhex(op), 1, now, now + 600, bytes.fromhex(digest),
            BootChallenge(boot, bytes.fromhex(tag), bytes.fromhex(nonce[:32])) if phase != Phase.PERMIT else None,
        )) for phase in (Phase.PERMIT, Phase.MQTT_PREPARE, Phase.COMMIT)]
        resume_boot, resume_nonce = boot + 1, 'f2' * 16

        def resume_ticket(phase):
            return sign(authority, Claims(phase, bytes.fromhex(deployment), bytes.fromhex(deployment), 3,
                bytes.fromhex(old), bytes.fromhex(uid), bytes.fromhex(op), response_generation,
                now + 601, now + 700, bytes.fromhex(digest),
                BootChallenge(resume_boot, bytes.fromhex(tag), bytes.fromhex(resume_nonce))))

        encoded = lambda value: base64.b64encode(value).decode('ascii')
        scope = {'device_uid': uid, 'configuration': text, 'request_id': request_id, 'boot_id': boot}
        proof_scope = {key: scope[key] for key in ('request_id', 'device_uid', 'boot_id')} | {'configuration_hash': digest}
        claims = proof_scope | {'operation_id': op, 'deployment_id': deployment, 'publisher_id': 3,
            'previous_device_uid': old, 'fingerprint': fingerprint, 'catalog_tag': tag, 'expires_at': now + 600}
        signatures = {'probe': encoded(b'fixture-proof'), 'cutover': encoded(b'fixture-cutover-proof')}
        trail = []

        def server(method, path, **kwargs):
            nonlocal remote_state
            trail.append((method, path))
            action = path.split('/')[-1]
            if action == 'revisions':
                return {'revisions': [base_revision]}
            if action == 'authority':
                return {'deployment_id': deployment, 'public_key': public}
            if path == 'node-replacement-tickets/nodes/3':
                return {'ticket': encoded(permit)}
            self.assertEqual(kwargs['bearer'], 'synthetic-human-token')
            if action == 'applied':
                self.assertEqual(method, 'GET')
                if remote_state == 'unknown':
                    raise CloudError('node_replacement_ticket_unknown', 404)
                if remote_state == 'unexpected_404':
                    raise CloudError('api_not_found', 404)
                return {'operation_id': op, 'node_id': 3, 'device_uid': uid, 'configuration_hash': digest,
                        'generation': 1, 'state': remote_state,
                        'is_current': remote_current and remote_state == 'applied',
                        'commit_digest': hashlib.sha256(commit).hexdigest() if remote_state == 'applied' else None}
            if action == 'mqtt-identity':
                remote_state = 'prepared'
                self.assertEqual(kwargs['body'], proof_scope | {'csr': csr, 'catalog_tag': tag})
                return claims | {'broker': {'host': 'broker.test', 'port': 8883}, 'replacement_state': 'pending_probe',
                    'probe_policy_applied': True, 'probe_topic': topic, 'probe_expires_at': now + 600,
                    'probe_challenge': encoded(json.dumps(claims | {'nonce': nonce}).encode())}
            if action in ('mqtt-ack', 'mqtt-cutover-ack'):
                phase = 'probe' if action == 'mqtt-ack' else 'cutover'
                self.assertEqual(kwargs['body'], proof_scope | {'signature': signatures[phase]})
                return proof_scope | {'operation_id': op, 'state': phase + '_acknowledged'}
            if action == 'mqtt-prepare-cutover':
                return {'state': 'cutover_prepared', 'operation_id': op, 'probe_topic': topic,
                    'ticket': encoded(cutover), 'probe_expires_at': now + 600,
                    'cutover_challenge': encoded(json.dumps(claims | {'nonce': nonce2,
                        'prepare_hash': hashlib.sha256(cutover).hexdigest()}).encode())}
            if action == 'mqtt-commit':
                self.assertEqual(kwargs['body'], proof_scope)
                with closing(sqlite3.connect(self.db)) as conn:
                    holder = conn.execute('SELECT uid FROM identity_bindings WHERE origin=3').fetchone()[0]
                    if holder == old:
                        self.assertEqual(identity.node_replacement_cutover_intent(conn, 3)[0], op)
                remote_state = 'applied'
                if lost_response:
                    raise CloudError('api_unavailable')
                return {'state': 'transfer_recorded', 'operation_id': op, 'replacement_policy_applied': policy} | (
                    {'ticket': encoded(commit)} if policy else {})
            if '/mqtt-resume/' in path:
                self.assertEqual(method, 'POST')
                body = proof_scope | {'boot_id': resume_boot, 'catalog_tag': tag, 'nonce': resume_nonce}
                if action == 'prepare':
                    self.assertEqual(kwargs['body'], body)
                    return {'state': 'resume_prepared', 'operation_id': op,
                            'ticket': encoded(resume_ticket(Phase.MQTT_PREPARE)),
                            'fingerprint': response_fingerprint or fingerprint}
                self.assertEqual(kwargs['body'], body | {'signature': signatures['cutover']})
                if not policy:
                    raise CloudError('node_mqtt_resume_policy_pending', 409)
                return {'state': 'transfer_recorded', 'operation_id': op,
                        'ticket': encoded(resume_ticket(Phase.COMMIT))}
            self.fail(path)

        self.cloud.side_effect = server
        self.enterContext(patch('setup_state.runtime_write_access', return_value=nullcontext(True)))
        self.enterContext(patch('mqtt_publisher.runtime_write_access', return_value=nullcontext(True)))
        buf = GatewayBuffer(self.db)
        self.addCleanup(buf.close)
        receiver = MqttPublisher(buf)
        receiver.deployment, receiver.topic_prefix, receiver.authentication = deployment, f'modulinkr/v2/{deployment}', 'client_certificate'

        def post(action, **extra):
            return self.client.post(route + '/' + action, headers=headers, json=scope | extra)

        def status(boot_id):
            return self.client.post(route + '/mqtt-resume-status', headers=headers,
                                    json={'device_uid': uid, 'configuration': text, 'boot_id': boot_id})

        def deliver(phase, *, retain=False, qos=1, data=raw_catalog, signature=None):
            chunks = [data[i:i + mqtt.CHUNK_SIZE] for i in range(0, len(data), mqtt.CHUNK_SIZE)]
            for index in reversed(range(len(chunks))):
                message = json.dumps({'phase': phase, 'signature': signature or signatures[phase],
                    'catalog': encoded(chunks[index]), 'part': index, 'parts': len(chunks)}, separators=(',', ':')).encode()
                receiver._on_message(None, None, SimpleNamespace(topic=topic, payload=message, qos=qos, retain=retain))
            receiver.drain_nbiot()

        self.assertEqual(status(boot).json()['state'], 'initial')
        remote_state = 'unexpected_404'
        self.assertEqual(status(boot).status_code, 404)
        remote_state = 'unknown'
        trail.clear()
        incorrect = post('mqtt-identity', csr=csr, catalog_tag=tag, configuration=text + ' ')
        self.assertEqual(incorrect.status_code, 409)
        self.assertEqual(trail, [])
        offered = post('mqtt-identity', csr=csr, catalog_tag=tag)
        self.assertEqual(offered.status_code, 200, offered.text)
        self.assertEqual(offered.json()['ticket'], encoded(permit))
        num = len(trail)
        deliver('probe', retain=True)
        deliver('probe', qos=0)
        self.assertEqual(post('mqtt-ack', signature=signatures['probe']).status_code, 409)
        self.assertEqual(len(trail), num)
        deliver('probe')
        self.assertEqual(post('mqtt-ack', signature=encoded(b'wrong-origin')).status_code, 409)
        response = post('mqtt-ack', signature=signatures['probe'])
        self.assertEqual(response.status_code, 200, response.text)
        response = post('mqtt-prepare-cutover')
        self.assertEqual(response.status_code, 200, response.text)
        deliver('cutover')
        response = post('mqtt-cutover-ack', signature=signatures['cutover'])
        self.assertEqual(response.status_code, 200, response.text)
        for changed in ({'operation_id': 'a2' * 16}, {'configuration_hash': 'e2' * 32}):
            with self.subTest(changed=changed), patch.object(api, 'latest_replacement_revision',
                                                            return_value=base_revision | changed):
                rejected = post('mqtt-commit')
                self.assertEqual(rejected.status_code, 409, rejected.text)
                self.assertEqual(rejected.json(), {'detail': 'node_configuration_revision_conflict'})
        self.assertFalse(any(path.endswith('/mqtt-commit') for _, path in trail))
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('SELECT uid FROM identity_bindings WHERE origin=3').fetchone(), (old,))
            self.assertIsNone(identity.node_replacement_cutover_intent(conn, 3))
        response = post('mqtt-commit')
        if lost_response:
            self.assertEqual(response.status_code, 503, response.text)
        else:
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), {'state': 'waiting_for_policy', 'operation_id': op})
        self.assertEqual(post('mqtt-identity', csr=csr, catalog_tag=tag).json()['replacement_state'], 'cutover_pending')
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('SELECT uid FROM identity_bindings WHERE origin=3').fetchone(), (old,))
        self.assertEqual(status(boot).json()['state'], 'initial')
        self.assertEqual(status(resume_boot).json()['state'], 'waiting_for_expiry')
        if not lost_response:
            policy = True
            response = post('mqtt-commit')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['ticket'], encoded(commit))
            self.assertEqual(post('mqtt-commit').json(), response.json())

        challenge = {'boot_id': resume_boot, 'catalog_tag': tag, 'nonce': resume_nonce}
        proof = challenge | {'signature': signatures['cutover']}
        with patch.object(api.time, 'time', return_value=now + 602):
            self.assertEqual(status(resume_boot).json()['state'], 'resume_ready')
            response_fingerprint = '17' * 32
            self.assertEqual(post('mqtt-resume-prepare', **challenge).status_code, 503)
            response_fingerprint = None
            response_generation = 2
            self.assertEqual(post('mqtt-resume-prepare', **challenge).status_code, 503)
            response_generation = 1
            prepared = post('mqtt-resume-prepare', **challenge)
            self.assertEqual(prepared.status_code, 200, prepared.text)
            self.assertEqual((prepared.json()['state'], prepared.json()['fingerprint']), ('resume_prepared', fingerprint))
            policy = False
            self.assertEqual(post('mqtt-resume-commit', **proof).json(),
                             {'state': 'waiting_for_policy', 'operation_id': op})
            policy = True
            if lost_response:
                with patch.object(api, 'latest_replacement_revision',
                                  return_value=base_revision | {'operation_id': 'a2' * 16}):
                    self.assertEqual(post('mqtt-resume-commit', **proof).status_code, 409)
                with closing(sqlite3.connect(self.db)) as conn:
                    self.assertEqual(conn.execute('SELECT uid FROM identity_bindings WHERE origin=3').fetchone(), (old,))
                    self.assertEqual(conn.execute('SELECT COUNT(*) FROM node_config_outbox').fetchone(), (0,))
            resumed = post('mqtt-resume-commit', **proof)
            self.assertEqual(resumed.status_code, 200, resumed.text)
            self.assertEqual(resumed.json()['state'], 'transfer_recorded')
            remote_current = False
            self.assertEqual(post('mqtt-resume-commit', **proof).status_code, 409)
            remote_current = True
            self.assertEqual(post('mqtt-resume-commit', **proof).status_code, 200)
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('SELECT uid FROM identity_bindings WHERE origin=3').fetchone(), (uid,))
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM node_config_outbox').fetchone(), (1,))
            self.assertIsNone(identity.node_replacement_cutover_intent(conn, 3))
            receipt = mqtt.committed_ticket(conn, op)
            self.assertEqual(encoded(receipt), resumed.json()['ticket'] if lost_response else encoded(commit))
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM identity_resolutions WHERE origin=3').fetchone(), (1,))
            self.assertEqual(conn.execute('SELECT boot FROM identity_bindings WHERE origin=3').fetchone(), (boot,))
