"""Comprueba los límites de LAN, el estado de puntos y el intercambio BACnet por UDP local."""
import asyncio
from importlib.util import find_spec
from ipaddress import IPv4Interface
import json
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import AsyncMock, Mock, patch

if find_spec('bacpypes3') is None:
    raise unittest.SkipTest('BACpypes3 no está disponible en el entorno de pruebas')

from bacpypes3.apdu import AbortPDU, Error, RejectPDU, WritePropertyMultipleRequest
from bacpypes3.app import Application
from bacpypes3.basetypes import PropertyValue, WriteAccessSpecification
from bacpypes3.constructeddata import Any
from bacpypes3.ipv4.bvll import ForwardedNPDU, OriginalBroadcastNPDU, OriginalUnicastNPDU
from bacpypes3.ipv4.service import BIPNormal
from bacpypes3.local.device import DeviceObject
from bacpypes3.local.networkport import NetworkPortObject
from bacpypes3.pdu import IPv4Address, LocalBroadcast
from bacpypes3.primitivedata import BitString, Real

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bacnet_network import HostNetworkError, host_network
from bacnet_service import BacnetService, LanAddress, LanApplication, LanLink, WriteQueue, active_lans, lan_socket
from wifi_recovery import NetworkFailure


def bind_loopback(interface, address):
    assert interface == 'lo' and address[0] == '127.0.0.1'
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(address)
        return sock
    except BaseException:
        sock.close()
        raise


def local_port():
    with bind_loopback('lo', ('127.0.0.1', 0)) as sock:
        return sock.getsockname()[1]


def point(key, instance, *, kind='analog-input', value=35.5, direction='read', state='available', unit='°C'):
    return dict(key=key, object_name=key, name=key, object_type=kind, object_instance=instance,
                unit=unit, value=value, fault=value is None or state != 'available', direction=direction, state=state)


class CommandError(RuntimeError):
    def __init__(self, code):
        self.code = code


class DiscoveryTests(unittest.TestCase):
    def test_container_inventory_excludes_virtual_links_and_access_points(self):
        def entry(name, address, *, carrier=True):
            return {'ifname': name,
                    'flags': ['UP', 'LOWER_UP'] if carrier else ['UP'],
                    'addr_info': [{'family': 'inet', 'scope': 'global', 'local': address, 'prefixlen': 24}]}

        links = [entry('eth0', '192.0.2.5'), entry('eth1', '192.0.2.8', carrier=False),
                 entry('wlan0', '198.51.100.4'), entry('wlan1', '198.51.100.9'),
                 entry('docker0', '172.17.0.1')]

        def run(command, **options):
            if command[0] == 'ip':
                return Mock(stdout=json.dumps(links))
            self.assertEqual(options['timeout'], 2)
            return Mock(stdout='type managed' if command[2] == 'wlan0' else 'type AP')

        with TemporaryDirectory() as directory:
            sys_net = Path(directory)
            for interface in ('eth0', 'eth1', 'wlan0', 'wlan1'):
                (sys_net / interface / 'device').mkdir(parents=True)
                (sys_net / interface / 'type').write_text('1\n')
            for interface in ('wlan0', 'wlan1'):
                (sys_net / interface / 'phy80211').mkdir()
            reported = host_network(sys_net=sys_net, run=run)
        self.assertEqual([(row['name'], row['connected'], row['addresses']) for row in reported], [
            ('eth0', True, [{'address': '192.0.2.5', 'prefix': 24}]),
            ('eth1', False, []),
            ('wlan0', True, [{'address': '198.51.100.4', 'prefix': 24}]),
        ])
        with self.assertRaises(HostNetworkError):
            host_network(run=Mock(side_effect=OSError()))

    def test_only_active_physical_ethernet_and_wifi_station(self):
        active = '098a8ce8-423e-4e34-b980-516d11df5012'
        inactive = '188a8ce8-423e-4e34-b980-516d11df5012'
        initial = 'eth0:ethernet:connected\nwlan0:wifi:connected\nwlan1:wifi:connected\n'
        initial += 'docker0:ethernet:connected\nwg0:wireguard:connected\nlo:loopback:connected\n'
        initial += ('eth1:ethernet:connecting (getting IP configuration)\neth2:ethernet:connected (externally)\n'
                    'eth3:ethernet:connected (externally)\nwlan2:wifi:connected (externally)')
        table = {
            'eth0': 'GENERAL.STATE:100 (connected)\nIP4.ADDRESS[1]:169.254.3.1/16\nIP4.ADDRESS[2]:192.168.0.12/24',
            'wlan0': f'GENERAL.STATE:100 (connected)\nGENERAL.CON-UUID:{active}\nIP4.ADDRESS[1]:10.1.2.14/24',
            'wlan1': f'GENERAL.STATE:100 (connected)\nGENERAL.CON-UUID:{inactive}\nIP4.ADDRESS[1]:10.42.0.1/24',
            'eth2': 'GENERAL.STATE:100 (connected (externally))\nIP4.ADDRESS[1]:192.168.9.12/24',
        }

        def command(args, **options):
            if args[-2:] == ['device', 'status']:
                return initial
            if args[-3:-1] == ['device', 'show']:
                return table[args[-1]]
            self.assertEqual(args[:4], ['-g', '802-11-wireless.mode', 'connection', 'show'])
            return 'ap' if args[-1] == inactive else ''

        with TemporaryDirectory() as directory:
            sys_net = Path(directory)
            for interface in ('eth0', 'eth1', 'eth2', 'eth3', 'wlan0', 'wlan1', 'wlan2', 'wg0', 'lo'):
                (sys_net / interface / 'device').mkdir(parents=True)
            (sys_net / 'eth2' / 'operstate').write_text('up\n')
            (sys_net / 'eth3' / 'operstate').write_text('down\n')
            found = active_lans(Mock(command=command), sys_net=sys_net)
        self.assertEqual(found, [LanAddress('eth0', IPv4Interface('192.168.0.12/24')),
                                 LanAddress('wlan0', IPv4Interface('10.1.2.14/24')),
                                 LanAddress('eth2', IPv4Interface('192.168.9.12/24'))])


