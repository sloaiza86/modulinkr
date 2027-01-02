"""Destino de los servicios durante la instalación y la vinculación del Gateway."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import setup_deployment as setup
from setup_state import SetupError
import setup_tls


HOST = 'server.example.test'
ORIGIN = 'https://192.0.2.10:8443'
VIEWER = 'https://viewer.example.test:8443'
UID = '02a003000001'


class SetupServerHostTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.handoff = self.directory / 'enrollment.json'
        environment = patch.dict(os.environ, MODULINKR_SETUP_HANDOFF=str(self.handoff),
                                 MODULINKR_SETUP_ORIGIN=ORIGIN, MODULINKR_MANAGEMENT_IPV4='',
                                 MODULINKR_COHOSTED_SERVER_HOST='')
        environment.start()
        self.addCleanup(environment.stop)
        self.details = dict(mode='existing', address=HOST, administrator='candidate',
                            administratorPassword='synthetic-password', sshUser='', sshFingerprint='',
                            gatewayCertificate={**setup_tls.EMPTY_CHOICE, 'host': 'viewer.example.test'},
                            serverCertificate=None)
        self.profile = dict(api=f'https://{HOST}:8444/api/v1', client_certificate='client', issuer_root='root',
                            server_ca='authority', identity=dict(issuer=f'https://{HOST}/realms/modulinkr',
                            client_id='gateway-' + UID, client_secret='synthetic', public_origin=VIEWER))

    def test_existing_server_uses_enrolled_https_port(self):
        for host in (HOST, '192.0.2.42'):
            api = f'https://{host}:8444/api/v1'
            setup._write(self.handoff, {'api': api})
            for address in (host.upper(), f'https://{host}:8444', api):
                with self.subTest(address=address):
                    setup.check_enrollment(address)
                    inputs = setup.validated({**self.details, 'address': address}, 'native', ORIGIN, None)
                    self.assertEqual(inputs['host'], host)
                    self.assertEqual(setup._existing(inputs)['api'], api)
            for address in ('other.example.test', f'https://{host}:9000', f'http://{host}',
                            f'https://user@{host}', f'https://{host}/login', host + '/path'):
                with self.subTest(address=address), self.assertRaises(SetupError):
                    setup.check_enrollment(address)

    def test_services_are_independent_of_ssh_and_viewer(self):
        for platform, mode, ssh, expected in (
                ('native', 'native', HOST, 'native'),
                ('native', 'container', '192.0.2.22', 'container'),
                ('container', 'native', '192.0.2.22', 'native'),
                ('container', 'container', '192.0.2.22', 'container'),
                ('container', 'container', '192.0.2.10', 'cohosted')):
            with self.subTest(platform=platform, mode=mode, ssh=ssh):
                remote = Mock(host=ssh)
                details = {**self.details, 'mode': mode, 'address': ssh,
                           'serverCertificate': {**setup_tls.EMPTY_CHOICE, 'host': HOST.upper()}}
                inputs = setup.validated(details, platform, ORIGIN, remote)
                self.assertEqual(inputs['mode'], expected)
                self.assertEqual(inputs['host'], HOST)
                self.assertEqual(inputs['remote'].host, ssh)
                self.assertEqual(inputs['gateway_certificate']['host'], 'viewer.example.test')

    def test_imported_certificate_must_cover_the_service_not_the_ssh_address(self):
        ssh = '192.0.2.22'
        certificate, key, authority = setup_tls.local_material(HOST)
        choice = dict(mode='organization', host=HOST, certificate=certificate.decode(),
                      key=key.decode(), authority=authority.decode())
        details = {**self.details, 'mode': 'native', 'address': ssh, 'serverCertificate': choice}
        self.assertEqual(setup.validated(details, 'native', ORIGIN, Mock())['host'], HOST)
        with self.assertRaisesRegex(SetupError, 'setup_certificate_chain_invalid'):
            setup.validated({**details, 'serverCertificate': {**choice, 'host': ssh}}, 'native', ORIGIN, Mock())

    def test_login_never_contacts_another_issuer(self):
        for mode in ('native', 'container', 'cohosted', 'existing'):
            with self.subTest(mode=mode), patch.object(setup, 'IDENTITY_DIRECTORY', self.directory), \
                    patch.object(setup.setup_tls, 'trusted_context') as context, \
                    patch.object(setup.httpx, 'Client') as http:
                self.profile['identity']['issuer'] = 'https://other.example.test/realms/modulinkr'
                http.return_value.__enter__.return_value.get.side_effect = AssertionError('unexpected discovery')
                with self.assertRaisesRegex(SetupError, 'setup_origin_invalid'):
                    self.apply_profile(mode)
                context.assert_not_called()
                http.assert_not_called()

    def apply_profile(self, mode):
        inputs = dict(mode=mode, host=HOST, gateway_certificate=setup_tls.EMPTY_CHOICE)
        setup._apply(self.profile, inputs, VIEWER, UID, self.directory / 'pending.json',
                     self.directory / 'tls', Mock(), Mock())

    def test_profile_cannot_change_the_selected_api_or_viewer(self):
        with patch.object(setup, 'IDENTITY_DIRECTORY', self.directory), patch.object(setup.httpx, 'Client') as http:
            self.profile['api'] = 'https://other.example.test:8444/api/v1'
            with self.assertRaisesRegex(SetupError, 'setup_origin_invalid'):
                self.apply_profile('native')
            self.profile['api'] = f'https://{HOST}:8444/api/v1'
            self.profile['identity']['public_origin'] = ORIGIN
            with self.assertRaisesRegex(SetupError, 'setup_origin_invalid'):
                self.apply_profile('native')
            http.assert_not_called()

    def test_mqtt_host_is_checked_before_tls_and_before_saving_cached_settings(self):
        for cached in (True, False):
            with self.subTest(cached=cached):
                self.check_broker('other.example.test', cached, accepted=False)
                self.check_broker(HOST, cached, accepted=False, tls_failure=True)
                self.check_broker(HOST, cached, accepted=True)

    def check_broker(self, host, cached, *, accepted, tls_failure=False):
        broker = dict(host=host, port=9883, mtls_enabled=True)
        self.profile['identity']['issuer'] = f'https://{HOST}:9443/realms/modulinkr'

        def enroll(*args, **kwargs):
            if not cached:
                kwargs.get('probe', setup.mqtt_identity.tls_probe)(host, broker['port'], Mock())
            return {'broker': broker}

        with TemporaryDirectory() as temporary, \
                patch.object(setup, 'IDENTITY_DIRECTORY', Path(temporary)), \
                patch.object(setup.mqtt_identity, 'MQTT_DIRECTORY', Path(temporary)), \
                patch.object(setup.setup_tls, 'trusted_context'), patch.object(setup.httpx, 'Client') as http, \
                patch.object(setup, '_verify_login'), patch.object(setup, 'CloudClient') as cloud, \
                patch.object(setup.cloud_identity, 'activate_certificate'), \
                patch.object(setup.mqtt_identity, 'ensure_identity', side_effect=enroll), \
                patch.object(setup.mqtt_identity, 'tls_probe', side_effect=OSError if tls_failure else None) as probe, \
                patch.object(setup.netstatus, 'gateway_link_state', return_value=dict(lora_link=True, mqtt_connected=True)):
            http.return_value.__enter__.return_value.get.return_value.json.return_value = self.profile['identity']
            cloud.return_value.identity = {'device_uid': UID}
            cloud.return_value.request.return_value = {'connected': True}
            connection = Path(temporary) / 'connection.json'
            pending = self.directory / 'pending.json'
            if accepted:
                self.apply_profile('existing')
                self.assertEqual(json.loads(connection.read_text()), {'host': HOST, 'port': 9883})
                settings = json.loads(pending.read_text())
                self.assertEqual(settings['public_origin'], VIEWER)
                self.assertEqual(settings['issuer'], self.profile['identity']['issuer'])
                pending.unlink()
                probe.assert_called_once()
                self.assertEqual(probe.call_args.args[:2], (HOST, 9883))
            else:
                with self.assertRaisesRegex(SetupError, 'setup_server_unreachable'):
                    self.apply_profile('existing')
                self.assertEqual(probe.call_count, int(tls_failure))
                self.assertFalse(connection.exists())
                self.assertFalse(pending.exists())
