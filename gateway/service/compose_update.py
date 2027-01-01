"""Aplica un paquete firmado como una imagen local de Compose."""

import base64
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

import update_handoff
from update_catalog import UpdateError, atomic_output, canonical, installer_policy, require_engine, version_number, write_bytes
from update_install import SERVER_BACKUP_CAPTURE, enrolled_backup_capture, extract, input_file, locked_server_backup, safe_target
from update_space import reading_reserve, require_space


IMAGE_ID = re.compile(r'sha256:[0-9a-f]{64}\Z')
LOCAL_TAG = re.compile(r'modulinkr/(?:gateway|server):[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}\Z')
CONTAINER_ID = re.compile(r'[0-9a-f]{64}\Z')
PRIMARY = {'gateway': 'gateway', 'server': 'api'}
BLUEPRINT_FILES = ('compose.yml', 'compose.updates.yml')
BLUEPRINT_ID = re.compile('[0-9a-f]{64}')
ACTIVE_BLUEPRINT = object()
APP_ROOT = '/opt/modulinkr'
BACKUP_RUNNER_MEMBER = 'server-backup/backup_restore.py'
BACKUP_RUNNER = Path(APP_ROOT) / BACKUP_RUNNER_MEMBER
BACKUP_CAPTURE = Path(APP_ROOT) / SERVER_BACKUP_CAPTURE
BACKUP_RUNNER_LIMIT = 512 * 1024
READ_VERSION = '''
import os
import stat
import sys
for path in sys.argv[1:]:
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as file:
            info = os.fstat(file.fileno())
            if info.st_uid or info.st_mode & 0o022 or not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 128:
                continue
            value = file.read(129).decode('ascii').strip()
            if value and not any(character.isspace() for character in value):
                print(value)
    except (OSError, ValueError):
        pass
'''
CHECK_VIEWER = '''
from http.client import HTTPSConnection
from ssl import _create_unverified_context
from pathlib import Path
import sys
sys.path.insert(0, '/opt/modulinkr/service')
from verify_viewer_build import verify_viewer_build
verify_viewer_build(Path('/opt/modulinkr/web/frontend/dist'),
                    connection_factory=lambda: HTTPSConnection(
                        '127.0.0.1', 8443, timeout=3, context=_create_unverified_context()))
'''
# La actualización sustituye código. Las cuentas, los módulos de la imagen y la
# configuración protegida de cada volumen se preparan en la instalación completa.
CHECK_SERVER_RUNTIME = '''
import grp
import os
from pathlib import Path
import pwd

import asyncssh
import mcp
import psycopg2
from paho.mqtt.client import CallbackAPIVersion

broker = pwd.getpwnam('modulinkr-external')
if grp.getgrnam('mosquitto').gr_gid not in os.getgrouplist(broker.pw_name, broker.pw_gid):
    raise SystemExit(1)
proxy = Path('/etc/modulinkr/nginx.conf').read_text()
pwd.getpwnam('modulinkr-mcp')
if (not Path('/etc/modulinkr/mcp-deployment').is_file() or 'location = /mcp {' not in proxy
        or 'location = /.well-known/oauth-protected-resource/mcp {' not in proxy):
    raise SystemExit(1)
if '/api/v1/external-mqtt/settings' not in proxy or 'external-(mqtt|database)/clients/' not in proxy:
    raise SystemExit(1)
query = pwd.getpwnam('modulinkr-query')
os.setgroups([])
os.setgid(query.pw_gid)
os.setuid(query.pw_uid)
if not os.access('/var/lib/modulinkr/query', os.W_OK | os.X_OK):
    raise SystemExit(1)
with psycopg2.connect(dbname='modulinkr', host='/var/run/postgresql', user=query.pw_name,
                      connect_timeout=3, options='-c statement_timeout=3000') as db:
    with db.cursor() as cur:
        cur.execute('SELECT client_id, fingerprint, role_id FROM modulinkr_queries.clients LIMIT 0')
        cur.execute('SELECT updated_at FROM modulinkr_queries.health LIMIT 0')
'''
CHECK_API = '''
import urllib.error
import urllib.request
try:
    urllib.request.urlopen('http://127.0.0.1:8081/api/v1/updates/catalog', timeout=3)
except urllib.error.HTTPError as error:
    raise SystemExit(0 if error.code in (401, 403) else 1)
raise SystemExit(1)
'''


