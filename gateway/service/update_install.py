"""Aplica paquetes del Gateway o del servidor con una transacción recuperable."""

from __future__ import annotations

import argparse
from contextlib import closing, contextmanager, nullcontext
import fcntl
import grp
import hashlib
import json
import os
import pwd
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import time

import httpx

from update_catalog import (CATALOG_LIMIT, CATALOG_NAME, COMPONENTS, DIGEST, UpdateError, atomic_output, canonical,
                            check_install_minute, download_verified, matched, package_matches, package_stamp,
                            MAX_ARCHIVE_FILES, REGISTRATION_FILES, RUNTIME_MANIFEST, require_newer_catalog, require_runtime,
                            unsatisfied, verify_catalog, version_number, write_bytes)
from verify_viewer_build import ViewerBuildError, validate_viewer_dist, verify_viewer_build
from update_space import SpaceRequired, check_activation, check_native, require_space

ROOT = Path('/opt/modulinkr')
STATE = Path('/var/lib/modulinkr-package-update')
BACKUP_CONTROL = Path('/var/lib/modulinkr-backup')
SERVER_BACKUP_CAPTURE = 'server-backup/server_backup_capture.py'
SERVER_BACKUP_SSH = Path('/etc/ssh/sshd_config.d/90-modulinkr-backup.conf')
INBOX = Path('/var/lib/modulinkr-web/updates')
DISTRIBUTION = Path('/var/lib/modulinkr-updates')
VERSION_DIRECTORY = 'update-versions'
DATABASE_REVIEW = 'postgres-review'
SERVER_RECEIPT = 'server-prepared.json'
GATEWAY_UNITS = ('modulinkr-gateway.service', 'modulinkr-web.service')
GATEWAY_BUFFER = Path('/var/lib/modulinkr-data/modulinkr_buffer.db')
GATEWAY_STARTUP_TIMEOUT = 60
BACNET_UNIT = 'modulinkr-bacnet.service'
DIAGNOSTICS_UNIT = 'modulinkr-diagnostics.service'
SERVER_UNITS = ('modulinkr-api.service', 'modulinkr-consumer.service', 'modulinkr-alarms.service',
                'modulinkr-update-distribution.service')
SYSTEMD_DIRECTORY = Path('/etc/systemd/system')
ETC = Path('/etc')
NETWORK_RULE = 'sudoers.d/modulinkr-network'
NETWORK_MODULES = {'service/network_config.py', 'service/network_profile.py', 'service/network_time.py'}
MQTT_UNIT = 'modulinkr-external-mqtt.service'
MCP_UNIT = 'modulinkr-external-mcp.service'
REGISTRATION_UNIT = 'modulinkr-mcp-registration.service'
QUERY_UNIT = 'modulinkr-query-access.service'
QUERY_STATE = Path('/var/lib/modulinkr-query')
QUERY_RECOVERY = QUERY_UNIT + '.d/package-recovery.conf'
API_PROXY = 'nginx/conf.d/modulinkr-api.conf'
EXTERNAL_ACCOUNTS = {MQTT_UNIT: 'modulinkr-external', MCP_UNIT: 'modulinkr-mcp', QUERY_UNIT: 'modulinkr-query'}
EXTERNAL_DROP_INS = {unit + '.d/package-recovery.conf' for unit in (*EXTERNAL_ACCOUNTS, REGISTRATION_UNIT)}
BOOTSTRAP_OWNER = Path('/var/lib/modulinkr-bootstrap/installation.json')
MQTT_STORE = Path('/var/lib/modulinkr-api/external-mqtt.sqlite')
USER_STORE = Path('/var/lib/modulinkr-api/users.sqlite')
MCP_ENV = 'modulinkr/external-mcp.env'
IDENTITY_PROXY = 'nginx/conf.d/modulinkr-keycloak.conf'
BROKER_OVERRIDES = ('apparmor.d/local/mosquitto', 'apparmor.d/local/usr.sbin.mosquitto')
GATEWAY_VIEWER_DROP_IN = 'modulinkr-web.service.d/zzzz-container-viewer.conf'
GATEWAY_PATH_UNITS = (BACNET_UNIT, DIAGNOSTICS_UNIT, 'modulinkr-setup-console.service',
                      'modulinkr-package-update.service', 'modulinkr-package-recovery.service',
                      'modulinkr-web.service.d/gui-v2-bench.conf')
GATEWAY_FOLDERS = ('service', 'web')
GATEWAY_ENV = ('modulinkr/web.env', 'modulinkr/gateway.env')
RECOVERY_UNIT = 'modulinkr-package-recovery.service'
SERVER_OPTIONAL_UNITS = (MQTT_UNIT, QUERY_UNIT, 'modulinkr-monitor.service', MCP_UNIT, REGISTRATION_UNIT)
SERVER_OPTIONAL_PACKAGES = {'systemd/' + unit for unit in SERVER_OPTIONAL_UNITS}
SERVER_ALARM_UNIT = 'modulinkr-alarms.service'
SERVER_ALARM_PACKAGE = 'systemd/' + SERVER_ALARM_UNIT
SERVER_CORE_UNITS = ('modulinkr-api.service', SERVER_ALARM_UNIT)
SERVER_CORE_PACKAGES = {'systemd/' + unit for unit in SERVER_CORE_UNITS}
SERVER_TLS_UNIT = 'modulinkr-server-tls-renewal.service'
SERVER_TLS_DROP_IN = SERVER_TLS_UNIT + '.d/package-recovery.conf'
SERVER_TLS_SOCKET = Path('/run/modulinkr-certificates/operations.sock')
SERVER_TLS_HELPERS = {'renew_certificate.py', 'setup_tls.py', 'certificate_root_transition.py'}
SERVER_TLS_PACKAGE = 'systemd/' + SERVER_TLS_UNIT
SERVER_BACKUP_MIGRATIONS = {
    'db/migrations/017_replacement_history_readers.sql',
    'db/migrations/018_replacement_catalog_receipts.sql',
    'db/migrations/019_server_availability.sql',
    'db/migrations/020_node_health_identity.sql',
    'db/migrations/021_node_activation.sql',
}
SERVER_RECOVERY = b'[Unit]\nRequires=modulinkr-server-package-recovery.service\nAfter=modulinkr-server-package-recovery.service\n[Service]\nExecCondition=/usr/bin/test ! -e /var/lib/modulinkr-package-update/postgres-review\n'
SERVER_UNPACKED_LIMIT = 256 * 1024 * 1024


def protected_directory(path, *, create=False):
    path = Path(path)
    if path == path.parent:
        return
    protected_directory(path.parent, create=create)
    if create:
        try:
            path.mkdir(mode=0o755)
        except FileExistsError:
            pass
        else:
            # La unidad aplica una máscara privada. Los servicios necesitan
            # atravesar los directorios nuevos del programa tras el reinicio.
            path.chmod(0o755)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise UpdateError('update_runtime_directory_untrusted')


@contextmanager
def locked_server_backup():
    protected_directory(BACKUP_CONTROL.parent)
    BACKUP_CONTROL.mkdir(mode=0o700, exist_ok=True)
    info = BACKUP_CONTROL.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise UpdateError('update_runtime_directory_untrusted')
    flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(BACKUP_CONTROL / 'lock', flags, 0o600), 'r+b') as lock:
        info = os.fstat(lock.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_nlink != 1 or info.st_mode & 0o077):
            raise UpdateError('update_runtime_file_untrusted')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise UpdateError('update_operation_busy') from None
        if any(os.path.lexists(BACKUP_CONTROL / name)
               for name in ('resume.json', 'transaction', 'transaction-committed')):
            raise UpdateError('update_operation_busy')
        yield


def safe_target(path, *, create_parent=False):
    protected_directory(path.parent, create=create_parent)
    if path.exists() or path.is_symlink():
        info = path.lstat()
        if info.st_uid != 0 or info.st_mode & 0o022 or not stat.S_ISREG(info.st_mode):
            raise UpdateError('update_runtime_file_untrusted')
    return path


def systemd_target(relative, *, create_parent=False):
    if relative not in (*GATEWAY_UNITS, *GATEWAY_PATH_UNITS, GATEWAY_VIEWER_DROP_IN, SERVER_TLS_UNIT, SERVER_TLS_DROP_IN,
                        *SERVER_CORE_UNITS, *SERVER_OPTIONAL_UNITS, *EXTERNAL_DROP_INS):
        raise UpdateError('update_systemd_file_invalid')
    return safe_target(SYSTEMD_DIRECTORY / relative, create_parent=create_parent)


