"""Instala en el anfitrión los servicios de actualización de un despliegue Compose."""

import argparse
import json
import os
from pathlib import Path
import pwd
import re
import socket
import stat
import subprocess
import sys
import time
from tempfile import NamedTemporaryFile


ROOT = Path(__file__).resolve().parent.parent
RUNTIME = Path('/usr/local/libexec/modulinkr-compose-updates')
STATE = Path('/var/lib/modulinkr-compose-updates')
RUN = Path('/run/modulinkr-compose-updates')
SYSTEMD = Path('/etc/systemd/system')
TMPFILES = Path('/etc/tmpfiles.d')
DISTRIBUTION_USER = 'modulinkr-compose-dist'
DISTRIBUTION_STATE = Path('/var/lib/modulinkr-updates')
DISTRIBUTION_RUN = Path('/run/modulinkr-updates')
SERVER_BACKUP_CONTROL = Path('/var/lib/modulinkr-backup')
SERVER_BACKUP_RUNTIME = Path('/opt/modulinkr/server-backup')
SAFE_PATH = re.compile(r'/[A-Za-z0-9_./-]+\Z')
ENVIRONMENT = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/bin', 'HOME': '/root', 'LC_ALL': 'C'}
WORKER_FILES = ('compose_update_worker.py', 'compose_update.py', 'update_catalog.py', 'update_install.py',
                'update_space.py', 'update_handoff.py', 'verify_viewer_build.py')


def checked_path(path, *, directory=False):
    path = Path(path)
    if not SAFE_PATH.fullmatch(str(path)) or path.resolve(strict=True) != path:
        raise ValueError('update_compose_path_invalid')
    for item in (*path.parents, path):
        metadata = item.lstat()
        kind = stat.S_ISDIR if item != path or directory else stat.S_ISREG
        if metadata.st_uid != 0 or metadata.st_mode & 0o022 or not kind(metadata.st_mode):
            raise ValueError('update_compose_path_untrusted')
    return path


def run(*args, capture=False, timeout=90):
    return subprocess.run([str(value) for value in args], check=True, text=True, env=ENVIRONMENT,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if capture else None,
                          timeout=timeout, umask=0o022).stdout


