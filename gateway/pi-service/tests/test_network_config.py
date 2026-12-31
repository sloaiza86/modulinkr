"""Pruebas de cambios recuperables sin acceder a la red del equipo."""
import copy
import json
from pathlib import Path
import stat
from types import SimpleNamespace
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from network_profile import NetworkInputError, validate_profile
from network_config import ChangeController, NetworkFailure, NetworkManager


def profile(**changes):
    return dict(interface='wlan0', kind='wifi', ssid='Red de prueba', password='',
                method='auto', address='', prefix='24', gateway='', dns_auto=True, dns=[], **changes)


class Backend:
    def __init__(self):
        self.current, self.ready, self.saved = 'previous', False, False
        self.checkpoints, self.calls = set(), []
        self.failure = False

    def active_uuid(self, _name):
        return self.current

    def checkpoint(self, name, timeout):
        self.calls.append(('checkpoint', name))
        self.timeout = timeout
        self.checkpoints.add('/checkpoint/1')
        return '/checkpoint/1'

    def checkpoint_deadline(self, _path):
        return 130

    def checkpoint_exists(self, path):
        return path in self.checkpoints

    def temporary(self, config):
        self.calls.append(('temporary', config['interface']))
        if self.failure:
            raise NetworkInputError('password', 'network_password_required')
        return dict(profile_path='/connection/2', uuid='temporary', priority=1)

    def rollback(self, path):
        self.calls.append(('rollback', path))
        self.checkpoints.discard(path)
        self.current = 'previous'

    def activate(self, operation):
        self.calls.append(('activate', operation['uuid']))
        self.current = operation['uuid']

    def connected(self, _name, expected):
        return self.current == expected and self.ready

    def offline(self, _name):
        return False

    def persistent(self, _operation):
        return self.saved

    def confirm(self, operation):
        self.calls.append(('confirm', operation['uuid']))
        self.saved = True
        self.checkpoints.discard(operation['checkpoint'])