@contextmanager
def input_file(path, maximum):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), 'rb') as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum:
            raise UpdateError('update_input_invalid')
        yield file


def load_input(path, maximum):
    with input_file(path, maximum) as file:
        contents = file.read(maximum + 1)
    if len(contents) > maximum:
        raise UpdateError('update_input_invalid')
    return contents


def permitted_file(component, name):
    if not re.fullmatch(r'[A-Za-z0-9_./-]{1,240}', name):
        return False
    path = PurePosixPath(name)
    if path.as_posix() != name or path.is_absolute() or any(s.startswith('.') for s in path.parts):
        return False
    if name in {RUNTIME_MANIFEST, 'compose/compose.yml', 'compose/compose.updates.yml'}:
        return True
    if component == 'gateway':
        return bool(re.fullmatch(r'(?:service|web)/[A-Za-z0-9_]+\.py', name)
                    or name == 'service/rak_policy.json'
                    or name == 'compose/compose.ai-origin.yml'
                    or name == 'compose/container-entrypoint.sh'
                    or name == 'web/firmware-attempts.es.json'
                    or name.startswith('web/frontend/dist/') and path.name != 'bench-bar.js'
                    or name == 'web/static/rak-onboarding.js'
                    or re.fullmatch(r'web/static/locales/[A-Za-z0-9_.-]+\.json', name))
    return bool(name == 'container_runtime.py' or re.fullmatch(r'(?:consumer|api)/[A-Za-z0-9_]+\.py', name)
                or name in {'api/user-profile-labels.es.json', 'update_catalog.py', 'node_locations.py',
                            'db/apply_migrations.sh', 'server-backup/backup_restore.py', SERVER_BACKUP_CAPTURE}
                or name in SERVER_TLS_HELPERS or name == SERVER_TLS_PACKAGE
                or name in SERVER_OPTIONAL_PACKAGES or name in SERVER_CORE_PACKAGES or name in REGISTRATION_FILES
                or name in {'api/query_access.sql', 'api/mcp_access.sql'}
                or re.fullmatch(r'db/migrations/[0-9]{3}_[a-z0-9_]+\.sql', name))


def extract(component, artifact, staging, *, unpacked_size=None, file_count=None):
    # El Servidor y las publicaciones con esquema 1 conservan su límite de extracción.
    expected = unpacked_size if component == 'gateway' else None
    limit = expected if expected is not None else SERVER_UNPACKED_LIMIT
    files = set()
    total = 0
    with tarfile.open(artifact, 'r:gz') as archive:
        for entry in archive:
            name = entry.name
            if (name in files or len(files) >= (file_count or MAX_ARCHIVE_FILES) or not permitted_file(component, name)
                    or not entry.isfile() or entry.sparse is not None or entry.size < 0 or entry.size > limit - total):
                raise UpdateError('update_archive_invalid')
            path = staging / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(entry) as source, path.open('xb') as destination:
                shutil.copyfileobj(source, destination)
            if name.endswith('.py'):
                compile(path.read_bytes(), name, 'exec')
            files.add(name)
            total += entry.size
    required = ({'service/gateway_service.py', 'web/web_service.py', 'web/frontend/dist/index.html'}
                if component == 'gateway' else {'api/app.py', 'consumer/consumer_service.py', 'db/apply_migrations.sh'})
    if (not required <= files or expected is not None and total != expected
            or file_count is not None and len(files) != file_count):
        raise UpdateError('update_archive_incomplete')
    if component == 'gateway':
        try:
            validate_viewer_dist(staging / 'web/frontend/dist')
        except ViewerBuildError as error:
            raise UpdateError('update_archive_invalid') from error
    return files


def run(*command, timeout=90, **kwargs):
    if 'input' not in kwargs:
        kwargs['stdin'] = subprocess.DEVNULL
    return subprocess.run(command, check=True, timeout=timeout, **kwargs)


