"""Registro local limitado al despliegue y al recurso MCP de esta instalación."""
from contextlib import contextmanager
import fcntl
import os
import pwd
import re
import secrets
import socket
import stat

from api import mcp_registration as protocol
from .installation import STATE_DIR
from .mcp_client import managed_endpoint, register
from .realm import LocalIdentity


@contextmanager
def registration_lock(identity, *, address_operation=False):
    # Se comparte el bloqueo del instalador sin recrear el directorio ni cambiar su modo.
    folder = identity.system.path(STATE_DIR)
    owner = identity.system.owner
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != owner or info.st_mode & 0o022:
        raise ValueError('identity_mcp_state_invalid')
    descriptor = os.open(folder / '.install.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != owner or info.st_mode & 0o077:
            raise ValueError('identity_mcp_lock_invalid')
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not address_operation and (folder / 'server-address.pending').exists():
            raise ValueError('server_address_pending')
        yield
    finally:
        os.close(descriptor)


def change_origin(identity, message, api_gid):
    from api import viewer_address
    from .management import read_configuration
    from .realm import OWNER_ATTRIBUTE, identifier
    if set(message) != {'mode', 'action', 'deployment', 'issuer', 'client', 'previous', 'candidate'}:
        raise ValueError('viewer_address_invalid')
    action, client = message['action'], message['client']
    previous, candidate = map(viewer_address.validate, (message['previous'], message['candidate']))
    if action not in ('verify', 'cancel', 'confirm') or candidate == previous:
        raise ValueError('viewer_address_invalid')
    owner, endpoint = managed_endpoint(identity)
    binding = read_configuration(identity)['gateway_clients'][client]
    if ((message['deployment'], message['issuer']) != (endpoint.deployment, endpoint.issuer)
            or binding['deployment_id'] != endpoint.deployment
            or binding['origin'] not in ((previous, candidate) if action == 'confirm' else (previous,))):
        raise ValueError('viewer_address_mismatch')

    path = '/clients/' + identifier(identity.client(client)['id'])
    record = identity.call(path)
    attributes = record['attributes']
    if (attributes.get(OWNER_ATTRIBUTE) != owner or attributes.get('modulinkr.embedded_login') != 'true'
            or record['clientId'] != client or record.get('serviceAccountsEnabled') or record.get('publicClient')):
        raise ValueError('viewer_address_mismatch')

    def redirects(origins):
        return sorted(origin + suffix for origin in origins for suffix in ('/auth/callback', '/auth/recovery/complete'))

    def logout(origins):
        return '##'.join(origin + '/auth/logout/callback' for origin in origins)

    both = (previous, candidate)
    target = {'verify': both, 'confirm': (candidate,), 'cancel': (previous,)}[action]
    # Se admite repetir la última operación si se perdió la respuesta del Servidor.
    current = (sorted(record['redirectUris']), attributes.get('post.logout.redirect.uris'))
    allowed = (both, target) if action == 'confirm' else ((previous,), both)
    if current not in [(redirects(origins), logout(origins)) for origins in allowed]:
        raise ValueError('viewer_address_mismatch')
    if current != (redirects(target), logout(target)):
        updated = dict(attributes, **{'post.logout.redirect.uris': logout(target)})
        identity.call(path, 'PUT', dict(redirectUris=redirects(target), attributes=updated), (204,))
        checked = identity.call(path)
        if (sorted(checked['redirectUris']) != redirects(target)
                or checked['attributes']['post.logout.redirect.uris'] != logout(target)):
            raise ValueError('viewer_address_mismatch')
    if action == 'confirm':
        viewer_address.save(endpoint.issuer, client, endpoint.deployment, candidate, api_gid)
    return dict(origin=target[0])


def provision(message, identity_factory, api_gid):
    if message.get('mode') == 'viewer_address':
        identity = identity_factory()
        with registration_lock(identity):
            return change_origin(identity, message, api_gid)
    if set(message) != {'mode', 'name', 'redirect_uri', 'oauth_client_id', 'allow_writes',
                        'deployment', 'issuer', 'resource'}:
        raise ValueError('identity_mcp_message_invalid')
    mode, name, callback = message['mode'], message['name'], message['redirect_uri']
    client, writes = message['oauth_client_id'], message['allow_writes']
    if (mode not in ('direct', 'manual', 'agent') or not isinstance(name, str)
            or not 1 <= len(name) <= 64 or name.strip() != name or not name.isprintable()
            or type(writes) is not bool):
        raise ValueError('identity_mcp_message_invalid')
    if mode == 'agent':
        if callback is not None:
            raise ValueError('identity_mcp_callback_invalid')
    else:
        protocol.check_callback(callback)
    if mode == 'direct':
        if not isinstance(client, str) or not re.fullmatch(protocol.DIRECT_ID, client):
            raise ValueError('identity_mcp_client_invalid')
    else:
        if client is not None:
            raise ValueError('identity_mcp_client_invalid')
        client = 'ml_' + mode + '_' + secrets.token_hex(16)

    identity = identity_factory()
    with registration_lock(identity):
        owner, endpoint = managed_endpoint(identity)
        if ((message['deployment'], message['issuer'], message['resource'])
                != (endpoint.deployment, endpoint.issuer, endpoint.resource)):
            raise ValueError('identity_mcp_binding_invalid')
        result = register(identity, owner, endpoint, client, callback, writes, api_gid=api_gid,
                          registration_name=name)
    reply = dict(oauth_client_id=client)
    if mode == 'agent':
        reply.update(subject=result['subject'], client_secret=result['client_secret'])
    return reply


def handle(channel, account, identity_factory):
    try:
        protocol.check_peer(channel, account.pw_uid)
        message = protocol.receive(channel, 3)
        response = provision(message, identity_factory, account.pw_gid)
    except Exception:
        # Ni la excepción de administración ni su respuesta se trasladan a la API o al registro.
        response = {}
    try:
        channel.settimeout(3)
        protocol.send(channel, response)
    except OSError:
        pass


@contextmanager
def listener(gid):
    protocol.check_socket(gid, directory=True)
    path = protocol.SOCKET
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            protocol.check_socket(gid)
        except FileNotFoundError:
            pass
        else:
            path.unlink()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            server.bind(str(path))
            try:
                os.chown(path, 0, gid)
                path.chmod(0o660)
                server.listen(8)
                yield server
            finally:
                path.unlink(missing_ok=True)
    finally:
        os.close(directory)


def serve(identity_factory=LocalIdentity):
    account = pwd.getpwnam('modulinkr-api')
    if os.geteuid() != 0 or account.pw_uid == 0:
        raise ValueError('identity_mcp_account_invalid')
    with listener(account.pw_gid) as server:
        while True:
            channel, _ = server.accept()
            with channel:
                handle(channel, account, identity_factory)


if __name__ == '__main__':
    serve()
