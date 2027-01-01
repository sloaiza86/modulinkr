"""Orígenes HTTPS de los clientes del visor, sin credenciales de las cuentas."""
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from urllib.parse import urlsplit


DIRECTORY = Path('/etc/modulinkr/viewer-address')


def validate(origin):
    if not isinstance(origin, str) or not re.fullmatch(r'https://[a-z0-9.-]{1,253}(?::[1-9][0-9]{0,4})?', origin):
        raise ValueError('viewer_address_invalid')
    url = urlsplit(origin)
    host = url.hostname
    if not host or '.' not in host or url.port == 443:
        raise ValueError('viewer_address_invalid')
    if re.fullmatch(r'[0-9.]+', host):
        ip = IPv4Address(host)
        if ip.is_unspecified or ip.is_multicast or ip.is_link_local or host == '255.255.255.255':
            raise ValueError('viewer_address_invalid')
    elif (host.endswith('.localhost') or re.fullmatch(r'[0-9]+|0x[0-9a-f]*', host.rsplit('.', 1)[1])
          or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', item) for item in host.split('.'))):
        raise ValueError('viewer_address_invalid')
    return origin


def filename(client):
    if not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', client):
        raise ValueError('viewer_address_invalid')
    return DIRECTORY / (client + '.json')


def restore(issuer, clients):
    for client, binding in clients.items():
        try:
            descriptor = os.open(filename(client), os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            continue
        with os.fdopen(descriptor) as source:
            meta = os.fstat(source.fileno())
            if not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0 or stat.S_IMODE(meta.st_mode) != 0o640:
                raise ValueError('viewer_address_untrusted')
            data = json.load(source)
        if data['issuer'] == issuer and data['deployment'] == binding['deployment_id']:
            binding['origin'] = validate(data['origin'])


def save(issuer, client, deployment, origin, gid):
    target = filename(client)
    descriptor, temporary = tempfile.mkstemp(dir=target.parent)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            os.fchown(stream.fileno(), 0, gid)
            os.fchmod(stream.fileno(), 0o640)
            json.dump(dict(issuer=issuer, deployment=deployment, origin=validate(origin)), stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
