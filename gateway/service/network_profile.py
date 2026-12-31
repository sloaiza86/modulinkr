"""Validación del direccionamiento solicitado desde el visor."""
import ipaddress
import re


def connected_addresses(*, ethernet_only=False):
    """Consulta solo las interfaces físicas con portadora sin bloquear la radio en un subproceso."""
    import fcntl
    from pathlib import Path
    import socket
    import struct

    result = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            for _, name in socket.if_nameindex():
                directory = Path('/sys/class/net') / name
                try:
                    if (not (directory / 'device').exists() or (directory / 'type').read_text().strip() != '1'
                            or (directory / 'carrier').read_text().strip() != '1'):
                        continue
                    wireless = (directory / 'wireless').exists() or (directory / 'phy80211').exists()
                    if ethernet_only and wireless:
                        continue
                    # SIOCGIFADDR devuelve la IPv4 principal en ifr_addr.
                    info = fcntl.ioctl(probe, 0x8915, struct.pack('256s', name.encode()[:15]))
                    result.append((wireless, name, socket.inet_ntoa(info[20:24])))
                except OSError:
                    continue
    except OSError:
        return ()
    return tuple(address for _, _, address in sorted(result))


class NetworkInputError(ValueError):
    def __init__(self, field, code):
        super().__init__(code)
        self.code = code
        self.field = field


def ipv4(value, field, optional=False):
    value = str(value or '').strip()
    if not value and optional:
        return ''
    try:
        address = ipaddress.IPv4Address(value)
        if address.is_multicast or address.is_unspecified or address.is_loopback and field != 'dns':
            raise ValueError()
        return str(address)
    except ValueError:
        raise NetworkInputError(field, 'network_ipv4_invalid') from None


def hostname(value):
    return (isinstance(value, str) and 1 <= len(value) <= 253 and not value.isnumeric()
            and all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
                    for label in value.split('.')))


def ipv6(value, field):
    try:
        if not isinstance(value, str) or '%' in value:
            raise ValueError()
        address = ipaddress.IPv6Address(value.strip())
        if address.is_multicast or address.is_unspecified or address.ipv4_mapped or address.is_loopback and field != 'dns6':
            raise ValueError()
        return str(address)
    except ValueError:
        raise NetworkInputError(field, 'network_ipv6_invalid') from None


def ipv6_profile(payload):
    method = payload.get('ipv6_method')
    if method not in ('auto', 'manual', 'disabled'):
        raise NetworkInputError('ipv6_method', 'network_method_invalid')
    result = dict(ipv6_method=method, address6='', prefix6=64, gateway6='', dns6_auto=True, dns6=[])
    if method == 'manual':
        address = ipv6(payload.get('address6'), 'address6')
        prefix = str(payload.get('prefix6', ''))
        if not re.fullmatch('[0-9]{1,3}', prefix) or not 1 <= int(prefix) <= 128:
            raise NetworkInputError('prefix6', 'network_prefix6_invalid')
        gateway = ipv6(payload['gateway6'], 'gateway6') if payload.get('gateway6') else ''
        if gateway == address:
            raise NetworkInputError('gateway6', 'network_gateway_same_address')
        result.update(address6=address, prefix6=int(prefix), gateway6=gateway)
    if method != 'disabled':
        auto = payload.get('dns6_auto', True)
        if not isinstance(auto, bool):
            raise NetworkInputError('dns6', 'network_dns_method_invalid')
        if not auto:
            servers = payload.get('dns6', [])
            if not isinstance(servers, list) or len(servers) > 32:
                raise NetworkInputError('dns6', 'network_dns_limit')
            result.update(dns6_auto=False, dns6=list(dict.fromkeys(ipv6(v, 'dns6') for v in servers if v != '')))
            if not result['dns6']:
                raise NetworkInputError('dns6', 'network_dns_required')
    return result


