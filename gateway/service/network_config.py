#!/usr/bin/python3
"""Cambios de red temporales con confirmación y reversión de NetworkManager."""
from contextlib import contextmanager
import fcntl
import json
import logging
import os
from pathlib import Path
import socket
import struct
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from network_profile import NetworkInputError, validate_profile

STATE = Path('/run/modulinkr-network-change/state.json')
TIMEOUT = 120
NM = 'org.freedesktop.NetworkManager'
ROOT = '/org/freedesktop/NetworkManager'


class NetworkFailure(RuntimeError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def clock():
    return time.clock_gettime(getattr(time, 'CLOCK_BOOTTIME', time.CLOCK_MONOTONIC))


@contextmanager
def network_operation_lock(path=STATE, *, blocking=True):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(path.parent/'operation.lock', 'a') as lock:
        os.chmod(lock.name, 0o600)
        flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
        fcntl.flock(lock, flags)
        yield


class NetworkManager:
    def __init__(self):
        import dbus
        self.dbus = dbus
        self.bus = dbus.SystemBus()
        self.manager = self.interface(ROOT, NM)
        self.settings = self.interface(ROOT + '/Settings', NM + '.Settings')

    def interface(self, path, name):
        return self.dbus.Interface(self.bus.get_object(NM, path), name)

    def properties(self, path, name):
        return self.interface(path, 'org.freedesktop.DBus.Properties').GetAll(name)

    def devices(self, include_vlan=False):
        devices = []
        for path in self.manager.GetDevices():
            values = self.properties(path, NM + '.Device')
            kind = {1: 'ethernet', 2: 'wifi'}.get(int(values['DeviceType']))
            if include_vlan and int(values['DeviceType']) == 11:
                kind = 'vlan'
            name = str(values['Interface'])
            if kind and (kind != 'ethernet' or Path('/sys/class/net', name, 'device').exists()):
                devices.append(dict(path=str(path), name=name, kind=kind, values=values))
        return devices

    def device(self, name):
        device = next((item for item in self.devices() if item['name'] == name), None)
        if device is None:
            raise NetworkInputError('interface', 'network_interface_missing')
        if not device['values'].get('Managed'):
            raise NetworkInputError('interface', 'network_interface_unmanaged')
        return device

    def active_uuid(self, name):
        return self.connection_uuid(self.device(name))

    def connected(self, name, expected_uuid):
        device = self.device(name)
        if self.connection_uuid(device) != expected_uuid:
            device = next((item for item in self.vlans(device) if self.connection_uuid(item) == expected_uuid), None)
        if not device or int(device['values']['State']) != 100:
            return False
        path = str(device['values'].get('Ip4Config', '/'))
        return path != '/' and bool(self.properties(path, NM + '.IP4Config').get('AddressData'))

    def connection_uuid(self, device):
        path = device['values'].get('ActiveConnection', '/')
        return '' if str(path) == '/' else str(self.properties(path, NM + '.Connection.Active')['Uuid'])

    def vlans(self, device):
        if device['kind'] == 'ethernet':
            for item in self.devices(include_vlan=True):
                if item['kind'] == 'vlan' and self.properties(item['path'], NM + '.Device.Vlan').get('Parent') == device['path']:
                    yield item

    def offline(self, name):
        device = self.device(name)
        return (device['kind'] == 'ethernet' and not self.active_uuid(name)
                and not bool(self.properties(device['path'], NM + '.Device.Wired').get('Carrier')))

    def profile(self, device, ssid=None, secrets=False, vlan=None):
        candidates = []
        active = str(device['values'].get('ActiveConnection', '/'))
        active_profile = str(self.properties(active, NM + '.Connection.Active')['Connection']) if active != '/' else ''
        for path in self.settings.ListConnections():
            connection = self.interface(path, NM + '.Settings.Connection')
            settings = connection.GetSettings()
            general = settings.get('connection', {})
            expected = '802-11-wireless' if device['kind'] == 'wifi' else '802-3-ethernet'
            if vlan:
                tag = settings.get('vlan', {})
                if general.get('type') != 'vlan' or tag.get('parent') != device['name'] or tag.get('id') != vlan:
                    continue
            elif general.get('type') != expected or general.get('interface-name', device['name']) != device['name']:
                continue
            wireless = settings.get('802-11-wireless', {})
            if device['kind'] == 'wifi':
                name = bytes(wireless.get('ssid', [])).decode('utf-8', errors='replace')
                if wireless.get('mode', 'infrastructure') != 'infrastructure' or ssid is not None and name != ssid:
                    continue
            candidates.append((str(path) == active_profile, int(general.get('autoconnect-priority', 0)),
                               int(general.get('timestamp', 0)), str(path), settings))
        if not candidates:
            return None, {}
        _, _, _, path, settings = max(candidates, key=lambda item: item[:4])
        if secrets:
            for section in ('802-11-wireless-security', '802-1x'):
                if section in settings:
                    values = self.interface(path, NM + '.Settings.Connection').GetSecrets(section)
                    for name, fields in values.items():
                        settings.setdefault(name, {}).update(fields)
        return path, settings

    def profile_data(self, name, ssid=None, vlan=None):
        device = self.device(name)
        if vlan is not None and (device['kind'] != 'ethernet' or type(vlan) is not int or not 1 <= vlan <= 4094):
            raise NetworkInputError('vlan', 'network_vlan_invalid')
        _, settings = self.profile(device, ssid, vlan=vlan)
        ip = settings.get('ipv4', {})
        addresses = ip.get('address-data', [])
        address = str(addresses[0]['address']) if addresses else ''
        prefix = int(addresses[0]['prefix']) if addresses else 24
        dns = [socket.inet_ntoa(struct.pack('=I', int(value))) for value in ip.get('dns', [])]
        ip6 = settings.get('ipv6', {})
        addr6 = next(iter(ip6.get('address-data', [])), {})
        extra = {}
        eap = settings.get('802-1x', {})
        if device['kind'] == 'wifi' and 'peap' in eap.get('eap', []):
            extra.update(auth='peap', identity=str(eap.get('identity', '')), domain=str(eap.get('domain-match', '')))
        return dict(interface=name, kind=device['kind'], method=str(ip.get('method', 'auto')),
                    ipv6_method=str(ip6.get('method', 'auto')), address6=str(addr6.get('address', '')),
                    prefix6=int(addr6.get('prefix', 64)), gateway6=str(ip6.get('gateway', '')),
                    dns6_auto=not bool(ip6.get('ignore-auto-dns', False)),
                    dns6=[socket.inet_ntop(socket.AF_INET6, bytes(value)) for value in ip6.get('dns', [])],
                    vlan=vlan, **extra,
                    address=address, prefix=prefix, gateway=str(ip.get('gateway', '')),
                    dns_auto=not bool(ip.get('ignore-auto-dns', False)), dns=dns,
                    ssid=ssid or bytes(settings.get('802-11-wireless', {}).get('ssid', [])).decode('utf-8', errors='replace'))

    def inspect(self):
        result = []
        for device in self.devices():
            values = device['values']
            addresses, gateway, dns = [], '', []
            path = str(values.get('Ip4Config', '/'))
            if path != '/':
                ip = self.properties(path, NM + '.IP4Config')
                addresses = [dict(address=str(item['address']), prefix=int(item['prefix'])) for item in ip.get('AddressData', [])]
                gateway = str(ip.get('Gateway', ''))
                dns = [str(item['address']) for item in ip.get('NameserverData', []) if 'address' in item]
            profile = self.profile_data(device['name']) if values.get('Managed') else None
            if profile:
                profile.pop('identity', None)
                profile.pop('domain', None)
            active_ssid = ''
            active = str(values.get('ActiveConnection', '/'))
            if device['kind'] == 'wifi' and active != '/':
                connection_path = self.properties(active, NM + '.Connection.Active')['Connection']
                settings = self.interface(connection_path, NM + '.Settings.Connection').GetSettings()
                active_ssid = bytes(settings.get('802-11-wireless', {}).get('ssid', [])).decode('utf-8', errors='replace')
            result.append(dict(name=device['name'], kind=device['kind'], managed=bool(values.get('Managed')),
                               connected=int(values['State']) == 100, addresses=addresses,
                               gateway=gateway, dns=dns, profile=profile, ssid=active_ssid))
        return result

    def checkpoint(self, name, timeout=TIMEOUT):
        device = self.device(name)
        paths = [self.dbus.ObjectPath(item['path']) for item in (device, *self.vlans(device))]
        # Se eliminan los perfiles de prueba y se desconectan las interfaces virtuales creadas durante el cambio.
        flags = 6 if device['kind'] == 'ethernet' else 2
        return str(self.manager.CheckpointCreate(paths, self.dbus.UInt32(timeout), self.dbus.UInt32(flags)))

    def checkpoint_deadline(self, path):
        values = self.properties(path, NM + '.Checkpoint')
        return int(values['Created']) / 1000 + int(values['RollbackTimeout'])

    def checkpoint_exists(self, path):
        return path in [str(item) for item in self.properties(ROOT, NM).get('Checkpoints', [])]

    def rollback(self, path):
        results = self.manager.CheckpointRollback(self.dbus.ObjectPath(path))
        if any(int(result) != 0 for result in results.values()):
            raise NetworkFailure('network_rollback_failed')
        if self.checkpoint_exists(path):
            self.manager.CheckpointDestroy(self.dbus.ObjectPath(path))

    def wireless_security(self, device, ssid):
        for path in self.interface(device['path'], NM + '.Device.Wireless').GetAllAccessPoints():
            values = self.properties(path, NM + '.AccessPoint')
            if bytes(values['Ssid']).decode('utf-8', errors='replace') != ssid:
                continue
            flags = int(values.get('RsnFlags', 0)) | int(values.get('WpaFlags', 0))
            if flags & 0x400 and not flags & 0x100:
                return 'sae'
            if flags & 0x100:
                return 'wpa-psk'
            if flags & 0x800:
                return 'owe'
            if flags & 0x200:
                return 'wpa-eap'
            return 'wpa-psk' if int(values.get('Flags', 0)) & 1 else ''
        return None

    def temporary(self, payload):
        dbus = self.dbus
        device = self.device(payload['interface'])
        if device['kind'] != payload['kind']:
            raise NetworkInputError('interface', 'network_interface_mismatch')
        vlan = payload.get('vlan')
        _, original = self.profile(device, payload.get('ssid'), secrets=True, vlan=vlan)
        # Los valores D-Bus conservan su firma al copiar solo las secciones.
        settings = {name: dict(fields) for name, fields in original.items()}
        general = settings.setdefault('connection', {})
        old_priority = int(general.get('autoconnect-priority', 0))
        profile_uuid = str(uuid.uuid4())
        # El perfil guardado debe tener un nombre propio para que Netplan no lo sustituya por el original.
        general.update(id=dbus.String(f"ModuLinkr {device['name']} {profile_uuid[:8]}"),
                       uuid=dbus.String(profile_uuid), type=dbus.String('802-11-wireless' if payload['kind']=='wifi' else '802-3-ethernet'),
                       **{'interface-name': dbus.String(device['name']), 'autoconnect': dbus.Boolean(False)})
        offline = False
        if payload['kind'] == 'wifi':
            wireless = settings.setdefault('802-11-wireless', {})
            wireless.update(ssid=dbus.ByteArray(payload['ssid'].encode('utf-8')), mode=dbus.String('infrastructure'))
            security = settings.get('802-11-wireless-security', {})
            visible = self.wireless_security(device, payload['ssid']) if 'auth' in payload or not security else None
            offline = 'auth' in payload and visible is None
            mode = str(security.get('key-mgmt', '')) or visible
            if mode is None:
                mode = 'wpa-psk' if payload['password'] else ''
            if payload.get('auth') == 'peap':
                previous = settings.get('802-1x', {})
                password = payload['password']
                if (not password and previous.get('identity') == payload['identity']
                        and previous.get('domain-match') == payload['domain']):
                    password = previous.get('password')
                if not password:
                    raise NetworkInputError('password', 'network_password_required')
                mode = 'wpa-eap'
                security = {}
                settings['802-1x'] = {
                    'eap': dbus.Array([dbus.String('peap')], signature='s'),
                    'identity': dbus.String(payload['identity']), 'password': dbus.String(password),
                    'password-flags': dbus.UInt32(0), 'phase2-auth': dbus.String('mschapv2'),
                    'system-ca-certs': dbus.Boolean(True), 'domain-match': dbus.String(payload['domain']),
                }
            elif mode == 'wpa-eap' and (not settings.get('802-1x') or payload.get('auth') == 'personal'):
                raise NetworkInputError('ssid', 'network_enterprise_profile_required')
            elif payload['password']:
                if mode not in ('wpa-psk', 'sae'):
                    raise NetworkInputError('password', 'network_personal_key_unsupported')
                if mode == 'wpa-psk' and not (8 <= len(payload['password'].encode('utf-8')) <= 63 or len(payload['password']) == 64 and all(c in '0123456789abcdefABCDEF' for c in payload['password'])):
                    raise NetworkInputError('password', 'network_wpa_key_invalid')
                security['psk'] = dbus.String(payload['password'])
                security['psk-flags'] = dbus.UInt32(0)
            if mode:
                if mode in ('wpa-psk', 'sae') and not security.get('psk'):
                    raise NetworkInputError('password', 'network_password_required')
                security['key-mgmt'] = dbus.String(mode)
                settings['802-11-wireless-security'] = dbus.Dictionary(security, signature='sv')
                wireless['security'] = dbus.String('802-11-wireless-security')
        elif vlan:
            general['type'] = dbus.String('vlan')
            general.pop('interface-name', None)
            settings['vlan'] = {'id':dbus.UInt32(vlan), 'parent':dbus.String(device['name'])}
        else:
            settings.setdefault('802-3-ethernet', dbus.Dictionary({}, signature='sv'))
        ip = settings.setdefault('ipv4', {})
        ip['method'] = dbus.String(payload['method'])
        for field in ('addresses', 'address-data', 'gateway'):
            ip.pop(field, None)
        if payload['method'] == 'manual':
            address = dbus.Dictionary({
                'address': dbus.String(payload['address']),
                'prefix': dbus.UInt32(payload['prefix']),
            }, signature='sv')
            ip['address-data'] = dbus.Array([address], signature='a{sv}')
            if payload['gateway']:
                ip['gateway'] = dbus.String(payload['gateway'])
        ip['ignore-auto-dns'] = dbus.Boolean(not payload['dns_auto'])
        ip['dns'] = dbus.Array([dbus.UInt32(struct.unpack('=I', socket.inet_aton(value))[0]) for value in payload['dns']], signature='u')
        settings.setdefault('ipv6', dbus.Dictionary({'method':dbus.String('auto')}, signature='sv'))
        if 'ipv6_method' in payload:
            ip6 = settings['ipv6']
            for field in ('addresses', 'address-data', 'gateway', 'dns', 'dns-data', 'ignore-auto-dns'):
                ip6.pop(field, None)
            ip6['method'] = dbus.String(payload['ipv6_method'])
            if payload['ipv6_method'] == 'manual':
                ip6['address-data'] = dbus.Array([dbus.Dictionary({
                    'address':dbus.String(payload['address6']), 'prefix':dbus.UInt32(payload['prefix6'])
                }, signature='sv')], signature='a{sv}')
                if payload['gateway6']:
                    ip6['gateway'] = dbus.String(payload['gateway6'])
            if payload['ipv6_method'] != 'disabled':
                ip6['ignore-auto-dns'] = dbus.Boolean(not payload['dns6_auto'])
                ip6['dns'] = dbus.Array([dbus.ByteArray(socket.inet_pton(socket.AF_INET6, value))
                                         for value in payload['dns6']], signature='ay')
        typed = dbus.Dictionary({name:dbus.Dictionary(fields, signature='sv') for name, fields in settings.items()}, signature='sa{sv}')
        path, _ = self.settings.AddConnection2(typed, dbus.UInt32(2), dbus.Dictionary({}, signature='sv'))
        return dict(profile_path=str(path), uuid=str(general['uuid']), priority=min(999, old_priority + 1),
                    vlan=vlan, offline=offline)

    def activate(self, operation):
        device = self.device(operation['interface'])
        target = '/' if operation.get('vlan') else device['path']
        self.manager.ActivateConnection(self.dbus.ObjectPath(operation['profile_path']), self.dbus.ObjectPath(target), self.dbus.ObjectPath('/'))

    def path_for_uuid(self, uuid):
        try:
            return str(self.settings.GetConnectionByUuid(self.dbus.String(uuid)))
        except Exception as error:
            if getattr(error, 'get_dbus_name', lambda: '')() in (
                    NM + '.Settings.InvalidConnection', NM + '.Settings.UnknownConnection'):
                return None
            raise

    def persistent(self, operation):
        path = self.path_for_uuid(operation['uuid'])
        if path is None:
            return False
        try:
            values = self.properties(path, NM + '.Settings.Connection')
        except Exception as error:
            if getattr(error, 'get_dbus_name', lambda: '')() in ('org.freedesktop.DBus.Error.UnknownObject', 'org.freedesktop.NetworkManager.Settings.UnknownConnection'):
                return False
            raise
        return not bool(int(values['Flags']) & 1)

    def confirm(self, operation):
        connection = self.interface(operation['profile_path'], NM + '.Settings.Connection')
        settings = connection.GetSettings()
        for section in ('802-11-wireless-security', '802-1x'):
            if section in settings:
                for name, fields in connection.GetSecrets(section).items():
                    settings.setdefault(name, {}).update(fields)
        settings['connection']['autoconnect'] = self.dbus.Boolean(True)
        settings['connection']['autoconnect-priority'] = self.dbus.Int32(operation['priority'])
        connection.Update2(settings, self.dbus.UInt32(1), self.dbus.Dictionary({}, signature='sv'))
        # Ubuntu puede sustituir el perfil activo al guardarlo mediante Netplan.
        deadline = min(operation['deadline'], clock() + 12)
        saved_path = self.path_for_uuid(operation['uuid'])
        if saved_path is None or not self.persistent(operation):
            raise NetworkFailure('network_save_failed')
        operation['profile_path'] = saved_path
        if not operation['offline'] and not self.connected(operation['interface'], operation['uuid']):
            self.activate(operation)
            while not self.connected(operation['interface'], operation['uuid']):
                if clock() >= deadline:
                    raise NetworkFailure('network_reconnect_failed')
                time.sleep(0.25)
        if clock() >= operation['deadline']:
            raise NetworkFailure('network_confirmation_expired')
        self.manager.CheckpointDestroy(self.dbus.ObjectPath(operation['checkpoint']))


class ChangeController:
    def __init__(self, backend, path=STATE, now=clock, *, source='viewer'):
        self.backend, self.path, self.now = backend, path, now
        self.source = source

    def load(self):
        return json.loads(self.path.read_text()) if self.path.exists() else None

    def save(self, value):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, 'w') as stream:
            json.dump(value, stream)
        os.replace(temporary, self.path)

    def status(self):
        operation = self.load()
        if not operation:
            return None
        if operation['state'] in ('prepared', 'applying', 'unconfirmed'):
            pending = self.backend.checkpoint_exists(operation['checkpoint'])
            try:
                connected = self.backend.connected(operation['interface'], operation['uuid'])
                if not pending:
                    active = self.backend.active_uuid(operation['interface'])
                    applied = operation.get('offline') or active == operation['uuid'] or (operation.get('vlan') and connected)
                    saved = applied and self.backend.persistent(operation)
                    state = 'confirmed' if saved else 'rolled_back' if active == operation['previous_uuid'] else 'unconfirmed'
            except NetworkInputError as exc:
                if exc.code not in ('network_interface_missing', 'network_interface_unmanaged'):
                    raise
                # Sin adaptador no se puede comprobar la restauración ni confirmar el perfil.
                connected, state = False, 'unconfirmed'
                operation['can_confirm'] = False
            else:
                operation['can_confirm'] = pending and (connected or operation.get('offline', False))
            if not pending and state != operation['state']:
                operation['state'] = state
                self.save(operation)
            operation['remaining_s'] = max(0, int(operation['deadline'] - self.now()))
            operation['connected'] = connected
        return operation

    def prepare(self, payload, *, timeout=TIMEOUT):
        config = validate_profile(payload)
        pending = self.status()
        if pending and pending['state'] in ('prepared', 'applying', 'unconfirmed'):
            raise NetworkFailure('network_change_pending')
        previous = self.backend.active_uuid(config['interface'])
        checkpoint = self.backend.checkpoint(config['interface'], timeout)
        try:
            deadline = self.backend.checkpoint_deadline(checkpoint)
            profile = self.backend.temporary(config)
            offline = profile.pop('offline', False) and self.source == 'viewer'
            if config['kind'] == 'ethernet':
                offline = self.backend.offline(config['interface'])
            operation = dict(id=str(uuid.uuid4()), state='prepared', interface=config['interface'],
                             checkpoint=checkpoint, previous_uuid=previous, deadline=deadline,
                             kind=config['kind'], offline=offline, **profile)
            if self.source != 'viewer':
                operation['source'] = self.source
            self.save(operation)
        except Exception:
            self.backend.rollback(checkpoint)
            raise
        return self.status()

    def get(self, identifier):
        operation = self.status()
        if not operation or operation['id'] != identifier or operation.get('source', 'viewer') != self.source:
            raise NetworkFailure('network_change_missing')
        return operation

    def rollback(self, identifier):
        operation = self.load()
        if (not operation or operation['id'] != identifier or operation.get('source', 'viewer') != self.source
                or operation['state'] not in ('prepared', 'applying', 'unconfirmed')):
            return
        if self.backend.checkpoint_exists(operation['checkpoint']):
            self.backend.rollback(operation['checkpoint'])
        operation['state'] = 'rolled_back'
        self.save(operation)

    def activate(self, identifier):
        operation = self.get(identifier)
        if operation['state'] != 'prepared' or operation['remaining_s'] <= 0:
            raise NetworkFailure('network_activation_expired')
        operation['state'] = 'applying'
        self.save(operation)
        try:
            if not operation.get('offline'):
                self.backend.activate(operation)
        except Exception:
            self.backend.rollback(operation['checkpoint'])
            raise
        return self.status()

    def confirm(self, identifier):
        operation = self.get(identifier)
        if operation['state'] != 'applying' or not operation.get('can_confirm') or operation['remaining_s'] <= 0:
            raise NetworkFailure('network_confirmation_unavailable')
        try:
            self.backend.confirm(operation)
        except Exception:
            recovered = self.status()
            if recovered and recovered['state'] == 'confirmed':
                return recovered
            raise
        operation['state'] = 'confirmed'
        self.save(operation)
        return operation


