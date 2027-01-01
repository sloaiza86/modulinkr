"""Configuración protegida del proxy y selección de la ruta de salida."""

from dataclasses import dataclass, field
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import stat
import tempfile
from typing import Literal
from urllib.parse import urlsplit

import httpx


SETTINGS = Path(os.environ.get('MODULINKR_PROXY_SETTINGS_FILE', '/var/lib/modulinkr-web/proxy.json'))
HOST_LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')


def address_format(host):
    return f'[{host}]' if ':' in host else host


def hostname(value):
    value = value.strip().lower().rstrip('.')
    if '%' in value:
        raise ValueError('proxy_address_invalid')
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        if value and len(value) <= 253 and all(HOST_LABEL.fullmatch(label) for label in value.split('.')):
            return value
        raise ValueError('proxy_address_invalid') from None


@dataclass(frozen=True)
class ProxySettings:
    revision: int = 0
    mode: Literal['direct', 'manual'] = 'direct'
    host: str = ''
    port: int | None = None
    username: str = field(default='', repr=False)
    password: str | None = field(default=None, repr=False)
    bypass: tuple[str, ...] = ()

    def __post_init__(self):
        if type(self.revision) is not int or self.revision < 0:
            raise ValueError('proxy_revision_invalid')
        if self.mode not in ('direct', 'manual'):
            raise ValueError('proxy_mode_invalid')
        if not isinstance(self.host, str) or len(self.host) > 253:
            raise ValueError('proxy_address_invalid')
        if self.port is not None and (type(self.port) is not int or not 1 <= self.port <= 65535):
            raise ValueError('proxy_port_invalid')
        if not isinstance(self.username, str) or len(self.username) > 254 or ':' in self.username or any(
                ord(character) < 32 or ord(character) == 127 for character in self.username):
            raise ValueError('proxy_username_invalid')
        if self.password is not None and (not isinstance(self.password, str) or len(self.password) > 1024):
            raise ValueError('proxy_password_invalid')
        if not isinstance(self.bypass, (tuple, list)) or len(self.bypass) > 32:
            raise ValueError('proxy_bypass_invalid')

        host = hostname(self.host) if self.host.strip() else ''
        if self.mode == 'manual' and (not host or self.port is None):
            raise ValueError('proxy_address_required')
        object.__setattr__(self, 'host', host)
        object.__setattr__(self, 'username', self.username.strip())
        object.__setattr__(self, 'bypass', self.parse_bypass(self.bypass))

    @staticmethod
    def parse_bypass(values):
        parsed = []
        for entry in values:
            if not isinstance(entry, str):
                raise ValueError('proxy_bypass_invalid')
            entry = entry.strip()
            if '/' in entry:
                parsed.append(str(ipaddress.ip_network(entry, strict=False)))
            elif entry.startswith('.'):
                parsed.append('.' + hostname(entry[1:]))
            else:
                parsed.append(hostname(entry))
        return tuple(dict.fromkeys(parsed))

    def connection_settings(self):
        return {'revision': self.revision, 'mode': self.mode, 'host': self.host,
                'port': self.port, 'username': self.username, 'bypass': self.bypass}

    def public(self):
        return {**self.connection_settings(), 'password_configured': bool(self.password)}

    def credentials(self):
        return (self.username, self.password) if self.username and self.password else None

    def applies_to(self, url, addresses=None):
        if self.mode != 'manual':
            return False
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            return False
        host = hostname(parsed.hostname)
        if host == 'localhost' or host.endswith(('.localhost', '.local')):
            return False
        if any(host == pattern or pattern.startswith('.') and (host == pattern[1:] or host.endswith(pattern))
               for pattern in self.bypass):
            return False
        if addresses is None:
            try:
                addresses = (str(ipaddress.ip_address(host)),)
            except ValueError:
                try:
                    addresses = {item[4][0] for item in socket.getaddrinfo(host, parsed.port, type=socket.SOCK_STREAM)}
                except socket.gaierror:
                    addresses = ()
        networks = tuple(ipaddress.ip_network(network) for network in self.bypass if '/' in network)
        for address in addresses:
            ip = ipaddress.ip_address(address)
            if not ip.is_global or any(ip in network for network in networks):
                return False
        return True

    def httpx_proxy(self, target):
        if self.applies_to(target):
            return httpx.Proxy(f'http://{address_format(self.host)}:{self.port}', auth=self.credentials())
        return None


def file_revision():
    try:
        info = SETTINGS.lstat()
        return info.st_ino, info.st_mtime_ns, info.st_size
    except FileNotFoundError:
        return None


def load():
    try:
        descriptor = os.open(SETTINGS, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return ProxySettings()
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, os.geteuid())
                or info.st_mode & 0o077 or info.st_size > 16384):
            raise OSError('proxy_settings_untrusted')
        try:
            return ProxySettings(**json.loads(stream.read(16385)))
        except (TypeError, ValueError, RecursionError):
            raise OSError('proxy_settings_invalid') from None


def save(configuration):
    info = SETTINGS.parent.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, os.geteuid()) or info.st_mode & 0o077):
        raise OSError('proxy_settings_directory_untrusted')
    with tempfile.NamedTemporaryFile(dir=SETTINGS.parent, delete=False) as stream:
        staging = Path(stream.name)
        try:
            values = configuration.connection_settings()
            credentials = configuration.credentials()
            if credentials:
                values['password'] = credentials[1]
            stream.write(json.dumps(values, ensure_ascii=False).encode('utf-8'))
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(staging, SETTINGS)
        finally:
            staging.unlink(missing_ok=True)
