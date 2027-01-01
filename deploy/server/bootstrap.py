"""Instalación inicial del Servidor y entrega de credenciales al Gateway."""

from contextlib import contextmanager, redirect_stdout
import fcntl
import hashlib
import json
import os
import platform
from pathlib import Path
from pwd import getpwnam
import re
import secrets
import sqlite3
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'gateway/service'))
import setup_tls

SERVER = ROOT / 'server'
STATE = Path('/var/lib/modulinkr-bootstrap')
SECRETS = Path('/etc/modulinkr-bootstrap')
FILES = Path('/opt/modulinkr')
PYTHON = FILES / 'api/.venv/bin/python'
HOST = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\Z')
UID = re.compile(r'[a-f0-9]{12}\Z')
API_PORT = 8444


def artifact_version():
    metadata = json.loads((ROOT / 'modulinkr-installation.json').read_text())
    architecture = {'aarch64': 'arm64', 'x86_64': 'amd64'}.get(platform.machine())
    if (metadata.get('schema') != 1 or architecture not in metadata.get('architectures', [])
            or not re.fullmatch(r'[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}', metadata.get('version', ''))):
        raise ValueError('bootstrap_artifact_incompatible')
    return metadata['version']


def safe_installation(data):
    required = {'mode', 'host', 'gateway_origin', 'uid', 'csr', 'admin', 'password'}
    if (not isinstance(data, dict) or not required <= data.keys()
            or data.keys() - required - {'server_certificate', 'gateway_certificate_mode', 'backup_public_key'}
            or data['mode'] not in ('native', 'container', 'cohosted')
            or not isinstance(data['host'], str) or not HOST.fullmatch(data['host'])
            or not isinstance(data['uid'], str) or not UID.fullmatch(data['uid']) or data['uid'] == '000000000000'
            or not isinstance(data['csr'], str) or not data['csr'].startswith('-----BEGIN CERTIFICATE REQUEST-----')
            or not isinstance(data['admin'], str) or not re.fullmatch(r'[a-zA-Z0-9_.@-]{1,128}', data['admin'])
            or not isinstance(data['password'], str) or not 12 <= len(data['password']) <= 256
            or any(ord(character) < 32 for character in data['password'])):
        raise ValueError('bootstrap_request_invalid')
    parsed = urlsplit(data['gateway_origin'])
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.path or parsed.query or parsed.fragment):
        raise ValueError('bootstrap_gateway_origin_invalid')
    if 'server_certificate' in data:
        data['server_certificate'] = setup_tls.choice(data['server_certificate'], data['host'])
        if data['server_certificate']['host'] != data['host']:
            raise ValueError('bootstrap_request_invalid')
    if data.get('gateway_certificate_mode', 'local') not in setup_tls.MODES:
        raise ValueError('bootstrap_request_invalid')
    if 'backup_public_key' in data:
        from server_backup_capture import public_key
        data['backup_public_key'] = public_key(data['backup_public_key'])
    return data


def write_private(path, content):
    with path.open('x') as stream:
        stream.write(content)


def read_secret(name):
    path = SECRETS / name
    if not path.exists():
        write_private(path, secrets.token_hex(32) + '\n')
    return path.read_text().strip()


def run(argv, *, cwd=SERVER, data=None, env=None, timeout=900):
    return subprocess.run([str(item) for item in argv], cwd=cwd, input=data, text=True,
                          capture_output=True, check=True, env=env, timeout=timeout).stdout


def installed(name):
    return subprocess.run(['systemctl', 'is-active', '--quiet', name], check=False).returncode == 0


def material(path, source, mode=0o600):
    if path.exists():
        if path.read_bytes() != source.read_bytes():
            raise ValueError('bootstrap_existing_material_changed')
        return
    with path.open('xb') as stream:
        stream.write(source.read_bytes())
    path.chmod(mode)


@contextmanager
def install_step(name):
    previous = install_step.completed
    try:
        yield
    except (OSError, ValueError, subprocess.SubprocessError, sqlite3.Error) as error:
        if isinstance(error, ValueError) and re.fullmatch(r'setup_(?:acme|certificate)_[a-z_]+', str(error)):
            raise
        raise ValueError(f'bootstrap_stage:{name}:{previous}') from None
    install_step.completed = name


install_step.completed = 'connection'


def stage(name, operation):
    marker = STATE / (name + '.done')
    with install_step(name.replace('-', '_')):
        if not marker.is_file():
            operation()
            write_private(marker, name + '\n')