def enrolled_backup_capture(candidate):
    if not candidate.is_file():
        return False
    installed = ROOT / SERVER_BACKUP_CAPTURE
    if not os.path.lexists(installed) and not os.path.lexists(SERVER_BACKUP_SSH):
        return False
    try:
        for path, mode in ((installed, 0o755), (SERVER_BACKUP_SSH, 0o644)):
            info = safe_target(path).lstat()
            if info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != mode:
                raise UpdateError('update_runtime_file_untrusted')
        run(sys.executable, '-I', '-B', '-c',
            'import runpy, sys; runpy.run_path(sys.argv[1])["check_ssh_configuration"]()',
            str(candidate), timeout=45, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        raise UpdateError('update_backup_access_unprepared') from None
    return True


def systemctl(*command):
    return run('/usr/bin/systemctl', *command, capture_output=True).stdout.decode().strip()


def version(component):
    try:
        return safe_target(ROOT / VERSION_DIRECTORY / component).read_text().strip()
    except FileNotFoundError:
        return None


def server_catalog():
    with httpx.Client(transport=httpx.HTTPTransport(uds='/run/modulinkr-updates/api.sock'),
                      base_url='http://localhost', timeout=125, trust_env=False) as client:
        response = client.get('/catalog')
        response.raise_for_status()
    publication = response.json()['catalog']
    return verify_catalog(canonical(publication)) if publication is not None else None


def prepare_server(digest, transaction):
    catalog = server_catalog()
    package = catalog.data['packages'].get('server') if catalog else None
    if not package or package['sha256'] != digest:
        raise UpdateError('update_package_changed')
    transaction.status('downloading', package['version'])
    with httpx.Client(transport=httpx.HTTPTransport(uds='/run/modulinkr-updates/api.sock'),
                      base_url='http://localhost', timeout=3600, trust_env=False) as client:
        response = client.get(f'/packages/server/{digest}')
        response.raise_for_status()
    artifact = DISTRIBUTION / digest
    transaction.status('preparing', package['version'])
    stamp = package_stamp(artifact, package['size'])
    if stamp is None or not package_matches(artifact, package) or package_stamp(artifact, package['size']) != stamp:
        raise UpdateError('update_package_hash_invalid')
    receipt = {'catalog': json.loads(catalog.raw), 'sha256': digest, 'stamp': stamp,
               'expires_at': catalog.data['expires_at']}
    write_bytes(STATE / SERVER_RECEIPT, canonical(receipt), 0o644)
    transaction.status('completed', package['version'])


def server_input(digest):
    try:
        receipt = json.loads(load_input(STATE / SERVER_RECEIPT, CATALOG_LIMIT + 4096))
    except (OSError, ValueError, UpdateError):
        raise UpdateError('update_package_not_downloaded') from None
    if not isinstance(receipt, dict) or receipt.get('sha256') != digest:
        raise UpdateError('update_package_not_downloaded')
    catalog = verify_catalog(canonical(receipt.get('catalog')))
    package = catalog.data['packages'].get('server')
    artifact = DISTRIBUTION / digest
    stamp = package_stamp(artifact, package['size']) if package else None
    if not package or package['sha256'] != digest or stamp is None or stamp != receipt.get('stamp'):
        raise UpdateError('update_package_not_downloaded')
    return catalog, artifact


def direct_input(component, directory, commit):
    """Limita la transición a la instalación nativa anterior y a la primera edición con las rutas nuevas."""
    if component not in ('server', 'gateway') or version(component) != '0.65.23':
        raise UpdateError('update_runtime_version_invalid')
    catalog = verify_catalog(load_input(directory / CATALOG_NAME, CATALOG_LIMIT))
    package = catalog.data['packages'].get(component)
    if (catalog.data['schema'] != 2 or catalog.data['tag'] != 'v1.1.0' or not package
            or package['version'] != '1.1.0' or package['tag'] != catalog.data['tag'] or package['commit'] != commit):
        raise UpdateError('update_runtime_revision_mismatch')
    saved = (INBOX if component == 'gateway' else DISTRIBUTION) / CATALOG_NAME
    if saved.exists():
        require_newer_catalog(catalog, verify_catalog(load_input(saved, CATALOG_LIMIT), allow_expired=True))
    if component == 'gateway':
        observed = json.loads(load_input(INBOX / 'observation.json', 4096))
        server = observed.get('server_version')
        # La fecha del catálogo puede estar en caché. La versión del Servidor se obtiene en cada consulta.
        checked = observed.get('attempted_at')
        if (observed.get('error') or type(checked) is not int or not 0 <= time.time() - checked <= 300
                or server != '1.1.0' or unsatisfied(package, {'server': server})):
            raise UpdateError('update_dependency_required')
    return catalog, directory / package['asset'], package['sha256']


def gateway_input(transaction=None):
    request = json.loads(load_input(INBOX / 'gateway-request.json', 2048))
    if not isinstance(request, dict):
        raise UpdateError('update_request_invalid')
    digest, timestamp = request.get('sha256'), request.get('requested_at')
    now = time.time()
    if not matched(DIGEST, digest) or type(timestamp) is not int:
        raise UpdateError('update_request_invalid')
    if transaction is not None:
        transaction.digest = digest
    if 'scheduled_at' in request:
        due = request['scheduled_at']
        if type(due) is not int or due <= 0 or due % 60 or not due <= timestamp < due + 60:
            raise UpdateError('update_request_invalid')
        # El arranque de la unidad es asíncrono y puede quedar fuera de la cita.
        check_install_minute(due)
        if transaction is not None:
            transaction.scheduled_at = due
    if not 0 <= now - timestamp <= 300:
        raise UpdateError('update_request_invalid')
    directory = INBOX / 'packages' / digest
    catalog = verify_catalog(load_input(directory / CATALOG_NAME, CATALOG_LIMIT))
    return catalog, directory / COMPONENTS['gateway'][0], digest


class Transaction:
    def __init__(self, component, *, action='install', digest=None):
        self.component = component
        self.action = action
        self.digest = digest
        self.scheduled_at = None
        self.directory = STATE / f'pending-{component}'
        self.journal = self.directory / 'journal.json'
        self.status_path = STATE / ('status.json' if component == 'gateway' else 'server-status.json')

    def status(self, phase, version=None, code=None, *, digest=None, space=None):
        write_bytes(self.status_path, canonical({'component': self.component, 'phase': phase,
                                                 'version': version, 'code': code, 'action': self.action,
                                                 **({'space': space} if space else {}),
                                                 'sha256': digest or self.digest, 'updated_at': time.time()}), 0o644)
        print(f'event=updates.{phase} component={self.component} version={version or "-"} code={code or "-"}', flush=True)

    @staticmethod
    def file_targets(targets, systemd_files):
        for relative in sorted(targets):
            yield relative, safe_target(ROOT / relative, create_parent=True)
        for relative in sorted(systemd_files):
            yield 'systemd/' + relative, systemd_target(relative, create_parent=True)

    def backup_targets(self, targets, systemd_files, host_files):
        yield from self.file_targets(targets, systemd_files)
        for relative in sorted(host_files):
            yield 'etc/' + relative, host_target(self.component, relative)

    def backup(self, targets, units, version_name, *, systemd_files=(), start_on_install=(), enable_on_install=(),
               host_files=(), move_gateway=False):
        backup = self.directory / 'backup'
        previous = {}
        for relative, path in self.backup_targets(targets, systemd_files, host_files):
            previous[relative] = path.is_file()
            if previous[relative]:
                copied = backup / relative
                copied.parent.mkdir(parents=True, exist_ok=True)
                with path.open('rb') as source, atomic_output(copied, mode=stat.S_IMODE(path.stat().st_mode)) as destination:
                    shutil.copyfileobj(source, destination)
        write_bytes(self.journal, canonical({'files': previous, 'units': list(units), 'version': version_name,
            'sha256': self.digest, 'move_gateway': move_gateway,
            'host_files': list(host_files), 'systemd_files': list(systemd_files), 'start_on_install': list(start_on_install),
            'enable_on_install': list(enable_on_install)}))

    def restore(self, *, boot=False):
        if not self.journal.is_file():
            return
        journal = json.loads(self.journal.read_bytes())
        database_backup = self.directory / 'database-backup'
        requires_review = database_backup.is_file()
        if requires_review:
            write_bytes(STATE / DATABASE_REVIEW, database_backup.read_bytes())
        if not boot:
            for unit in journal.get('start_on_install', ()):
                if (systemd_target(unit).is_file()
                        and systemctl('show', unit, '--property=ActiveState', '--value') in ('active', 'activating')):
                    systemctl('stop', unit)
            systemctl('stop', *journal['units'])
        if self.component == 'gateway' and journal.get('move_gateway'):
            move_gateway_folders(restoring=True)
        for unit in journal.get('enable_on_install', ()):
            if systemd_target(unit).is_file():
                systemctl('disable', unit)
        systemd_files = journal.get('systemd_files', ())
        systemd_keys = {'systemd/' + relative for relative in systemd_files}
        host_files = journal.get('host_files', ())
        host_keys = {'etc/' + relative for relative in host_files}
        targets = journal['files'].keys() - systemd_keys - host_keys
        for relative, path in self.backup_targets(targets, systemd_files, host_files):
            existed = journal['files'][relative]
            if existed:
                backup = self.directory / 'backup' / relative
                with backup.open('rb') as source, atomic_output(path, mode=stat.S_IMODE(backup.stat().st_mode)) as destination:
                    if relative in host_keys:
                        os.fchown(destination.fileno(), 0, 0)
                    shutil.copyfileobj(source, destination)
            else:
                path.unlink(missing_ok=True)
        if systemd_files:
            systemctl('daemon-reload')
        if self.component == 'server' and host_files:
            reload_policies(host_files)
        if self.component == 'server':
            restore_permissions(self)
            restore_query_state(self)
            remove_new_accounts(self)
        if not boot and not requires_review:
            started_at = time.time()
            systemctl('start', *journal['units'])
            healthy(journal['units'], started_at)
        self.journal.unlink()
        self.status('recovery_required' if requires_review else 'rolled_back', journal['version'],
                    'update_database_backup_retained' if requires_review else 'update_previous_restored',
                    digest=journal.get('sha256'))


def gateway_started(started_at):
    with closing(sqlite3.connect(GATEWAY_BUFFER.as_uri() + '?mode=ro', uri=True, timeout=1)) as connection:
        try:
            row = connection.execute('SELECT t_updated FROM gateway_status WHERE id=1').fetchone()
        except sqlite3.OperationalError as error:
            if getattr(error, 'sqlite_errorcode', None) == sqlite3.SQLITE_BUSY:
                return False
            raise
    return bool(row and started_at <= row[0] <= time.time())


def healthy(units, started_at):
    processes = {}
    gateway = GATEWAY_UNITS[0] in units
    deadline = time.monotonic() + GATEWAY_STARTUP_TIMEOUT
    checks = 0
    while True:
        time.sleep(2)
        for unit in units:
            if systemctl('is-active', unit) != 'active':
                raise UpdateError('update_health_check_failed')
            process = systemctl('show', unit, '--property=MainPID', '--value')
            if not process.isdigit() or process == '0' or checks and process != processes[unit]:
                raise UpdateError('update_health_check_failed')
            processes[unit] = process
        checks += 1
        if checks < 3:
            continue
        if not gateway:
            break
        if gateway_started(started_at):
            return
        if time.monotonic() >= deadline:
            raise UpdateError('update_gateway_heartbeat_missing')
    with httpx.Client(trust_env=False, timeout=5) as client:
        # Un 401 o 403 acredita que el middleware HTTPS interno atiende la petición.
        if client.get('http://127.0.0.1:8081/api/v1/updates/catalog').status_code not in {401, 403}:
            raise UpdateError('update_server_health_check_failed')
    if SERVER_TLS_UNIT in units and not SERVER_TLS_SOCKET.is_socket():
        raise UpdateError('update_certificate_worker_unavailable')


def service_account(unit):
    name = EXTERNAL_ACCOUNTS[unit]
    try:
        account = pwd.getpwnam(name)
    except KeyError:
        return None
    groups = {grp.getgrgid(gid).gr_name for gid in os.getgrouplist(name, account.pw_gid)}
    expected = {name, 'mosquitto'} if unit == MQTT_UNIT else {name}
    if (not account.pw_uid or account.pw_shell != '/usr/sbin/nologin'
            or grp.getgrgid(account.pw_gid).gr_name != name or groups != expected):
        raise UpdateError('update_external_account_invalid')
    return account.pw_uid


def ensure_accounts(units, transaction):
    for unit in units:
        if service_account(unit) is not None:
            continue
        name = EXTERNAL_ACCOUNTS[unit]
        groups = ('--groups', 'mosquitto') if unit == MQTT_UNIT else ()
        run('/usr/sbin/useradd', '--system', '--user-group', '--no-create-home', '--shell',
            '/usr/sbin/nologin', *groups, name, capture_output=True)
        uid = service_account(unit)
        if not uid:
            raise UpdateError('update_external_account_invalid')
        write_bytes(transaction.directory / name, str(uid).encode())


def remove_new_accounts(transaction):
    for unit, name in EXTERNAL_ACCOUNTS.items():
        marker = transaction.directory / name
        if marker.is_file():
            uid = service_account(unit)
            if uid is not None:
                if uid != int(marker.read_text()):
                    raise UpdateError('update_external_account_changed')
                run('/usr/sbin/userdel', name, capture_output=True)
            marker.unlink()


def reload_policies(files):
    for name in BROKER_OVERRIDES:
        if name in files:
            profile = ETC / 'apparmor.d' / Path(name).name
            run('/usr/sbin/apparmor_parser', '-r', str(profile), capture_output=True)
    if IDENTITY_PROXY in files or API_PROXY in files:
        run('/usr/sbin/nginx', '-t', capture_output=True)
        if systemctl('show', 'nginx.service', '--property=ActiveState', '--value') == 'active':
            systemctl('reload', 'nginx.service')


def external_command(directory, action, unit, binding):
    protocol = 'mcp' if unit == MCP_UNIT else 'mqtt'
    try:
        return run(sys.executable, '-IB', str(directory / 'api/native_external.py'),
                   action, protocol, *binding, capture_output=True).stdout
    except subprocess.SubprocessError:
        code = 'unprepared' if action == 'plan' else 'not_ready'
        raise UpdateError(f'update_external_{protocol}_{code}') from None


def service_database(user, sql):
    result = run('/usr/sbin/runuser', '-u', user, '--', '/usr/bin/psql', '-XAtq', '-v', 'ON_ERROR_STOP=1',
                 '-h', '/var/run/postgresql', '-d', database_name(), input=sql.encode(), capture_output=True)
    return result.stdout.decode().strip()


def private_api_plan(staging, files, host_files):
    if 'api/configure_proxy.py' not in files:
        raise UpdateError('update_archive_incomplete')
    target = host_target('server', API_PROXY)
    if not target.is_file() or stat.S_IMODE(target.stat().st_mode) not in (0o400, 0o600):
        raise UpdateError('update_api_proxy_untrusted')
    # Del paquete verificado solo se solicitan las ubicaciones. La clave se queda en el archivo local.
    output = run(sys.executable, '-IB', '-c',
                 'import json,sys; sys.path.insert(0,sys.argv[1]); '
                 'from api.configure_proxy import MANAGEMENT_LOCATIONS; print(json.dumps(MANAGEMENT_LOCATIONS))',
                 str(staging), capture_output=True).stdout
    current = target.read_bytes()
    updated = merge_api_locations(current, json.loads(output))
    run('/usr/sbin/nginx', '-t', capture_output=True)
    if updated != current:
        host_files[API_PROXY] = (updated, stat.S_IMODE(target.stat().st_mode))


def merge_api_locations(current, locations):
    anchor = b'    location /api/v1/ {\n'
    prefix, _, _ = current.partition(anchor)
    if (current.count(anchor) != 1 or len(re.findall(rb'(?m)^\s*server\s*\{', current)) != 1
            or b'upstream modulinkr_api_backend {\n' not in prefix
            or b'\n    ssl_verify_client on;\n' not in prefix
            or b'\n    proxy_set_header X-Modulinkr-Client-Verify $ssl_client_verify;\n' not in prefix
            or b'\n    proxy_set_header X-Modulinkr-Client-Cert $ssl_client_escaped_cert;\n' not in prefix
            or not re.search(rb'\n    proxy_set_header X-Modulinkr-Proxy-Key "[0-9a-f]{64}";\n', prefix)):
        raise UpdateError('update_api_proxy_unmanaged')
    # Una política local para el mismo selector no se sobrescribe ni se duplica.
    normalized = b' '.join(re.sub(rb'#[^\n]*', b'', current).split())
    additions = []
    for location in locations:
        block = location.encode()
        selector = block.split(b' {', 1)[0].strip()
        if selector not in normalized:
            path = selector.split(b' ', 2)[2]
            if re.search(rb'\blocation (?:[=~*^]+ )?' + re.escape(path) + rb' ?\{', normalized):
                raise UpdateError('update_api_proxy_conflict')
            additions.append(block)
        elif normalized.count(selector) != 1 or b' '.join(block.split()) not in normalized:
            raise UpdateError('update_api_proxy_conflict')
    return current.replace(anchor, b''.join(additions) + anchor, 1)


def query_preflight(staging, files):
    if not {'api/query_access.py', 'api/query_access.sql', 'api/external_database.py'} <= files:
        raise UpdateError('update_archive_incomplete')
    try:
        run(sys.executable, '-IB', '-c', 'import sys; sys.path.insert(0,sys.argv[1]); import api.query_access',
            str(staging), capture_output=True)
    except subprocess.SubprocessError:
        raise UpdateError('update_query_dependencies_missing') from None
    uid = service_account(QUERY_UNIT)
    protected_directory(QUERY_STATE.parent)
    if os.path.lexists(QUERY_STATE):
        info = QUERY_STATE.lstat()
        if (uid is None or not stat.S_ISDIR(info.st_mode) or info.st_uid != uid
                or info.st_gid != pwd.getpwnam(EXTERNAL_ACCOUNTS[QUERY_UNIT]).pw_gid
                or stat.S_IMODE(info.st_mode) != 0o711):
            raise UpdateError('update_query_state_untrusted')
        key = QUERY_STATE / 'host-key'
        if os.path.lexists(key):
            info = key.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) != 0o600):
                raise UpdateError('update_query_identity_untrusted')


