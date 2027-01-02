"""Configuración pública y recuperación local del nombre del Servidor."""

from contextlib import closing, contextmanager
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import subprocess
import sys
import time

from renew_certificate import fingerprint, replace, setup_tls, verify_services, write
from .mcp_identity import Endpoint


MISMATCH = 'server_address_mismatch'
UNSUPPORTED = 'server_address_unsupported'
INVALID_CERTIFICATE = 'server_address_certificate_invalid'


def require(valid, error=MISMATCH):
    if not valid:
        raise ValueError(error)


def encoded(value):
    return (json.dumps(value, separators=(',', ':')) + '\n').encode()


def endpoint(deployment, host):
    require(setup_tls.normalize_host(host) == host)
    return Endpoint(deployment, f'https://{host}/realms/modulinkr', f'https://{host}/mcp')


def same_destination(previous, host):
    # No se abre ninguna conexión a una dirección introducida por el navegador.
    def addresses(name):
        return {ipaddress.ip_address(row[4][0]) for row in socket.getaddrinfo(name, None, type=socket.SOCK_STREAM)}
    old, new = addresses(previous), addresses(host)
    require(new and new <= old and all(not (ip.is_loopback or ip.is_link_local or ip.is_unspecified
                                           or ip.is_multicast or ip.is_reserved) for ip in new))


def mcp_database(source, target, *, change):
    # Los dos extremos proceden de Endpoint y normalize_host. Solo se modifica el servicio existente.
    sql = f"""SELECT deployment FROM modulinkr_mcp.service WHERE deployment='{source.deployment}'
                AND issuer='{source.issuer}' AND resource='{source.resource}';"""
    if change:
        sql = f"""UPDATE modulinkr_mcp.service SET issuer='{target.issuer}', resource='{target.resource}'
                WHERE deployment='{source.deployment}' AND (issuer,resource) IN
                (('{source.issuer}','{source.resource}'),('{target.issuer}','{target.resource}')) RETURNING deployment;"""
    database = os.environ.get('MODULINKR_API_DB_NAME', 'modulinkr')
    port = int(os.environ.get('MODULINKR_API_DB_PORT', '5432'))
    require(re.fullmatch('[a-z][a-z0-9_]{0,62}', database) and 1 <= port <= 65535, UNSUPPORTED)
    result = subprocess.run(['runuser', '-u', 'postgres', '--', 'psql', '-X', '-qAt', '-v', 'ON_ERROR_STOP=1',
                             '--no-password', '-h', '/var/run/postgresql', '-p', str(port), '-d', database],
                            input=sql.encode(), capture_output=True, check=True, timeout=15)
    require(result.stdout.strip() == source.deployment.encode())


def pending_accounts(source, target):
    # La base local de cuentas pertenece a la API. El gestor no la abre como administrador del sistema.
    subprocess.run(['runuser', '-u', 'modulinkr-api', '--', sys.executable, '-EBs', '-m',
                    'api.server_address', source.issuer, target.issuer], cwd='/opt/modulinkr',
                   capture_output=True, check=True, timeout=15)


