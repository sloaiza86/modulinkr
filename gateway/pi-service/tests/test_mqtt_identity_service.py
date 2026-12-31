"""Ámbito y límites del canal MQTT de certificados y custodia."""
import base64
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import identity
from buffer import GatewayBuffer
from mqtt_identity_service import CloudError, MqttIdentityService, api_configuration, process_request
from mqtt_public_trust import PublicTrustDelivery
from supernode_renewal import WAITING


class ApiConfigurationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.endpoint = self.directory / 'endpoint.json'
        self.origin = 'https://api.example.test:8444'
        self.url = self.origin + '/api/v1'
        self.environment = {'MODULINKR_API_CERT_FILE': str(self.directory / 'client.pem')}

    def test_mqtt_worker_uses_the_origin_saved_with_the_endpoint(self):
        self.endpoint.write_text(json.dumps({'url': self.url, 'trusted_origin': self.origin}))
        self.endpoint.chmod(0o600)
        with patch.dict(os.environ, self.environment, clear=True):
            settings = api_configuration()
        self.assertEqual(settings.url, self.url)
        self.assertEqual(settings.trusted_origin, self.origin)
        settings.require_trusted_origin()

    def test_mqtt_worker_prefers_the_environment_pin_and_rejects_a_missing_pin(self):
        self.endpoint.write_text(json.dumps({'url': self.url, 'trusted_origin': self.origin}))
        self.endpoint.chmod(0o600)
        with patch.dict(os.environ, {**self.environment, 'MODULINKR_API_TRUSTED_ORIGIN': 'https://api.example.test'}, clear=True):
            with self.assertRaisesRegex(CloudError, 'api_url_untrusted'):
                api_configuration()
        self.endpoint.write_text(json.dumps({'url': self.url}))
        with patch.dict(os.environ, self.environment, clear=True):
            with self.assertRaisesRegex(CloudError, 'api_trusted_origin_missing'):
                api_configuration()
        with patch.dict(os.environ, {**self.environment, 'MODULINKR_API_TRUSTED_ORIGIN': self.origin}, clear=True):
            self.assertEqual(api_configuration().trusted_origin, self.origin)

    def test_mqtt_worker_rejects_unsafe_endpoint_files(self):
        configuration = json.dumps({'url': self.url, 'trusted_origin': self.origin})
        with patch.dict(os.environ, self.environment, clear=True):
            for content, mode in ((configuration.ljust(4097), 0o644), (configuration, 0o666), ('[]', 0o644)):
                with self.subTest(size=len(content), mode=mode):
                    self.endpoint.write_text(content)
                    self.endpoint.chmod(mode)
                    with self.assertRaisesRegex(CloudError, 'api_endpoint_invalid'):
                        api_configuration()
            self.endpoint.rename(self.directory / 'other.json')
            self.endpoint.symlink_to(self.directory / 'other.json')
            with self.assertRaisesRegex(CloudError, 'api_endpoint_invalid'):
                api_configuration()


class IdentityServiceTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory(prefix='modulinkr-control-');self.addCleanup(self.directory.cleanup)
        self.database=Path(self.directory.name)/'gateway.sqlite';self.buffer=GatewayBuffer(str(self.database));self.addCleanup(self.buffer.close)
        for origin,uid in [(255,'112233445566'),(7,'aabbccddeeff'),(3,'010203040506')]:identity.observe(self.buffer.conn,origin,uid,1)
        self.buffer.conn.commit()

    def queue_manual(self):
        with self.buffer.conn as conn:
            conn.execute('''CREATE TABLE certificate_operations (
                request_id TEXT PRIMARY KEY, certificate_id TEXT NOT NULL, action TEXT NOT NULL,
                state TEXT NOT NULL, expected_fingerprint TEXT NOT NULL, reason TEXT,
                candidate_fingerprint TEXT, candidate_issuer TEXT, candidate_not_after REAL, updated_at REAL)''')
            conn.execute('INSERT INTO certificate_operations VALUES (?,?,?,?,?,?,NULL,NULL,NULL,0)',
                         ('a'*32, 'supernode_mqtt:aabbccddeeff', 'renew', 'waiting', 'b'*64, WAITING))

    def test_offline_manual_renewal_survives_worker_restart_and_targets_current_binding(self):
        self.queue_manual()
        published = Mock()
        worker = MqttIdentityService(self.database, '112233445566', published)
        worker.deliver_renewals()
        worker.close()
        self.assertEqual(published.call_count, 0)
        worker = MqttIdentityService(self.database, '112233445566', published, authenticated=lambda: True)
        self.addCleanup(worker.close)
        worker.deliver_renewals()
        topic, data = published.call_args.args
        self.assertEqual(topic, 'modulinkr/v2/112233445566/7/cmd')
        self.assertEqual(json.loads(data), {'kind': 'certificate_renewal', 'request_id': 'a'*32,
            'device_uid': 'aabbccddeeff', 'expected_fingerprint': 'b'*64})
        with self.buffer.conn:
            self.buffer.conn.execute('UPDATE identity_bindings SET conflict=1 WHERE origin=7')
        worker.deliver_renewals()
        self.assertEqual(published.call_count, 1)

    def test_manual_renewal_requires_exact_issued_fingerprint_after_authentication(self):
        self.queue_manual()
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'supernode-mqtt-aabbccddeeff')])
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        csr = x509.CertificateSigningRequestBuilder().subject_name(subject).sign(key, hashes.SHA256())
        now = datetime.now(UTC)
        certificate = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + timedelta(days=365)).sign(key, hashes.SHA256()))
        fingerprint = certificate.fingerprint(hashes.SHA256()).hex()
        response = {'request_id': 'a'*32, 'device_uid': 'aabbccddeeff', 'deployment_id': '112233445566',
            'purpose': 'supernode_mqtt', 'state': 'issued', 'fingerprint': fingerprint,
            'certificate': certificate.public_bytes(serialization.Encoding.PEM).decode()}
        request = Mock(return_value=response)
        payload = {'request_id': 'a'*32, 'csr_der': base64.b64encode(csr.public_bytes(serialization.Encoding.DER)).decode(),
                   'expected_fingerprint': 'b'*64}
        def process(data, publisher=7, authenticated=True):
            return process_request(self.database, '112233445566', publisher, 'identity', data, request,
                                   authenticated=authenticated)
        with self.assertRaises(ValueError):
            process(payload, authenticated=False)
        with self.assertRaises(ValueError):
            process(payload, publisher=3)
        self.assertEqual(request.call_count, 0)
        self.assertEqual(process(payload), response)
        self.assertEqual(request.call_args.kwargs['body']['expected_fingerprint'], 'b'*64)
        state = lambda: self.buffer.conn.execute('SELECT state,candidate_fingerprint FROM certificate_operations').fetchone()
        self.assertEqual(tuple(state()), ('installing', fingerprint))
        receipt = {'request_id': 'a'*32, 'installed_fingerprint': 'b'*64}
        process(receipt)
        self.assertEqual(tuple(state()), ('installing', fingerprint))
        with self.assertRaises(ValueError):
            process({**receipt, 'installed_fingerprint': fingerprint})
        self.assertEqual(tuple(state()), ('installing', fingerprint))
        request.return_value = {'state': 'observed', 'request_id': 'a'*32, 'fingerprint': fingerprint}
        self.assertIsNone(process({**receipt, 'installed_fingerprint': fingerprint}))
        self.assertEqual(request.call_args.args[1], 'devices/identity-renewal-confirmations')
        self.assertEqual(tuple(state()), ('completed', fingerprint))
        automatic = {'request_id': 'c'*32, 'csr_der': payload['csr_der'], 'previous_fingerprint': fingerprint}
        with self.assertRaises(ValueError):
            process(automatic, authenticated=False)
        process(automatic)
        self.assertEqual(request.call_args.kwargs['body']['previous_fingerprint'], fingerprint)
        self.assertNotIn('expected_fingerprint', request.call_args.kwargs['body'])

    def test_custody_is_limited_to_known_uid_and_dedicated_deployment(self):
        payload={'request_id':'a'*32,'owner_id':3,'owner_uid':'010203040506'};calls=[]
        def request(method,path,**options):calls.append((method,path,options));return {'state':'pending'}
        result=process_request(self.database,'112233445566',7,'custody',payload,request)
        self.assertEqual(result['state'],'pending');self.assertEqual(calls[0][2]['body']['device_uid'],'aabbccddeeff')
        for deployment,change in [('112233445566',{'owner_id':255}),('112233445566',{'owner_uid':'ffffffffffff'}),('112233445566',{'owner_id':True}),('ffffffffffff',{})]:
            with self.assertRaises(ValueError):process_request(self.database,deployment,7,'custody',{**payload,**change},request)
        self.assertEqual(len(calls),1)

    def test_public_trust_announces_and_confirms_only_the_bound_target(self):
        import time
        plan = {'state': 'staging', 'request_id': 'a'*32, 'deployment_id': '112233445566',
                'candidate_fingerprint': 'b'*64, 'next_root_fingerprint': 'c'*64, 'probe_port': 9443,
                'expires_at': int(time.time()) + 100, 'old_ca': 'old-ca', 'next_ca': 'next-ca',
                'targets': [{'device_uid': 'aabbccddeeff', 'publisher_id': 7}]}
        request, publish = Mock(return_value=plan), Mock()
        delivery = PublicTrustDelivery(self.database, '112233445566', request, publish)
        delivery.refresh()
        delivery.deliver()
        topic, content = publish.call_args.args
        self.assertEqual(topic, 'modulinkr/v2/112233445566/7/cmd')
        self.assertEqual(json.loads(content)['kind'], 'public_tls_trust')
        self.assertNotIn('next_ca', json.loads(content))
        receipt = {'request_id': 'a'*32, 'trust_state': 'requested'}
        with self.assertRaises(ValueError):
            delivery.handle(3, receipt, authenticated=True)
        with self.assertRaises(ValueError):
            delivery.handle(7, receipt, authenticated=False)
        self.assertEqual(delivery.handle(7, receipt, authenticated=True)['next_ca'], 'next-ca')
        prepared = {**receipt, 'trust_state': 'prepared', 'client_fingerprint': 'd'*64,
                    'candidate_fingerprint': 'b'*64, 'next_root_fingerprint': 'c'*64}
        with self.assertRaises(ValueError):
            delivery.handle(7, {**prepared, 'candidate_fingerprint': 'e'*64}, authenticated=True)
        self.assertIsNone(delivery.handle(7, prepared, authenticated=True))
        self.assertEqual(request.call_args.kwargs['body'], dict(request_id='a'*32, candidate_fingerprint='b'*64,
           next_root_fingerprint='c'*64, device_uid='aabbccddeeff', publisher_id=7, purpose='supernode_mqtt',
           client_fingerprint='d'*64))
        delivery.deliver()
        self.assertEqual(publish.call_count, 1)

    def test_retained_oversized_duplicates_and_per_publisher_flood_are_bounded(self):
        worker=MqttIdentityService(self.database,'112233445566',lambda *args:None);self.addCleanup(worker.close)
        topic='modulinkr/v2/112233445566/7/identity/request'
        payload=json.dumps({'request_id':'a'*32}).encode()
        self.assertTrue(worker.submit(topic,payload,True));self.assertTrue(worker.submit(topic,b'x'*1025));self.assertEqual(worker.jobs.qsize(),0)
        for token in ['a','a','b','c']:self.assertTrue(worker.submit(topic,json.dumps({'request_id':token*32}).encode()))
        self.assertEqual(worker.jobs.qsize(),2)
        self.assertFalse(worker.submit(topic.replace('112233445566','ffffffffffff'),payload))
        self.assertEqual(worker.jobs.qsize(),2)

    def test_cloud_assignment_stays_pending_until_broker_policy_matches(self):
        worker = MqttIdentityService(self.database, '112233445566', lambda *_: None)
        self.addCleanup(worker.close)
        operation = 'aa'*16
        conn = self.buffer.conn
        with conn:
            conn.execute('''INSERT INTO node_catalog(origin_id,catalog_json,t_updated)
                VALUES(7,'{"device_uid":"aabbccddeeff"}',0)''')
            identity.prepare_address_change(conn, operation, 'aabbccddeeff', 7, 8, 'bb'*32, True)
            conn.execute("UPDATE identity_address_assignments SET state='confirmed',mqtt_pending=1")
        worker.request = Mock(side_effect=[
            {'operation_id': operation, 'state': 'confirmed', 'policy_applied': False},
            {'operation_id': 'cc'*16, 'state': 'confirmed', 'policy_applied': True},
            {'operation_id': operation, 'state': 'confirmed', 'policy_applied': True}])
        for expected in (1, 1, 0):
            worker.synchronize_address_assignments()
            self.assertEqual(conn.execute('SELECT mqtt_pending FROM identity_address_assignments').fetchone()[0], expected)
        self.assertEqual(worker.request.call_args.kwargs['body'], dict(operation_id=operation, device_uid='aabbccddeeff',
                                                                       previous_origin=7, node_id=8, state='confirmed'))

    @staticmethod
    def write_access(permit, denied):
        @contextmanager
        def access():
            allowed = permit.is_set()
            if not allowed:
                denied.set()
            yield allowed

        return patch('setup_state.runtime_write_access', access)

    def test_restore_keeps_identity_work_queued_until_writes_can_resume(self):
        permit, denied, published = Event(), Event(), Event()

        worker = MqttIdentityService(self.database, '112233445566',
                                     Mock(side_effect=lambda *_: published.set()))
        worker.refresh_endpoint = Mock()
        worker.synchronize_address_assignments = Mock()
        worker.deliver_renewals = Mock()
        worker.submit('modulinkr/v2/112233445566/7/identity/request',
                      json.dumps({'request_id': 'a' * 32}).encode())

        with self.write_access(permit, denied), patch(
                'mqtt_identity_service.process_request', return_value={'request_id': 'a' * 32}) as process:
            worker.start()
            try:
                self.assertTrue(denied.wait(3))
                self.assertEqual(worker.jobs.qsize(), 1)
                self.assertIn((7, 'identity', 'a' * 32), worker.pending)
                worker.refresh_endpoint.assert_not_called()
                worker.synchronize_address_assignments.assert_not_called()
                worker.deliver_renewals.assert_not_called()
                process.assert_not_called()
                worker.publish.assert_not_called()

                permit.set()
                self.assertTrue(published.wait(3))
                process.assert_called_once()
                worker.refresh_endpoint.assert_called_once()
                worker.synchronize_address_assignments.assert_called_once()
                worker.deliver_renewals.assert_called_once()
                self.assertEqual(worker.jobs.qsize(), 0)
            finally:
                worker.close()

    def test_restore_can_pause_an_in_progress_custody_poll(self):
        permit, denied, published = Event(), Event(), Event()
        permit.set()

        worker = MqttIdentityService(self.database, '112233445566',
                                     Mock(side_effect=lambda *_: published.set()))
        worker._periodic = Mock()
        topic = 'modulinkr/v2/112233445566/7/custody/request'
        payload = {'request_id': 'a' * 32, 'owner_id': 3, 'owner_uid': '010203040506'}
        encoded = json.dumps(payload).encode()
        worker.submit(topic, encoded)

        def first_poll(*_args, **_kwargs):
            permit.clear()
            return {'state': 'pending', 'request_id': payload['request_id']}

        result = {'state': 'authorized', **payload}
        with self.write_access(permit, denied), patch(
                'mqtt_identity_service.process_request') as process:
            process.side_effect = lambda *args, **kwargs: first_poll() if process.call_count == 1 else result
            worker.start()
            try:
                self.assertTrue(denied.wait(3))
                process.assert_called_once()
                worker.publish.assert_not_called()
                self.assertIn((7, 'custody', 'a' * 32), worker.pending)
                self.assertTrue(worker.submit(topic, encoded))
                self.assertEqual(worker.jobs.qsize(), 0)

                permit.set()
                self.assertTrue(published.wait(3))
                self.assertEqual(process.call_count, 2)
                response_topic, response = worker.publish.call_args.args
                self.assertEqual(response_topic, 'modulinkr/v2/112233445566/7/custody/response')
                self.assertEqual(json.loads(response), result)
            finally:
                worker.close()


if __name__=='__main__':unittest.main()