def prepare_query_state(transaction):
    if QUERY_STATE.exists():
        return
    account = pwd.getpwnam(EXTERNAL_ACCOUNTS[QUERY_UNIT])
    QUERY_STATE.mkdir(mode=0o700)
    info = QUERY_STATE.lstat()
    write_bytes(transaction.directory / 'query-directory', canonical([info.st_dev, info.st_ino]))
    QUERY_STATE.chmod(0o711)
    os.chown(QUERY_STATE, account.pw_uid, account.pw_gid, follow_symlinks=False)


def restore_query_state(transaction):
    marker = transaction.directory / 'query-directory'
    if marker.is_file() and os.path.lexists(QUERY_STATE):
        info = QUERY_STATE.lstat()
        if not stat.S_ISDIR(info.st_mode) or [info.st_dev, info.st_ino] != json.loads(marker.read_bytes()):
            raise UpdateError('update_query_state_changed')
        # Se conserva cualquier identidad generada hasta que se revise la copia de PostgreSQL.
        QUERY_STATE.rename(transaction.directory / 'query-state')


def query_schema_present(missing):
    present = service_database('postgres', "SELECT to_regclass('modulinkr_queries.clients') IS NOT NULL")
    if present not in ('t', 'f'):
        raise UpdateError('update_query_schema_unknown')
    if present == 't' and (QUERY_UNIT in missing or not (QUERY_STATE / 'host-key').is_file()):
        if service_database('postgres', 'SELECT EXISTS (SELECT FROM modulinkr_queries.clients)') != 'f':
            raise UpdateError('update_query_clients_require_review')
    return present == 't'


def prepare_query_database(staging, present):
    # apply_migrations.sh ya ha actualizado las vistas si existía la tabla de clientes.
    if not present:
        service_database('postgres', (staging / 'api/query_access.sql').read_text())
    user = EXTERNAL_ACCOUNTS[QUERY_UNIT]
    if service_database(user, 'SELECT client_id,fingerprint,role_id FROM modulinkr_queries.clients LIMIT 0; '
                       'SELECT current_user') != user:
        raise UpdateError('update_query_peer_invalid')


def verify_query_service(started_at, missing):
    # La API debe poder leer un latido posterior al arranque, nunca uno retenido.
    sql = ('SELECT EXISTS (SELECT FROM modulinkr_queries.health '
           f'WHERE singleton AND updated_at >= to_timestamp({started_at}))')
    if QUERY_UNIT in missing:
        sql += ' AND NOT EXISTS (SELECT FROM modulinkr_queries.clients)'
    for _ in range(10):
        if service_database('modulinkr-api', sql) == 't':
            return
        time.sleep(1)
    raise UpdateError('update_query_not_ready')