def runner_record(path, *, installed=False, candidate_mode=0o644):
    try:
        if installed:
            safe_target(path)
        with input_file(path, BACKUP_RUNNER_LIMIT) as stream:
            info = os.fstat(stream.fileno())
            mode = stat.S_IMODE(info.st_mode)
            if installed and (info.st_uid != os.geteuid() or info.st_nlink != 1 or mode & 0o7022):
                raise UpdateError('update_runtime_file_untrusted')
            content = stream.read(BACKUP_RUNNER_LIMIT + 1)
            if len(content) != info.st_size:
                raise UpdateError('update_runtime_file_untrusted')
    except FileNotFoundError:
        return None
    return {'contents': base64.b64encode(content).decode('ascii'), 'sha256': hashlib.sha256(content).hexdigest(),
            'mode': mode if installed else candidate_mode}


def runner_contents(record):
    if (not isinstance(record, dict) or set(record) != {'contents', 'sha256', 'mode'}
            or not isinstance(record['contents'], str) or len(record['contents']) > (BACKUP_RUNNER_LIMIT + 2) // 3 * 4
            or type(record['mode']) is not int or not 0 <= record['mode'] <= 0o777 or record['mode'] & 0o022):
        raise UpdateError('update_recovery_incomplete')
    content = base64.b64decode(record['contents'], validate=True)
    if not 0 < len(content) <= BACKUP_RUNNER_LIMIT or hashlib.sha256(content).hexdigest() != record['sha256']:
        raise UpdateError('update_recovery_incomplete')
    return content


def sync_runner_parent(path):
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