def mcp_clients(identity, source, target, *, change):
    """Actualiza el recurso y el público del token de cada cliente propio sin volver a darlo de alta."""
    from keycloak.realm import OWNER_ATTRIBUTE, identifier
    state = identity.state()
    identity.bootstrap()
    realm = identity.owned_realm(state)
    require(state['state'] == 'ready' and realm and realm.get('enabled'))
    deadline = time.monotonic() + 90
    for start in range(0, 10001, 100):
        clients = identity.call(f'/clients?first={start}&max=100')
        for client in clients:
            require(time.monotonic() < deadline, 'server_address_unavailable')
            attrs = client.get('attributes', {})
            if attrs.get('modulinkr.mcp.deployment') != source.deployment:
                continue
            path = '/clients/' + identifier(client['id'])
            actual = identity.call(path)
            attrs = actual['attributes']
            require(attrs.get(OWNER_ATTRIBUTE) == state['installation_id']
                    and attrs.get('modulinkr.mcp.deployment') == source.deployment)
            mappers = [item for item in actual['protocolMappers'] if item['name'] == 'modulinkr-mcp-audience']
            require(len(mappers) == 1 and mappers[0]['protocolMapper'] == 'oidc-audience-mapper')
            mapper = mappers[0]
            accepted = {source.resource, target.resource} if change else {source.resource}
            require(attrs.get('modulinkr.mcp.resource') in accepted
                    and mapper['config'].get('included.custom.audience') in accepted)
            if not change:
                continue
            if mapper['config']['included.custom.audience'] != target.resource:
                mapper['config']['included.custom.audience'] = target.resource
                identity.call(path + '/protocol-mappers/models/' + identifier(mapper['id']), 'PUT', mapper, (204,))
            if attrs['modulinkr.mcp.resource'] != target.resource:
                attrs['modulinkr.mcp.resource'] = target.resource
                identity.call(path, 'PUT', {'attributes': attrs}, (204,))
            refreshed = identity.call(path)
            require(refreshed['attributes']['modulinkr.mcp.resource'] == target.resource
                    and refreshed.get('redirectUris') == actual.get('redirectUris')
                    and any(item['id'] == mapper['id'] and item['config']['included.custom.audience'] == target.resource
                            for item in refreshed['protocolMappers']))
        if len(clients) < 100:
            return
    raise ValueError(UNSUPPORTED)


def checked_file(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 1024 * 1024
            and not info.st_mode & 0o022 and path.resolve(strict=True) == path
            and path.parent.stat().st_uid == os.geteuid() and not path.parent.stat().st_mode & 0o022, UNSUPPORTED)
    return path.read_bytes()


def change_file(path, data):
    if path.exists():
        checked_file(path)
        replace(path, data)
    else:
        require(not path.is_symlink() and path.parent.resolve(strict=True) == path.parent, UNSUPPORTED)
        write(path, data)


def read_json(path):
    return json.loads(checked_file(path))


def proxy_names(text, previous, host, aliases):
    names = ' '.join(dict.fromkeys((host, previous, *aliases)))
    text, count = re.subn(r'(?m)^    server_name ' + re.escape(previous) + r'(?: [a-z0-9.-]+)*;$',
                          '    server_name ' + names + ';', text)
    require(count > 0, UNSUPPORTED)
    for field in ('Host', 'X-Forwarded-Host'):
        text = text.replace('proxy_set_header ' + field + ' ' + previous + ';',
                            'proxy_set_header ' + field + ' ' + host + ';')
    return text


def check_services(host, public):
    """Comprueba el destino local, incluido el descubrimiento tras reiniciar los servicios."""
    verify_services(host, public.leaf.read_bytes(), public.root.read_bytes())
    context = setup_tls.trusted_context(public.root.read_text())
    issuer = f'https://{host}/realms/modulinkr'
    resource = f'https://{host}/mcp'
    checks = {
        '/realms/modulinkr/.well-known/openid-configuration': {
            'issuer': issuer, 'authorization_endpoint': issuer + '/protocol/openid-connect/auth',
            'token_endpoint': issuer + '/protocol/openid-connect/token'},
        '/.well-known/oauth-protected-resource/mcp': {'resource': resource, 'authorization_servers': [issuer]},
        '/.well-known/oauth-authorization-server/realms/modulinkr': {
            'issuer': issuer, 'authorization_endpoint': resource + '/authorize',
            'registration_endpoint': resource + '/register', 'token_endpoint': issuer + '/protocol/openid-connect/token',
            'jwks_uri': issuer + '/protocol/openid-connect/certs'},
    }
    deadline = time.monotonic() + 150
    while True:
        try:
            with closing(http.client.HTTPConnection('127.0.0.1', 8081, timeout=3)) as api:
                api.request('GET', '/api/v1/system/status')
                reply = api.getresponse()
                require(reply.status == 401 and json.loads(reply.read(8192))['error']['code'] == 'proxy_identity_required')
            for path, expected in checks.items():
                with socket.create_connection(('127.0.0.1', 443), timeout=3) as raw:
                    with context.wrap_socket(raw, server_hostname=host) as tls:
                        tls.sendall(f'GET {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n'.encode())
                        response = http.client.HTTPResponse(tls)
                        response.begin()
                        require(response.status == 200)
                        result = json.loads(response.read(131072))
                        require(isinstance(result, dict) and all(result.get(k) == v for k, v in expected.items()))
            return
        except (OSError, ValueError, KeyError, http.client.HTTPException):
            if time.monotonic() >= deadline:
                raise ValueError('server_address_unavailable') from None
            time.sleep(1)