def install_base(host):
    environment = {**os.environ, 'DEBIAN_FRONTEND': 'noninteractive', 'MODULINKR_BROKER_PRIVATE_NAME': host,
                   'MODULINKR_MQTT_PASSWORD': read_secret('mqtt-bootstrap'), 'MODULINKR_DB_PASSWORD': read_secret('database')}
    run(['bash', SERVER / 'install.sh', '--components', 'all', '--yes'], env=environment)


def service_certificate(data):
    broker = Path('/etc/mosquitto/certs')
    config = data.get('server_certificate', {**setup_tls.EMPTY_CHOICE, 'host': data['host']})
    paths = {'server.crt': 'tls.pem', 'server.key': 'tls.key', 'ca.crt': 'tls-ca.pem'}
    if config['mode'] != 'local':
        parts = setup_tls.server_material(config, SECRETS / 'acme')
        for (relative, target), value in zip(paths.items(), parts):
            source = broker / relative
            check = SECRETS / target
            mode = 0o640 if target == 'tls.key' else 0o644
            if not check.is_file():
                with TemporaryDirectory(dir=source.parent, prefix='.setup-tls-') as temporary:
                    candidate = Path(temporary) / relative
                    candidate.write_bytes(value)
                    os.chown(candidate, 0, source.stat().st_gid)
                    candidate.chmod(mode)
                    candidate.replace(source)
            elif source.read_bytes() != value or check.read_bytes() != value:
                raise ValueError('bootstrap_existing_material_changed')
    for relative, target in paths.items():
        material(SECRETS / target, broker / relative, 0o600 if target == 'tls.key' else 0o644)


def viewer_acme_policy(data):
    if data.get('gateway_certificate_mode') != 'public_acme':
        return
    hostname = urlsplit(data['gateway_origin']).hostname
    policy, configuration = setup_tls.viewer_policy(hostname, data['uid'])
    api = getpwnam('modulinkr-api')
    base = Path('/etc/modulinkr')
    for directory in (base / 'viewer-certificates', base / 'viewer-certificates' / data['uid']):
        directory.mkdir(mode=0o750, exist_ok=True)
        os.chown(directory, 0, api.pw_gid)
    provider = directory / 'certbot.ini'
    if not provider.exists():
        write_private(provider, configuration.decode())
        os.chown(provider, 0, api.pw_gid)
        provider.chmod(0o640)
    destination = base / 'viewer-certificate-policy.json'
    value = json.dumps(policy) + '\n'
    if not destination.exists():
        write_private(destination, value)
        destination.chmod(0o644)
    elif json.loads(destination.read_text()) != policy:
        raise ValueError('bootstrap_existing_material_changed')


def enable_api(host, uid):
    backup = Path('/var/backups/modulinkr-pki')
    backup.mkdir(mode=0o700, parents=True, exist_ok=True)
    read_secret('root-backup-passphrase')
    run(['bash', SERVER / 'install_api.sh', '--host', host, '--port', API_PORT, '--certificate-inventory',
         '--certificate', SECRETS / 'tls.pem', '--key', SECRETS / 'tls.key',
         '--root-backup-dir', backup, '--root-backup-passphrase-file', SECRETS / 'root-backup-passphrase'])
    run(['bash', SERVER / 'install_external_mcp.sh', uid, host])


