"""Instalación local del runtime, sin publicar ni activar el acceso de usuarios."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile

from .artifacts import download_archive, pinned_release, prepare_runtime, verify_archive


SERVICE_USER = 'modulinkr-keycloak'
DATABASE = 'modulinkr_identity'
CONFIG_DIR = Path('/etc/modulinkr-keycloak')
STATE_DIR = Path('/var/lib/modulinkr-keycloak')
RUNTIME_DIR = Path('/opt/modulinkr/keycloak')
CACHE_DIR = Path('/var/cache/modulinkr-keycloak')
UNIT_FILE = Path('/etc/systemd/system/modulinkr-keycloak.service')
MIN_AVAILABLE_MEMORY = 256 * 1024**2
MIN_TOTAL_MEMORY = 768 * 1024**2
MIN_FREE_SWAP = 1024**3
MIN_FREE_STORAGE = 3 * 1024**3


def hostname(value):
    value = value.lower().rstrip('.')
    label = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
    if len(value) > 253 or not re.fullmatch(label + r'(?:\.' + label + ')*', value):
        raise ValueError('identity_hostname_invalid')
    return value


def select_cluster(text):
    clusters = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 5 and fields[0].isdigit() and fields[3] == 'online':
            clusters.append(fields)
    if len(clusters) != 1:
        raise ValueError('identity_postgresql_cluster_missing_or_ambiguous')
    version, _, port, _, owner = clusters[0][:5]
    if int(version) not in (14, 15, 16, 17, 18) or not port.isdigit() or owner != 'postgres':
        raise ValueError('identity_postgresql_cluster_unsupported')
    return int(port)


def runtime_configuration(host, port, management_port, database_port):
    host = hostname(host)
    for value in (port, management_port, database_port):
        if type(value) is not int or not 1024 <= value <= 65535:
            raise ValueError('identity_port_invalid')
    if len({port, management_port, database_port}) != 3:
        raise ValueError('identity_ports_conflict')
    return f'''hostname=https://{host}
hostname-strict=true
http-enabled=true
http-host=127.0.0.1
http-port={port}
http-management-host=127.0.0.1
http-management-port={management_port}
proxy-headers=xforwarded
proxy-trusted-addresses=127.0.0.1
db=postgres
db-url=jdbc:postgresql://127.0.0.1:{database_port}/{DATABASE}
db-username={DATABASE}
db-pool-initial-size=1
db-pool-min-size=1
db-pool-max-size=3
cache=local
health-enabled=true
'''


def service_unit(java_home):
    if not re.fullmatch(r'/usr/lib/jvm/[A-Za-z0-9+_.-]+', java_home):
        raise ValueError('identity_java_home_invalid')
    return f'''[Unit]
Description=ModuLinkr Keycloak identity service
After=network.target postgresql.service
Requires=postgresql.service
ConditionPathExists={CONFIG_DIR}/runtime.env

[Service]
Type=simple
User={SERVICE_USER}
Group={SERVICE_USER}
EnvironmentFile={CONFIG_DIR}/runtime.env
Environment=JAVA_HOME={java_home}
Environment="JAVA_OPTS_KC_HEAP=-Xms64m -Xmx256m"
ExecStart={RUNTIME_DIR}/current/bin/kc.sh --config-file={CONFIG_DIR}/keycloak.conf start --optimized
WorkingDirectory={STATE_DIR}/data
Restart=on-failure
RestartSec=5
TimeoutStartSec=180
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths={STATE_DIR}/data
RestrictSUIDSGID=true
CapabilityBoundingSet=
MemoryMax=640M
MemorySwapMax=768M

[Install]
WantedBy=multi-user.target
'''


class System:
    """Aísla los comandos del sistema para comprobar la instalación sin root real."""

    def __init__(self, root=Path('/')):
        self.root = Path(root)
        self.owner = os.geteuid()

    def path(self, path):
        return self.root / str(path).lstrip('/')

    def run(self, arguments, *, data=None, environment=None, visible=False, check=True):
        env = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8', 'DEBIAN_FRONTEND': 'noninteractive'}
        env.update(environment or {})
        if visible:
            print('Command: ' + shlex.join([str(value) for value in arguments]), flush=True)
        result = subprocess.run(arguments, input=data, text=True, env=env,
                                stdout=None if visible else subprocess.PIPE,
                                stderr=None if visible else subprocess.PIPE)
        if check and result.returncode:
            # La respuesta de PostgreSQL puede incluir partes de una sentencia con secretos.
            raise ValueError('identity_command_failed:' + Path(arguments[0]).name)
        return result

    def facts(self):
        release_path = self.path('/etc/os-release')
        release = {}
        if release_path.is_file():
            for line in release_path.read_text().splitlines():
                if '=' in line and not line.startswith('#'):
                    key, value = line.split('=', 1)
                    words = shlex.split(value)
                    release[key] = words[0] if words else ''
        if release.get('ID') != 'ubuntu' or not self.path('/run/systemd/system').is_dir():
            raise ValueError('identity_ubuntu_systemd_required')
        memory = {}
        for line in self.path('/proc/meminfo').read_text().splitlines():
            match = re.fullmatch(r'(\w+):\s+(\d+) kB', line)
            if match:
                memory[match[1]] = int(match[2]) * 1024
        available = memory.get('MemAvailable', 0)
        total = memory.get('MemTotal', 0)
        free_swap = memory.get('SwapFree', 0)
        if available < MIN_AVAILABLE_MEMORY or total < MIN_TOTAL_MEMORY:
            raise ValueError('identity_memory_below_installation_budget')
        if total < 1536 * 1024**2 and free_swap < MIN_FREE_SWAP:
            raise ValueError('identity_free_swap_below_1_gib')
        free = min(shutil.disk_usage(self.path(path)).free for path in ('/opt', '/var', '/etc'))
        if free < MIN_FREE_STORAGE:
            raise ValueError('identity_free_storage_below_3_gib')
        port = select_cluster(self.run(['pg_lsclusters', '-h']).stdout)
        return {'ubuntu': release.get('VERSION_ID'), 'available_memory_bytes': available,
                'total_memory_bytes': total, 'free_swap_bytes': free_swap,
                'free_storage_bytes': free, 'postgresql_port': port}

    def require_root(self):
        if os.geteuid() != 0:
            raise ValueError('identity_root_required')

    def free_port(self, port):
        try:
            with socket.socket() as connection:
                connection.bind(('127.0.0.1', port))
            return True
        except OSError:
            return False


class Installer:
    def __init__(self, system, release=None):
        self.system = system
        self.release = release or pinned_release()
        self.path = system.path
        self.gid = None
        self.service_uid = None

    def directory(self, path, mode=0o755, uid=None, gid=None):
        target = self.path(path)
        # Se comprueban los antecesores antes de crear o cambiar permisos.
        for parent in [target] + list(target.parents):
            if parent == self.system.root.parent:
                break
            if parent.is_symlink():
                raise ValueError('identity_directory_symlink_rejected')
            if parent == self.system.root:
                break
        if target.exists() and target.stat().st_uid not in (
            self.system.owner, self.system.owner if uid is None else uid
        ):
            raise ValueError('identity_directory_owner_invalid')
        target.mkdir(parents=True, exist_ok=True)
        target.chmod(mode)
        os.chown(target, self.system.owner if uid is None else uid, -1 if gid is None else gid)
        return target

    def read_file(self, path, private=False):
        target = self.path(path)
        descriptor = os.open(target, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor) as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != self.system.owner:
                raise ValueError('identity_file_owner_or_type_invalid')
            if info.st_mode & (0o077 if private else 0o022):
                raise ValueError('identity_file_permissions_invalid')
            return handle.read()

    def write_file(self, path, content, mode=0o600, replace=False, gid=None):
        target = self.path(path)
        if target.is_symlink():
            raise ValueError('identity_file_symlink_rejected')
        if target.exists():
            existing = self.read_file(path, private=mode == 0o600)
            if existing == content:
                return
            if not replace:
                raise ValueError('identity_existing_configuration_differs')
        descriptor, temporary = tempfile.mkstemp(prefix='.identity-', dir=target.parent)
        try:
            with os.fdopen(descriptor, 'w') as output:
                os.fchmod(output.fileno(), mode)
                os.fchown(output.fileno(), self.system.owner, -1 if gid is None else gid)
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, target)
        finally:
            Path(temporary).unlink(missing_ok=True)

    @contextmanager
    def lock(self):
        self.directory(STATE_DIR)
        descriptor = os.open(self.path(STATE_DIR / '.install.lock'), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        except BlockingIOError:
            raise ValueError('identity_installation_already_running') from None
        finally:
            os.close(descriptor)

    def psql(self, sql, port, database='postgres'):
        arguments = ['runuser', '-u', 'postgres', '--', 'psql', '-X', '-h', '/var/run/postgresql',
                     '-p', str(port), '-d', database, '-At', '-v', 'ON_ERROR_STOP=1']
        return self.system.run(arguments, data=sql).stdout.strip()

    def database_state(self, port):
        role = self.psql(f"SELECT row_to_json(r) FROM (SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls, rolcanlogin FROM pg_roles WHERE rolname='{DATABASE}') r;", port)
        database = self.psql(f"SELECT json_build_object('owner', pg_get_userbyid(datdba)) FROM pg_database WHERE datname='{DATABASE}';", port)
        return json.loads(role) if role else None, json.loads(database) if database else None

    def install_database(self, port, password, role, database):
        if role is None:
            self.psql(f"CREATE ROLE {DATABASE} LOGIN PASSWORD '{password}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;", port)
        else:
            if not role.get('rolcanlogin') or any(role.get(key) for key in (
                'rolsuper', 'rolcreatedb', 'rolcreaterole', 'rolreplication', 'rolbypassrls'
            )):
                raise ValueError('identity_database_role_privileged')
            membership = self.psql(f"SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname='{DATABASE}';", port)
            if membership != '0':
                raise ValueError('identity_database_role_has_memberships')
        if database is None:
            self.psql(f'CREATE DATABASE {DATABASE} OWNER {DATABASE};', port)
        elif database.get('owner') != DATABASE:
            raise ValueError('identity_database_owner_invalid')
        self.psql(f'REVOKE ALL ON DATABASE {DATABASE} FROM PUBLIC;', port)
        self.psql(f'ALTER SCHEMA public OWNER TO {DATABASE};', port, DATABASE)
        self.psql('REVOKE CREATE ON SCHEMA public FROM PUBLIC;', port, DATABASE)
        result = self.system.run(['psql', '-X', '-h', '127.0.0.1', '-p', str(port), '-U', DATABASE,
                                  '-d', DATABASE, '-At', '-v', 'ON_ERROR_STOP=1', '-c', 'SELECT 1'],
                                 environment={'PGPASSWORD': password})
        if result.stdout.strip() != '1':
            raise ValueError('identity_database_connection_failed')

    def prepare_runtime(self, archive, java_home):
        target = self.path(RUNTIME_DIR / self.release.version)
        if target.exists():
            manifest = json.loads(self.read_file(RUNTIME_DIR / self.release.version / 'modulinkr-release.json'))
            if manifest.get('version') != self.release.version or manifest.get('archive_sha256') != self.release.sha256:
                raise ValueError('identity_installed_runtime_mismatch')
            return
        parent = Path(tempfile.mkdtemp(prefix='.identity-build-', dir=self.path(RUNTIME_DIR)))
        try:
            parent.chmod(0o755)
            stage = parent / 'runtime'
            prepare_runtime(archive, stage, self.release)
            for item in [stage] + list(stage.rglob('*')):
                os.chown(item, self.service_uid, self.gid, follow_symlinks=False)
                if item.is_dir():
                    item.chmod(0o755)
            self.system.run(['runuser', '-u', SERVICE_USER, '--', str(stage / 'bin/kc.sh'),
                             'build', '--db=postgres', '--health-enabled=true'],
                            environment={'JAVA_HOME': java_home, 'JAVA_OPTS_KC_HEAP': '-Xms64m -Xmx256m',
                                         'HOME': str(self.path(STATE_DIR / 'data'))}, visible=True)
            data = stage / 'data'
            if data.is_symlink():
                raise ValueError('identity_runtime_data_symlink_unexpected')
            if data.exists():
                shutil.rmtree(data)
            for item in [stage] + list(stage.rglob('*')):
                if item.is_symlink():
                    raise ValueError('identity_runtime_build_symlink_unexpected')
                os.chown(item, self.system.owner, self.gid)
                item.chmod(0o755 if item.is_dir() or item.stat().st_mode & 0o111 else 0o644)
            data.symlink_to(self.path(STATE_DIR / 'data'))
            stage.rename(target)
        finally:
            shutil.rmtree(parent)

    def install(self, host=None, archive=None):
        self.system.require_root()
        facts = self.system.facts()
        if self.system.run(['systemctl', 'is-active', '--quiet', 'modulinkr-keycloak.service'], check=False).returncode == 0:
            raise ValueError('identity_active_service_requires_upgrade_procedure')
        if self.system.run(['systemctl', 'is-enabled', '--quiet', 'modulinkr-keycloak.service'], check=False).returncode == 0:
            raise ValueError('identity_enabled_service_requires_upgrade_procedure')
        with self.lock():
            marker_path = STATE_DIR / 'install.json'
            existing = json.loads(self.read_file(marker_path, private=True)) if self.path(marker_path).exists() else None
            if existing and (existing.get('version') != self.release.version or existing.get('archive_sha256') != self.release.sha256):
                raise ValueError('identity_upgrade_requires_backup_procedure')
            if existing and existing.get('state') not in ('preparing', 'runtime_installed'):
                raise ValueError('identity_installation_state_requires_review')
            if existing and existing.get('postgresql_port') != facts['postgresql_port']:
                raise ValueError('identity_postgresql_cluster_changed')
            host = hostname(host or (existing or {}).get('hostname') or input('Keycloak DNS name or IP: ').strip())
            if existing and existing.get('hostname') != host:
                raise ValueError('identity_hostname_change_requires_review')
            role, database = self.database_state(facts['postgresql_port'])
            user = self.system.run(['getent', 'passwd', SERVICE_USER], check=False)
            if not existing and (role is not None or database is not None or user.returncode == 0 or
                                 self.path(CONFIG_DIR).exists() or self.path(RUNTIME_DIR).exists() or self.path(UNIT_FILE).exists()):
                raise ValueError('identity_unmanaged_installation_exists')
            ports = []
            for key, start in (('http_port', 9080), ('management_port', 9180)):
                port = (existing or {}).get(key)
                if port is None:
                    port = next((candidate for candidate in range(start, start + 20)
                                 if candidate != facts['postgresql_port'] and self.system.free_port(candidate)), None)
                if port is None or not self.system.free_port(port):
                    raise ValueError('identity_listener_port_unavailable')
                ports.append(port)
            metadata = {'version': self.release.version, 'archive_sha256': self.release.sha256,
                        'hostname': host, 'http_port': ports[0], 'management_port': ports[1],
                        'postgresql_port': facts['postgresql_port'], 'state': 'preparing'}
            self.write_file(marker_path, json.dumps(metadata, indent=2) + '\n', replace=True)
            self.system.run(['apt-get', 'update'], visible=True)
            self.system.run(['apt-get', 'install', '-y', 'openjdk-21-jre-headless', 'ca-certificates'], visible=True)
            if user.returncode != 0:
                self.system.run(['useradd', '--system', '--user-group', '--no-create-home', '--home-dir',
                                 str(STATE_DIR / 'data'), '--shell', '/usr/sbin/nologin', SERVICE_USER])
            else:
                account = user.stdout.strip().split(':')
                if len(account) != 7 or account[5] != str(STATE_DIR / 'data') or account[6] != '/usr/sbin/nologin':
                    raise ValueError('identity_service_account_invalid')
            self.service_uid = int(self.system.run(['id', '-u', SERVICE_USER]).stdout)
            self.gid = int(self.system.run(['id', '-g', SERVICE_USER]).stdout)
            if self.service_uid == 0:
                raise ValueError('identity_service_account_must_not_be_root')
            self.directory(CONFIG_DIR, 0o750, gid=self.gid)
            self.directory(RUNTIME_DIR)
            self.directory(CACHE_DIR, 0o700)
            self.directory(STATE_DIR / 'data', 0o700, self.service_uid, self.gid)
            secret_path = CONFIG_DIR / 'runtime.env'
            if self.path(secret_path).exists():
                secret = self.read_file(secret_path, private=True)
                match = re.fullmatch('KC_DB_PASSWORD=([0-9a-f]{64})\n', secret)
                if not match:
                    raise ValueError('identity_database_secret_invalid')
                password = match[1]
            else:
                if role is not None:
                    raise ValueError('identity_database_secret_missing')
                password = secrets.token_hex(32)
                self.write_file(secret_path, 'KC_DB_PASSWORD=' + password + '\n')
            self.install_database(facts['postgresql_port'], password, role, database)
            java_files = self.system.run(['dpkg-query', '-L', 'openjdk-21-jre-headless']).stdout.splitlines()
            java_homes = {str(Path(path).parent.parent) for path in java_files if path.endswith('/bin/java')}
            if len(java_homes) != 1:
                raise ValueError('identity_java_home_not_detected')
            java_home = java_homes.pop()
            unit = service_unit(java_home)
            archive = Path(archive) if archive else self.path(CACHE_DIR / self.release.archive)
            if archive.exists():
                verify_archive(archive, self.release)
            else:
                print(json.dumps({'action': 'download_started', 'size': self.release.size}), flush=True)
                download_archive(archive, self.release, progress=lambda current, total: print(
                    json.dumps({'action': 'download_progress', 'bytes': current, 'total': total}), flush=True))
            self.prepare_runtime(archive, java_home)
            current = self.path(RUNTIME_DIR / 'current')
            if current.is_symlink():
                if current.resolve() != self.path(RUNTIME_DIR / self.release.version).resolve():
                    raise ValueError('identity_current_runtime_mismatch')
            elif current.exists():
                raise ValueError('identity_current_runtime_not_symlink')
            else:
                current.symlink_to(self.release.version)
            configuration = runtime_configuration(host, *ports, facts['postgresql_port'])
            self.write_file(CONFIG_DIR / 'keycloak.conf', configuration, 0o640, gid=self.gid)
            self.write_file(UNIT_FILE, unit, 0o644)
            self.system.run(['systemctl', 'daemon-reload'])
            metadata.update(state='runtime_installed', activation='pending')
            self.write_file(marker_path, json.dumps(metadata, indent=2) + '\n', replace=True)
            return metadata


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--host')
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args(argv)
    system = System()
    try:
        result = system.facts() if args.check else Installer(system).install(args.host, args.archive)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (ValueError, OSError, EOFError, tarfile.TarError) as error:
        code = str(error) if isinstance(error, ValueError) else 'identity_installation_failed'
        print(json.dumps({'error': {'code': code, 'type': type(error).__name__}}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
