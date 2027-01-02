"""Selección compartida del Servidor para el visor, los temporizadores y la radio."""
from dataclasses import replace
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import stat
from threading import RLock
from urllib.parse import urlsplit

LOCK = RLock()
FILE = 'server-address.json'
MAX_BYTES = 65536


def directory():
    return Path(os.environ.get('MODULINKR_API_CERT_FILE', '/etc/modulinkr/api-client/client.pem')).parent


def hostname(value):
    if not isinstance(value, str) or not value.isascii():
        raise ValueError('server_address_invalid')
    host = value.strip().lower()
    if re.fullmatch(r'[0-9.]+', host):
        address = IPv4Address(host)
        if (address.is_unspecified or address.is_loopback or address.is_link_local
                or address.is_multicast or host == '255.255.255.255'):
            raise ValueError('server_address_invalid')
        return str(address)
    if (len(host) > 253 or '.' not in host or host.endswith('.localhost')
            or re.fullmatch(r'[0-9]+|0x[0-9a-f]*', host.rsplit('.', 1)[1])
            or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in host.split('.'))):
        raise ValueError('server_address_invalid')
    return host


def at_host(url, host):
    """Conserva el puerto explícito y la ruta del servicio."""
    parsed = urlsplit(url)
    port = ':' + str(parsed.port) if parsed.port is not None else ''
    return parsed._replace(netloc=host + port).geturl()


def read(directory_path=None):
    path = (directory_path or directory()) / FILE
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    with os.fdopen(fd, 'rb') as source:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid not in (0, os.getuid())
                or path.parent.is_symlink() or path.parent.stat().st_mode & 0o022 or info.st_size > MAX_BYTES):
            raise ValueError('server_address_state_invalid')
        state = json.loads(source.read(MAX_BYTES + 1))
    if not isinstance(state, dict) or state.get('version') != 1:
        raise ValueError('server_address_state_invalid')
    active = state.get('active')
    if active is not None:
        if (not isinstance(active, dict) or hostname(active.get('host')) != active['host']
                or not isinstance(active.get('url'), str) or not active['url']
                or not isinstance(active.get('origin'), str) or not active['origin']
                or not isinstance(active.get('deployment_id'), str)
                or not re.fullmatch('[a-f0-9]{12}', active.get('deployment_id', ''))
                or type(active.get('port')) is not int or not 1 <= active['port'] <= 65535):
            raise ValueError('server_address_state_invalid')
    op = state.get('operation')
    if op is not None and (not isinstance(op, dict)
            or op.get('phase') not in ('preparing', 'prepared', 'applying', 'confirming', 'cancelling')
            or not isinstance(op.get('request_id'), str) or not re.fullmatch('[a-f0-9]{32}', op['request_id'])
            or hostname(op.get('host')) != op['host'] or not isinstance(op.get('account'), str)
            or not re.fullmatch('[a-f0-9]{64}', op['account'])):
        raise ValueError('server_address_state_invalid')
    return state


def broker():
    """Se usa el mismo destino al publicar, dar de alta un nodo y leer su configuración."""
    active = read().get('active')
    if active:
        return active['host'], active['port']
    path = os.environ.get('MODULINKR_MQTT_CONNECTION_FILE', '/etc/modulinkr/mqtt-client/connection.json')
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 1024:
            raise ValueError('mqtt_configuration_invalid')
        value = json.loads(stream.read(1025))
    if (not isinstance(value, dict) or set(value) != {'host', 'port'} or
            not isinstance(value['host'], str) or type(value['port']) is not int or not 1 <= value['port'] <= 65535 or
            not re.fullmatch('[A-Za-z0-9.:-]{1,253}', value['host'])):
        raise ValueError('mqtt_configuration_invalid')
    return value['host'], value['port']


def save(state):
    from cloud_identity import private_directory, write_atomic
    path = private_directory(directory())
    raw = json.dumps(dict(state, version=1), separators=(',', ':')).encode()
    if len(raw) > MAX_BYTES:
        raise ValueError('server_address_state_invalid')
    write_atomic(path / FILE, raw, 0o600)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def selected(configuration):
    """Se conserva el origen de instalación. Solo la selección confirmada permite cambiar el nombre."""
    from cloud_client import CloudError
    path = Path(configuration.certificate).parent
    try:
        active = read(path).get('active')
        if not active:
            return configuration
        deployment = active['deployment_id']
        if configuration.deployment_id and configuration.deployment_id != deployment:
            raise ValueError('server_address_source_changed')
        original = replace(configuration, url=configuration.url or active['url'],
                           trusted_origin=configuration.trusted_origin or active['origin'], deployment_id=deployment)
        original.require_trusted_origin()
        # Tras la recuperación, el perfil puede incluir ya la dirección confirmada.
        candidate = replace(original, trusted_origin=active['origin'])
        if urlsplit(original.url).hostname == active['host']:
            candidate = replace(candidate, approved_host=active['host'])
        candidate.require_trusted_origin()
        result = replace(original, url=at_host(original.url, active['host']), approved_host=active['host'])
        result.require_trusted_origin()
        return result
    except (OSError, KeyError, TypeError, ValueError):
        raise CloudError('server_address_recovery_required') from None