def main():
    if os.geteuid() != 0 or len(sys.argv) != 2 or sys.argv[1] not in (
            'inspect', 'profile', 'prepare', 'activate', 'confirm', 'status', 'time-status', 'time-save'):
        raise NetworkFailure('network_operation_denied')
    # D-Bus puede volcar argumentos con credenciales si falla la serialización.
    logging.getLogger('dbus.connection').disabled = True
    raw = sys.stdin.read(65537)
    if len(raw) > 65536:
        raise NetworkInputError('form', 'network_request_too_large')
    payload = json.loads(raw or '{}')
    with network_operation_lock():
        command = sys.argv[1]
        if command in ('time-status', 'time-save'):
            from network_time import SystemTime
            service = SystemTime()
            result = service.status() if command == 'time-status' else service.save(payload)
            print(json.dumps(dict(ok=True, data=result)))
            return
        backend = NetworkManager()
        controller = ChangeController(backend)
        if command == 'inspect':
            result = dict(interfaces=backend.inspect(), pending=controller.status())
        elif command == 'profile':
            result = backend.profile_data(str(payload.get('interface', '')), payload.get('ssid'), payload.get('vlan'))
        elif command == 'status':
            result = controller.status()
        elif command == 'prepare':
            result = controller.prepare(payload)
        else:
            result = getattr(controller, command)(str(payload.get('id', '')))
    print(json.dumps(dict(ok=True, data=result), ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except NetworkInputError as error:
        print(json.dumps(dict(ok=False, code='invalid', field=error.field, error=dict(code=error.code)), ensure_ascii=False))
        sys.exit(1)
    except NetworkFailure as error:
        print(json.dumps(dict(ok=False, code='network', error=dict(code=error.code)), ensure_ascii=False))
        sys.exit(1)
    except Exception as error:
        print(json.dumps(dict(ok=False, code='network', error=dict(code='network_operation_failed'), error_type=type(error).__name__)))
        sys.exit(1)