def enroll(data):
    parent = STATE / 'gateways'
    parent.mkdir(mode=0o700, exist_ok=True)
    binding = parent / data['uid']
    binding.mkdir(mode=0o700, exist_ok=True)
    csr, certificate = binding / 'client.csr', binding / 'client.pem'
    if csr.is_file() and csr.read_text() != data['csr']:
        raise ValueError('bootstrap_gateway_request_changed')
    if not csr.is_file():
        write_private(csr, data['csr'])
    if not certificate.is_file():
        account = getpwnam('modulinkr-api')
        with TemporaryDirectory(prefix='modulinkr-gateway-enrollment-') as temporary:
            directory = Path(temporary)
            request, issued = directory / 'request.csr', directory / 'certificate.pem'
            write_private(request, data['csr'])
            os.chown(request, account.pw_uid, account.pw_gid)
            os.chown(directory, account.pw_uid, account.pw_gid)
            run(['runuser', '-u', 'modulinkr-api', '--', PYTHON, '-m', 'api.admin', 'enroll-gateway',
                 '--uid', data['uid'], '--deployment', data['uid'], '--csr', request, '--output', issued], cwd=FILES)
            descriptor = os.open(issued, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(descriptor, 'rb') as output:
                status = os.fstat(output.fileno())
                if not stat.S_ISREG(status.st_mode) or status.st_uid != account.pw_uid or not 0 < status.st_size <= 65536:
                    raise ValueError('bootstrap_gateway_certificate_invalid')
                content = output.read(65537).decode('ascii')
                if len(content) != status.st_size or not content.startswith('-----BEGIN CERTIFICATE-----'):
                    raise ValueError('bootstrap_gateway_certificate_invalid')
            write_private(certificate, content)
    return certificate


def identity_admin(data):
    if not installed('modulinkr-keycloak.service'):
        run(['bash', SERVER / 'install_keycloak.sh', '--host', data['host']])
        run(['python3', '-m', 'keycloak.activate'])
    run(['python3', '-c', '''
import json, sys
from keycloak.realm import LocalIdentity
value = json.load(sys.stdin)
LocalIdentity().provision(value["username"], supplied_password=value["password"], permanent_password=True)
'''], data=json.dumps({'username': data['admin'], 'password': data['password']}))
    run(['bash', SERVER / 'install_keycloak.sh', 'embedded'])
    run(['bash', SERVER / 'install_keycloak.sh', 'https', '--host', data['host'],
         '--certificate', SECRETS / 'tls.pem', '--key', SECRETS / 'tls.key',
         '--ca-certificate', SECRETS / 'tls-ca.pem'])


def install_gateway_client(data):
    client = 'gateway-' + data['uid']
    origin = data['gateway_origin']
    run(['bash', SERVER / 'install_keycloak.sh', 'gateway-client', '--client-id', client, '--gateway-origin', origin])
    run(['bash', SERVER / 'install_keycloak.sh', 'management'])
    return json.loads((Path('/etc/modulinkr-keycloak/gateways') / (client + '.json')).read_text())


def management_material():
    run(['bash', SERVER / 'install_update_distribution.sh'])
    run(['systemctl', 'restart', 'modulinkr-api.service'])


def enable_tls_renewal(host, public):
    directory = FILES / 'server-tls'
    directory.mkdir(mode=0o700, exist_ok=True)
    for source in (ROOT / 'gateway/service/setup_tls.py', ROOT / 'gateway/service/certificate_root_transition.py',
                   ROOT / 'deploy/server/renew_certificate.py'):
        material(directory / source.name, source, 0o600)
    hostname = SECRETS / 'service-host'
    if not hostname.is_file():
        write_private(hostname, host + '\n')
    marker = SECRETS / 'renewal-host'
    if public and not marker.is_file():
        write_private(marker, host + '\n')
    name = 'modulinkr-server-tls-renewal.service'
    material(Path('/etc/systemd/system') / name, SERVER / 'api/systemd' / name, 0o644)
    run(['systemctl', 'daemon-reload'])
    run(['systemctl', 'enable', '--now', name])


def installation_owner(data):
    return {'host': data['host'], 'uid': data['uid'], 'admin': data['admin'],
            'csr_sha256': hashlib.sha256(data['csr'].encode()).hexdigest()}


def inspect_installation(data):
    marker = STATE / ('installation.json' if data['mode'] == 'native' else 'compose-installation.json')
    try:
        descriptor = os.open(STATE / 'lock', os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return {'state': 'unknown'}
    with os.fdopen(descriptor, 'r') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {'state': 'running'}
        if marker.is_file() and json.loads(marker.read_text()) == installation_owner(data):
            return {'state': 'resumable'}
        return {'state': 'unknown'}


def install_native(data):
    host = data['host']
    initial = STATE / 'installation.json'
    ownership = installation_owner(data)
    if initial.exists():
        if json.loads(initial.read_text()) != ownership:
            raise ValueError('bootstrap_installation_conflict')
    else:
        if (any(installed(unit) for unit in ('modulinkr-api.service', 'modulinkr-consumer.service', 'modulinkr-keycloak.service'))
                or any((Path('/etc/modulinkr') / name).exists() for name in ('api.env', 'database.env', 'broker.env'))):
            raise ValueError('bootstrap_existing_server_requires_link')
        write_private(initial, json.dumps(ownership) + '\n')
    stage('data-services', lambda: install_base(host))
    modes = {data.get('server_certificate', {}).get('mode'), data.get('gateway_certificate_mode')}
    if 'public_acme' in modes:
        stage('acme-client', lambda: run(['apt-get', 'install', '-y', 'certbot']))
    stage('service-certificate', lambda: service_certificate(data))
    stage('api', lambda: enable_api(host, data['uid']))
    viewer_acme_policy(data)
    certificate = enroll(data)
    stage('keycloak', lambda: identity_admin(data))
    run(['python3', '-I', SERVER / 'consumer/server_health.py', '--configure-identity'])
    run(['systemctl', 'restart', 'modulinkr-monitor.service'])
    stage('mqtt', lambda: run(['bash', SERVER / 'install_mqtt_security.sh', '--activate']))
    stage('certificate-operations', lambda: enable_tls_renewal(host, data.get('server_certificate', {}).get('mode') == 'public_acme'))
    identity = install_gateway_client(data)
    stage('management', management_material)
    installed_version = FILES / 'update-versions/server'
    if not installed_version.exists():
        write_private(installed_version, artifact_version() + '\n')
        installed_version.chmod(0o644)
    for service in ('modulinkr-api.service', 'modulinkr-keycloak.service', 'modulinkr-consumer.service',
                    'modulinkr-monitor.service', 'modulinkr-external-mcp.service',
                    'modulinkr-mcp-registration.service', 'mosquitto.service'):
        if not installed(service):
            raise ValueError('bootstrap_service_unavailable')
    return {
        'api': f'https://{host}:{API_PORT}/api/v1',
        'client_certificate': certificate.read_text(),
        'issuer_root': Path('/etc/modulinkr/pki/root_ca.crt').read_text(),
        'server_ca': (SECRETS / 'tls-ca.pem').read_text(),
        'identity': identity,
    }


def main():
    if os.geteuid() != 0:
        raise ValueError('bootstrap_privileges_required')
    os.umask(0o077)
    raw = sys.stdin.buffer.read(setup_tls.MAX_REQUEST_BYTES + 1)
    if len(raw) > setup_tls.MAX_REQUEST_BYTES:
        raise ValueError('bootstrap_request_too_large')
    data = json.loads(raw)
    artifact_version()
    if sys.argv[1:] == ['--probe']:
        print(json.dumps(inspect_installation(data)))
        return
    data = safe_installation(data)
    STATE.mkdir(0o700, parents=True, exist_ok=True)
    SECRETS.mkdir(0o700, parents=True, exist_ok=True)
    for directory in (STATE, SECRETS):
        status = directory.lstat()
        if directory.is_symlink() or status.st_uid != 0 or status.st_mode & 0o077:
            raise ValueError('bootstrap_directory_untrusted')
    holder = os.open(STATE / 'lock', os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(holder, 'w') as lock, redirect_stdout(sys.stderr):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if data['mode'] == 'native':
            result = install_native(data)
        else:
            from compose_bootstrap import install_container
            result = install_container(data)
        with install_step('management'):
            backup_directory = FILES / 'server-backup'
            migrations = FILES / 'db/migrations'
            directories = (FILES, backup_directory)
            if data['mode'] == 'native':
                directories += (migrations.parent, migrations)
            for directory in directories:
                try:
                    directory.mkdir(mode=0o755)
                except FileExistsError:
                    pass
                else:
                    directory.chmod(0o755)
                metadata = directory.lstat()
                if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_mode & 0o022
                        or not metadata.st_mode & stat.S_IXOTH):
                    raise ValueError('bootstrap_directory_untrusted')
            material(backup_directory / 'backup_restore.py', ROOT / 'deploy/server/backup_restore.py', 0o644)
            if data['mode'] == 'native':
                for migration in ('017_replacement_history_readers.sql', '018_replacement_catalog_receipts.sql',
                                  '019_server_availability.sql', '020_node_health_identity.sql', '021_node_activation.sql'):
                    material(migrations / migration, SERVER / 'db/migrations' / migration, 0o644)
            if 'backup_public_key' in data:
                from server_backup_capture import install as install_backup_access
                result['backup_access'] = install_backup_access(
                    data['backup_public_key'], 'native' if data['mode'] == 'native' else 'compose',
                )
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    try:
        sys.path[:0] = [str(ROOT / 'deploy/server'), str(ROOT / 'deploy')]
        main()
    except (OSError, ValueError, subprocess.SubprocessError, sqlite3.Error) as error:
        reason = (str(error) if isinstance(error, ValueError)
                  and re.fullmatch(r'(?:backup|bootstrap|setup)_[a-z_]+|bootstrap_stage:[a-z_]+:[a-z_]+', str(error))
                  else 'bootstrap_failed')
        raise SystemExit(reason) from None
