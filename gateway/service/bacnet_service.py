#!/usr/bin/env python3
"""Publica los puntos ModuLinkr seleccionados en las interfaces BACnet/IP de la LAN."""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from ipaddress import IPv4Address as IPv4, IPv4Interface
import logging
import math
import os
from pathlib import Path
import re
import signal
import socket
import time

from bacnet_network import HostNetworkError, host_network, usable_ipv4
import operational_events
from bacnet_points import INTERFACE_NAME, host_runtime_ready, write_peer_allowed
from bacpypes3.apdu import ConfirmedRequestPDU, RejectPDU, SimpleAckPDU
from bacpypes3.app import Application
from bacpypes3.basetypes import EngineeringUnits, ServicesSupported
from bacpypes3.comm import bind
from bacpypes3.errors import ExecutionError
from bacpypes3.ipv4 import IPv4DatagramProtocol, IPv4DatagramServer
from bacpypes3.ipv4.bvll import BVLLCodec, OriginalBroadcastNPDU, OriginalUnicastNPDU
from bacpypes3.ipv4.service import BIPNormal, UDPMultiplexer
from bacpypes3.local.analog import AnalogInputObject, AnalogValueObject
from bacpypes3.local.binary import BinaryInputObject
from bacpypes3.local.device import DeviceObject
from bacpypes3.local.networkport import NetworkPortObject
from bacpypes3.local.object import Object as LocalObject
from bacpypes3.object import BinaryValueObject, BitStringValueObject, LargeAnalogValueObject
from bacpypes3.pdu import IPv4Address
from bacpypes3.primitivedata import Null, ObjectIdentifier, PropertyIdentifier

from wifi_recovery import NetworkFailure, NetworkManager, fields


LOG = logging.getLogger('modulinkr.bacnet')
POLL_SECONDS = 3
STATUS_SECONDS = 10
MAX_REAL = 3.4028234663852886e38
ACTIVE_UUID = re.compile(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')
READ_ERRORS = {'changed': 'configuration-error', 'unavailable': 'communication-failure'}
WRITE_ERRORS = {
    'bacnet_write_denied': ('property', 'writeAccessDenied'),
    'bacnet_value_invalid': ('property', 'valueOutOfRange'),
    'bacnet_point_unavailable': ('device', 'operationalProblem'),
    'bacnet_node_busy': ('device', 'deviceBusy'),
    'bacnet_gateway_unavailable': ('device', 'operationalProblem'),
}
RECEIVED_SERVICES = frozenset(('WhoIsRequest', 'WhoHasRequest', 'ReadPropertyRequest',
                              'ReadPropertyMultipleRequest', 'WritePropertyRequest'))
SERVICES = ('whoIs', 'whoHas', 'readProperty', 'readPropertyMultiple', 'writeProperty')
UNITS = {'°c': 'degrees-celsius', '°f': 'degrees-fahrenheit', '%': 'percent', 'pa': 'pascals',
         'kpa': 'kilopascals', 'bar': 'bars', 'v': 'volts', 'a': 'amperes', 'ma': 'milliamperes',
         'w': 'watts', 'kw': 'kilowatts', 'wh': 'watt-hours', 'kwh': 'kilowatt-hours', 'hz': 'hertz',
         's': 'seconds', 'ms': 'milliseconds', 'min': 'minutes', 'h': 'hours', 'm': 'meters',
         'mm': 'millimeters', 'cm': 'centimeters', 'm/s': 'meters-per-second', 'l': 'liters',
         'l/min': 'liters-per-minute', 'm³/h': 'cubic-meters-per-hour', 'ppm': 'parts-per-million',
         'lux': 'luxes', '°': 'degrees-angular', 'kg': 'kilograms'}


@dataclass(frozen=True)
class LanAddress:
    interface: str
    ipv4: IPv4Interface


def active_lans(manager=None, *, sys_net=Path('/sys/class/net')):
    """Selecciona la primera IPv4 utilizable de cada interfaz física activa."""
    manager = manager or NetworkManager('')
    rows = manager.command(['-t', '-f', 'DEVICE,TYPE,STATE', 'device', 'status'], wait=2)
    result = []
    for row in map(fields, rows.splitlines()):
        if len(row) != 3:
            continue
        interface, kind, state = row
        if (not INTERFACE_NAME.fullmatch(interface) or interface == 'lo'
                or kind not in ('ethernet', 'wifi') or not (sys_net / interface / 'device').exists()):
            continue
        if state != 'connected':
            if kind != 'ethernet' or state != 'connected (externally)':
                continue
            try:
                if (sys_net / interface / 'operstate').read_text().strip() != 'up':
                    continue
            except OSError:
                continue
        try:
            info = manager.command(['-t', '-f', 'GENERAL,IP4.ADDRESS', 'device', 'show', interface], wait=2)
            data = dict(item for item in map(fields, info.splitlines()) if len(item) == 2)
            if not data.get('GENERAL.STATE', '').startswith('100 '):
                continue
            if kind == 'wifi':
                uuid = data.get('GENERAL.CON-UUID', '')
                if not ACTIVE_UUID.fullmatch(uuid):
                    continue
                mode = manager.command(['-g', '802-11-wireless.mode', 'connection', 'show', 'uuid', uuid], wait=2)
                if mode not in ('', '--', 'infrastructure'):
                    continue
        except NetworkFailure:
            continue
        for key, value in data.items():
            if not key.startswith('IP4.ADDRESS['):
                continue
            address = usable_ipv4(value)
            if address is not None:
                result.append(LanAddress(interface, address))
                break
    return result


def lan_socket(interface, address):
    # El enlace por dispositivo evita que Linux acepte el mismo destino por otra red.
    if not hasattr(socket, 'SO_BINDTODEVICE'):
        raise OSError('interface_bound_udp_unavailable')
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.encode('ascii') + b'\0')
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(address)
        return sock
    except BaseException:
        sock.close()
        raise


