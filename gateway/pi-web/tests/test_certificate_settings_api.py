"""Comprueba permisos, inventario y operaciones con material temporal."""
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(WEB.parent / 'pi-service'))

import certificate_settings_api as certificates
from cloud_client import CloudError, CloudSettings
from identity_api import ensure_origin
from keycloak_auth import AuthenticationError
import user_permissions
from test_viewer_identity import make_certificate, make_key


ORIGIN = 'https://gateway.local:8443'
FINGERPRINT = 'f' * 64
UID = '123456789abc'
REQUEST = 'a' * 32
HEADERS = {'origin': ORIGIN, 'x-modulinkr-csrf': 'fixture-csrf'}


class CertificateSettingsTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        database = self.path / 'certificates.db'
        sqlite3.connect(database).close()
        self.enterContext(patch.object(certificates.netstatus, 'DB_PATH', database))
        self.enterContext(patch.object(certificates.viewer_identity, 'DIRECTORY', self.path / 'viewer'))
        self.enterContext(patch.object(certificates.mqtt_identity, 'MQTT_DIRECTORY', self.path / 'mqtt'))
        self.enterContext(patch.dict(certificates.os.environ, {'MODULINKR_WEB_CERT': str(self.path / 'viewer.pem'),
                                                               'MODULINKR_WEB_KEY': str(self.path / 'viewer.key')}))
        self.configuration = CloudSettings('https://api.example.test', str(self.path / 'api.pem'), str(self.path / 'api.key'))
        self.enterContext(patch.object(certificates.cloud_runtime, 'settings', return_value=self.configuration))
        self.access = {'permissions': ['gateway.configure'], 'canManage': False}
        self.subject = 'fixture-actor'
        self.identity_origin = ORIGIN
        self.sent_bearer = []

        def mock_auth(request: Request):
            if request.method == 'POST':
                ensure_origin(request, SimpleNamespace(settings=SimpleNamespace(public_origin=ORIGIN)))
            user_permissions.authorize(request.method, request.url.path, self.access)
            request.state.identity_subject = self.subject
            request.state.identity_origin = self.identity_origin
            request.state.identity_can_manage = self.access['canManage']

            def csrf(value):
                if value != 'fixture-csrf':
                    raise AuthenticationError('identity_csrf_invalid')

            def admin(operation, token):
                csrf(token)
                self.assertTrue(self.access['canManage'])
                self.sent_bearer.append('fixture-bearer')
                return operation('fixture-bearer')

            request.state.verify_identity_csrf = csrf
            request.state.run_certificate_admin = admin

        app = FastAPI()
        app.include_router(certificates.router, dependencies=[Depends(mock_auth)])
        self.client = self.enterContext(TestClient(app, base_url=ORIGIN))

    def post(self, target, action, fingerprint=FINGERPRINT, *, headers=HEADERS, **extra):
        return self.client.post('/api/certificates/operations', headers=headers, json=dict(
            request_id=REQUEST, certificate_id=target, action=action, expected_fingerprint=fingerprint, **extra))

    def test_server_renewal_polls_and_requires_explicit_validation(self):
        vm = {'state': 'available'}
        row = dict(id='api_server', fingerprint=FINGERPRINT, purpose='api_server', issuer_modes=['public_acme'],
                   actions=[dict(id='renew', available=True)])
        candidate = dict(fingerprint='e' * 64, issuer='Test CA', not_after=2_000_000_000)
        self.access['canManage'] = True
        remote_state = 'staged'

        def response(method, path, **kwargs):
            self.assertEqual(path, 'certificates/service-operations')
            if method == 'GET':
                self.assertEqual(kwargs['params']['request_id'], REQUEST)
                return dict(state=remote_state, candidate=candidate)
            self.assertEqual(kwargs['bearer'], 'fixture-bearer')
            body = kwargs['body']
            self.assertEqual(body['target'], 'api_server')
            action = body['action']
            if action == 'stage':
                self.assertEqual(body['mode'], 'public_acme')
                return dict(state='requested')
            if action == 'install' and remote_state == 'staged':
                raise CloudError('certificate_candidate_state_invalid', 409)
            return dict(state='validated' if action == 'validate' else 'completed', candidate=candidate)

        with patch.object(certificates, 'inventory', return_value={'vm': vm, 'certificates': [row]}), \
                patch.object(certificates.cloud_runtime, 'request', side_effect=response):
            request = self.post('api_server', 'renew')
            self.assertEqual(request.status_code, 202, request.text)
            self.assertEqual(request.json()['operation']['state'], 'requested')
            operation = self.client.get('/api/certificates').json()['operations'][0]
            self.assertEqual(operation['state'], 'staged')
            self.assertTrue(operation['candidate_actions']['validate'])
            self.assertFalse(operation['candidate_actions']['install'])
            route = '/api/certificates/operations/' + REQUEST + '/candidate'
            self.assertEqual(self.client.post(route, json={'action': 'install'}, headers=HEADERS).status_code, 409)
            verified = self.client.post(route, json={'action': 'validate'}, headers=HEADERS).json()['operation']
            self.assertEqual(verified['state'], 'validated')
            self.assertTrue(verified['candidate_actions']['install'])
            remote_state = 'validated'
            installed = self.client.post(route, json={'action': 'install'}, headers=HEADERS).json()['operation']
            self.assertEqual(installed['state'], 'completed')
            self.assertEqual(installed['candidate'], candidate)

    def test_public_trust_keeps_polling_until_install_or_expiry(self):
        self.access['canManage'] = True
        target = 'api_server'
        row = dict(id=target, fingerprint=FINGERPRINT, purpose=target, issuer_modes=['organization_manual'],
                   actions=[dict(id='renew', available=True)])
        candidate = dict(fingerprint='e' * 64, issuer='Organization Root', not_after=2_000_000_000,
                         root_fingerprint='b' * 64, root_requires_approval=True)
        waiting = dict(state='validated', candidate=candidate,
                       reason='certificate_service_trust_destinations_unverified')
        reply = dict(state='staged', candidate=candidate)
        polls = 0

        def response(method, path, **kwargs):
            nonlocal polls
            self.assertEqual(path, 'certificates/service-operations')
            if method == 'GET':
                self.assertEqual(kwargs['params']['request_id'], REQUEST)
                polls += 1
                return reply
            if kwargs['body']['action'] == 'stage':
                return dict(state='requested')
            self.assertEqual(kwargs['body']['action'], 'validate')
            return waiting

        def current():
            return self.client.get('/api/certificates').json()['operations'][0]

        with patch.object(certificates, 'inventory', return_value={'vm': {'state': 'available'}, 'certificates': [row]}), \
                patch.object(certificates.cloud_runtime, 'request', side_effect=response):
            self.assertEqual(self.post(target, 'renew').status_code, 202)
            self.assertTrue(current()['candidate_actions']['validate'])
            route = '/api/certificates/operations/' + REQUEST + '/candidate'
            validated = self.client.post(route, json={'action': 'validate', 'approved_root_sha256': 'b' * 64},
                                         headers=HEADERS).json()['operation']
            self.assertEqual(validated['reason'], waiting['reason'])
            self.assertFalse(validated['candidate_actions']['install'])
            reply = dict(state='validated', candidate=candidate)
            ready = current()
            self.assertIsNone(ready['reason'])
            self.assertTrue(ready['candidate_actions']['install'])
            reply = waiting
            blocked = current()
            self.assertEqual(blocked['reason'], waiting['reason'])
            self.assertFalse(blocked['candidate_actions']['install'])
            reply = dict(state='failed', reason='certificate_service_trust_check_expired', candidate=None)
            expired = current()
            self.assertEqual(expired['state'], 'failed')
            self.assertEqual(expired['reason'], reply['reason'])
            self.assertNotIn('candidate', expired)
            self.assertNotIn('candidate_actions', expired)
            self.assertEqual(polls, 4)
            self.assertEqual(current(), expired)
            self.assertEqual(polls, 4)

    def test_consumer_authority_sends_confirmed_root_and_keeps_it_with_the_candidate(self):
        self.access['canManage'] = True
        target = 'consumer_mqtt_issuer'
        row = dict(id=target, fingerprint=FINGERPRINT, purpose=target, issuer_modes=['organization_manual'],
                   actions=[dict(id='renew', available=True)])
        root = 'b' * 64
        expected = dict(fingerprint='e' * 64, issuer='Organization Root', not_after=2_000_000_000,
                        root_fingerprint=root, root_requires_approval=True)

        def response(method, path, **kwargs):
            self.assertEqual((method, path), ('POST', 'certificates/service-operations'))
            body = kwargs['body']
            self.assertEqual(body['target'], target)
            action = body['action']
            if action == 'stage':
                self.assertEqual(body['mode'], 'organization_manual')
                return dict(state='awaiting_certificate')
            if action == 'upload':
                self.assertEqual(body['certificate'], 'signed')
                self.assertEqual(body['ca_bundle'], 'trust')
                return dict(state='staged', candidate=expected)
            self.assertEqual(action, 'validate')
            self.assertEqual(body['approved_root_sha256'], root)
            return dict(state='validated', candidate=expected)

        with patch.object(certificates, 'inventory', return_value={'certificates': [row]}), \
             patch.object(certificates.cloud_runtime, 'request', side_effect=response):
            prepared = self.post(target, 'renew').json()['operation']
            self.assertEqual(prepared['state'], 'awaiting_certificate')
            self.assertTrue(prepared['candidate_actions']['upload'])
            self.assertTrue(prepared['csr_download'].endswith('/csr'))
            route = '/api/certificates/operations/' + REQUEST + '/candidate'
            upload = self.client.post(route, json={'action': 'upload', 'certificate': 'signed', 'issuer_root': 'trust'}, headers=HEADERS)
            self.assertEqual(upload.json()['operation']['candidate'], expected)
            validate = self.client.post(route, json={'action': 'validate', 'approved_root_sha256': root}, headers=HEADERS)
            self.assertEqual(validate.json()['operation']['state'], 'validated')
            self.assertTrue(validate.json()['operation']['candidate_actions']['install'])

    def test_supernode_renewal_waits_and_replays_without_a_retry_button(self):
        self.access['canManage'] = True
        target = 'supernode_mqtt:' + UID
        row = dict(id=target, fingerprint=FINGERPRINT, purpose='supernode_mqtt', state='active', device_uid=UID,
                   publisher_id=2, evidence='observed', revocation_available=False)
        row['actions'] = certificates._actions(row, True, (), self.configuration, time.time(), True, False)
        with patch.object(certificates, 'inventory', return_value={'certificates': [row]}):
            first = self.post(target, 'renew')
            self.assertEqual(first.status_code, 202, first.text)
            operation = first.json()['operation']
            self.assertEqual(operation['state'], 'waiting')
            self.assertNotIn('retry_allowed', operation)
            self.assertEqual(self.post(target, 'renew').json()['operation'], operation)
            duplicate = self.client.post('/api/certificates/operations', headers=HEADERS, json=dict(
                request_id='b' * 32, certificate_id=target, action='renew', expected_fingerprint=FINGERPRINT))
            self.assertEqual(duplicate.status_code, 409)

    def staged_external_candidate(self):
        viewer = certificates.viewer_identity
        live = viewer._local_pair(viewer.DIRECTORY, 'gateway.local', ())
        old = Path(live['certificate_file']).read_bytes()
        key = Path(live['key_file']).read_bytes()
        config = self.path / 'web-identity.json'
        config.write_text('{"public_origin": "https://gateway.local:8443"}')
        self.enterContext(patch.dict(certificates.os.environ, {
            'MODULINKR_WEB_CERT': live['certificate_file'],
            'MODULINKR_WEB_KEY': live['key_file'],
            'MODULINKR_IDENTITY_CONFIG': str(config),
        }, clear=False))
        self.enterContext(patch.object(certificates.viewer_renewal, '_reload_port', 8443))
        self.enterContext(patch.object(certificates.cloud_runtime, 'request', side_effect=CloudError('api_unavailable')))
        self.access['canManage'] = True
        prepare = self.post('viewer_https', 'stage_viewer', certificates.viewer_renewal._fingerprint(old), mode='organization_manual')
        self.assertEqual(prepare.status_code, 202, prepare.text)
        operation = self.client.get('/api/certificates').json()['operations'][0]
        self.assertEqual(operation['state'], 'awaiting_certificate')
        csr_response = self.client.get(operation['csr_download'])
        self.assertEqual(csr_response.status_code, 200)
        csr = x509.load_pem_x509_csr(csr_response.content)
        private = serialization.load_pem_private_key(key, password=None)
        self.assertEqual(viewer._spki(csr.public_key()), viewer._spki(private.public_key()))
        signer = make_key()
        authority = make_certificate('ca.example.test', signer, ca=True)
        leaf = make_certificate('gateway.local', private, signer=(authority, signer))
        route = '/api/certificates/operations/' + REQUEST + '/candidate'
        uploaded = self.client.post(route, json={'action': 'upload',
            'certificate': viewer._pem(leaf).decode(), 'issuer_root': viewer._pem(authority).decode()}, headers=HEADERS)
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        candidate = uploaded.json()['operation']
        self.assertEqual(candidate['candidate']['issuer'], authority.subject.rfc4514_string())
        self.assertEqual(candidate['candidate']['not_after'], leaf.not_valid_after_utc.timestamp())
        self.assertTrue(candidate['candidate_actions']['validate'])
        self.assertFalse(candidate['candidate_actions']['install'])
        self.assertEqual(Path(live['certificate_file']).read_bytes(), old)
        self.assertEqual(self.client.post(route, json={'action': 'install'}, headers=HEADERS).status_code, 409)
        self.assertEqual(self.client.post(route, json={'action': 'validate'}, headers={'origin': ORIGIN}).status_code, 403)
        verified = self.client.post(route, json={'action': 'validate'}, headers=HEADERS)
        self.assertEqual(verified.json()['operation']['state'], 'validated')
        self.assertTrue(verified.json()['operation']['candidate_actions']['install'])
        return route, live, old, viewer._pem(leaf), viewer._pem(authority)

    def test_external_viewer_csr_validate_and_activate(self):
        route, live, old, candidate, authority = self.staged_external_candidate()
        renew = certificates.viewer_renewal
        apply_candidate = renew.activate_candidate

        def verify(site, fingerprint, _, *, trust):
            self.assertEqual(trust, authority)
            self.assertEqual(site.certificate.read_bytes(), candidate)
            return fingerprint == renew._fingerprint(candidate)

        def activate(*args):
            return apply_candidate(*args, verify=verify)

        with patch.object(renew, 'activate_candidate', side_effect=activate):
            result = self.client.post(route, json={'action': 'install'}, headers=HEADERS)
        self.assertEqual(result.json()['operation']['state'], 'running')
        current = self.client.get('/api/certificates').json()
        self.assertEqual(current['operations'][0]['state'], 'completed')
        self.assertEqual(Path(live['certificate_file']).read_bytes(), candidate)
        self.assertEqual(Path(live['certificate_file']).with_name('issuer-root.pem').read_bytes(), authority)
        self.assertNotEqual(old, candidate)
        self.assertEqual(self.client.post(route, json={'action': 'install'}, headers=HEADERS).status_code, 200)

    def test_external_viewer_rolls_back_if_https_verification_fails(self):
        route, live, old, candidate, authority = self.staged_external_candidate()
        renew = certificates.viewer_renewal
        apply_candidate = renew.activate_candidate
        probes = []

        def verify(site, fingerprint, _, *, trust):
            probes.append((fingerprint, trust))
            return site.certificate.read_bytes() == old

        def activate(*args):
            return apply_candidate(*args, verify=verify)

        with patch.object(renew, 'activate_candidate', side_effect=activate):
            self.assertEqual(self.client.post(route, json={'action': 'install'}, headers=HEADERS).status_code, 200)
        current = self.client.get('/api/certificates').json()
        self.assertEqual(current['operations'][0]['reason'], 'viewer_renewal_https_unverified')
        self.assertEqual(current['operations'][0]['state'], 'validated')
        self.assertEqual(Path(live['certificate_file']).read_bytes(), old)
        self.assertFalse(Path(live['certificate_file']).with_name('issuer-root.pem').exists())
        self.assertEqual(probes, [(renew._fingerprint(candidate), authority), (renew._fingerprint(old), old)])

    def test_remote_failure_preserves_local_metadata_and_permissions(self):
        with patch.object(certificates.cloud_runtime, 'request', side_effect=CloudError('api_unavailable')):
            value = self.client.get('/api/certificates').json()
        self.assertEqual(value['vm']['state'], 'unavailable')
        self.assertEqual(value['local']['state'], 'available')
        self.assertEqual(value['viewer_modes']['allowed'], [])
        self.assertEqual(next(item for item in value['certificates'] if item['id'] == 'viewer_https')['state'], 'not_installed')
        self.access = {'permissions': ['readings.view'], 'canManage': False}
        self.assertEqual(self.client.get('/api/certificates').status_code, 403)

    def test_vm_issued_leaf_does_not_replace_local_viewer_or_expose_material(self):
        vm = {'viewer_policy': {'mode': 'public_acme', 'state': 'available'}, 'certificates': [
            {'kind': 'viewer_https', 'state': 'valid', 'evidence': 'issued', 'mode': 'public_acme',
             'request_id': REQUEST, 'fingerprint': FINGERPRINT, 'certificate': 'fixture certificate', 'private_key': 'fixture key'}]}
        with patch.object(certificates.cloud_runtime, 'request', return_value=vm):
            payload = self.client.get('/api/certificates').json()
        self.assertEqual(payload['vm']['viewer_request']['fingerprint'], FINGERPRINT)
        self.assertEqual(payload['viewer_modes']['allowed'], ['public_acme'])
        self.assertNotIn('certificate', payload['vm']['viewer_request'])
        self.assertNotIn('private_key', payload['vm']['viewer_request'])
        self.assertIsNone(next(item for item in payload['certificates'] if item['id'] == 'viewer_https')['fingerprint'])

    def test_csrf_fingerprint_and_idempotence_gate_renewal(self):
        row = {'id': 'gateway_api', 'fingerprint': FINGERPRINT, 'purpose': 'gateway_api', 'state': 'expiring',
               'actions': [{'id': 'renew', 'available': True, 'reason': None}]}
        with (patch.object(certificates, 'inventory', return_value={'certificates': [row]}),
              patch.object(certificates, '_local', return_value={'gateway_api': row}),
              patch.object(certificates, '_renew', return_value=('completed', None, 'b' * 64, None)) as renew):
            self.assertEqual(self.post('gateway_api', 'renew', headers={'origin': ORIGIN}).status_code, 403)
            self.assertEqual(self.post('gateway_api', 'renew', headers=dict(HEADERS, origin='https://elsewhere.example')).status_code, 403)
            self.assertEqual(self.post('gateway_api', 'renew', 'b' * 64).status_code, 409)
            initial = self.post('gateway_api', 'renew')
            self.assertEqual(initial.status_code, 202, initial.text)
            self.assertEqual(initial.json()['operation']['state'], 'requested')
            replay = self.post('gateway_api', 'renew')
            self.assertEqual(replay.json()['operation']['state'], 'completed')
            self.assertEqual(replay.json()['operation']['candidate_fingerprint'], 'b' * 64)
            self.assertEqual(self.post('gateway_api', 'renew', 'b' * 64).json()['detail'], 'certificate_operation_conflict')
            renew.assert_called_once()

    def test_supernode_revocation_requires_admin_capability_and_exact_binding(self):
        vm = {'revocation_available': True, 'certificates': [{'kind': 'supernode_mqtt', 'state': 'valid',
              'evidence': 'issued', 'fingerprint': FINGERPRINT, 'device_uid': UID}]}
        identifier = 'supernode_mqtt:' + UID

        def request(method, path, **options):
            if method == 'GET':
                self.assertEqual(path, 'certificates')
                return vm
            self.assertEqual(path, 'certificates/mqtt/revocations')
            self.assertEqual(options['body'], {'request_id': REQUEST, 'device_uid': UID, 'expected_fingerprint': FINGERPRINT})
            self.assertEqual(options['bearer'], 'fixture-bearer')
            return {'state': 'recorded', 'revoked_at': 1920000000}

        with patch.object(certificates.cloud_runtime, 'request', side_effect=request):
            self.assertEqual(self.post(identifier, 'revoke').status_code, 403)
            self.access['canManage'] = True
            vm['revocation_available'] = False
            self.assertEqual(self.post(identifier, 'revoke').status_code, 409)
            vm['revocation_available'] = True
            value = self.post(identifier, 'revoke')
            self.assertEqual(value.status_code, 202, value.text)
            self.assertEqual(value.json()['operation']['state'], 'recorded')
            self.assertEqual(value.json()['operation']['reason'], 'certificate_revocation_recorded')
            repeated = self.post(identifier, 'revoke')
            self.assertEqual(repeated.json(), value.json())
        self.assertEqual(len(self.sent_bearer), 1)

    def test_waiting_retry_is_only_exposed_and_executable_by_owner(self):
        row = {'id': 'gateway_api', 'fingerprint': FINGERPRINT, 'purpose': 'gateway_api', 'state': 'expiring',
               'actions': [{'id': 'renew', 'available': True, 'reason': None}]}
        snapshot = {'certificates': [row]}
        with (patch.object(certificates, 'inventory', return_value=snapshot.copy()),
              patch.object(certificates, '_local', return_value={'gateway_api': row}),
              patch.object(certificates, '_renew', return_value=('waiting', 'certificate_operation_busy', None, time.time() + 60)) as renew):
            self.assertEqual(self.post('gateway_api', 'renew').status_code, 202)
            waiting = self.client.get('/api/certificates').json()['operations'][0]
            self.assertTrue(waiting['retry_allowed'])
            self.assertEqual(waiting['expected_fingerprint'], FINGERPRINT)
            self.assertEqual(self.post('gateway_api', 'renew').json()['operation'], waiting)
            self.subject = 'different-actor'
            public = self.client.get('/api/certificates').json()['operations'][0]
            self.assertNotIn('retry_allowed', public)
            self.assertNotIn('expected_fingerprint', public)
            self.assertNotIn('retry_at', public)
            self.assertNotIn('mode', public)
            self.assertEqual(self.post('gateway_api', 'renew').status_code, 409)
        renew.assert_called_once()

    def test_organization_csr_wait_retries_the_same_operation_after_provider_backoff(self):
        row = {'id': 'viewer_https', 'fingerprint': FINGERPRINT, 'purpose': 'viewer_https', 'mode': 'local',
               'actions': [{'id': 'stage_viewer', 'available': True, 'reason': None}]}
        snapshot = {'certificates': [row], 'viewer_modes': {'allowed': ['organization']}}
        pending = CloudError('viewer_organization_certificate_pending', 409)
        staged = ('staged', None, 'a' * 64, None, 'b' * 64)
        with (patch.object(certificates, 'inventory', side_effect=lambda *_, **__: snapshot.copy()),
              patch.object(certificates, '_local', return_value={'viewer_https': row}),
              patch.object(certificates, '_stage_viewer', side_effect=[pending, staged]) as stage):
            before = time.time()
            self.assertEqual(self.post('viewer_https', 'stage_viewer', mode='organization').status_code, 202)
            waiting = self.client.get('/api/certificates').json()['operations'][0]
            self.assertEqual((waiting['request_id'], waiting['state'], waiting['reason']),
                             (REQUEST, 'waiting', 'viewer_organization_certificate_pending'))
            self.assertGreaterEqual(waiting['retry_at'], before + 60)
            self.assertEqual(self.post('viewer_https', 'stage_viewer', mode='organization').json()['operation'], waiting)
            with sqlite3.connect(certificates.netstatus.DB_PATH) as connection:
                connection.execute('UPDATE certificate_operations SET retry_at=? WHERE request_id=?', (before, REQUEST))
            self.assertEqual(self.post('viewer_https', 'stage_viewer', mode='organization').status_code, 202)
            completed = self.client.get('/api/certificates').json()['operations'][0]
            self.assertEqual((completed['request_id'], completed['state']), (REQUEST, 'staged'))
            self.assertEqual([call.args[0].request_id for call in stage.call_args_list], [REQUEST, REQUEST])

    def test_long_dns_request_can_only_be_downloaded_for_its_full_name(self):
        viewer = certificates.viewer_identity
        directory = viewer.private_directory(viewer.DIRECTORY)
        host = 'g' * 52 + '.gateway.test'
        self.identity_origin = 'https://' + host
        row = {'id': 'viewer_https', 'fingerprint': None, 'purpose': 'viewer_https', 'mode': 'local',
               'actions': [{'id': 'stage_viewer', 'available': True, 'reason': None}]}
        snapshot = {'certificates': [row], 'viewer_modes': {'allowed': ['organization_manual']}}
        _, request = viewer._request(directory, REQUEST, host, None)
        with (patch.object(certificates, 'inventory', return_value=snapshot),
              patch.object(certificates, '_local', return_value={'viewer_https': row}),
              patch.object(certificates, '_stage_viewer', return_value=('awaiting_certificate', None, None, None))):
            self.access['canManage'] = True
            result = self.post('viewer_https', 'stage_viewer', None, mode='organization_manual')
            self.assertEqual(result.status_code, 202, result.text)
            route = self.client.get('/api/certificates').json()['operations'][0]['csr_download']
            self.assertEqual(self.client.get(route).content, request)
            self.identity_origin = 'https://' + 'x' + host[1:]
            self.assertEqual(self.client.get(route).status_code, 404)

    def test_staged_csr_and_trust_are_public_and_bound_to_operation(self):
        viewer = certificates.viewer_identity
        directory = viewer.private_directory(viewer.DIRECTORY)
        key = make_key()
        leaf = make_certificate('gateway.local', key)
        candidate = viewer._pem(leaf)
        fingerprint = leaf.fingerprint(hashes.SHA256()).hex()
        row = {'id': 'viewer_https', 'fingerprint': None, 'purpose': 'viewer_https', 'mode': 'local',
               'actions': [{'id': 'stage_viewer', 'available': True, 'reason': None}]}
        snapshot = {'certificates': [row], 'viewer_modes': {'allowed': ['organization']}}

        def stage(*_):
            viewer._request(directory, REQUEST, 'gateway.local', None)
            path = directory / 'staged' / REQUEST
            path.mkdir(parents=True)
            (path / viewer.CERTIFICATE).write_bytes(candidate)
            return 'staged', None, fingerprint, None, fingerprint

        with (patch.object(certificates, 'inventory', return_value=snapshot),
              patch.object(certificates, '_local', return_value={'viewer_https': row}),
              patch.object(certificates, '_stage_viewer', side_effect=stage)):
            self.assertEqual(self.post('viewer_https', 'stage_viewer', None, mode='public_acme').status_code, 409)
            value = self.post('viewer_https', 'stage_viewer', None, mode='organization')
            self.assertEqual(value.status_code, 202, value.text)
            operation = self.client.get('/api/certificates').json()['operations'][0]
            csr = self.client.get(operation['csr_download'])
            trust = self.client.get(operation['trust_download'])
        self.assertTrue(x509.load_pem_x509_csr(csr.content).is_signature_valid)
        self.assertEqual(trust.content, candidate)
        self.assertNotIn(b'PRIVATE KEY', csr.content + trust.content)
        (directory / 'staged' / REQUEST / viewer.CERTIFICATE).write_bytes(candidate + viewer._key_pem(key))
        self.assertEqual(self.client.get(operation['trust_download']).status_code, 404)


if __name__ == '__main__':
    unittest.main()