class NetworkProfileTests(unittest.TestCase):
    def test_ipv6_vlan_and_enterprise_require_valid_fields(self):
        wired = {**profile(), 'kind':'ethernet', 'interface':'eth0'}
        for value in (0, 4095, '1.5', True):
            with self.assertRaises(NetworkInputError):
                validate_profile({**wired, 'vlan':value})
        for value in (1, 4094):
            self.assertEqual(validate_profile({**wired, 'vlan':value})['vlan'], value)
        manual = dict(ipv6_method='manual', address6='2001:db8::1', gateway6='fe80::1', prefix6='64',
                      dns6_auto=False, dns6=['2001:db8::a'])
        for changes in (dict(ipv6_method='bad'), dict(address6='127.0.0.1'), dict(address6='::'),
                        dict(prefix6=129), dict(gateway6='ff00::1'), dict(dns6=['192.0.2.1'])):
            with self.assertRaises(NetworkInputError):
                validate_profile({**wired, **manual, **changes})
        self.assertEqual(validate_profile({**wired, **manual})['prefix6'], 64)
        for changes in (dict(vlan=42), dict(auth='peap'), dict(auth='other'),
                        dict(auth='peap', identity='a', domain='bad name')):
            with self.assertRaises(NetworkInputError):
                validate_profile({**profile(), **changes})

    def test_distinct_field_and_reason_without_echoing_input(self):
        manual = dict(method='manual', address='192.0.2.27', prefix=24)
        cases = [
            ('form', 'profile_invalid', None),
            ('interface', 'interface_invalid', dict(interface='')),
            ('kind', 'kind_invalid', dict(kind='not-a-link')),
            ('ssid', 'ssid_invalid', dict(ssid='á' * 17)),
            ('password', 'password_characters', dict(password='a\nb')),
            ('password', 'password_too_long', dict(password='á' * 33)),
            ('method', 'method_invalid', dict(method='invalid')),
            ('address', 'ipv4_invalid', {**manual, 'address': '127.0.0.1'}),
            ('prefix', 'prefix_invalid', {**manual, 'prefix': 34}),
            ('address', 'address_reserved', {**manual, 'address': '192.0.2.255'}),
            ('gateway', 'gateway_subnet', {**manual, 'gateway': '198.51.100.1'}),
            ('gateway', 'gateway_same_address', {**manual, 'gateway': manual['address']}),
            ('gateway', 'ipv4_invalid', {**manual, 'gateway': 'invalid'}),
            ('dns_auto', 'dns_method_invalid', dict(dns_auto=None)),
            ('dns', 'dns_limit', dict(dns_auto=False, dns=['192.0.2.3'] * 33)),
            ('dns', 'dns_required', dict(dns_auto=False, dns=['  '])),
            ('dns', 'ipv4_invalid', dict(dns_auto=False, dns=['192.0.2.3', 'invalid'])),
        ]
        for field, reason, changes in cases:
            with self.subTest(field=field, reason=reason), self.assertRaises(NetworkInputError) as raised:
                validate_profile(None if changes is None else {**profile(), **changes})
            self.assertEqual((raised.exception.field, raised.exception.code), (field, 'network_' + reason))
            self.assertEqual(str(raised.exception), raised.exception.code)

    def test_automatic_ignores_disabled_address_and_dns(self):
        value = profile()
        value.update(address='invalid', prefix='invalid', gateway='invalid', dns=['invalid'])
        result = validate_profile(value)
        self.assertEqual((result['address'], result['gateway'], result['dns']), ('', '', []))

    def test_mask_gateway_and_dns_are_validated(self):
        value = profile()
        value.update(method='manual', address='192.0.2.7', prefix='255.255.255.0', gateway='192.0.2.1', dns_auto=False, dns=['1.1.1.1', '1.1.1.1'])
        result = validate_profile(value)
        self.assertEqual(result['prefix'], 24)
        self.assertEqual(result['dns'], ['1.1.1.1'])
        for changes in (dict(gateway='198.51.100.1'), dict(address='192.0.2.0'), dict(prefix='255.0.255.0'), dict(dns=['::1']), dict(interface='../wlan0')):
            candidate = copy.deepcopy(value)
            candidate.update(changes)
            with self.assertRaises(NetworkInputError):
                validate_profile(candidate)

    def test_manual_dns_requires_a_server(self):
        value = profile()
        value['dns_auto'] = False
        with self.assertRaises(NetworkInputError):
            validate_profile(value)