class LanDatagrams(IPv4DatagramServer):
    def __init__(self, address, lan, socket_factory):
        self.lan = lan
        self.socket_factory = socket_factory
        super().__init__(address, no_broadcast=lan.ipv4.network.prefixlen >= 31)

    async def retrying_create_datagram_endpoint(self, loop, address, bind_socket=None):
        # Cada socket se abre una vez. El servicio reintenta con el estado actual de la interfaz.
        sock = self.socket_factory(self.lan.interface, address)

        def protocol_factory():
            protocol = IPv4DatagramProtocol()
            protocol.server = self
            return protocol

        try:
            return await loop.create_datagram_endpoint(protocol_factory, sock=sock)
        except BaseException:
            sock.close()
            raise

    def set_local_transport_protocol(self, address, task):
        if not task.cancelled() and task.exception() is None:
            super().set_local_transport_protocol(address, task)

    def set_broadcast_transport_protocol(self, address, task):
        if not task.cancelled() and task.exception() is None:
            super().set_broadcast_transport_protocol(address, task)

    async def ready(self):
        results = await asyncio.gather(*self._transport_tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result

    def close(self):
        for task in self._transport_tasks:
            if not task.done():
                task.cancel()
        super().close()


class LanLink(BIPNormal):
    def __init__(self, address, lan, socket_factory, direct_ingress):
        super().__init__()
        self.lan = lan
        self.direct_ingress = direct_ingress
        self.server = LanDatagrams(address, lan, socket_factory)
        codec, multiplexer = BVLLCodec(), UDPMultiplexer()
        bind(self, codec, multiplexer.annexJ)
        bind(multiplexer, self.server)

    async def confirmation(self, lpdu):
        peer = lpdu.pduSource
        if (isinstance(lpdu, (OriginalUnicastNPDU, OriginalBroadcastNPDU)) and isinstance(peer, IPv4Address)
                and IPv4(peer.addrTuple[0]) in self.lan.ipv4.network):
            destination = lpdu.pduDestination
            if (isinstance(lpdu, OriginalUnicastNPDU) and isinstance(destination, IPv4Address)
                    and destination.addrTuple == self.server.local_address):
                lpdu.pduUserData = self.direct_ingress
            await super().confirmation(lpdu)

    def close(self):
        self.server.close()


class MeasuredPoint:
    async def read_property(self, attribute, index=None):
        if attribute in (PropertyIdentifier.presentValue, 'presentValue', 'present-value') and self._value_missing:
            raise ExecutionError(errorClass='property', errorCode='valueNotInitialized')
        return await super().read_property(attribute, index)

    def refresh(self, point):
        value = point['value']
        out_of_range = (type(value) in (float, int) and
                        (not math.isfinite(value) or (point['object_type'] in ('analog-input', 'analog-value')
                                                     and abs(value) > MAX_REAL)))
        self._value_missing = value is None or out_of_range
        if out_of_range:
            reliability = 'unreliable-other'
        elif point['fault'] or self._value_missing:
            reliability = READ_ERRORS.get(point['state'], 'unreliable-other')
        else:
            reliability = 'no-fault-detected'
        self.reliability = reliability
        if not self._value_missing:
            self.presentValue = int(value) if type(value) is bool else value


class AnalogInput(MeasuredPoint, AnalogInputObject):
    pass


class BinaryInput(MeasuredPoint, BinaryInputObject):
    pass


class AnalogValue(MeasuredPoint, AnalogValueObject):
    pass


class BinaryValue(MeasuredPoint, LocalObject, BinaryValueObject):
    pass


class LargeAnalogValue(MeasuredPoint, LocalObject, LargeAnalogValueObject):
    pass


class BitStringValue(MeasuredPoint, LocalObject, BitStringValueObject):
    pass


POINT_TYPES = {'analog-input': AnalogInput, 'binary-input': BinaryInput, 'analog-value': AnalogValue,
               'binary-value': BinaryValue, 'large-analog-value': LargeAnalogValue, 'bitstring-value': BitStringValue}


def point_object(point):
    point_type = point['object_type']
    values = dict(objectIdentifier=(point_type, point['object_instance']), objectName=point['object_name'],
                  description=point['name'], eventState='normal', outOfService=False)
    # El valor inicial tipado permite anunciar Present_Value. La lectura se bloquea hasta observar un valor.
    values['presentValue'] = {'binary-input': 'inactive', 'binary-value': 'inactive', 'bitstring-value': []}.get(point_type, 0.0)
    if point_type == 'binary-input':
        values['polarity'] = 'normal'
    if point_type in ('analog-input', 'analog-value', 'large-analog-value'):
        original_unit = (point['unit'] or '').strip()
        unit = original_unit.lower()
        try:
            values['units'] = EngineeringUnits(UNITS.get(unit, unit))
        except (ValueError, TypeError):
            values['units'] = 'no-units'
            if original_unit:
                values['description'] = f'{point["name"]} ({original_unit})'
    factory = POINT_TYPES[point_type]
    obj = factory(**values)
    obj.refresh(point)
    return obj


class WriteQueue:
    def __init__(self, path, command, command_error):
        self.path = path
        self.command = command
        self.command_error = command_error
        self.slots = asyncio.Semaphore(2)

    async def enqueue(self, key, value, peer, invoke_id, listener):
        if self.slots.locked():
            raise ExecutionError(errorClass='device', errorCode='deviceBusy')
        async with self.slots:
            try:
                await asyncio.to_thread(self.command, self.path, key, value, peer, invoke_id, int(time.time()),
                                        listener=listener)
            except self.command_error as error:
                error_class, code = WRITE_ERRORS.get(error.code, ('device', 'operationalProblem'))
                raise ExecutionError(errorClass=error_class, errorCode=code) from None


class LanApplication(Application):
    @classmethod
    async def start(cls, lan, revision, settings, points, writes, socket_factory=lan_socket):
        address = IPv4Address(f'{lan.ipv4.with_prefixlen}:{settings["udp_port"]}')
        device = DeviceObject(objectIdentifier=('device', settings['instance']), objectName=settings['name'],
                              vendorName='ModuLinkr', modelName='ModuLinkr Gateway', databaseRevision=revision,
                              segmentationSupported='segmented-transmit')
        app = cls.from_object_list([device])
        app.direct_ingress = object()
        app.writes = writes
        app.listener = (lan.interface, settings['udp_port'])
        app.points = {}
        app.point_signature = None
        app.network_port = NetworkPortObject(address, objectIdentifier=('network-port', 1),
                                             objectName=settings['name'] + ' BACnet/IP')
        app.configure(revision, settings, points)
        link = LanLink(address, lan, socket_factory, app.direct_ingress)
        # El puerto se registra con su propio enlace para fijar ambos sockets al dispositivo.
        port = app.network_port
        app.objectName[port.objectName] = port
        app.objectIdentifier[port.objectIdentifier] = port
        port._app = app
        app.link_layers[port.objectIdentifier] = link
        try:
            app.nsap.bind(link, address=address)
            await link.server.ready()
        except BaseException:
            app.close()
            raise
        return app

    def configure(self, revision, settings, points):
        device = self.device_object
        name = settings['name']
        port_name = name + ' BACnet/IP'
        signature = [(point['key'], point['object_type'], point['object_instance'], point['object_name'],
                      point['name'], point['unit']) for point in points]
        published = {ObjectIdentifier((point['object_type'], point['object_instance'])): point for point in points}
        names = {point['object_name'] for point in points}
        if len(names) != len(points) or len(published) != len(points) or names & {name, port_name}:
            raise ValueError('bacnet_object_name_or_instance_duplicate')
        if signature != self.point_signature:
            objects = [point_object(point) for point in points]
            for obj in self.points:
                self.delete_object(self.get_object_id(obj))
        device.objectIdentifier = ('device', settings['instance'])
        if self.network_port.objectName == name:
            self.network_port.objectName = port_name
        device.objectName = name
        self.network_port.objectName = port_name
        device.databaseRevision = revision
        self.write_access = dict(restrict_write_peers=settings.get('restrict_write_peers', True),
                                 write_peers=frozenset(settings['write_peers']))
        if signature != self.point_signature:
            for obj in objects:
                self.add_object(obj)
            self.point_signature = signature
        self.points = published
        for object_id, point in self.points.items():
            self.get_object_id(object_id).refresh(point)

    def get_services_supported(self):
        flags = ServicesSupported([])
        for service in SERVICES:
            flags[getattr(ServicesSupported, service)] = 1
        return flags

    async def indication(self, apdu):
        if type(apdu).__name__ in RECEIVED_SERVICES:
            await super().indication(apdu)
        elif isinstance(apdu, ConfirmedRequestPDU):
            await self.response(RejectPDU(reason='unrecognizedService', context=apdu))

    async def do_WritePropertyRequest(self, apdu):
        point = self.points.get(apdu.objectIdentifier)
        peer = apdu.pduSource
        if (not isinstance(peer, IPv4Address) or not write_peer_allowed(self.write_access, peer.addrTuple[0])
                or apdu.pduUserData is not self.direct_ingress
                or not point or point['direction'] != 'write' or point['state'] != 'available'
                or apdu.propertyIdentifier != PropertyIdentifier.presentValue or apdu.propertyArrayIndex is not None):
            raise ExecutionError(errorClass='property', errorCode='writeAccessDenied')

        obj = self.get_object_id(apdu.objectIdentifier)
        datatype = obj.get_property_type(apdu.propertyIdentifier)
        try:
            value = apdu.propertyValue.cast_out(datatype, null=True)
            if isinstance(value, Null):
                raise ValueError()
            if point['object_type'] == 'binary-value':
                numeric = int(value)
                if numeric not in (0, 1):
                    raise ValueError()
                value = bool(numeric)
            elif point['object_type'] == 'bitstring-value':
                if not 1 <= len(value) <= 125:
                    raise ValueError()
                value = [bool(bit) for bit in value]
            else:
                value = float(value)
                if not math.isfinite(value):
                    raise ValueError()
        except (TypeError, ValueError, RuntimeError):
            raise ExecutionError(errorClass='property', errorCode='invalidDataType') from None
        await self.writes.enqueue(point['key'], value, peer.addrTuple, int(apdu.apduInvokeID), self.listener)
        await self.response(SimpleAckPDU(context=apdu))


class BacnetService:
    def __init__(self, path, published, record_runtime, writes, discover=active_lans, start=LanApplication.start,
                 discover_host=None, record_host=None):
        self.path = path
        self.published = published
        self.record_runtime = record_runtime
        self.writes = writes
        self.discover = discover
        self.discover_host = discover_host
        self.record_host = record_host
        self.start = start
        self.endpoints = {}
        self.status = None
        self.last_status_at = -math.inf
        self.endpoint_errors = {}

    def close(self):
        for app in self.endpoints.values():
            app.close()
        self.endpoints.clear()
        self.endpoint_errors.clear()

    async def update(self):
        now = int(time.time())
        try:
            revision, settings, points = await asyncio.to_thread(self.published, self.path, now)
        except Exception as error:
            self.close()
            self.status = None
            LOG.warning('event=bacnet.configuration_unavailable type=%s', type(error).__name__)
            return
        status, reason = 'disabled', None
        lans = []
        if self.discover_host is not None:
            try:
                inventory = await asyncio.to_thread(self.discover_host)
            except HostNetworkError:
                inventory = None
                reason = 'bacnet_network_unavailable'
            try:
                await asyncio.to_thread(self.record_host, self.path, inventory, now)
            except Exception as error:
                LOG.warning('event=bacnet.host_network_not_recorded type=%s', type(error).__name__)
            for row in inventory or ():
                if row['addresses']:
                    address = row['addresses'][0]
                    lans.append(LanAddress(row['name'], IPv4Interface(f"{address['address']}/{address['prefix']}")))
        if settings['enabled']:
            if self.discover_host is None:
                try:
                    lans = await asyncio.to_thread(self.discover)
                except NetworkFailure:
                    reason = 'bacnet_network_unavailable'
            interfaces = settings.get('interfaces')
            if interfaces is not None:
                lans = [lan for lan in lans if lan.interface in interfaces]
            status = 'unavailable'
            desired = {(lan, settings['udp_port']) for lan in lans}
            for key in self.endpoints.keys() - desired:
                self.endpoints.pop(key).close()
            self.endpoint_errors = {key: code for key, code in self.endpoint_errors.items() if key in desired}
            for key in sorted(desired, key=lambda item: (item[0].interface, item[0].ipv4)):
                try:
                    if key in self.endpoints:
                        self.endpoints[key].configure(revision, settings, points)
                    else:
                        self.endpoints[key] = await self.start(key[0], revision, settings, points, self.writes)
                    self.endpoint_errors.pop(key, None)
                except (OSError, TypeError, ValueError, RuntimeError) as error:
                    stale = self.endpoints.pop(key, None)
                    if stale:
                        stale.close()
                    reason = 'bacnet_bind_failed'
                    error_type = type(error).__name__
                    if self.endpoint_errors.get(key) != error_type:
                        LOG.warning('event=bacnet.endpoint_unavailable interface=%s type=%s', key[0].interface, error_type)
                    self.endpoint_errors[key] = error_type
            if self.endpoints:
                status = 'active'
            elif reason is None:
                reason = 'bacnet_no_lan' if interfaces is None else 'bacnet_selected_interfaces_unavailable'
        else:
            self.close()
            reason = None
        addresses = sorted((dict(interface=lan.interface, address=str(lan.ipv4.ip)) for lan, _ in self.endpoints),
                           key=lambda item: (item['interface'], item['address']))
        current = (revision, status, addresses, reason)
        await asyncio.to_thread(operational_events.diagnostic_trace, self.path, 'bacnet', enabled=settings['enabled'],
                                interfaces=len(addresses), points=len(points), errors=len(self.endpoint_errors))
        status_clock = time.monotonic()
        if current != self.status or status_clock - self.last_status_at >= STATUS_SECONDS:
            try:
                await asyncio.to_thread(self.record_runtime, self.path, *current, now)
            except Exception as error:
                LOG.warning('event=bacnet.runtime_unavailable type=%s', type(error).__name__)
            else:
                self.last_status_at = status_clock
        if current != self.status:
            LOG.info('event=bacnet.runtime state=%s reason=%s interfaces=%d', status, reason or 'none', len(addresses))
            self.status = current


async def run(path):
    from bacnet_points import BacnetError, published, record_host_network, record_runtime
    from commandapi import bacnet_write

    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    container = os.environ.get('MODULINKR_INSTALLATION_PLATFORM') == 'container'
    service = BacnetService(path, published, record_runtime, WriteQueue(path, bacnet_write, BacnetError),
                            discover_host=host_network if container else None, record_host=record_host_network)
    try:
        while not stop.is_set():
            await service.update()
            try:
                await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
            except TimeoutError:
                pass
    finally:
        service.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=os.environ.get('MODULINKR_DB'), required='MODULINKR_DB' not in os.environ)
    parser.add_argument('--health', action='store_true')
    args = parser.parse_args()
    if args.health:
        raise SystemExit(0 if host_runtime_ready(args.database, time.time()) else 1)
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(name)s %(message)s')
    asyncio.run(run(args.database))


if __name__ == '__main__':
    main()