def require_mqtt_disabled():
    store = MQTT_STORE
    if not os.path.lexists(store):
        return
    if not stat.S_ISREG(store.lstat().st_mode):
        raise UpdateError('update_external_mqtt_unprepared')
    with closing(sqlite3.connect(store.as_uri() + '?mode=ro', uri=True)) as db:
        if db.execute('SELECT 1 FROM deployments WHERE enabled LIMIT 1').fetchone():
            raise UpdateError('update_external_mqtt_already_enabled')


def registration_plan(staging, files, installed, host_files):
    if 'systemd/' + REGISTRATION_UNIT not in files:
        return ()
    if not REGISTRATION_FILES | {'api/mcp_connect.py', 'api/mcp_registration.py', 'api/mcp_install.py',
                                 'api/viewer_address.py', 'api/native_external.py', 'systemd/' + MCP_UNIT} <= files:
        raise UpdateError('update_archive_incomplete')
    if MCP_UNIT in installed:
        # Solo se amplía el sitio gestionado. Se conserva el emisor del servicio ya instalado.
        binding = service_database('postgres', 'SELECT deployment, issuer FROM modulinkr_mcp.service')
        match = re.fullmatch(r'([a-z0-9]+)\|https://([a-z0-9.-]+)/realms/modulinkr', binding)
        if not match:
            raise UpdateError('update_external_mcp_unprepared')
        plan = json.loads(external_command(staging, 'plan', MCP_UNIT, match.groups()))
        if host_target('server', IDENTITY_PROXY).read_text() != plan['proxy']:
            host_files[IDENTITY_PROXY] = (plan['proxy'].encode(), 0o644)
    if REGISTRATION_UNIT in installed:
        return ()
    if systemctl('show', REGISTRATION_UNIT, '--property=LoadState', '--value') != 'not-found':
        raise UpdateError('update_external_unit_conflict')
    return (REGISTRATION_UNIT,)


def external_plan(staging, units, files, host_files):
    binding = ('', '')
    sql = None
    if not units:
        return binding, sql
    if 'api/native_external.py' not in files:
        raise UpdateError('update_archive_incomplete')
    for unit in units:
        if systemctl('show', unit, '--property=LoadState', '--value') != 'not-found':
            raise UpdateError('update_external_unit_conflict')
        if unit != QUERY_UNIT:
            service_account(unit)
    if MQTT_UNIT in units:
        if not {'api/external_mqtt_service.py', 'api/external_mqtt_worker.py', 'consumer/modbus_command.py'} <= files:
            raise UpdateError('update_archive_incomplete')
        if (not os.access('/usr/sbin/mosquitto', os.X_OK)
                or not all((ETC / 'modulinkr' / name).is_file() for name in ('mqtt-mtls.enabled', 'mqtt-endpoint.json'))):
            raise UpdateError('update_external_mqtt_unprepared')
        api = safe_target(ETC / 'modulinkr/api.env')
        registries = re.findall(r'^MODULINKR_API_REGISTRY=(.*)$', api.read_text(), re.MULTILINE)
        if registries not in ([], ['/var/lib/modulinkr-api/identities.sqlite']):
            raise UpdateError('update_external_mqtt_unprepared')
        grp.getgrnam('mosquitto')
        key = ETC / 'mosquitto/certs/ca.key'
        if os.path.lexists(key):
            info = key.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid or info.st_mode & 0o077:
                raise UpdateError('update_external_mqtt_signing_key_unprotected')
        plan = json.loads(external_command(staging, 'plan', MQTT_UNIT, binding))
        for path, content in plan['policies'].items():
            name = Path(path).relative_to('/etc').as_posix()
            if name not in BROKER_OVERRIDES:
                raise UpdateError('update_host_file_invalid')
            host_files[name] = (content.encode(), 0o644)
    if MCP_UNIT in units:
        if not {'api/mcp_service.py', 'api/mcp_install.py', 'api/mcp_access.sql'} <= files:
            raise UpdateError('update_archive_incomplete')
        if not safe_target(BOOTSTRAP_OWNER).is_file():
            raise UpdateError('update_external_mcp_unprepared')
        owner = json.loads(BOOTSTRAP_OWNER.read_bytes())
        if not isinstance(owner, dict):
            raise UpdateError('update_external_mcp_unprepared')
        binding = owner.get('uid'), owner.get('host')
        if not all(isinstance(item, str) and item for item in binding):
            raise UpdateError('update_external_mcp_unprepared')
        env = host_target('server', MCP_ENV)
        api = safe_target(ETC / 'modulinkr/api.env')
        ports = re.findall(r'^MODULINKR_MCP_PORT=(.*)$', api.read_text(), re.MULTILINE)
        if (ports not in ([], ['8082']) or not (ETC / 'modulinkr-bootstrap/tls-ca.pem').is_file()
                or not host_target('server', IDENTITY_PROXY).is_file() or env.exists()):
            raise UpdateError('update_external_mcp_unprepared')
        if service_database('postgres', """SELECT EXISTS(SELECT FROM pg_roles WHERE rolname='modulinkr-mcp')
                            OR to_regnamespace('modulinkr_mcp') IS NOT NULL""") != 'f':
            raise UpdateError('update_external_mcp_conflict')
        plan = json.loads(external_command(staging, 'plan', MCP_UNIT, binding))
        host_files[IDENTITY_PROXY] = (plan['proxy'].encode(), 0o644)
        host_files[MCP_ENV] = (f'MODULINKR_API_DB_NAME={database_name()}\nMODULINKR_MCP_PORT=8082\n'
                               f'MODULINKR_MCP_DEPLOYMENT={binding[0]}\n'.encode(), 0o600)
        sql = plan['sql']
    return binding, sql


def host_target(component, relative):
    allowed = (NETWORK_RULE, *GATEWAY_ENV) if component == 'gateway' else (MCP_ENV, IDENTITY_PROXY, API_PROXY, *BROKER_OVERRIDES)
    if relative not in allowed:
        raise UpdateError('update_host_file_invalid')
    path = safe_target(ETC / relative, create_parent=relative in BROKER_OVERRIDES)
    if path.exists() and (path.stat().st_nlink != 1 or path.stat().st_gid != 0):
        raise UpdateError('update_runtime_file_untrusted')
    return path


def install_host_file(component, name, payload, mode):
    # El trabajador del Servidor hereda el grupo del socket de la API.
    with atomic_output(host_target(component, name), mode) as output:
        os.fchown(output.fileno(), 0, 0)
        output.write(payload)


def legacy_folder(name):
    return 'pi-' + name


def new_paths(content):
    for name in GATEWAY_FOLDERS:
        content = content.replace(os.fsencode(ROOT / legacy_folder(name)), os.fsencode(ROOT / name))
    return content


def gateway_layout_changes(boot, host_files):
    """Conserva las definiciones locales y cambia solo los destinos del programa."""
    scripts = {}
    for name in GATEWAY_FOLDERS:
        directory = ROOT / legacy_folder(name)
        protected_directory(directory)
        if os.path.lexists(ROOT / name) or not (directory / '.venv/bin/python').is_file():
            raise UpdateError('update_gateway_layout_unsupported')
        # Los lanzadores creados por venv guardan el intérprete con su ruta absoluta.
        for path in [directory / '.venv/pyvenv.cfg', *(directory / '.venv/bin').iterdir()]:
            if path.is_symlink() or not path.is_file():
                continue
            original = safe_target(path).read_bytes()
            if b'\x00' not in original and (changed := new_paths(original)) != original:
                scripts[path.relative_to(ROOT).as_posix()] = (changed, stat.S_IMODE(path.stat().st_mode))
    for name in (*GATEWAY_UNITS, *GATEWAY_PATH_UNITS, GATEWAY_VIEWER_DROP_IN):
        if not os.path.lexists(SYSTEMD_DIRECTORY / name):
            continue
        path = systemd_target(name)
        original = path.read_bytes()
        changed = new_paths(boot.get(name, original))
        if changed != original:
            boot[name] = changed
    if not {*GATEWAY_UNITS, RECOVERY_UNIT, 'modulinkr-package-update.service'} <= boot.keys():
        raise UpdateError('update_gateway_layout_unsupported')
    # Se valida antes de detener servicios. La recuperación debe funcionar desde ambas rutas.
    recovery_during_move(boot[RECOVERY_UNIT])
    for name in GATEWAY_ENV:
        if not os.path.lexists(ETC / name):
            continue
        path = host_target('gateway', name)
        original = path.read_bytes()
        # No se modifican valores de credenciales que pudieran contener texto similar.
        changed = b''.join(new_paths(line) if line.partition(b'=')[0] in
                           (b'MODULINKR_GUI_V2_DIST', b'MODULINKR_WEB_CERT', b'MODULINKR_WEB_KEY',
                            b'MODULINKR_VIEWER_TRUST_CERT') else line for line in original.splitlines(keepends=True))
        if changed != original:
            host_files[name] = (changed, stat.S_IMODE(path.stat().st_mode))
    return scripts