class ServerConfiguration:
    def __init__(self, public, backup, root=Path('/')):
        self.public, self.backup, self.root = public, backup, root
        self.native = public.platform == 'native'
        self.etc = root / 'etc/modulinkr'
        self.state = root / 'var/lib/modulinkr-keycloak'
        self.identity = root / 'etc/modulinkr-keycloak'
        self.history = self.state / 'server-address.json'
        self.pending = self.state / 'server-address.pending'

    def _identity(self):
        if self.native:
            from keycloak.realm import LocalIdentity
            return LocalIdentity()
        from container_runtime import ContainerIdentity
        return ContainerIdentity()

    @contextmanager
    def _lock(self):
        from keycloak.mcp_registration import registration_lock
        identity = self._identity()
        with registration_lock(identity, address_operation=True):
            yield identity

    def _files(self, job):
        old, new = job['previous'], job['host']
        source, target = (endpoint(job['deployment_id'], name) for name in (old, new))
        require(self.public._host() == old)
        aliases = self.public._aliases()
        require(len(aliases) < 32 or new in aliases, UNSUPPORTED)
        files = {self.public.hostname: (new + '\n').encode(),
                 self.public.hostname.with_name('service-aliases.json'): encoded(
                     list(dict.fromkeys(name for name in (old, *aliases) if name != new)))}
        if self.public.provider.exists():
            files[self.public.provider] = files[self.public.hostname]
        mqtt = read_json(self.public.endpoint)
        require(mqtt['host'] == old and fingerprint(mqtt['server_ca'].encode()) == fingerprint(self.public.root.read_bytes()))
        files[self.public.endpoint] = encoded(dict(mqtt, host=new))
        config = self.identity / 'keycloak.conf'
        text = checked_file(config).decode()
        require(text.splitlines().count('hostname=https://' + old) == 1)
        files[config] = re.sub('(?m)^hostname=https://' + re.escape(old) + '$', 'hostname=https://' + new, text).encode()
        install = self.state / 'install.json'
        metadata = read_json(install)
        require(metadata['hostname'] == old)
        files[install] = encoded(dict(metadata, hostname=new))
        https = self.state / 'https.json'
        if https.exists():
            metadata = read_json(https)
            require(metadata['host'] == old)
            files[https] = encoded(dict(metadata, host=new))
        management = self.etc / 'user-management.json'
        settings = read_json(management)
        require(settings['issuer'] == source.issuer
                and {v['deployment_id'] for v in settings['gateway_clients'].values()} == {source.deployment})
        files[management] = encoded(dict(settings, issuer=target.issuer))
        for folder in (self.identity / 'gateways', self.identity / 'mcp', self.etc / 'viewer-address',
                       self.etc / 'mcp-applications', self.etc / 'mcp-registrations'):
            require(not folder.is_symlink(), UNSUPPORTED)
            for path in folder.glob('*.json'):
                item = read_json(path)
                require(item.get('deployment', source.deployment) == source.deployment and item['issuer'] == source.issuer)
                item['issuer'] = target.issuer
                if 'resource' in item:
                    require(item['resource'] == source.resource)
                    item['resource'] = target.resource
                files[path] = encoded(item)
        if self.native:
            proxies = [self.root / 'etc/nginx/conf.d' / ('modulinkr-' + name + '.conf') for name in ('api', 'keycloak')]
            env = self.etc / 'broker.env'
            if env.is_file():
                text = checked_file(env).decode()
                updated = re.sub('(?m)^MODULINKR_BROKER_ADDR=' + re.escape(old) + '$',
                                 'MODULINKR_BROKER_ADDR=' + new, text)
                if text != updated:
                    files[env] = updated.encode()
            marker = self.root / 'var/lib/modulinkr-bootstrap/installation.json'
            if marker.exists():
                metadata = read_json(marker)
                require(metadata['host'] == old)
                files[marker] = encoded(dict(metadata, host=new))
        else:
            proxies = [self.etc / 'nginx.conf']
        for path in proxies:
            files[path] = proxy_names(checked_file(path).decode(), old, new, aliases).encode()
        return files

    def _snapshot(self, name, files):
        folder = self.backup / name
        folder.mkdir(mode=0o700)
        contents = {}
        for index, (path, value) in enumerate(files.items()):
            exists = path.exists()
            if exists:
                write(folder / str(index), checked_file(path))
            contents[str(path)] = [index, exists, hashlib.sha256(value).hexdigest()]
        write(folder / 'index.json', encoded(contents))

    def _restore(self, name):
        folder = self.backup / name
        if not (folder / 'index.json').exists():
            return
        for filename, (index, exists, digest) in read_json(folder / 'index.json').items():
            path = Path(filename)
            original = checked_file(folder / str(index)) if exists else None
            current = checked_file(path) if path.exists() else None
            if current == original:
                continue
            require(current is not None and hashlib.sha256(current).hexdigest() == digest)
            if exists:
                change_file(path, original)
            else:
                path.unlink()

    def _endpoints(self, job, reverse=False):
        pair = tuple(endpoint(job['deployment_id'], job[k]) for k in ('previous', 'host'))
        return pair[::-1] if reverse else pair

    def _verify(self, job):
        require(fingerprint(self.public.leaf.read_bytes()) == job['certificate_sha256'], INVALID_CERTIFICATE)
        from .external_mqtt_service import COMPOSE_HEALTH, HEALTH, PORT
        health = HEALTH if self.native else COMPOSE_HEALTH
        external = health.is_file() and json.loads(health.read_bytes()).get('enabled') is True
        for host in (job['previous'], job['host']):
            verify_services(host, self.public.leaf.read_bytes(), self.public.root.read_bytes())
            if external:
                context = setup_tls.trusted_context(self.public.root.read_text())
                with socket.create_connection(('127.0.0.1', PORT), timeout=3) as raw:
                    with context.wrap_socket(raw, server_hostname=host) as channel:
                        require(hashlib.sha256(channel.getpeercert(binary_form=True)).hexdigest()
                                == job['certificate_sha256'], INVALID_CERTIFICATE)

    def _reload_tls(self):
        if self.native:
            subprocess.run(['nginx', '-t'], check=True, timeout=10, capture_output=True)
            subprocess.run(['systemctl', 'reload', 'nginx.service', 'mosquitto.service'],
                           check=True, timeout=30, capture_output=True)
        else:
            self.public._reload()

    def prepare(self, job):
        require(not self.pending.exists(), 'server_address_pending')
        if self.history.exists():
            history = read_json(self.history)
            require(history['host'] == job['previous'] and history['deployment_id'] == job['deployment_id']
                    and history['request_id'] != job['request_id'])
        same_destination(job['previous'], job['host'])
        require('api_server' in self.public.capabilities(), UNSUPPORTED)
        with self._lock() as identity:
            self._files(job)
            mcp_database(*self._endpoints(job), change=False)
            mcp_clients(identity, *self._endpoints(job), change=False)
        self.backup.mkdir(mode=0o700)
        write(self.pending, job['request_id'].encode())
        try:
            material, updates = self.public.address_material(job['host'], job['request_id'])
            setup_tls.check_material(job['host'], *(v.decode() for v in material))
            if updates:
                write(self.backup / 'renewal.json', encoded({str(k): v.decode() for k, v in updates.items()}))
            if fingerprint(material[0]) != fingerprint(self.public.leaf.read_bytes()):
                files = {path: value for group, value in zip(self.public.paths, material) for path in group}
                self._snapshot('tls', files)
                for path, value in files.items():
                    change_file(path, value)
                self._reload_tls()
            self._verify(dict(job, certificate_sha256=fingerprint(material[0])))
        except (ValueError, OSError, subprocess.SubprocessError):
            raise ValueError(INVALID_CERTIFICATE) from None

    def _restart(self):
        if self.native:
            subprocess.run(['nginx', '-t'], check=True, timeout=10, capture_output=True)
            subprocess.run(['systemctl', 'reload', 'nginx.service'], check=True, timeout=20, capture_output=True)
            subprocess.run(['systemctl', 'restart', 'modulinkr-keycloak.service', 'modulinkr-external-mcp.service',
                            'modulinkr-api.service'], check=True, timeout=150, capture_output=True)
        else:
            write(self.etc / 'server-address-generation', secrets.token_hex(16).encode())

    def apply(self, job):
        same_destination(job['previous'], job['host'])
        self._verify(job)
        with self._lock() as identity:
            files = self._files(job)
            renewal = self.backup / 'renewal.json'
            if renewal.exists():
                files.update({Path(k): v.encode() for k, v in read_json(renewal).items()})
            mcp_database(*self._endpoints(job), change=False)
            mcp_clients(identity, *self._endpoints(job), change=False)
            require(time.time() < job['expires_at'], 'server_address_expired')
            self._snapshot('settings', files)
            write(self.backup / 'applying', b'1')
            mcp_clients(identity, *self._endpoints(job), change=True)
            mcp_database(*self._endpoints(job), change=True)
            pending_accounts(*self._endpoints(job))
            for path, value in files.items():
                change_file(path, value)
        self._restart()
        check_services(job['host'], self.public)

    def confirm(self, job):
        require(self.public._host() == job['host'])
        require(fingerprint(self.public.leaf.read_bytes()) == job['certificate_sha256'], INVALID_CERTIFICATE)
        previous = read_json(self.history) if self.history.exists() else None
        if previous:
            require(previous['host'] == job['previous'] and previous['deployment_id'] == job['deployment_id'])
        aliases = set(previous['aliases'] if previous else [])
        aliases.add(job['previous'])
        aliases.discard(job['host'])
        write(self.history, encoded(dict(host=job['host'], aliases=sorted(aliases), deployment_id=job['deployment_id'],
                                        request_id=job['request_id'])))
        self.pending.unlink(missing_ok=True)

    def confirmed(self, job):
        if not self.history.exists():
            return False
        history = read_json(self.history)
        return (history['host'], history['request_id'], history['deployment_id']) == (
            job['host'], job['request_id'], job['deployment_id'])

    def rollback(self, job):
        if not self.backup.exists():
            return
        if self.pending.exists():
            require(checked_file(self.pending).decode() == job['request_id'])
        applied = (self.backup / 'applying').exists()
        if applied:
            self._restore('settings')
            mcp_database(*self._endpoints(job, reverse=True), change=True)
            pending_accounts(*self._endpoints(job, reverse=True))
        if (self.backup / 'tls/index.json').exists():
            self._restore('tls')
            self._reload_tls()
            verify_services(job['previous'], self.public.leaf.read_bytes(), self.public.root.read_bytes())
        if applied:
            self._restart()
            check_services(job['previous'], self.public)
            with self._lock() as identity:
                mcp_clients(identity, *self._endpoints(job, reverse=True), change=True)
        self.pending.unlink(missing_ok=True)
