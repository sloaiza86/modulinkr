"""Pruebas de reserva y continuidad de sesiones de radio."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import unquote

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from api import admin
from api import gateway_radio_sessions as sessions
from api.errors import ApiError
from api.gateway_replacement import activate_replacement
from shared.backup.equipment_registry_custody import EquipmentRegistryCustody
from test_gateway_recovery_enrollments import GatewayRecoveryTransitionFixture


PATH = '/api/v1/devices/gateway-radio-sessions/reserve'
INSTALLATION = '1' * 32
REPLACEMENT = '2' * 32


class RadioSessionTests(GatewayRecoveryTransitionFixture, unittest.TestCase):
    def request_payload(self, request_id=1, **values):
        return {'installation_id': INSTALLATION, 'request_id': f'{request_id:032x}', 'minimum_boot': 12, **values}

    def reserve_http(self, request_id=1, *, headers=None, **values):
        return self.client.post(PATH, headers=self.gateway if headers is None else headers,
                                json=self.request_payload(request_id, **values))

    def reserve_cli(self, request_id, **values):
        body = self.request_payload(request_id, minimum_boot=1) | {'deployment_id': self.deployment,
            'device_uid': self.deployment, 'installation_id': REPLACEMENT, 'mode': 'restore'} | values
        output = StringIO()
        with patch.object(admin.Settings, 'from_environment', return_value=self.settings), \
                patch.object(admin.sys, 'stdin', SimpleNamespace(buffer=BytesIO(json.dumps(body).encode()))), \
                redirect_stdout(output):
            code = admin.main(['reserve-gateway-radio-sessions'])
        return code, json.loads(output.getvalue())

    def test_gateway_reserves_after_reported_legacy_boot_and_retries_the_exact_request(self):
        first = self.reserve_http()
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.headers['cache-control'], 'no-store')
        self.assertEqual(first.json(), {'deployment_id': self.deployment, 'device_uid': self.deployment,
            'installation_id': INSTALLATION, 'request_id': f'{1:032x}', 'first_boot': 13, 'last_boot': 268})
        self.assertEqual(self.reserve_http(mode='continue').json(), first.json())
        self.assert_error(self.reserve_http(minimum_boot=13), 409, sessions.CONFLICT)
        self.assert_error(self.reserve_http(installation_id=REPLACEMENT), 409, sessions.CONFLICT)
        for invalid in ({'mode': 'restore'}, {'minimum_boot': 0}, {'minimum_boot': True},
                        {'minimum_boot': 1 << 32}, {'deployment_id': self.deployment},
                        {'device_uid': self.deployment}, {'installation_id': '0' * 32}):
            self.assertEqual(self.reserve_http(2, **invalid).status_code, 422, invalid)

    def test_new_installation_after_an_existing_grant_uses_a_disjoint_block(self):
        self.assertEqual(self.reserve_cli(2), (1, {'error': {'code': sessions.CONTINUITY}}))
        original = self.reserve_http().json()
        status, recovered = self.reserve_cli(2)
        self.assertEqual(status, 0, recovered)
        self.assertEqual(recovered['installation_id'], REPLACEMENT)
        self.assertEqual(recovered['first_boot'], original['last_boot'] + 1)
        self.assertEqual(self.reserve_cli(2), (0, recovered))
        self.assertEqual(self.reserve_cli(2, minimum_boot=11), (1, {'error': {'code': sessions.CONFLICT}}))
        self.assertEqual(self.reserve_cli(3, mode='continue'), (1, {'error': {'code': sessions.INVALID}}))
        next_block = self.reserve_http(3, installation_id=REPLACEMENT).json()
        self.assertEqual(next_block['first_boot'], recovered['last_boot'] + 1)

    def test_parallel_requests_are_disjoint_and_parallel_retries_share_the_receipt(self):
        with ThreadPoolExecutor(max_workers=4) as executor:
            responses = list(executor.map(self.reserve_http, (1, 2, 1, 3)))
        self.assertEqual([item.status_code for item in responses], [200] * 4)
        grants = [item.json() for item in responses]
        self.assertEqual(grants[0], grants[2])
        ordered = sorted((item['first_boot'], item['last_boot']) for item in (grants[0], grants[1], grants[3]))
        self.assertEqual(ordered, [(13, 268), (269, 524), (525, 780)])

    def test_same_uid_reinstallation_cannot_bootstrap_without_an_earlier_reservation(self):
        reinstalled, proof = self.prepare_target(self.deployment, self.deployment, self.operation)
        activate_replacement(self.registry, self.settings, proof)
        self.assert_error(self.reserve_http(), 403, 'client_certificate_not_authorized')
        self.assert_error(self.reserve_http(headers=reinstalled), 409, sessions.CONTINUITY)
        self.assertEqual(self.reserve_cli(2), (1, {'error': {'code': sessions.CONTINUITY}}))
        with self.registry.connection() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM gateway_radio_session_reservations').fetchone()[0], 0)

    def test_reinstallation_preserves_existing_limit_and_revocation_is_rechecked_in_the_transaction(self):
        original = self.reserve_http().json()
        reinstalled, proof = self.prepare_target(self.deployment, self.deployment, self.operation)
        activate_replacement(self.registry, self.settings, proof)
        self.assert_error(self.reserve_http(), 403, 'client_certificate_not_authorized')
        self.assertEqual(self.reserve_cli(2)[1]['first_boot'], original['last_boot'] + 1)

        authenticate = self.registry.authenticate

        def revoke(pem):
            current = authenticate(pem)
            self.registry.revoke(current.fingerprint)
            return current

        with patch.object(self.registry, 'authenticate', side_effect=revoke):
            self.assert_error(self.reserve_http(3, headers=reinstalled), 403, 'gateway_identity_retired')
        self.assertEqual(self.reserve_cli(3), (1, {'error': {'code': 'gateway_identity_retired'}}))

    def test_pinned_server_restore_keeps_existing_floor_when_old_certificate_expired(self):
        original = self.reserve_http().json()
        with self.registry.connection() as conn:
            conn.execute("UPDATE certificates SET expires_at=1 WHERE purpose='gateway_api' AND device_uid=?",
                         (self.deployment,))
        self.assert_error(self.reserve_http(2), 403, 'client_certificate_not_authorized')
        status, restored = self.reserve_cli(2)
        self.assertEqual(status, 0)
        self.assertEqual(restored['first_boot'], original['last_boot'] + 1)

    def test_same_uid_recovers_a_protected_floor_after_losing_local_grants(self):
        local = self.reserve_http().json()
        directory = Path(self.enterContext(TemporaryDirectory())) / 'protected'
        custody = EquipmentRegistryCustody.initialize(directory, Ed25519PrivateKey.generate())
        with patch.object(sessions, 'configured_writer', return_value=custody):
            protected = self.reserve_http(2).json()
            self.assertEqual(protected['first_boot'], local['last_boot'] + 1)
        self.assert_error(self.reserve_http(3), 409, sessions.CONTINUITY)

        with self.registry.connection() as conn:
            conn.execute('DELETE FROM gateway_radio_session_reservations')
            conn.execute('DROP TABLE gateway_radio_session_custody_requests')
            conn.execute('DROP TABLE gateway_radio_session_custody')
        restored, proof = self.prepare_target(self.deployment, self.deployment, self.operation)
        activate_replacement(self.registry, self.settings, proof)
        self.assertEqual(self.reserve_cli(4), (1, {'error': {'code': sessions.CONTINUITY}}))

        reserve = custody.reserve_radio_sessions
        committed = {}

        def lose_first_ack(**values):
            result = reserve(**values)
            if values['request_id'] == f'{4:032x}' and not committed:
                committed.update(result)
                raise OSError('fixture lost acknowledgement')
            return result

        with patch.object(sessions, 'configured_writer', return_value=custody), \
                patch.object(custody, 'reserve_radio_sessions', side_effect=lose_first_ack) as remote:
            first = self.reserve_http(4, headers=restored, installation_id=REPLACEMENT)
            self.assert_error(first, 409, sessions.CONTINUITY)
            status, later = self.reserve_cli(5)
            self.assertEqual(status, 0, later)
            retry = self.reserve_http(4, headers=restored, installation_id=REPLACEMENT)
            self.assertEqual(retry.status_code, 200, retry.text)
            self.assertEqual(retry.json()['first_boot'], protected['last_boot'] + 1)
            self.assertEqual(later['first_boot'], retry.json()['last_boot'] + 1)
            self.assertEqual([call.kwargs['mode'] for call in remote.call_args_list], ['restore'] * 3)

    def test_publication_protects_the_latest_local_floor_with_one_stable_undelivered_grant(self):
        principal = self.registry.authenticate(unquote(self.gateway['x-modulinkr-client-cert']))
        directory = Path(self.enterContext(TemporaryDirectory())) / 'protected'
        custody = EquipmentRegistryCustody.initialize(directory, Ed25519PrivateKey.generate())
        original_reserve = custody.reserve_radio_sessions
        calls, acknowledgments = [], []

        def reserve(**values):
            calls.append(values)
            if len(calls) == 1:
                raise OSError('fixture interrupted before the request arrived')
            receipt = original_reserve(**values)
            acknowledgments.append(receipt)
            if len(calls) == 2:
                raise OSError('fixture lost the acknowledged block')
            return receipt

        def ensure(operation=self.operation):
            return sessions.ensure_protected_floor(self.registry, principal, custody, operation)

        with patch.object(custody, 'reserve_radio_sessions', side_effect=reserve):
            self.assertIs(ensure(), False)
            self.assertEqual(calls, [])
            self.assertEqual(self.reserve_http().status_code, 200)
            local = self.reserve_http(2, installation_id=REPLACEMENT)
            self.assertEqual(local.status_code, 200, local.text)
            floor = local.json()['last_boot']
            with self.assertRaises(ApiError) as interrupted:
                ensure()
            self.assertEqual(interrupted.exception.detail, sessions.CONTINUITY)
            self.assert_error(self.reserve_http(3), 409, sessions.CONTINUITY)
            planned = calls[0]
            self.assertEqual((planned['installation_id'], planned['minimum_boot']), (REPLACEMENT, floor))

            advanced = floor + 1
            late_local = sessions.GatewaySessionRequest(installation_id='3' * 32, request_id='4' * 32, minimum_boot=floor)
            with self.registry.connection() as conn:
                sessions._insert(conn, (self.deployment, self.deployment), late_local, (advanced, advanced))
            with self.assertRaises(ApiError) as lost_reply:
                ensure()
            self.assertEqual(lost_reply.exception.detail, sessions.CONTINUITY)
            self.assertIs(ensure(), True)
            self.assertIs(ensure('b' * 32), True)

        self.assertEqual(calls[1:], [dict(planned, known_local_floor=advanced)] * 2)
        saved, replayed = acknowledgments
        self.assertEqual(saved, replayed)
        self.assertEqual(saved['first_boot'], advanced + 1)
        with self.registry.connection() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM gateway_radio_session_custody_requests').fetchone()[0], 1)
            maximum = conn.execute('SELECT MAX(last_boot) FROM gateway_radio_session_reservations').fetchone()[0]
            self.assertEqual(maximum, saved['last_boot'])

    def test_final_partial_range_does_not_wrap(self):
        result = self.reserve_http(minimum_boot=sessions.MAX_BOOT - 2)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual((result.json()['first_boot'], result.json()['last_boot']), (sessions.MAX_BOOT - 1, sessions.MAX_BOOT))
        self.assert_error(self.reserve_http(2), 409, sessions.EXHAUSTED)
        self.assertEqual(self.reserve_cli(3), (1, {'error': {'code': sessions.EXHAUSTED}}))