class NetworkManagerProfileTests(unittest.TestCase):
    def test_hardware_detection_does_not_require_a_carrier(self):
        from unittest.mock import patch
        backend = NetworkManager.__new__(NetworkManager)
        devices = {'eth0': 1, 'wlan0': 2, 'veth0': 1, 'vlan0': 11}
        backend.manager = SimpleNamespace(GetDevices=lambda: list(devices))
        backend.properties = lambda path, _: dict(Interface=path, DeviceType=devices[path], State=30, Managed=False)
        with patch.object(Path, 'exists', lambda path: path.parent.name == 'eth0'):
            result = backend.inspect()
        self.assertEqual([(i['kind'], i['connected']) for i in result], [('ethernet', False), ('wifi', False)])

    def test_ethernet_vlan_and_peap_create_independent_temporary_profiles(self):
        backend = NetworkManager.__new__(NetworkManager)
        backend.dbus = SimpleNamespace(String=str, UInt32=int, Boolean=bool, ByteArray=bytes,
            Dictionary=lambda value, signature: dict(value), Array=lambda values, signature: list(values))
        backend.device = lambda name: dict(name=name, kind='wifi' if name == 'wlan0' else 'ethernet')
        backend.profile = lambda *args, **kwargs: (None, {})
        backend.wireless_security = lambda *_: None
        profiles = []
        def capture(data, flags, options):
            profiles.append(data)
            self.assertEqual(flags, 2)
            return '/trial', {}
        backend.settings = SimpleNamespace(AddConnection2=capture)
        wired = {**profile(), 'kind':'ethernet', 'interface':'eth0', 'vlan':34,
                 'ipv6_method':'manual', 'address6':'2001:db8::1', 'prefix6':64,
                 'dns6_auto':False, 'dns6':['2001:db8::2']}
        job = backend.temporary(validate_profile(wired))
        self.assertEqual(job['vlan'], 34)
        ethernet = profiles.pop()
        self.assertEqual(ethernet['vlan'], {'id':34, 'parent':'eth0'})
        self.assertEqual(ethernet['connection']['type'], 'vlan')
        self.assertNotIn('interface-name', ethernet['connection'])
        self.assertEqual(ethernet['ipv6']['address-data'], [{'address':'2001:db8::1', 'prefix':64}])
        self.assertEqual(ethernet['ipv6']['dns'], [bytes.fromhex('20010db8000000000000000000000002')])
        wireless = {**profile(), 'auth':'peap', 'identity':'example', 'domain':'radius.example.org',
                    'password': ''.join(chr(65+i) for i in range(10)), 'ipv6_method':'disabled'}
        job = backend.temporary(validate_profile(wireless))
        self.assertTrue(job['offline'])
        self.assertNotIn(wireless['password'], json.dumps(job))
        wifi = profiles.pop()
        self.assertEqual(wifi['ipv6'], {'method':'disabled'})
        self.assertEqual(wifi['802-11-wireless-security']['key-mgmt'], 'wpa-eap')
        eap = wifi['802-1x']
        self.assertEqual(eap['eap'], ['peap'])
        self.assertEqual(eap['phase2-auth'], 'mschapv2')
        self.assertTrue(eap['system-ca-certs'])
        self.assertEqual(eap['domain-match'], wireless['domain'])
        self.assertNotIn('vlan', wifi)

    def test_confirmation_reconnects_a_profile_recreated_by_persistence(self):
        calls = []
        backend = NetworkManager.__new__(NetworkManager)
        backend.dbus = SimpleNamespace(String=str, UInt32=int, Int32=int, Boolean=bool,
                                       ObjectPath=str, Dictionary=lambda value, **_kwargs: value)
        connection = SimpleNamespace(GetSettings=lambda: {'connection': {}},
                                     Update2=lambda *_args: calls.append('persist'))
        backend.interface = lambda *_args: connection
        backend.settings = SimpleNamespace(GetConnectionByUuid=lambda _uuid: '/saved')
        backend.properties = lambda path, _interface: {'Flags': 0 if path == '/saved' else 1}
        backend.connected = lambda *_args: ('activate', '/saved') in calls
        backend.activate = lambda item: calls.append(('activate', item['profile_path']))
        backend.manager = SimpleNamespace(CheckpointDestroy=lambda path: calls.append(('destroy', path)))
        operation = dict(profile_path='/memory', uuid='candidate', interface='wlan0', priority=1,
                         checkpoint='/checkpoint', offline=False, deadline=float('inf'))

        backend.confirm(operation)

        self.assertEqual(calls, ['persist', ('activate', '/saved'), ('destroy', '/checkpoint')])
        self.assertEqual(operation['profile_path'], '/saved')

    def test_temporary_profile_preserves_unedited_ipv6_routes_and_credentials(self):
        class DbusArray(list):
            def __init__(self, values, signature=None):
                super().__init__(values)
                self.signature = signature

            def __deepcopy__(self, _memo):
                return DbusArray(self)

        password = ''.join(chr(65+i) for i in range(12))
        original = {'connection':{'id':'existing', 'uuid':'previous', 'type':'802-11-wireless',
                                  'permissions':DbusArray([], signature='s')},
                    '802-11-wireless':{'ssid':b'Red de prueba', 'mode':'infrastructure'},
                    '802-11-wireless-security':{'key-mgmt':'sae', 'psk':password},
                    'ipv4':{'method':'manual', 'gateway':'192.0.2.2',
                            'address-data':[{'address':'192.0.2.8','prefix':24}],
                            'addresses':DbusArray([[134348992, 24, 33685696]], signature='au'),
                            'route-data':[{'dest':'198.51.100.0','prefix':24}]},
                    'ipv6':{'method':'manual','address-data':[{'address':'2001:db8::7','prefix':64}]}}
        untouched = copy.deepcopy(original)
        captured = {}
        def add(settings, flags, _options):
            captured.update(settings=settings, flags=flags)
            return '/temporary', {}
        backend = NetworkManager.__new__(NetworkManager)
        backend.dbus = SimpleNamespace(String=str, UInt32=int, Int32=int, Boolean=bool, ByteArray=bytes,
            Dictionary=lambda value=None, signature=None: dict(value or {}),
            Array=DbusArray)
        backend.device = lambda _name: dict(name='wlan0', kind='wifi', path='/device')
        backend.profile = lambda *_args, **_kwargs: ('/existing', original)
        backend.settings = SimpleNamespace(AddConnection2=add)
        config = profile()
        config.update(method='manual', address='192.0.2.7', prefix=24, gateway='192.0.2.1', dns_auto=False, dns=['127.0.0.53'])
        result = backend.temporary(validate_profile(config))
        self.assertNotEqual(result['uuid'], 'previous')
        self.assertEqual(captured['settings']['connection']['id'], f"ModuLinkr wlan0 {result['uuid'][:8]}")
        self.assertEqual(captured['flags'], 2)
        self.assertFalse(captured['settings']['connection']['autoconnect'])
        self.assertEqual(captured['settings']['connection']['permissions'].signature, 's')
        self.assertEqual(captured['settings']['ipv6'], original['ipv6'])
        self.assertEqual(captured['settings']['ipv4']['route-data'], original['ipv4']['route-data'])
        self.assertNotIn('addresses', captured['settings']['ipv4'])
        self.assertEqual(captured['settings']['ipv4']['gateway'], '192.0.2.1')
        self.assertEqual(captured['settings']['802-11-wireless-security']['psk'], password)

        backend.temporary(validate_profile(profile()))
        self.assertEqual(captured['settings']['ipv4']['method'], 'auto')
        for key in ('addresses', 'address-data', 'gateway'):
            self.assertNotIn(key, captured['settings']['ipv4'])

        config['gateway'] = ''
        backend.temporary(validate_profile(config))
        self.assertEqual(captured['settings']['ipv4']['address-data'], [{'address':'192.0.2.7', 'prefix':24}])
        self.assertNotIn('gateway', captured['settings']['ipv4'])
        self.assertEqual(original, untouched)