def recovery_during_move(body):
    # Si se reinicia entre los dos cambios de nombre, la recuperación necesita un intérprete que todavía exista.
    marker = b'ExecStart='
    command = b' -B /usr/local/libexec/modulinkr-updates/update_install.py gateway --recover'
    old = os.fsencode(ROOT / legacy_folder('web') / '.venv/bin/python')
    new = os.fsencode(ROOT / 'web/.venv/bin/python')
    temporary = marker + b"/bin/sh -ec 'if test -x " + new + b"; then exec " + new + command + b"; else exec " + old + command + b"; fi'"
    if temporary in body.splitlines():
        return body
    for path in (old, new):
        current = marker + path + command
        if current in body.splitlines():
            return body.replace(current, temporary, 1)
    raise UpdateError('update_gateway_layout_unsupported')


def move_gateway_folders(*, restoring):
    recovery = systemd_target(RECOVERY_UNIT)
    body = recovery.read_bytes()
    temporary = recovery_during_move(body)
    if temporary != body:
        write_bytes(recovery, temporary, stat.S_IMODE(recovery.stat().st_mode))
    for name in GATEWAY_FOLDERS:
        before, after = ROOT / legacy_folder(name), ROOT / name
        if restoring:
            before, after = after, before
            if not os.path.lexists(before) and after.is_dir():
                continue
        protected_directory(before)
        if os.path.lexists(after):
            raise UpdateError('update_gateway_layout_unsupported')
        before.rename(after)


def gateway_network_policy(files, staging):
    if not files & NETWORK_MODULES:
        return None
    if not NETWORK_MODULES <= files:
        raise UpdateError('update_archive_incomplete')
    user = systemctl('show', GATEWAY_UNITS[1], '--property=User', '--value')
    if not re.fullmatch('[a-z_][a-z0-9_-]*', user) or not pwd.getpwnam(user).pw_uid:
        raise UpdateError('update_gateway_layout_unsupported')
    target = host_target('gateway', NETWORK_RULE)
    operations = ('inspect', 'profile', 'prepare', 'activate', 'confirm', 'status', 'time-status', 'time-save')

    def rules(directory, actions):
        prefix = f'{user} ALL=(root) NOPASSWD: /usr/bin/python3 -I {directory}/network_config.py '
        return ''.join(prefix + action + '\n' for action in actions).encode()

    installed = ROOT / 'service'
    candidate = rules(installed, operations)
    if target.exists():
        previous = sorted(target.read_bytes().splitlines())
        known = (candidate, rules(installed, operations[:6]), rules('/usr/local/lib/modulinkr', operations[:6]))
        if version('gateway') == '0.65.23':
            legacy = ROOT / legacy_folder('service')
            known += (rules(legacy, operations), rules(legacy, operations[:6]))
        if not any(previous == sorted(policy.splitlines()) for policy in known):
            raise UpdateError('update_gateway_network_policy_unknown')
    run('/usr/bin/python3', '-IB', '-c', 'import dbus', capture_output=True)
    check = staging / 'network.sudoers'
    write_bytes(check, candidate, 0o440)
    run('/usr/sbin/visudo', '-cf', str(check), capture_output=True)
    return candidate


def gateway_boot_migration():
    changes = {}
    legacy = b'\nAfter=multi-user.target\nWants=network-online.target\n'
    for name in GATEWAY_UNITS:
        if not os.path.lexists(SYSTEMD_DIRECTORY / name):
            continue
        path = systemd_target(name)
        content = path.read_bytes()
        if (content.startswith(b'[Unit]\n# Generado por el instalador de ModuLinkr.')
                and legacy in content.partition(b'\n[Service]')[0]):
            changes[name] = content.replace(legacy, b'\nAfter=network-online.target\nWants=network-online.target\n', 1)
    return changes


def gateway_viewer_migration(files):
    if 'web/container_viewer.py' not in files:
        return None
    path = ROOT / 'web/.venv/bin'
    command = systemctl('show', GATEWAY_UNITS[1], '--property=ExecStart', '--value')
    if version('gateway') == '0.65.23':
        command = new_paths(os.fsencode(command)).decode()
    legacy = f'argv[]={path}/uvicorn web_service:app --host 0.0.0.0 '
    if f'path={path}/uvicorn ' in command and legacy in command:
        return f'[Service]\nExecStart=\nExecStart={path}/python -m container_viewer\n'.encode()
    if f'path={path}/python ' in command and f'argv[]={path}/python -m container_viewer ' in command:
        return None
    raise UpdateError('update_gateway_layout_unsupported')


def database_name():
    match = re.search(r'^MODULINKR_API_DB_NAME=([A-Za-z_][A-Za-z0-9_]{0,62})$',
                      Path('/etc/modulinkr/api.env').read_text(), re.MULTILINE)
    if not match:
        raise UpdateError('update_database_name_invalid')
    return match[1]


def backup_database(transaction, digest, name):
    backup = STATE / f'postgres-{digest}-{time.time_ns()}.dump'
    with atomic_output(backup) as stream:
        run('/usr/sbin/runuser', '-u', 'postgres', '--', '/usr/bin/pg_dump', '--format=custom',
            '--dbname', name, stdout=stream, timeout=1800)
    run('/usr/bin/pg_restore', '--list', str(backup), stdout=subprocess.DEVNULL)
    write_bytes(transaction.directory / 'database-backup', str(backup).encode())


def check_schema(staging):
    expected = [path.name + '|' + hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted((staging / 'db/migrations').glob('*.sql'))]
    actual = service_database('postgres', 'SELECT filename, checksum FROM public.schema_migrations ORDER BY filename')
    if not expected or actual.splitlines() != expected:
        raise UpdateError('update_database_review_required')


@contextmanager
def permission_store():
    # La transición solo admite el almacén local de la API. Se excluyen enlaces y bases compartidas.
    info = USER_STORE.lstat()
    if (USER_STORE.resolve() != USER_STORE or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_mode & 0o077 or info.st_uid != pwd.getpwnam('modulinkr-api').pw_uid):
        raise UpdateError('update_runtime_file_untrusted')
    with closing(sqlite3.connect(USER_STORE.as_uri() + '?mode=rw', uri=True)) as db, db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('BEGIN IMMEDIATE')
        yield db


def save_permissions(transaction):
    # La primera apertura migra los perfiles y las excepciones. El resto de los datos se conserva en su sitio.
    with permission_store() as db:
        row = db.execute('SELECT revision,profiles FROM management_state WHERE id=1').fetchone()
        if not row or db.execute("SELECT 1 FROM sqlite_master WHERE name IN "
                                 "('permission_catalog','gateway_install_grants')").fetchone():
            raise UpdateError('update_database_review_required')
        saved = dict(revision=row[0], profiles=row[1],
                     overrides=db.execute('SELECT overrides,subject FROM user_metadata').fetchall())
        write_bytes(transaction.directory / 'permissions.json', canonical(saved), 0o600)


def restore_permissions(transaction):
    snapshot = transaction.directory / 'permissions.json'
    if not snapshot.is_file():
        return
    saved = json.loads(snapshot.read_bytes())
    with permission_store() as db:
        current = db.execute('SELECT revision FROM management_state WHERE id=1').fetchone()
        # La creación de las tablas precede a la transacción que migra los perfiles.
        migrated = (db.execute("SELECT 1 FROM sqlite_master WHERE name='permission_catalog'").fetchone()
                    and db.execute('SELECT 1 FROM permission_catalog').fetchone())
        subjects = {row[0] for row in db.execute('SELECT subject FROM user_metadata')}
        if (not current or current[0] != saved['revision'] + int(bool(migrated))
                or subjects != {row[1] for row in saved['overrides']}):
            raise UpdateError('update_database_review_required')
        if migrated:
            db.execute('UPDATE management_state SET revision=?,profiles=? WHERE id=1', (saved['revision'], saved['profiles']))
            db.executemany('UPDATE user_metadata SET overrides=? WHERE subject=?', saved['overrides'])
        db.execute('DROP TABLE IF EXISTS gateway_install_grants')
        db.execute('DROP TABLE IF EXISTS permission_catalog')