def write(path, content, mode=0o644):
    checked_path(path.parent, directory=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        output = Path(stream.name)
        try:
            stream.write(content.encode() if isinstance(content, str) else content)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            output.replace(path)
        finally:
            output.unlink(missing_ok=True)


def compose_args(component, files, env_file, *, project_directory=None):
    arguments = ['docker', 'compose', '--project-name', f'modulinkr-{component}',
                 '--project-directory', str(project_directory or files[0].parent)]
    for file in files:
        arguments.extend(('--file', str(file)))
    if env_file:
        arguments.extend(('--env-file', str(env_file)))
    return arguments


def installed_worker_layout(component):
    path = SYSTEMD / f'modulinkr-compose-updates-{component}.service'
    if not path.exists() and not path.is_symlink():
        return None
    commands = [line.removeprefix('ExecStart=').split() for line in checked_path(path).read_text().splitlines()
                if line.startswith('ExecStart=')]
    runtime = RUNTIME / component
    prefix = [str(runtime / 'venv/bin/python'), '-B', str(runtime / 'compose_update_worker.py'), component]
    if len(commands) != 1 or commands[0][:len(prefix)] != prefix:
        raise ValueError('update_compose_layout_unsupported')
    options = commands[0][len(prefix):]
    if len(options) % 2:
        raise ValueError('update_compose_layout_unsupported')
    pairs = list(zip(options[::2], options[1::2]))
    files = [checked_path(file) for flag, file in pairs if flag == '--compose-file']
    environments = [checked_path(file) for flag, file in pairs if flag == '--env-file']
    if not files or len(environments) > 1:
        raise ValueError('update_compose_layout_unsupported')
    return files, environments[0] if environments else None


def active_stack(component, files, env_file):
    marker = STATE / component / 'compose-blueprint'
    if not marker.exists() and not marker.is_symlink():
        return compose_args(component, files, env_file)
    identifier = checked_path(marker).read_text().strip()
    if not re.fullmatch('[0-9a-f]{64}', identifier):
        raise ValueError('update_compose_layout_unsupported')
    blueprint = marker.parent / 'blueprints' / identifier
    base = checked_path(blueprint / 'compose.yml')
    override = checked_path(blueprint / 'compose.updates.yml')
    remaining = [override if file.name == 'compose.updates.yml' else file for file in files[1:]]
    if override not in remaining:
        remaining.append(override)
    return compose_args(component, [base, *remaining], env_file, project_directory=files[0].parent)


def discover_gateway_updates(arguments):
    containers = run(*arguments, 'ps', '--quiet', 'gateway', capture=True).split()
    if len(containers) != 1 or not re.fullmatch(r'[a-f0-9]{64}', containers[0]):
        raise ValueError('update_compose_gateway_not_running')
    mounts = json.loads(run('docker', 'container', 'inspect', '--format', '{{json .Mounts}}',
                            containers[0], capture=True))
    sources = [Path(mount['Source']) for mount in mounts if mount.get('Destination') == '/var/lib/modulinkr-web'
               and mount.get('Type') == 'volume']
    if len(sources) != 1 or not SAFE_PATH.fullmatch(str(sources[0])) or sources[0].resolve() != sources[0]:
        raise ValueError('update_compose_volume_invalid')
    return sources[0] / 'updates'


def code_directory(path):
    path.mkdir(mode=0o755, exist_ok=True)
    checked_path(path, directory=True).chmod(0o755)


def prepare_runtime(component):
    checked_path(RUNTIME.parent.parent, directory=True)
    code_directory(RUNTIME.parent)
    code_directory(RUNTIME)
    runtime = RUNTIME / component
    code_directory(runtime)
    for name in (*WORKER_FILES, f'installer_{component}.py'):
        source = checked_path(ROOT / 'gateway/service' / name)
        write(runtime / name, source.read_bytes())
    if component == 'server':
        api = runtime / 'api'
        code_directory(api)
        for source in (ROOT / 'server/api').glob('*.py'):
            write(api / source.name, checked_path(source).read_bytes())
    python = runtime / 'venv/bin/python'
    if not python.exists():
        run(sys.executable, '-I', '-m', 'venv', python.parent.parent, timeout=120)
    dependency_marker = runtime / 'dependencies-ready'
    if not dependency_marker.is_file():
        if component == 'server':
            run(python, '-I', '-m', 'pip', '--isolated', 'install', '-r', ROOT / 'server/api/requirements.txt', timeout=600)
        else:
            run(python, '-I', '-m', 'pip', '--isolated', 'install', 'httpx>=0.28,<1', 'cryptography>=44,<51', timeout=600)
        run(python, '-I', '-c', 'import cryptography, httpx')
        write(dependency_marker, '')
    return runtime, python


def configure_directories(component, gid):
    paths = [(RUN, 0o755, 0, 0), (RUN / component, 0o750, 0, gid), (STATE, 0o700, 0, 0),
             (STATE / component, 0o700, 0, 0)]
    if component == 'server':
        code_directory(SERVER_BACKUP_RUNTIME.parent)
        paths.extend(((SERVER_BACKUP_CONTROL, 0o700, 0, 0), (SERVER_BACKUP_RUNTIME, 0o755, 0, 0)))
        try:
            account = pwd.getpwnam(DISTRIBUTION_USER)
        except KeyError:
            run('useradd', '--system', '--no-create-home', '--shell', '/usr/sbin/nologin', DISTRIBUTION_USER)
            account = pwd.getpwnam(DISTRIBUTION_USER)
        paths.extend((path, 0o750, account.pw_uid, gid) for path in (DISTRIBUTION_RUN, DISTRIBUTION_STATE))
    for path, mode, uid, group in paths:
        path.mkdir(mode=mode, exist_ok=True)
        metadata = path.lstat()
        if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid not in (0, uid) or metadata.st_mode & 0o022:
            raise ValueError('update_compose_directory_untrusted')
        os.chown(path, uid, group)
        path.chmod(mode)
    write(TMPFILES / f'modulinkr-compose-updates-{component}.conf',
          ''.join(f'd {path} {mode:04o} {uid} {group} -\n' for path, mode, uid, group in paths if path.is_relative_to('/run')))


def worker_unit(component, python, runtime, gid, source, key, files, env_file):
    socket_directory = RUN / component
    writable = [STATE / component, socket_directory]
    command = [str(python), '-B', str(runtime / 'compose_update_worker.py'), component,
               '--state', str(STATE / component), '--socket', str(socket_directory / 'control.sock'),
               '--gid', str(gid), '--source', str(source), '--public-key', str(key)]
    for file in files:
        command.extend(('--compose-file', str(file)))
    if env_file:
        command.extend(('--env-file', str(env_file)))
    if component == 'server':
        command.extend(('--distribution-socket', str(DISTRIBUTION_RUN / 'api.sock')))
        writable.extend((SERVER_BACKUP_CONTROL, SERVER_BACKUP_RUNTIME))
    return f'''[Unit]
Description=ModuLinkr {component} Compose update worker
Requires=docker.service
After=docker.service systemd-tmpfiles-setup.service

[Service]
Type=simple
ExecStart={' '.join(command)}
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ReadWritePaths={' '.join(map(str, writable))}
RestrictAddressFamilies=AF_UNIX AF_NETLINK

[Install]
WantedBy=multi-user.target
'''


def wait_for_worker(socket_path):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(2)
                client.connect(str(socket_path))
                client.sendall(b'{"action":"status"}\n')
                with client.makefile('rb') as response:
                    status = json.loads(response.readline(8192))
            if isinstance(status, dict) and isinstance(status.get('managed'), bool):
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.2)
    raise ValueError('update_compose_worker_unavailable')