class NetworkChangeTests(unittest.TestCase):
    def test_unreachable_wifi_is_saved_only_after_confirmation(self):
        self.backend.temporary = lambda _: dict(profile_path='/temporary', uuid='new', priority=2, offline=True)
        operation = self.controller.prepare(profile())
        pending = self.controller.activate(operation['id'])
        self.assertTrue(pending['can_confirm'])
        self.assertFalse(pending['connected'])
        self.assertFalse(self.backend.saved)
        self.assertEqual(self.backend.current, 'previous')
        self.assertEqual(self.controller.confirm(operation['id'])['state'], 'confirmed')

    def test_cannot_save_an_offline_profile_after_timeout(self):
        self.backend.temporary = lambda _: dict(profile_path='/temporary', uuid='new', priority=2, offline=True)
        operation = self.controller.prepare(profile())
        self.controller.activate(operation['id'])
        self.now = 131
        self.backend.rollback('/checkpoint/1')
        self.assertEqual(self.controller.status()['state'], 'rolled_back')
        with self.assertRaises(NetworkFailure):
            self.controller.confirm(operation['id'])
        self.assertFalse(self.backend.saved)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name)/'private'/'state.json'
        self.backend = Backend()
        self.now = 10
        self.controller = ChangeController(self.backend, self.path, lambda: self.now)

    def test_preparation_is_temporary_and_does_not_persist_the_secret(self):
        value = profile()
        value['password'] = ''.join(chr(65+i) for i in range(12))
        operation = self.controller.prepare(value)
        self.assertEqual(operation['state'], 'prepared')
        self.assertEqual(operation['remaining_s'], 120)
        self.assertEqual(self.backend.current, 'previous')
        self.assertFalse(self.backend.saved)
        self.assertNotIn(value['password'], self.path.read_text())
        self.assertNotIn('ssid', json.loads(self.path.read_text()))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_connecting_does_not_allow_premature_confirmation(self):
        operation = self.controller.prepare(profile())
        self.controller.activate(operation['id'])
        self.assertFalse(self.controller.status()['connected'])
        with self.assertRaises(NetworkFailure):
            self.controller.confirm(operation['id'])
        self.assertFalse(self.backend.saved)
        self.backend.ready = True
        self.assertEqual(self.controller.confirm(operation['id'])['state'], 'confirmed')
        self.assertTrue(self.backend.saved)

    def test_timeout_reports_actual_restoration_and_refuses_late_confirmation(self):
        operation = self.controller.prepare(profile())
        self.controller.activate(operation['id'])
        self.now = 131
        self.backend.rollback('/checkpoint/1')
        self.assertEqual(self.controller.status()['state'], 'rolled_back')
        with self.assertRaises(NetworkFailure):
            self.controller.confirm(operation['id'])

    def test_removed_adapter_cannot_be_confirmed_and_recovers_after_rollback(self):
        operation = self.controller.prepare(profile())
        self.controller.activate(operation['id'])
        original = self.backend.connected

        def disconnected(*args):
            raise NetworkInputError('interface', 'network_interface_missing')

        self.backend.connected = disconnected
        self.assertFalse(self.controller.status()['can_confirm'])
        self.backend.rollback('/checkpoint/1')
        self.assertEqual(self.controller.status()['state'], 'unconfirmed')
        with self.assertRaises(NetworkFailure):
            self.controller.confirm(operation['id'])
        self.backend.connected = original
        self.assertEqual(self.controller.status()['state'], 'rolled_back')
        self.assertEqual(self.controller.prepare(profile())['state'], 'prepared')

    def test_offline_confirmation_recovers_a_lost_reply_without_claiming_connection(self):
        self.backend.offline = lambda _name: True
        operation = self.controller.prepare(dict(interface='eth0',kind='ethernet',method='auto',dns_auto=True,dns=[]))
        self.controller.activate(operation['id'])
        original = self.backend.confirm
        def lost_reply(operation):
            original(operation)
            raise OSError('reply lost')
        self.backend.confirm = lost_reply
        result = self.controller.confirm(operation['id'])
        self.assertEqual(result['state'], 'confirmed')
        self.assertFalse(result['connected'])

    def test_failed_preparation_rolls_back_without_replacing_the_previous_profile(self):
        self.backend.failure = True
        with self.assertRaises(NetworkInputError):
            self.controller.prepare(profile())
        self.assertEqual(self.backend.current, 'previous')
        self.assertFalse(self.path.exists())
        self.assertIn(('rollback', '/checkpoint/1'), self.backend.calls)

    def test_concurrent_change_and_wrong_identifier_cannot_activate(self):
        operation = self.controller.prepare(profile())
        with self.assertRaises(NetworkFailure):
            self.controller.prepare(profile())
        with self.assertRaises(NetworkFailure):
            self.controller.activate('another-operation')
        self.assertEqual(self.backend.current, 'previous')
        self.assertEqual(self.controller.get(operation['id'])['id'], operation['id'])

    def test_ethernet_without_cable_saves_a_profile_without_claiming_connection(self):
        value = profile()
        value.update(kind='ethernet', interface='eth0')
        self.backend.current = ''
        self.backend.offline = lambda _name: True
        operation = self.controller.prepare(value)
        pending = self.controller.activate(operation['id'])
        self.assertTrue(pending['offline'])
        self.assertFalse(pending['connected'])
        self.assertTrue(pending['can_confirm'])
        self.assertFalse(any(call[0]=='activate' for call in self.backend.calls))
        self.assertEqual(self.controller.confirm(operation['id'])['state'], 'confirmed')

    def test_confirmation_recovers_from_a_lost_response_after_persistence(self):
        operation = self.controller.prepare(profile())
        self.controller.activate(operation['id'])
        self.backend.ready = True
        def saved_then_failed(value):
            self.backend.saved = True
            self.backend.checkpoints.discard(value['checkpoint'])
            raise OSError('response lost')
        self.backend.confirm = saved_then_failed
        self.assertEqual(self.controller.confirm(operation['id'])['state'], 'confirmed')


if __name__ == '__main__':
    unittest.main()
