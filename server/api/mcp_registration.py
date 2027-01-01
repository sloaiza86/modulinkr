"""Protocolo local de alta de aplicaciones MCP. No transporta credenciales de administración."""
import json
import os
from pathlib import Path
import re
import socket
import stat
import struct
import time
from urllib.parse import urlsplit

REGISTRATIONS = Path('/etc/modulinkr/mcp-registrations')
SOCKET = Path('/run/modulinkr-mcp-registration/register.sock')
MAX_MESSAGE = 8192
DIRECT_ID = r'ml_assistant_[0-9a-f]{32}'


def check_callback(value):
    if not isinstance(value, str):
        raise ValueError('identity_mcp_callback_invalid')
    uri = urlsplit(value)
    local = uri.scheme == 'http' and uri.hostname in ('127.0.0.1', 'localhost') and uri.port
    if ((uri.scheme != 'https' and not local) or not uri.hostname or uri.port == 0
            or not re.fullmatch(r'[a-zA-Z0-9.-]+(:[0-9]+)?', uri.netloc)
            or not re.fullmatch(r'/[a-zA-Z0-9_./~-]*', uri.path) or '..' in uri.path.split('/')
            or uri.query or uri.fragment or uri.geturl() != value):
        raise ValueError('identity_mcp_callback_invalid')


def check_socket(gid, *, directory=False):
    path = SOCKET.parent if directory else SOCKET
    info = path.lstat()
    kind, mode = (stat.S_ISDIR, 0o750) if directory else (stat.S_ISSOCK, 0o660)
    if not kind(info.st_mode) or info.st_uid != 0 or info.st_gid != gid or stat.S_IMODE(info.st_mode) != mode:
        raise ValueError('identity_mcp_socket_invalid')


def check_peer(channel, expected_uid):
    if not hasattr(socket, 'SO_PEERCRED'):
        raise ValueError('identity_mcp_peer_unavailable')
    credentials = channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('iII'))
    if struct.unpack('iII', credentials)[1] != expected_uid:
        raise ValueError('identity_mcp_peer_invalid')


def send(channel, message):
    data = json.dumps(message, separators=(',', ':')).encode()
    if len(data) > MAX_MESSAGE:
        raise ValueError('identity_mcp_message_invalid')
    channel.sendall(data)
    channel.shutdown(socket.SHUT_WR)


def receive(channel, timeout):
    deadline = time.monotonic() + timeout
    data = bytearray()
    while len(data) <= MAX_MESSAGE:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        channel.settimeout(remaining)
        block = channel.recv(MAX_MESSAGE + 1 - len(data))
        if not block:
            message = json.loads(data.decode())
            if isinstance(message, dict):
                return message
            break
        data.extend(block)
    raise ValueError('identity_mcp_message_invalid')


def exchange(message):
    check_socket(os.getegid(), directory=True)
    check_socket(os.getegid())
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
        channel.settimeout(3)
        channel.connect(str(SOCKET))
        check_peer(channel, 0)
        send(channel, message)
        return receive(channel, 15)


def register(endpoint, *, mode, name, redirect_uri, allow_writes, oauth_client_id):
    result = exchange(dict(mode=mode, name=name, redirect_uri=redirect_uri, allow_writes=allow_writes,
                           oauth_client_id=oauth_client_id, deployment=endpoint.deployment, issuer=endpoint.issuer,
                           resource=endpoint.resource))
    fields = {'oauth_client_id'}
    if mode == 'agent':
        fields.update(('subject', 'client_secret'))
        if (not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', result.get('subject', ''))
                or not re.fullmatch(r'[0-9a-f]{64}', result.get('client_secret', ''))):
            raise ValueError('identity_mcp_registration_failed')
    client = result.get('oauth_client_id')
    if set(result) != fields or not isinstance(client, str) or not (
            client == oauth_client_id if mode == 'direct' else re.fullmatch('ml_' + mode + '_[0-9a-f]{32}', client)):
        raise ValueError('identity_mcp_registration_failed')
    return result