def validate_profile(payload):
    if not isinstance(payload, dict):
        raise NetworkInputError('form', 'network_profile_invalid')
    interface = payload.get('interface')
    if not isinstance(interface, str) or not re.fullmatch(r'[a-zA-Z0-9_.:-]{1,15}', interface):
        raise NetworkInputError('interface', 'network_interface_invalid')
    kind = payload.get('kind')
    if kind not in ('wifi', 'ethernet'):
        raise NetworkInputError('kind', 'network_kind_invalid')
    result = dict(interface=interface, kind=kind)
    if 'ipv6_method' in payload:
        result.update(ipv6_profile(payload))
    if payload.get('vlan') not in (None, ''):
        number = str(payload['vlan'])
        if kind != 'ethernet' or not re.fullmatch('[0-9]{1,4}', number) or not 1 <= int(number) <= 4094:
            raise NetworkInputError('vlan', 'network_vlan_invalid')
        result['vlan'] = int(number)
    if kind == 'wifi':
        auth = payload.get('auth')
        if auth not in (None, 'personal', 'peap'):
            raise NetworkInputError('auth', 'network_profile_invalid')
        if auth == 'peap':
            identity = payload.get('identity')
            if (not isinstance(identity, str) or not identity.strip() or len(identity.encode()) > 253
                    or any(ord(char) < 32 for char in identity)):
                raise NetworkInputError('identity', 'network_identity_invalid')
            domain = payload.get('domain')
            if not hostname(domain) or '.' not in domain or domain.rsplit('.', 1)[1].isdigit():
                raise NetworkInputError('domain', 'network_domain_invalid')
            result.update(identity=identity, domain=domain.lower())
        if auth:
            result['auth'] = auth
        ssid, password = payload.get('ssid'), payload.get('password', '')
        if not isinstance(ssid, str) or not 1 <= len(ssid.encode('utf-8')) <= 32 or '\x00' in ssid:
            raise NetworkInputError('ssid', 'network_ssid_invalid')
        if not isinstance(password, str) or '\x00' in password or '\n' in password or '\r' in password:
            raise NetworkInputError('password', 'network_password_characters')
        if len(password.encode('utf-8')) > 64:
            raise NetworkInputError('password', 'network_password_too_long')
        result.update(ssid=ssid, password=password)
    method = payload.get('method')
    if method not in ('auto', 'manual'):
        raise NetworkInputError('method', 'network_method_invalid')
    result.update(method=method, address='', prefix=24, gateway='')
    if method == 'manual':
        address = ipv4(payload.get('address'), 'address')
        raw_prefix = str(payload.get('prefix', '')).strip()
        try:
            if not raw_prefix:
                raise ValueError()
            prefix = ipaddress.IPv4Network('0.0.0.0/' + raw_prefix).prefixlen
            if prefix == 0:
                raise ValueError()
        except ValueError:
            raise NetworkInputError('prefix', 'network_prefix_invalid') from None
        gateway = ipv4(payload.get('gateway'), 'gateway', optional=True)
        network = ipaddress.IPv4Network(f'{address}/{prefix}', strict=False)
        if prefix < 31 and ipaddress.IPv4Address(address) in (network.network_address, network.broadcast_address):
            raise NetworkInputError('address', 'network_address_reserved')
        if gateway and ipaddress.IPv4Address(gateway) not in network:
            raise NetworkInputError('gateway', 'network_gateway_subnet')
        if gateway == address:
            raise NetworkInputError('gateway', 'network_gateway_same_address')
        result.update(address=address, prefix=prefix, gateway=gateway)
    dns_auto = payload.get('dns_auto')
    if not isinstance(dns_auto, bool):
        raise NetworkInputError('dns_auto', 'network_dns_method_invalid')
    servers = payload.get('dns', [])
    if not isinstance(servers, list) or len(servers) > 32:
        raise NetworkInputError('dns', 'network_dns_limit')
    result['dns_auto'] = dns_auto
    result['dns'] = [] if dns_auto else list(dict.fromkeys(ipv4(value, 'dns') for value in servers if str(value).strip()))
    if not dns_auto and not result['dns']:
        raise NetworkInputError('dns', 'network_dns_required')
    return result
