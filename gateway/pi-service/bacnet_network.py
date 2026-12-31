"""Observa las interfaces físicas del anfitrión Linux mediante consultas de solo lectura."""
from ipaddress import IPv4Interface
import json
from pathlib import Path
import re
import subprocess

INTERFACE_NAME = re.compile(r'[A-Za-z0-9_.-]{1,15}')


class HostNetworkError(RuntimeError):
    pass


def usable_ipv4(value):
    try:
        address = IPv4Interface(value)
    except ValueError:
        return None
    ip, network = address.ip, address.network
    if (ip.is_unspecified or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved
            or not 1 <= network.prefixlen <= 32
            or (network.prefixlen < 31 and ip in (network.network_address, network.broadcast_address))):
        return None
    return address


def host_network(*, sys_net=Path('/sys/class/net'), run=subprocess.run):
    try:
        output = run(['ip', '-j', '-4', 'address', 'show'], check=True,
                     capture_output=True, text=True, timeout=2)
        interfaces = json.loads(output.stdout)
        if not isinstance(interfaces, list):
            raise ValueError()
    except (OSError, ValueError, subprocess.SubprocessError):
        raise HostNetworkError('bacnet_network_unavailable') from None

    result = []
    for entry in interfaces:
        if not isinstance(entry, dict):
            continue
        interface = entry.get('ifname', '')
        if not isinstance(interface, str) or not INTERFACE_NAME.fullmatch(interface) or interface in ('lo', '.', '..'):
            continue
        directory = sys_net / interface
        try:
            if not (directory / 'device').exists() or (directory / 'type').read_text().strip() != '1':
                continue
        except OSError:
            continue
        wireless = (directory / 'phy80211').exists() or (directory / 'wireless').exists()
        if wireless:
            try:
                details = run(['iw', 'dev', interface, 'info'], check=True,
                              capture_output=True, text=True, timeout=2)
            except (OSError, subprocess.SubprocessError):
                continue
            if 'type managed' not in (line.strip() for line in details.stdout.splitlines()):
                continue
        has_carrier = {'UP', 'LOWER_UP'} <= set(entry.get('flags', ()))
        addresses = []
        if has_carrier:
            for item in entry.get('addr_info', ()):
                if item.get('family') == 'inet' and item.get('scope') == 'global':
                    address = usable_ipv4(f"{item.get('local')}/{item.get('prefixlen')}")
                    if address is not None:
                        addresses.append({'address': str(address.ip), 'prefix': address.network.prefixlen})
        result.append({'name': interface, 'kind': 'wifi' if wireless else 'ethernet',
                       'connected': bool(addresses), 'managed': False, 'addresses': addresses,
                       'gateway': '', 'dns': [], 'profile': None})
    return sorted(result, key=lambda row: row['name'])