def migrate(staging, transaction, digest):
    name = database_name()
    backup_database(transaction, digest, name)
    transaction.status('migrating')
    script = staging / 'db/apply_migrations.sh'
    run('/bin/bash', str(script), '--db', name, timeout=1800,
        env={'PATH': '/usr/sbin:/usr/bin:/bin', 'MODULINKR_PSQL': '/usr/sbin/runuser -u postgres -- /usr/bin/psql'})


def apply(component, catalog, source, digest):
    with locked_server_backup() if component == 'server' else nullcontext():
        return _apply(component, catalog, source, digest)


def _apply(component, catalog, source, digest):
    transaction = Transaction(component, digest=digest)
    package = catalog.data['packages'].get(component)
    if not package or package['sha256'] != digest:
        raise UpdateError('update_package_changed')
    transaction.restore()
    if component == 'server' and (STATE / DATABASE_REVIEW).is_file():
        raise UpdateError('update_database_review_required')
    previous = version(component)
    transition = previous == '0.65.23' and package['version'] == '1.1.0'
    move_gateway = transition and component == 'gateway'
    if previous and (not version_number(previous) or version_number(previous) >= version_number(package['version'])):
        raise UpdateError('update_package_older')
    if transaction.directory.is_dir():
        shutil.rmtree(transaction.directory)
    transaction.directory.mkdir(mode=0o700)
    transaction.status('preparing', package['version'])
    if component == 'gateway':
        check_native(package, ROOT, STATE, GATEWAY_BUFFER)
    artifact = transaction.directory / package['asset']
    with input_file(source, package['size']) as stream:
        download_verified(iter(lambda: stream.read(128 * 1024), b''), package, artifact)
    staging = transaction.directory / 'new'
    files = extract(component, artifact, staging, unpacked_size=package.get('unpacked_size'),
                    file_count=package.get('file_count'))
    require_runtime(component, 'native', staging)
    files.remove(RUNTIME_MANIFEST)
    if component == 'server' and SERVER_BACKUP_CAPTURE in files and not enrolled_backup_capture(staging / SERVER_BACKUP_CAPTURE):
        files.remove(SERVER_BACKUP_CAPTURE)
    units = GATEWAY_UNITS if component == 'gateway' else SERVER_UNITS
    tls_files = SERVER_TLS_HELPERS | {SERVER_TLS_PACKAGE}
    install_tls = component == 'server' and bool(files & tls_files)
    if install_tls and not tls_files <= files:
        raise UpdateError('update_archive_incomplete')
    start_on_install = ()
    enable_on_install = ()
    systemd_files = ()
    host_files = {}
    viewer_override = None
    boot_changes = {}
    if install_tls:
        systemd_files = (SERVER_TLS_UNIT, SERVER_TLS_DROP_IN)
        if systemctl('show', SERVER_TLS_UNIT, '--property=ActiveState', '--value') == 'active':
            units = (*units, SERVER_TLS_UNIT)
        else:
            start_on_install = (SERVER_TLS_UNIT,)
        if systemctl('show', SERVER_TLS_UNIT, '--property=UnitFileState', '--value') != 'enabled':
            enable_on_install = (SERVER_TLS_UNIT,)
    installed_optional = ()
    installed_core = ()
    missing = ()
    introduced = ()
    query_package = False
    recovery_files = ()
    if component == 'server':
        installed_optional = tuple(unit for unit in SERVER_OPTIONAL_UNITS
                                   if 'systemd/' + unit in files and systemd_target(unit).is_file())
        missing = tuple(unit for unit in EXTERNAL_ACCOUNTS
                        if 'systemd/' + unit in files and unit not in installed_optional)
        query_package = 'systemd/' + QUERY_UNIT in files
        if query_package:
            query_preflight(staging, files)
        if transition:
            # El retorno automático solo es posible si PostgreSQL no necesita cambiar.
            if missing or query_package and not query_schema_present(missing):
                raise UpdateError('update_database_review_required')
            check_schema(staging)
        if any('systemd/' + unit in files for unit in EXTERNAL_ACCOUNTS):
            private_api_plan(staging, files, host_files)
        binding, sql = external_plan(staging, missing, files, host_files)
        introduced = missing + registration_plan(staging, files, installed_optional, host_files)
        start_on_install += introduced
        enable_on_install += introduced
        for unit in introduced:
            drop_in = unit + '.d/package-recovery.conf'
            if any((SYSTEMD_DIRECTORY / (unit + '.d')).glob('*.conf')):
                raise UpdateError('update_external_unit_conflict')
            recovery_files += (drop_in,)
        if QUERY_UNIT in installed_optional and not os.path.lexists(SYSTEMD_DIRECTORY / QUERY_RECOVERY):
            recovery_files += (QUERY_RECOVERY,)
        systemd_files += introduced + recovery_files
        installed_core = tuple(unit for unit in SERVER_CORE_UNITS if 'systemd/' + unit in files)
        systemd_files += installed_core + installed_optional
        units += tuple(unit for unit in installed_optional
                       if systemctl('show', unit, '--property=ActiveState', '--value') == 'active')
    if component == 'gateway':
        units += tuple(unit for unit in (BACNET_UNIT, DIAGNOSTICS_UNIT)
                       if systemctl('show', unit, '--property=ActiveState', '--value') == 'active')
        for unit in units:
            workdir = 'web' if unit == GATEWAY_UNITS[1] else 'service'
            if move_gateway:
                workdir = legacy_folder(workdir)
            if systemctl('show', unit, '--property=WorkingDirectory', '--value') != str(ROOT / workdir):
                raise UpdateError('update_gateway_layout_unsupported')
        rule = gateway_network_policy(files, staging)
        if rule is not None:
            host_files[NETWORK_RULE] = (rule, 0o440)
        viewer_override = gateway_viewer_migration(files)
        if viewer_override is not None:
            systemd_files = (GATEWAY_VIEWER_DROP_IN,)
        boot_changes = gateway_boot_migration()
        if move_gateway:
            scripts = gateway_layout_changes(boot_changes, host_files)
        systemd_files = tuple(dict.fromkeys((*systemd_files, *boot_changes)))
    for unit in units:
        if systemctl('is-active', unit) != 'active':
            raise UpdateError('update_service_unavailable')
    installed = VERSION_DIRECTORY + '/' + component
    runtime_files = {
        name: 'server-tls/' + name if install_tls and name in SERVER_TLS_HELPERS else name
        for name in files
        if (name in SERVER_BACKUP_MIGRATIONS or not name.startswith(('db/', 'compose/')))
        and name not in {SERVER_TLS_PACKAGE, 'container_runtime.py', *SERVER_CORE_PACKAGES, *SERVER_OPTIONAL_PACKAGES}
    }
    backup_files = set(runtime_files.values())
    if move_gateway:
        backup_files = {legacy_folder(path) for path in backup_files} | scripts.keys()
    transaction.backup(backup_files | {installed}, units, package['version'], move_gateway=move_gateway,
                       systemd_files=systemd_files, start_on_install=start_on_install,
                       enable_on_install=enable_on_install, host_files=host_files)
    if component == 'gateway' and 'unpacked_size' in package:
        try:
            check_activation(ROOT, staging, runtime_files, GATEWAY_BUFFER)
        except (OSError, UpdateError):
            # Aún no se ha detenido ningún servicio ni modificado la instalación.
            shutil.rmtree(transaction.directory)
            raise
    try:
        transaction.status('installing', package['version'])
        systemctl('stop', *units)
        if move_gateway:
            move_gateway_folders(restoring=False)
            for name, (payload, mode) in scripts.items():
                write_bytes(safe_target(ROOT / name.removeprefix('pi-')), payload, mode)
        if component == 'server':
            if MQTT_UNIT in missing:
                require_mqtt_disabled()
            if query_package:
                present = query_schema_present(missing)
            accounts = missing + ((QUERY_UNIT,) if QUERY_UNIT in installed_optional else ())
            ensure_accounts(accounts, transaction)
            if query_package:
                prepare_query_state(transaction)
            if API_PROXY in host_files:
                install_host_file(component, API_PROXY, *host_files[API_PROXY])
                run('/usr/sbin/nginx', '-t', capture_output=True)
            if transition:
                save_permissions(transaction)
            else:
                migrate(staging, transaction, digest)
            if query_package:
                prepare_query_database(staging, present)
        for source, relative in sorted(runtime_files.items()):
            target = safe_target(ROOT / relative, create_parent=True)
            mode = 0o755 if source == SERVER_BACKUP_CAPTURE else 0o644
            if install_tls and source in SERVER_TLS_HELPERS:
                mode = 0o600
            with (staging / source).open('rb') as old, atomic_output(target, mode) as new:
                shutil.copyfileobj(old, new)
        for name, (payload, mode) in host_files.items():
            if name != API_PROXY:
                install_host_file(component, name, payload, mode)
        if missing:
            reload_policies(host_files.keys() & set(BROKER_OVERRIDES))
            if MCP_UNIT in missing:
                run('/usr/sbin/runuser', '-u', 'modulinkr-mcp', '--', sys.executable, '-EBs',
                    '-c', 'import api.mcp_service', cwd=ROOT, capture_output=True)
                service_database('postgres', sql)
                if service_database('modulinkr-mcp', 'SELECT deployment,enabled FROM modulinkr_mcp.service') != binding[0] + '|f':
                    raise UpdateError('update_external_mcp_not_disabled')
        for drop_in in recovery_files:
            write_bytes(systemd_target(drop_in), SERVER_RECOVERY, 0o644)
        for unit in installed_core + installed_optional + introduced:
            write_bytes(systemd_target(unit), (staging / 'systemd' / unit).read_bytes(), 0o644)
        if install_tls:
            write_bytes(systemd_target(SERVER_TLS_UNIT, create_parent=True), (staging / SERVER_TLS_PACKAGE).read_bytes(), 0o644)
            write_bytes(systemd_target(SERVER_TLS_DROP_IN, create_parent=True), SERVER_RECOVERY, 0o644)
        if installed_optional or installed_core or install_tls or introduced:
            systemctl('daemon-reload')
            if enable_on_install:
                systemctl('enable', *enable_on_install)
        for name, content in boot_changes.items():
            path = systemd_target(name)
            write_bytes(path, content, stat.S_IMODE(path.stat().st_mode))
        if viewer_override is not None:
            write_bytes(systemd_target(GATEWAY_VIEWER_DROP_IN, create_parent=True), viewer_override, 0o644)
        if boot_changes or viewer_override is not None:
            systemctl('daemon-reload')
            if viewer_override is not None and gateway_viewer_migration(files) is not None:
                raise UpdateError('update_gateway_layout_unsupported')
        started_at = time.time()
        installed_units = (*units, *start_on_install)
        systemctl('start', *installed_units)
        transaction.status('checking_boot', package['version'])
        healthy(installed_units, started_at)
        for unit in missing:
            if unit != QUERY_UNIT:
                external_command(ROOT, 'check', unit, binding)
        if QUERY_UNIT in installed_units:
            verify_query_service(started_at, missing)
        proxies = host_files.keys() & {API_PROXY, IDENTITY_PROXY}
        if proxies:
            reload_policies(proxies)
        if component == 'gateway':
            try:
                if move_gateway:
                    for unit in installed_units:
                        expected = 'web' if unit == GATEWAY_UNITS[1] else 'service'
                        if systemctl('show', unit, '--property=WorkingDirectory', '--value') != str(ROOT / expected):
                            raise UpdateError('update_gateway_layout_unsupported')
                verify_viewer_build(staging / 'web/frontend/dist')
            except ViewerBuildError as error:
                print(f'event=updates.viewer_check_failed code={error}', flush=True)
                raise UpdateError('update_health_check_failed') from error
        write_bytes(ROOT / installed, package['version'].encode(), 0o644)
        if component == 'gateway':
            previous_directory = STATE / 'previous-gateway'
            if previous_directory.exists():
                shutil.rmtree(previous_directory)
            artifact.unlink()
            shutil.rmtree(staging)
            transaction.directory.rename(previous_directory)
        else:
            transaction.journal.unlink()
            shutil.rmtree(transaction.directory)
        transaction.status('completed', package['version'])
    except BaseException:
        transaction.restore()
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('component', choices=('gateway', 'server'))
    parser.add_argument('--sha256')
    parser.add_argument('--release', type=Path)
    parser.add_argument('--commit')
    parser.add_argument('--scheduled-at', type=int)
    parser.add_argument('--download-only', action='store_true')
    parser.add_argument('--recover', action='store_true')
    parser.add_argument('--restore-previous', action='store_true')
    parser.add_argument('--describe', action='store_true')
    args = parser.parse_args()
    if args.release is not None or args.commit is not None:
        if (not args.release or not args.commit or not args.sha256 or args.scheduled_at is not None
                or args.download_only or args.describe or args.recover or args.restore_previous):
            raise SystemExit('update_request_invalid')
    if args.scheduled_at is not None and (args.component != 'server' or args.download_only or args.describe
                                          or args.recover or args.restore_previous or args.scheduled_at <= 0
                                          or args.scheduled_at % 60):
        raise SystemExit('update_request_invalid')
    if os.geteuid() != 0:
        raise SystemExit('update_root_required')
    STATE.mkdir(mode=0o755, exist_ok=True)
    protected_directory(STATE)
    protected_directory(ROOT)
    with (STATE / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        transaction = Transaction(args.component, action='download' if args.download_only else 'install', digest=args.sha256)
        if args.recover:
            guard = locked_server_backup() if args.component == 'server' and transaction.journal.is_file() else nullcontext()
            with guard:
                transaction.restore(boot=True)
            return
        started = time.time()
        try:
            if args.describe:
                if args.component != 'server':
                    raise UpdateError('update_request_invalid')
                catalog = server_catalog()
                package = catalog.data['packages'].get('server') if catalog else None
                print(canonical({'installed': version('server'), 'available': package}).decode())
                return
            if args.restore_previous:
                previous = STATE / 'previous-gateway'
                if args.component != 'gateway' or transaction.journal.exists() or not previous.is_dir():
                    raise UpdateError('update_previous_unavailable')
                if transaction.directory.exists():
                    shutil.rmtree(transaction.directory)
                previous.rename(transaction.directory)
                transaction.restore()
                shutil.rmtree(transaction.directory)
                return
            if args.download_only:
                if args.component != 'server' or not matched(DIGEST, args.sha256):
                    raise UpdateError('update_request_invalid')
                prepare_server(args.sha256, transaction)
                return
            if args.release:
                catalog, source, digest = direct_input(args.component, args.release, args.commit)
                if digest != args.sha256:
                    raise UpdateError('update_package_changed')
            elif args.component == 'gateway':
                catalog, source, digest = gateway_input(transaction)
            else:
                if (STATE / DATABASE_REVIEW).is_file():
                    raise UpdateError('update_database_review_required')
                digest = args.sha256
                if not matched(DIGEST, digest):
                    raise UpdateError('update_request_invalid')
                check_install_minute(args.scheduled_at)
                catalog, source = server_input(digest)
                package = catalog.data['packages'].get('server')
                if package and unsatisfied(package, {}):
                    raise UpdateError('update_server_requires_gateway')
            check_install_minute(transaction.scheduled_at if args.component == 'gateway' else args.scheduled_at)
            apply(args.component, catalog, source, digest)
        except (UpdateError, OSError, ValueError, tarfile.TarError, subprocess.SubprocessError,
                sqlite3.Error, httpx.HTTPError, KeyError) as error:
            if transaction.journal.is_file():
                transaction.status('recovery_required', code='update_recovery_incomplete')
            else:
                status = json.loads(transaction.status_path.read_bytes()) if transaction.status_path.is_file() else {}
                if status.get('updated_at', 0) < started or status.get('phase') not in {'rolled_back', 'recovery_required'}:
                    transaction.status('failed', code=str(error) if isinstance(error, UpdateError) else 'update_install_failed',
                                       space=error.space if isinstance(error, SpaceRequired) else None)
            raise SystemExit(1) from None


if __name__ == '__main__':
    main()