class ComposeUpdate:
    def __init__(self, component, compose, state, *, docker='docker', execute=subprocess.run):
        if component not in ('server', 'gateway'):
            raise ValueError('update_component_invalid')
        self.component = component
        self.policy = installer_policy(component)
        self.compose = tuple(compose)
        self.state = Path(state)
        self.docker = docker
        self.execute = execute
        self.journal = self.state / 'transaction.json'
        self.version = self.state / 'installed-version'
        self.blueprint_version = self.state / 'compose-blueprint'

    def run(self, command, *, timeout=90, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE):
        return self.execute(command, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE,
                            check=True, timeout=timeout).stdout

    def current_blueprint(self):
        try:
            identifier = self.blueprint_version.read_text().strip()
        except FileNotFoundError:
            return None
        if not BLUEPRINT_ID.fullmatch(identifier):
            raise UpdateError('update_compose_layout_unsupported')
        return identifier

    def compose_arguments(self, identifier):
        if identifier is None:
            return self.compose
        if not isinstance(identifier, str) or not BLUEPRINT_ID.fullmatch(identifier):
            raise UpdateError('update_compose_layout_unsupported')
        files = self.state / 'blueprints' / identifier
        arguments = list(self.compose)
        positions = [index + 1 for index, argument in enumerate(arguments[:-1]) if argument == '--file']
        if not positions or not all((files / name).is_file() for name in BLUEPRINT_FILES):
            raise UpdateError('update_compose_layout_unsupported')
        tail = next((index for index in positions[1:] if Path(arguments[index]).name == 'compose.updates.yml'), None)
        arguments[positions[0]] = str(files / BLUEPRINT_FILES[0])
        if tail is None:
            arguments.extend(('--file', str(files / BLUEPRINT_FILES[1])))
        else:
            arguments[tail] = str(files / BLUEPRINT_FILES[1])
        return arguments

    def run_compose(self, *arguments, blueprint=ACTIVE_BLUEPRINT, **kwargs):
        identifier = self.current_blueprint() if blueprint is ACTIVE_BLUEPRINT else blueprint
        return self.run([self.docker, 'compose', *self.compose_arguments(identifier), *arguments], **kwargs)

    def store_blueprint(self, directory):
        paths = [directory / name for name in BLUEPRINT_FILES]
        if not any(path.is_file() for path in paths):
            return None
        if not all(path.is_file() for path in paths):
            raise UpdateError('update_archive_incomplete')
        origin = directory / 'compose.ai-origin.yml'
        if self.component == 'gateway' and origin.is_file():
            paths.append(origin)
        data = [path.read_bytes() for path in paths]
        identifier = hashlib.sha256(b''.join(hashlib.sha256(value).digest() for value in data)).hexdigest()
        target = self.state / 'blueprints' / identifier
        target.mkdir(parents=True, mode=0o700, exist_ok=True)
        for path, value in zip(paths, data):
            write_bytes(target / path.name, value)
        return identifier

    def set_blueprint(self, identifier):
        if identifier is None:
            self.blueprint_version.unlink(missing_ok=True)
        else:
            write_bytes(self.blueprint_version, identifier.encode())

    def candidate_services(self, identifier, current):
        if identifier is None:
            return current
        configured = self.run_compose('config', '--services', blueprint=identifier).decode().split()
        required = {*current, *self.policy.ADDED_SERVICES}
        if not required.issubset(configured):
            raise UpdateError('update_compose_layout_unsupported')
        return [service for service in self.policy.COMPOSE_SERVICES if service in required]

    def descriptor(self, container):
        output = self.run([self.docker, 'container', 'inspect', '--format',
                           '{{.Config.Image}} {{.Image}}', container]).decode().strip()
        tag, _, image = output.partition(' ')
        if (not LOCAL_TAG.fullmatch(tag) or not tag.startswith(f'modulinkr/{self.component}:')
                or tag.endswith(':previous') or not IMAGE_ID.fullmatch(image)):
            raise UpdateError('update_compose_image_invalid')
        return tag, image

    def live(self):
        services = self.run_compose('ps', '--status', 'running', '--services').decode().split()
        active = [service for service in self.policy.COMPOSE_SERVICES if service in services]
        if PRIMARY[self.component] not in active:
            raise UpdateError('update_service_unavailable')
        tags = set()
        for service in active:
            containers = self.run_compose('ps', '--quiet', service).decode().split()
            if len(containers) != 1:
                raise UpdateError('update_compose_layout_unsupported')
            tags.add(self.descriptor(containers[0]))
        if len(tags) != 1:
            raise UpdateError('update_compose_layout_unsupported')
        tag, image = tags.pop()
        return tag, image, active

    def stored_version(self):
        try:
            value = self.version.read_text().strip()
        except OSError:
            return None
        return value if version_number(value) else None

    def active_version(self):
        paths = [f'{APP_ROOT}/update-versions/{self.component}']
        python = 'python'
        if self.component == 'server':
            paths.append('/var/lib/modulinkr/server-version')
            python = f'{APP_ROOT}/.venv/bin/python'
        try:
            output = self.run_compose('exec', '-T', PRIMARY[self.component], python, '-I', '-c', READ_VERSION,
                                      *paths, timeout=2).decode()
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        return next((value for value in output.splitlines() if version_number(value)), None)

    def verify_version(self, expected):
        if self.active_version() != expected:
            raise UpdateError('update_health_check_failed')

    def finish(self, version):
        write_bytes(self.version, version.encode())
        self.journal.unlink()

    @staticmethod
    def publish_backup_file(path, records, *, rollback):
        candidate, previous = records['candidate'], records['previous']
        candidate_bytes = runner_contents(candidate)
        previous_bytes = runner_contents(previous) if previous is not None else None
        wanted, other = (previous, candidate) if rollback else (candidate, previous)
        current = runner_record(path, installed=True)
        if current == wanted:
            if path.parent.is_dir():
                sync_runner_parent(path)
            return
        if current != other:
            raise UpdateError('update_runtime_file_untrusted')
        if wanted is not None:
            write_bytes(safe_target(path, create_parent=True), previous_bytes if rollback else candidate_bytes, wanted['mode'])
        else:
            path.unlink()
            sync_runner_parent(path)

    def publish_backup_files(self, transaction, *, rollback=False):
        if self.component != 'server':
            return
        files = (('backup_runner', BACKUP_RUNNER), ('backup_capture', BACKUP_CAPTURE))
        for name, path in reversed(files) if rollback else files:
            if name in transaction:
                self.publish_backup_file(path, transaction[name], rollback=rollback)

    def check_gateway_space(self, package, *, download=None, activating=False):
        if self.component != 'gateway' or 'unpacked_size' not in package:
            return
        container = self.run_compose('ps', '--quiet', 'gateway').decode().strip()
        if not CONTAINER_ID.fullmatch(container):
            raise UpdateError('update_compose_layout_unsupported')
        mounts = json.loads(self.run([self.docker, 'container', 'inspect', '--format', '{{json .Mounts}}', container]))
        data = [Path(m['Source']) for m in mounts if m.get('Type') == 'volume'
                and m.get('Destination') == '/var/lib/modulinkr-data']
        if len(data) != 1 or not data[0].is_absolute() or data[0].resolve(strict=True) != data[0]:
            raise UpdateError('update_compose_layout_unsupported')
        database = data[0] / 'modulinkr_buffer.db'
        reserve = (database, reading_reserve(database))
        if activating:
            # La nueva imagen y la anterior ya coexisten en el almacenamiento de Docker.
            require_space(reserve)
            return
        docker = Path(self.run([self.docker, 'info', '--format', '{{.DockerRootDir}}']).decode().strip())
        if not docker.is_absolute() or not docker.is_dir():
            raise UpdateError('update_space_unavailable')
        size, count = package['unpacked_size'], package['file_count']
        # La capa de escritura del contenedor y la nueva capa de la imagen coinciden al confirmar.
        require_space((download, package['size'] if download else 0),
                      (self.state, package['size'] + size, count + 1), (docker, 2 * size, 2 * count), reserve)

    def build(self, source, package, base, stage):
        runtime = stage / 'runtime'
        extract(self.component, source, runtime, unpacked_size=package.get('unpacked_size'),
                file_count=package.get('file_count'))
        require_engine(self.component, 'compose', runtime)
        capture = runtime / SERVER_BACKUP_CAPTURE
        if self.component == 'server' and capture.is_file():
            capture.rename(stage / capture.name)
        layout = runtime / 'compose'
        if layout.is_dir():
            layout.rename(stage / 'compose')
        units = runtime / 'systemd'
        if units.is_dir():
            shutil.rmtree(units)
        version = runtime / 'update-versions' / self.component
        version.parent.mkdir()
        version.write_text(package['version'] + '\n')
        # Docker conserva los modos al copiar. Los servicios de la imagen ejecutan el código con usuarios propios.
        for directory, _, filenames in os.walk(runtime):
            path = Path(directory)
            path.chmod(0o755)
            for filename in filenames:
                (path / filename).chmod(0o644)
        container = self.run([self.docker, 'container', 'create', '--pull', 'never', '--network', 'none', base]).decode().strip()
        if not CONTAINER_ID.fullmatch(container):
            raise UpdateError('update_compose_container_invalid')
        try:
            self.run([self.docker, 'container', 'cp', str(runtime) + '/.', f'{container}:{APP_ROOT}/'], timeout=240)
            entrypoint = stage / 'compose/container-entrypoint.sh'
            if self.component == 'gateway' and entrypoint.is_file():
                entrypoint.chmod(0o755)
                self.run([self.docker, 'container', 'cp', str(entrypoint),
                          f'{container}:/usr/local/bin/modulinkr-gateway'], timeout=240)
            image = self.run([self.docker, 'container', 'commit', container], timeout=240).decode().strip()
            if not IMAGE_ID.fullmatch(image):
                raise UpdateError('update_compose_image_invalid')
            return image
        finally:
            self.run([self.docker, 'container', 'rm', container])

    def up(self, services):
        self.run_compose('up', '--force-recreate', '--no-build', '--pull', 'never', '--wait',
                         '--wait-timeout', '1200', *services, timeout=1230)

    def verify(self, tag, image, services, *, viewer_build=True):
        observed_tag, observed, running = self.live()
        if observed_tag != tag or observed != image or running != services:
            raise UpdateError('update_health_check_failed')
        if self.component == 'gateway':
            if viewer_build:
                self.run_compose('exec', '-T', 'gateway', 'python', '-I', '-c', CHECK_VIEWER, timeout=40)
        else:
            self.run_compose('exec', '-T', 'api', APP_ROOT + '/.venv/bin/python', '-I', '-c', CHECK_API)

    def check_server_runtime(self):
        try:
            self.run_compose('exec', '-T', 'api', APP_ROOT + '/.venv/bin/python',
                             '-I', '-B', '-c', CHECK_SERVER_RUNTIME, timeout=15)
        except (OSError, subprocess.SubprocessError) as error:
            raise UpdateError('update_compose_runtime_unavailable') from error

    def backup_database(self):
        backup = self.state / 'postgres-before-update.dump'
        with atomic_output(backup) as output:
            self.run_compose('exec', '-T', 'database', 'runuser', '-u', 'postgres', '--',
                             'pg_dump', '--format=custom', '--dbname=modulinkr', timeout=1800, stdout=output)
            output.flush()
            output.seek(0)
            self.run_compose('exec', '-T', 'database', 'runuser', '-u', 'postgres', '--',
                             'pg_restore', '--list', timeout=1800, stdin=output, stdout=subprocess.DEVNULL)
        return backup

    def stop_dependents(self, services):
        dependent = [service for service in services if service not in {'entry', 'database'}]
        if dependent:
            self.run_compose('stop', *dependent)

    def migrate(self):
        # Se conserva el volumen y socket PostgreSQL del despliegue.
        self.run_compose('--profile', 'bootstrap', 'run', '--rm', '--no-deps', '-T', '--pull', 'never',
                         '-e', 'PGHOST=/var/run/postgresql', '-e', 'MODULINKR_PSQL=runuser -u postgres -- /usr/bin/psql',
                         '--entrypoint', '/bin/bash', 'bootstrap', APP_ROOT + '/db/apply_migrations.sh',
                         '--db', 'modulinkr', timeout=1800)

    def recover(self):
        if not self.journal.is_file():
            return 'failed'
        pending = json.loads(self.journal.read_bytes())
        guard = locked_server_backup() if self.component == 'server' else nullcontext()
        with guard:
            return self.recover_update(pending)

    def recover_update(self, pending):
        tag, previous, services = pending['tag'], pending['image'], pending['services']
        previous_services = pending.get('previous_services', services)
        blueprint = pending.get('blueprint')
        installed = pending.get('installed')
        replacement = pending.get('replacement')
        if (not pending.get('backup_runner_rollback') and version_number(installed)
                and isinstance(replacement, str) and IMAGE_ID.fullmatch(replacement)):
            try:
                self.verify(tag, replacement, services)
                self.verify_version(installed)
            except (UpdateError, OSError, subprocess.SubprocessError, ValueError):
                pass
            else:
                self.publish_backup_files(pending)
                self.finish(installed)
                return 'completed'
        if (self.component == 'server' and ('backup_runner' in pending or 'backup_capture' in pending)
                and not pending.get('backup_runner_rollback')):
            pending['backup_runner_rollback'] = True
            write_bytes(self.journal, canonical(pending))
        self.publish_backup_files(pending, rollback=True)
        self.run([self.docker, 'image', 'tag', previous, tag])
        if pending['migration_started']:
            # El respaldo y la base modificada se conservan para recuperación supervisada.
            if blueprint:
                self.set_blueprint(blueprint)
            try:
                self.stop_dependents(services)
            finally:
                if blueprint:
                    self.set_blueprint(pending.get('previous_blueprint'))
            return 'recovery_required'
        if blueprint:
            added = [service for service in services if service not in previous_services]
            if added:
                self.run_compose('stop', *added, blueprint=blueprint)
            self.set_blueprint(pending.get('previous_blueprint'))
        try:
            self.verify(tag, previous, previous_services, viewer_build=False)
        except (UpdateError, OSError, subprocess.SubprocessError, ValueError):
            self.up(previous_services)
            self.verify(tag, previous, previous_services, viewer_build=False)
        previous_version = pending.get('previous_version')
        if version_number(previous_version):
            self.finish(previous_version)
        else:
            if 'previous_version' in pending:
                self.version.unlink(missing_ok=True)
            self.journal.unlink()
        return 'rolled_back'

    def apply(self, source, package, progress):
        if self.journal.exists():
            raise UpdateError('update_recovery_incomplete')
        current = self.active_version() or self.stored_version()
        if version_number(current) and version_number(current) >= version_number(package['version']):
            raise UpdateError('update_package_older')
        with update_handoff.installer(self.component, 'compose', self.state, source, package) as selected:
            if selected:
                update_handoff.resume(selected, self.component, 'compose', source, package,
                                      controller=self, progress=progress)
            else:
                self.install_verified(source, package, progress)

    def install_verified(self, source, package, progress):
        tag, base, services = self.live()
        version = package['version']
        current = self.active_version() or self.stored_version()
        if self.component == 'server':
            self.check_server_runtime()
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        previous_blueprint = self.current_blueprint()
        with tempfile.TemporaryDirectory(dir=self.state) as workspace:
            progress('installing')
            workspace = Path(workspace)
            replacement = self.build(source, package, base, workspace)
            blueprint = self.store_blueprint(workspace / 'compose')
            runner = runner_record(workspace / 'runtime' / BACKUP_RUNNER_MEMBER) if self.component == 'server' else None
            new_services = self.candidate_services(blueprint, services)
            self.check_gateway_space(package, activating=True)
            transaction = dict(tag=tag, image=base, services=new_services, previous_services=services,
                               migration_started=False, replacement=replacement, previous_version=current,
                               blueprint=blueprint, previous_blueprint=previous_blueprint)
            with locked_server_backup() if self.component == 'server' else nullcontext():
                if runner is not None:
                    transaction['backup_runner'] = {'candidate': runner, 'previous': runner_record(BACKUP_RUNNER, installed=True)}
                if self.component == 'server':
                    capture = workspace / BACKUP_CAPTURE.name
                    if enrolled_backup_capture(capture):
                        transaction['backup_capture'] = {'candidate': runner_record(capture, candidate_mode=0o755),
                                                         'previous': runner_record(BACKUP_CAPTURE, installed=True)}
                    self.backup_database()
                if self.live() != (tag, base, services) or self.current_blueprint() != previous_blueprint:
                    raise UpdateError('update_compose_layout_unsupported')
                write_bytes(self.journal, canonical(transaction))
                self.run([self.docker, 'image', 'tag', base, f'modulinkr/{self.component}:previous'])
                self.run([self.docker, 'image', 'tag', replacement, tag])
                if self.component == 'server':
                    self.stop_dependents(services)
                    transaction['migration_started'] = True
                    write_bytes(self.journal, canonical(transaction))
                if blueprint:
                    self.set_blueprint(blueprint)
                if self.component == 'server':
                    progress('migrating')
                    self.migrate()
                progress('checking_boot')
                self.up(new_services)
                self.verify(tag, replacement, new_services)
                self.verify_version(version)
                transaction['installed'] = version
                write_bytes(self.journal, canonical(transaction))
                self.publish_backup_files(transaction)
                self.finish(version)