class ReconcileTests(unittest.IsolatedAsyncioTestCase):
    async def test_container_observes_while_disabled_and_listens_only_on_selected_host_links(self):
        inventory = [
            {'name': 'eth0', 'addresses': [{'address': '192.0.2.5', 'prefix': 24}]},
            {'name': 'wlan0', 'addresses': [{'address': '198.51.100.4', 'prefix': 24}]},
        ]
        settings = dict(enabled=False, udp_port=47808, interfaces=['wlan0'])
        record, record_network = Mock(), Mock()
        start = AsyncMock(return_value=Mock())
        service = BacnetService('db', lambda *_: (1, settings, []), record, Mock(),
                                start=start, discover_host=lambda: inventory, record_host=record_network)
        self.addCleanup(service.close)
        await service.update()
        self.assertEqual(record_network.call_args.args[:2], ('db', inventory))
        start.assert_not_awaited()
        settings['enabled'] = True
        await service.update()
        self.assertEqual(start.call_args.args[0], LanAddress('wlan0', IPv4Interface('198.51.100.4/24')))
        self.assertEqual(record.call_args.args[2:5],
                         ('active', [{'interface': 'wlan0', 'address': '198.51.100.4'}], None))

    async def test_manual_interfaces_limit_listeners_without_automatic_fallback(self):
        wifi = LanAddress('wlan0', IPv4Interface('192.168.8.34/24'))
        wire = LanAddress('eth0', IPv4Interface('192.168.7.31/24'))
        settings = dict(enabled=True, udp_port=47808)
        discover = Mock(return_value=[wire, wifi])
        wifi_listener, wire_listener, automatic_listener = Mock(), Mock(), Mock()
        start = AsyncMock(side_effect=[wifi_listener, wire_listener, automatic_listener])
        store = Mock()
        service = BacnetService('fixture.sqlite', lambda *args: (1, settings, []), store, None,
                                discover=discover, start=start)

        settings['interfaces'] = ['wlan0']
        await service.update()
        self.assertEqual(list(service.endpoints), [(wifi, 47808)])

        settings['interfaces'] = ['eth0', 'wlan0']
        await service.update()
        self.assertEqual(set(service.endpoints), {(wifi, 47808), (wire, 47808)})

        settings['interfaces'] = ['eth0']
        await service.update()
        self.assertEqual(list(service.endpoints), [(wire, 47808)])
        wifi_listener.close.assert_called_once()

        settings['interfaces'] = ['wlan0']
        discover.return_value = [wire]
        await service.update()
        self.assertEqual(service.endpoints, {})
        wire_listener.close.assert_called_once()
        self.assertEqual(store.call_args.args[2:5], ('unavailable', [], 'bacnet_selected_interfaces_unavailable'))

        settings['interfaces'] = None
        await service.update()
        self.assertEqual(list(service.endpoints), [(wire, 47808)])
        self.assertEqual([call.args[0] for call in start.await_args_list], [wifi, wire, wire])

    async def test_failed_new_lan_keeps_working_one_and_retries_until_attached(self):
        wifi = LanAddress('wlan0', IPv4Interface('192.168.8.34/24'))
        wire = LanAddress('eth0', IPv4Interface('192.168.7.31/24'))
        settings = dict(enabled=True, name='Lab Gateway', instance=300, udp_port=47808, write_peers=[])
        existing, replacement = Mock(), Mock()
        start = AsyncMock(side_effect=[existing, OSError(), replacement])
        discover = Mock(side_effect=[[wifi], [wire, wifi], [wire, wifi], [wire], NetworkFailure('unavailable')])
        store = Mock()
        service = BacnetService('fixture.sqlite', lambda *args: (1, settings, []), store, None,
                                discover=discover, start=start)
        for _ in range(5):
            await service.update()
        states = [(args[2], args[3], args[4]) for args, _ in store.call_args_list]
        self.assertEqual(states, [
            ('active', [{'interface': 'wlan0', 'address': '192.168.8.34'}], None),
            ('active', [{'interface': 'wlan0', 'address': '192.168.8.34'}], 'bacnet_bind_failed'),
            ('active', [{'interface': 'eth0', 'address': '192.168.7.31'}, {'interface': 'wlan0', 'address': '192.168.8.34'}], None),
            ('active', [{'interface': 'eth0', 'address': '192.168.7.31'}], None),
            ('unavailable', [], 'bacnet_network_unavailable'),
        ])
        existing.close.assert_called_once()
        replacement.close.assert_called_once()
        self.assertEqual(start.await_count, 3)

    async def test_forwarded_broadcast_and_off_lan_datagrams_cannot_claim_direct_write_ingress(self):
        lan = LanAddress('wlan0', IPv4Interface('192.0.2.11/24'))
        incoming = object()
        direct = IPv4Address('192.0.2.11')
        local_peer = IPv4Address('192.0.2.12')
        with (patch('bacnet_service.LanDatagrams') as datagrams, patch('bacnet_service.bind'),
              patch.object(BIPNormal, 'confirmation', new_callable=AsyncMock) as base):
            datagrams.return_value.local_address = direct.addrTuple
            link = LanLink(direct, lan, None, incoming)
            broadcast = OriginalBroadcastNPDU(b'', source=local_peer, destination=LocalBroadcast())
            forwarded = ForwardedNPDU(local_peer, b'', source=local_peer, destination=direct)
            foreign = OriginalUnicastNPDU(b'', source=IPv4Address('198.51.100.2'), destination=direct)
            unicast = OriginalUnicastNPDU(b'', source=local_peer, destination=direct)
            for datagram in (broadcast, forwarded, foreign, unicast):
                await link.confirmation(datagram)
            self.assertEqual([call.args[0] for call in base.await_args_list], [broadcast, unicast])
            self.assertIsNone(broadcast.pduUserData)
            self.assertIs(unicast.pduUserData, incoming)


class SocketTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        server_port, client_port = local_port(), local_port()
        while client_port == server_port:
            client_port = local_port()
        local = IPv4Address(f'127.0.0.1/32:{client_port}')
        self.peer_port = client_port
        self.address = IPv4Address(f'127.0.0.1/32:{server_port}')
        self.settings = dict(name='ModuLinkr bench', instance=1000, udp_port=server_port, enabled=True, write_peers=['127.0.0.1'])
        self.points = [point('temperature', 2), point('meter', 4, kind='large-analog-value', value=4294967295, unit='pulsos'),
                       point('setpoint', 3, kind='analog-value', direction='write', value=None),
                       point('limit', 5, kind='binary-input', value=True),
                       point('bits', 6, kind='bitstring-value', value=[True, False, True]),
                       point('coils', 7, kind='bitstring-value', direction='write', value=None)]
        self.command = Mock(return_value={'id': 'fixture', 'state': 'queued'})
        self.server = await LanApplication.start(LanAddress('lo', IPv4Interface('127.0.0.1/32')), 1, self.settings,
                                                self.points, WriteQueue('fixture.sqlite', self.command, CommandError),
                                                socket_factory=lan_socket if sys.platform == 'linux' else bind_loopback)
        self.addCleanup(self.server.close)
        self.client = Application.from_object_list([
            DeviceObject(objectIdentifier=('device', 2000), objectName='Test BMS'),
            NetworkPortObject(local, objectIdentifier=('network-port', 1), objectName='BMS port'),
        ])
        self.addCleanup(self.client.close)

    async def read(self, kind_and_instance, property_name):
        return await asyncio.wait_for(self.client.read_property(self.address, kind_and_instance, property_name), timeout=3)

    async def write(self, kind_and_instance, property_name, value):
        return await asyncio.wait_for(self.client.write_property(self.address, kind_and_instance, property_name, value), timeout=3)

    async def test_discovery_precise_read_quality_and_reconfiguration(self):
        found = await self.client.who_is(address=self.address, timeout=0.5)
        self.assertEqual([str(item.iAmDeviceIdentifier) for item in found], ['device,1000'])
        self.assertEqual(float(await self.read('analog-input,2', 'present-value')), 35.5)
        self.assertEqual(str(await self.read('analog-input,2', 'units')), 'degrees-celsius')
        self.assertEqual(float(await self.read('large-analog-value,4', 'present-value')), 4294967295)
        self.assertEqual(str(await self.read('large-analog-value,4', 'description')), 'meter (pulsos)')
        self.assertEqual(str(await self.read('binary-input,5', 'present-value')), 'active')
        self.assertEqual(list(await self.read('bitstring-value,6', 'present-value')), [1, 0, 1])
        self.assertEqual(list(await self.read('analog-value,3', 'status-flags')), [0, 1, 0, 0])
        with self.assertRaises(Error) as missing:
            await self.read('analog-value,3', 'present-value')
        self.assertEqual(str(missing.exception.errorCode), 'value-not-initialized')
        updated = dict(self.points[0], value=19.0, state='unavailable', fault=True)
        self.server.configure(2, self.settings, [updated, *self.points[1:]])
        self.assertEqual(float(await self.read('analog-input,2', 'present-value')), 19.0)
        self.assertEqual(str(await self.read('analog-input,2', 'reliability')), 'communication-failure')
        self.assertEqual(int(await self.read('device,1000', 'database-revision')), 2)
        services = await self.read('device,1000', 'protocol-services-supported')
        self.assertTrue(services['write-property'])
        self.assertFalse(services['write-property-multiple'])

    async def test_live_device_rename_reindexes_objects_and_rejects_reserved_duplicates(self):
        new_name = self.settings['name'] + ' BACnet/IP'
        self.server.configure(2, dict(self.settings, name=new_name, instance=2001), self.points)
        self.assertEqual(str(await self.read('device,2001', 'object-name')), new_name)
        self.assertEqual(str(await self.read('network-port,1', 'object-name')), new_name + ' BACnet/IP')
        with self.assertRaises(Error) as old:
            await self.read('device,1000', 'object-name')
        self.assertEqual(str(old.exception.errorCode), 'unknown-object')
        self.assertEqual(str(self.server.get_object_name(new_name).objectIdentifier), 'device,2001')
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            self.server.configure(3, dict(self.settings, name='temperature', instance=3001), self.points)
        self.assertEqual(str(await self.read('device,2001', 'object-name')), new_name)
        self.server.configure(3, self.settings, self.points)
        self.assertEqual(str(await self.read('device,1000', 'object-name')), self.settings['name'])
        self.assertEqual(str(await self.read('network-port,1', 'object-name')), new_name)

    async def test_unapproved_peers_properties_and_batch_write_never_enqueue(self):
        for name, property_name in (('analog-input,2', 'present-value'), ('analog-value,3', 'description'),
                                    ('device,1000', 'object-name'), ('network-port,1', 'object-name')):
            with self.subTest(name=name), self.assertRaises(Error) as denied:
                await self.write(name, property_name, 'Bad name' if property_name != 'present-value' else 10)
            self.assertEqual(str(denied.exception.errorCode), 'write-access-denied')
        specification = WriteAccessSpecification(objectIdentifier=('analog-value', 3), listOfProperties=[
            PropertyValue(propertyIdentifier='present-value', propertyValue=Any(Real(10))),
        ])
        request = WritePropertyMultipleRequest(listOfWriteAccessSpecifications=[specification], destination=self.address)
        with self.assertRaises((RejectPDU, AbortPDU)) as batch:
            await asyncio.wait_for(self.client.request(request), timeout=3)
        self.assertEqual(str(batch.exception.apduAbortRejectReason), 'unrecognized-service')
        self.server.configure(2, dict(self.settings, write_peers=[]), self.points)
        with self.assertRaises(Error) as unapproved:
            await self.write('analog-value,3', 'present-value', 10)
        self.assertEqual(str(unapproved.exception.errorCode), 'write-access-denied')
        self.command.assert_not_called()

        self.server.configure(3, dict(self.settings, write_peers=[], restrict_write_peers=False), self.points)
        self.assertEqual(float(await self.read('analog-input,2', 'present-value')), 35.5)
        await self.write('analog-value,3', 'present-value', 10)
        self.command.assert_called_once()
        self.server.configure(4, dict(self.settings, write_peers=['192.0.2.20'], restrict_write_peers=True), self.points)
        with self.assertRaises(Error) as restricted_again:
            await self.write('analog-value,3', 'present-value', 10)
        self.assertEqual(str(restricted_again.exception.errorCode), 'write-access-denied')
        self.command.assert_called_once()

    async def test_ack_waits_for_commit_and_never_replaces_observed_measurement(self):
        started, unblock = Event(), Event()

        def command(*args, listener):
            self.assertEqual(listener, ('lo', self.settings['udp_port']))
            started.set()
            if not unblock.wait(2):
                raise RuntimeError('test_timeout')
            return {'id': 'fixture', 'state': 'queued'}

        self.command.side_effect = command
        pending = asyncio.create_task(self.write('analog-value,3', 'present-value', 22.25))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 1.5))
            self.assertFalse(pending.done())
            self.assertEqual(float(await self.read('analog-input,2', 'present-value')), 35.5)
        finally:
            unblock.set()
        await pending
        self.command.assert_called_once()
        args = self.command.call_args.args
        self.assertEqual(args[:4], ('fixture.sqlite', 'setpoint', 22.25, ('127.0.0.1', self.peer_port)))
        self.assertIsInstance(args[4], int)
        with self.assertRaises(Error) as missing:
            await self.read('analog-value,3', 'present-value')
        self.assertEqual(str(missing.exception.errorCode), 'value-not-initialized')
        self.command.side_effect = CommandError('bacnet_node_busy')
        with self.assertRaises(Error) as busy:
            await self.write('analog-value,3', 'present-value', 14)
        self.assertEqual(str(busy.exception.errorCode), 'device-busy')
        self.command.side_effect = None
        await self.write('bitstring-value,7', 'present-value', BitString([1, 0, 0, 1, 0]))
        vector = self.command.call_args.args[2]
        self.assertEqual(vector, [True, False, False, True, False])
        self.assertTrue(all(type(bit) is bool for bit in vector))