def install_distribution(python, runtime, gid, key):
    service = 'modulinkr-compose-update-distribution.service'
    write(SYSTEMD / service, f'''[Unit]
Description=ModuLinkr Compose release distribution
Wants=network-online.target
After=network-online.target systemd-tmpfiles-setup.service

[Service]
Type=simple
User={DISTRIBUTION_USER}
Group={gid}
WorkingDirectory={runtime}
Environment=PYTHONPATH={runtime}
Environment=PYTHONDONTWRITEBYTECODE=1
Environment=MODULINKR_UPDATE_CATALOG_PUBLIC_KEY={key}
ExecStart={python} -m uvicorn api.update_distribution:create_app --factory --uds {DISTRIBUTION_RUN / 'api.sock'} --no-proxy-headers --no-access-log
Restart=on-failure
RestartSec=10
UMask=0027
PrivateTmp=true
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths={DISTRIBUTION_RUN} {DISTRIBUTION_STATE}
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6

[Install]
WantedBy=multi-user.target
''')
    run('systemctl', 'daemon-reload')
    run('systemctl', 'enable', service)
    run('systemctl', 'restart', service)
    run('systemctl', 'is-active', '--quiet', service)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('component', choices=('gateway', 'server'))
    parser.add_argument('--compose-file', type=Path, action='append', required=True)
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--public-key', type=Path, default=ROOT / 'gateway/service/update-catalog.pub')
    parser.add_argument('--preserve-layout', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if os.geteuid() or sys.platform != 'linux':
        raise SystemExit('update_compose_host_required')
    os.umask(0o077)
    layout = installed_worker_layout(args.component) if args.preserve_layout else None
    if layout is None:
        files = [checked_path(file) for file in args.compose_file]
        default_environment = files[0].parent / '.env'
        env_file = checked_path(args.env_file or default_environment) if (
            args.env_file or default_environment.exists() or default_environment.is_symlink()) else None
        override = checked_path(ROOT / 'deploy' / args.component / 'compose.updates.yml')
        if override not in files:
            files.append(override)
    else:
        files, env_file = layout
    key = checked_path(args.public_key)
    stack = active_stack(args.component, files, env_file)
    target = 'gateway' if args.component == 'gateway' else 'api'
    identity = ('-g',) if args.component == 'gateway' else ('-g', 'modulinkr-api')
    gid = int(run(*stack, 'exec', '-T', target, 'id', *identity, capture=True).strip())
    if gid <= 0:
        raise ValueError('update_compose_client_group_invalid')
    if args.component == 'gateway':
        source = discover_gateway_updates(stack)
        run(*stack, 'exec', '-T', target, 'install', '-d', '-m', '0700', '/var/lib/modulinkr-web/updates')
    else:
        source = DISTRIBUTION_STATE
    runtime, python = prepare_runtime(args.component)
    run(python, '-I', '-c', 'from pathlib import Path; import sys; '
        'from cryptography.hazmat.primitives.serialization import load_pem_public_key; '
        'from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey; '
        'sys.exit(0 if isinstance(load_pem_public_key(Path(sys.argv[1]).read_bytes()), Ed25519PublicKey) else 1)', key)
    trusted_key = runtime / 'catalog.pub'
    write(trusted_key, key.read_bytes())
    configure_directories(args.component, gid)
    if args.component == 'server':
        installed = STATE / 'server/installed-version'
        if not installed.exists():
            version = run(*stack, 'exec', '-T', target, 'cat', '/var/lib/modulinkr/server-version', capture=True).strip()
            if not re.fullmatch(r'(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}', version):
                raise ValueError('update_compose_version_invalid')
            write(installed, version + '\n', 0o600)
    name = f'modulinkr-compose-updates-{args.component}.service'
    write(SYSTEMD / name, worker_unit(args.component, python, runtime, gid, source, trusted_key, files, env_file))
    run('systemctl', 'daemon-reload')
    run('systemctl', 'enable', name)
    run('systemctl', 'restart', name)
    run('systemctl', 'is-active', '--quiet', name)
    wait_for_worker(RUN / args.component / 'control.sock')
    if args.component == 'server':
        install_distribution(python, runtime, gid, trusted_key)
    run(*stack, 'up', '--detach', '--no-deps', '--no-build', '--pull', 'never', '--wait', target, timeout=240)


if __name__ == '__main__':
    try:
        main()
    except ValueError as error:
        raise SystemExit(str(error)) from None
    except (OSError, subprocess.SubprocessError):
        raise SystemExit('update_compose_host_install_failed') from None
