#!/usr/bin/python3 -I
"""Acceso SSH limitado a la captura programada del Servidor."""

import base64
from contextlib import contextmanager, suppress
import fcntl
from fnmatch import fnmatchcase
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
from pwd import getpwnam
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time


USERNAME = 'modulinkr-backup'
SSH_COMMAND = 'modulinkr-backup-v1'
TOOL = Path('/opt/modulinkr/server-backup/server_backup_capture.py')
SPOOL = Path('/var/lib/modulinkr-backup/scheduled')
LOGIN_HOME = Path('/var/lib/modulinkr-backup-ssh')
AUTHORIZED_KEYS = Path('/etc/ssh/modulinkr-backup.keys')
SSH_CONFIG = Path('/etc/ssh/sshd_config.d/90-modulinkr-backup.conf')
SUDO_RULE = Path('/etc/sudoers.d/modulinkr-backup-capture')
SYSTEMD = Path('/etc/systemd/system')
RECOVERY_UNIT = 'modulinkr-backup-capture-recovery.service'
RECOVERY_TIMER = 'modulinkr-backup-capture-recovery.timer'
OPERATION = re.compile(r'[a-f0-9]{32}\Z')
DIGEST = re.compile(r'[a-f0-9]{64}\Z')
ERROR = re.compile(r'(?:server_)?backup_[a-z0-9_]{1,88}\Z')
MAX_ARCHIVE = 32 * 1024**3
MAX_READ = 1024**2
RETENTION = 48 * 60 * 60
MAX_ATTEMPTS = 3
COMMAND_ENV = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C', 'HOME': '/root'}


def public_key(value):
    if not isinstance(value, str) or not re.fullmatch(r'ssh-ed25519 [A-Za-z0-9+/]{68}(?: [!-~][ -~]{0,127})?', value):
        raise ValueError('backup_access_public_key_invalid')
    token = value.split(' ', 2)[1]
    decoded = base64.b64decode(token, validate=True)
    if len(decoded) != 51 or not decoded.startswith(b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20'):
        raise ValueError('backup_access_public_key_invalid')
    return 'ssh-ed25519 ' + token


def engine():
    path = TOOL.with_name('backup_restore.py')
    check_file(path)
    spec = importlib.util.spec_from_file_location('backup_restore', path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def check_file(path):
    status = path.lstat()
    if not stat.S_ISREG(status.st_mode) or status.st_uid != 0 or status.st_mode & 0o022 or status.st_nlink != 1:
        raise ValueError('backup_access_file_untrusted')


def check_directory(path, *, mode=None):
    status = path.lstat()
    if not stat.S_ISDIR(status.st_mode) or status.st_uid != 0 or status.st_mode & 0o022:
        raise ValueError('backup_access_directory_untrusted')
    if mode is not None and stat.S_IMODE(status.st_mode) != mode:
        raise ValueError('backup_access_directory_untrusted')


def read_authentication_file(path, *, uid, mode):
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(descriptor, 'rb') as source:
        status = os.fstat(source.fileno())
        if (not stat.S_ISREG(status.st_mode) or status.st_uid != uid or status.st_nlink != 1
                or stat.S_IMODE(status.st_mode) != mode):
            raise ValueError('backup_access_credential_inactive')
        value = source.read(1025)
    if not value or len(value) > 1024:
        raise ValueError('backup_access_credential_inactive')
    return value


def authorized_key():
    current = read_authentication_file(AUTHORIZED_KEYS, uid=0, mode=0o644)
    prefix = f'restrict,command="{TOOL}" '.encode('ascii')
    if current.startswith(prefix) and current.endswith(b'\n'):
        key = current[len(prefix):-1].decode('ascii')
        if public_key(key) == key:
            return key
    raise ValueError('backup_access_credential_inactive')


def credential_id(key):
    return sha256(key.encode('ascii')).hexdigest()


def require_current_credential(auth_path, uid):
    if not re.fullmatch(r'/tmp/sshauth\.[A-Za-z0-9]+', auth_path):
        raise ValueError('backup_access_credential_inactive')
    try:
        authenticated = read_authentication_file(auth_path, uid=uid, mode=0o600)
        key = authorized_key()
        if authenticated == b'publickey ' + key.encode('ascii') + b'\n':
            return credential_id(key)
    except (OSError, ValueError):
        pass
    raise ValueError('backup_access_credential_inactive')


def run(*argv, timeout=30):
    return subprocess.run(argv, env=COMMAND_ENV, capture_output=True, check=True, timeout=timeout, text=True).stdout


def install_file(path, content, mode, installed):
    for parent in path.parents:
        check_directory(parent)
    if os.path.lexists(path):
        check_file(path)
        if path.read_bytes() != content or stat.S_IMODE(path.stat().st_mode) != mode:
            raise ValueError('backup_access_installation_conflict')
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(content)
            output.flush()
            os.fchmod(output.fileno(), mode)
            os.fsync(output.fileno())
            os.link(temporary, path)
            installed.append(path)
        finally:
            temporary.unlink(missing_ok=True)
    descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def ssh_configuration():
    return f'''Match User {USERNAME}
    AuthorizedKeysFile {AUTHORIZED_KEYS}
    AuthorizedKeysCommand none
    TrustedUserCAKeys none
    AuthenticationMethods publickey
    ExposeAuthInfo yes
    PubkeyAuthentication yes
    PasswordAuthentication no
    KbdInteractiveAuthentication no
    ForceCommand {TOOL}
    DisableForwarding yes
    PermitTunnel no
    PermitTTY no
    PermitUserRC no
Match all
'''.encode('ascii')


def check_ssh_configuration():
    run('/usr/sbin/sshd', '-t')
    settings = run('/usr/sbin/sshd', '-T', '-C', f'user={USERNAME},host=localhost,addr=127.0.0.1')
    expected = {f'authorizedkeysfile {AUTHORIZED_KEYS}', f'forcecommand {TOOL}', 'disableforwarding yes',
                'permittty no', 'authenticationmethods publickey', 'passwordauthentication no',
                'kbdinteractiveauthentication no', 'authorizedkeyscommand none', 'trustedusercakeys none',
                'permituserrc no', 'permittunnel no', 'exposeauthinfo yes', 'permituserenvironment no'}
    effective = {name.lower() + separator + value for line in settings.splitlines()
                 for name, separator, value in (line.partition(' '),)}
    allowed_environment = [pattern for setting in effective if setting.startswith('acceptenv ')
                           for pattern in setting.split()[1:]]
    if not expected <= effective or any(fnmatchcase('SSH_USER_AUTH', pattern) for pattern in allowed_environment):
        raise ValueError('backup_access_ssh_configuration_inactive')


def checked_upgrade_configuration():
    for path, mode in ((TOOL, 0o755), (SSH_CONFIG, 0o644)):
        for parent in path.parents:
            check_directory(parent)
        check_file(path)
        if stat.S_IMODE(path.stat().st_mode) != mode:
            raise ValueError('backup_access_installation_conflict')
    current = SSH_CONFIG.read_bytes()
    expected = ssh_configuration()
    if current not in (expected, expected.replace(b'    ExposeAuthInfo yes\n', b'')):
        raise ValueError('backup_access_installation_conflict')
    run('/usr/sbin/sshd', '-t')
    return current


def replace_managed_file(path, content, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(content)
            output.flush()
            os.fchmod(output.fileno(), mode)
            os.fsync(output.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def upgrade_ssh_access():
    previous = checked_upgrade_configuration()
    expected = ssh_configuration()
    try:
        if previous != expected:
            replace_managed_file(SSH_CONFIG, expected, 0o644)
        check_ssh_configuration()
        run('/usr/bin/systemctl', 'reload', 'ssh.service')
    except (OSError, ValueError, subprocess.SubprocessError):
        if previous != expected:
            replace_managed_file(SSH_CONFIG, previous, 0o644)
        raise
    # Las sesiones nuevas ya reciben la información de OpenSSH antes de exigirla en el ejecutable.
    replace_managed_file(TOOL, Path(__file__).resolve().read_bytes(), 0o755)


def install(key, mode):
    key = public_key(key)
    try:
        account = getpwnam(USERNAME)
    except KeyError:
        run('/usr/sbin/useradd', '--system', '--no-create-home', '--user-group', '--home-dir', str(LOGIN_HOME),
            '--shell', '/bin/sh', '--comment', 'ModuLinkr Backup', USERNAME)
        account = getpwnam(USERNAME)
    if (account.pw_uid == 0 or account.pw_dir != str(LOGIN_HOME) or account.pw_shell != '/bin/sh'
            or os.getgrouplist(USERNAME, account.pw_gid) != [account.pw_gid]
            or run('/usr/bin/passwd', '-S', USERNAME).split()[1:2] != ['L']):
        raise ValueError('backup_access_account_untrusted')
    try:
        LOGIN_HOME.mkdir(mode=0o755)
    except FileExistsError:
        pass
    else:
        LOGIN_HOME.chmod(0o755)
    check_directory(LOGIN_HOME, mode=0o755)
    installed = []
    try:
        source = Path(__file__).resolve().read_bytes()
        install_file(TOOL, source, 0o755, installed)
        install_file(SUDO_RULE, f'{USERNAME} ALL=(root) NOPASSWD:NOSETENV: {TOOL} ""\n'.encode(), 0o440, installed)
        line = f'restrict,command="{TOOL}" {key}\n'
        install_file(AUTHORIZED_KEYS, line.encode(), 0o644, installed)
        install_file(SSH_CONFIG, ssh_configuration(), 0o644, installed)
        unit = f'''[Unit]
Description=ModuLinkr scheduled backup recovery
After=docker.service

[Service]
Type=oneshot
ExecStart={TOOL} --recover
Restart=on-failure
RestartSec=30s

[Install]
WantedBy=multi-user.target
'''
        install_file(SYSTEMD / RECOVERY_UNIT, unit.encode(), 0o644, installed)
        timer = '''[Unit]
Description=ModuLinkr scheduled backup maintenance

[Timer]
OnBootSec=5min
OnUnitActiveSec=1h

[Install]
WantedBy=timers.target
'''
        install_file(SYSTEMD / RECOVERY_TIMER, timer.encode(), 0o644, installed)
        run('/usr/sbin/visudo', '-c', '-q')
        check_ssh_configuration()
        run('/usr/bin/systemctl', 'daemon-reload')
        run('/usr/bin/systemctl', 'enable', '--now', RECOVERY_UNIT, RECOVERY_TIMER)
        run('/usr/bin/systemctl', 'reload', 'ssh.service')
    except (OSError, ValueError, subprocess.SubprocessError):
        for unit_name in (RECOVERY_TIMER, RECOVERY_UNIT):
            with suppress(OSError, subprocess.SubprocessError):
                if SYSTEMD / unit_name in installed:
                    run('/usr/bin/systemctl', 'disable', '--now', unit_name)
        for path in reversed(installed):
            path.unlink(missing_ok=True)
        with suppress(OSError, subprocess.SubprocessError):
            run('/usr/bin/systemctl', 'daemon-reload')
        raise
    return {'version': 1, 'username': USERNAME, 'mode': mode}


def request(raw):
    if len(raw) > 4096:
        raise ValueError('backup_access_request_invalid')
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ValueError('backup_access_request_invalid') from None
    if not isinstance(data, dict) or not isinstance(action := data.get('action'), str):
        raise ValueError('backup_access_request_invalid')
    fields = {'probe': set(), 'start': {'operation_id'}, 'status': {'operation_id'},
              'read': {'operation_id', 'offset'}, 'ack': {'operation_id', 'sha256'}}
    expected = fields.get(action, set()) | {'action'}
    if action == 'start' and 'include_recovery_authority' in data:
        expected.add('include_recovery_authority')
        if type(data['include_recovery_authority']) is not bool:
            raise ValueError('backup_access_request_invalid')
    if action not in fields or set(data) != expected:
        raise ValueError('backup_access_request_invalid')
    if action != 'probe' and (not isinstance(data['operation_id'], str) or not OPERATION.fullmatch(data['operation_id'])):
        raise ValueError('backup_access_request_invalid')
    if action == 'read' and (type(data['offset']) is not int or not 0 <= data['offset'] < MAX_ARCHIVE):
        raise ValueError('backup_access_request_invalid')
    if action == 'ack' and (not isinstance(data['sha256'], str) or not DIGEST.fullmatch(data['sha256'])):
        raise ValueError('backup_access_request_invalid')
    return data


def unit_name(operation):
    return 'modulinkr-backup-capture-' + operation + '.service'


@contextmanager
def spool_lock(backup):
    backup._private_dir(SPOOL.parent, create=True)
    directory = backup._private_dir(SPOOL, create=True)
    descriptor = os.open(directory / 'lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'rb') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield directory


def state(backup, directory):
    try:
        return backup._decode(backup._read(directory / 'state.json'))
    except FileNotFoundError:
        return {'state': 'missing'}


def finish(backup, directory, result):
    backup._write(directory / 'state.json', backup._json(result))


def capture_policy(backup, directory):
    try:
        value = backup._read(directory / 'include-recovery-authority', 1)
    except FileNotFoundError:
        return None
    if value not in (b'0', b'1'):
        raise ValueError('backup_capture_failed')
    return value == b'1'


def running(operation):
    status = run('/usr/bin/systemctl', 'show', '-p', 'ActiveState', '--value', unit_name(operation)).strip()
    return status in {'active', 'activating', 'reloading', 'deactivating'}


def cleanup_directory(backup, directory):
    shutil.rmtree(directory)
    backup._sync_dir(directory.parent)


def prune(backup):
    with spool_lock(backup) as spool:
        cutoff = time.time() - RETENTION
        for directory in spool.iterdir():
            if not OPERATION.fullmatch(directory.name):
                continue
            backup._private_dir(directory)
            previous = state(backup, directory)['state']
            if previous == 'complete':
                (directory / 'snapshot.tar.gz').unlink(missing_ok=True)
            if directory.stat().st_mtime < cutoff and (previous != 'running' or not running(directory.name)):
                cleanup_directory(backup, directory)


def capture_owner(backup, directory):
    try:
        owner = backup._read(directory / 'owner.sha256', 64).decode('ascii')
    except FileNotFoundError:
        return None
    if not DIGEST.fullmatch(owner):
        raise ValueError('backup_access_file_untrusted')
    return owner


def rotate_credential(backup, old_key, new_key):
    new_key = public_key(new_key)
    with spool_lock(backup) as spool:
        if authorized_key() != old_key:
            raise ValueError('backup_access_credential_inactive')
        if old_key == new_key:
            return
        # Se separan las capturas antes del cambio. Un fallo conserva el acceso de la clave todavía vigente.
        for directory in spool.iterdir():
            if not OPERATION.fullmatch(directory.name):
                continue
            backup._private_dir(directory)
            if capture_owner(backup, directory) is None:
                before = directory.stat()
                backup._write(directory / 'owner.sha256', credential_id(old_key).encode('ascii'))
                os.utime(directory, ns=(before.st_atime_ns, before.st_mtime_ns))
                backup._sync_dir(directory)
        line = f'restrict,command="{TOOL}" {new_key}\n'.encode('ascii')
        replace_managed_file(AUTHORIZED_KEYS, line, 0o644)


def collect(backup, spool, operation, now, owner):
    for existing in spool.iterdir():
        if existing.name == operation or not OPERATION.fullmatch(existing.name):
            continue
        backup._private_dir(existing)
        current = state(backup, existing)['state']
        if current == 'running':
            if running(existing.name):
                raise ValueError('backup_capture_busy')
            finish(backup, existing, {'state': 'failed', 'error': 'backup_capture_interrupted'})
        if existing.stat().st_mtime < now - RETENTION:
            cleanup_directory(backup, existing)
        elif current == 'ready' and capture_owner(backup, existing) in (None, owner):
            raise ValueError('backup_capture_transfer_pending')
        elif current == 'complete':
            (existing / 'snapshot.tar.gz').unlink(missing_ok=True)


def start(backup, spool, directory, current, *, owner, include_recovery_authority):
    operation = directory.name
    policy = capture_policy(backup, directory)
    if policy is True and not include_recovery_authority and current['state'] != 'complete':
        raise ValueError('backup_capture_mode_conflict')
    if current['state'] not in ('missing', 'failed'):
        return current
    try:
        attempts = int(backup._read(directory / 'attempts', 8))
    except FileNotFoundError:
        attempts = 0
    if attempts >= MAX_ATTEMPTS:
        return {**current, 'exhausted': True}
    collect(backup, spool, operation, time.time(), owner)
    if attempts:
        if running(operation):
            return {'state': 'running'}
        backup.resume_pending(capture_only=True, operation_id=operation)
        (directory / 'snapshot.tar.gz').unlink(missing_ok=True)
        for stage in directory.glob('.snapshot-*'):
            shutil.rmtree(stage)
    else:
        backup._private_dir(directory, create=True)
    if policy is None:
        policy = include_recovery_authority if not attempts else False
        backup._write(directory / 'include-recovery-authority', b'1' if policy else b'0')
    backup._write(directory / 'attempts', str(attempts + 1).encode('ascii'))
    current = {'state': 'running'}
    finish(backup, directory, current)
    try:
        run('/usr/bin/systemd-run', '--quiet', '--no-block', '--collect', '--unit=' + unit_name(operation),
            '--property=Type=exec', '--property=RuntimeMaxSec=3h', f'--property=OnFailure={RECOVERY_UNIT}',
            '--property=ExecStopPost=' + str(TOOL) + ' --recover ' + operation, str(TOOL), '--capture', operation)
    except (OSError, subprocess.SubprocessError):
        current = {'state': 'failed', 'error': 'backup_capture_start_failed'}
        finish(backup, directory, current)
    return current


def rpc(backup, data, *, owner):
    action = data['action']
    with spool_lock(backup) as spool:
        # Una sesión SSH que entró antes del relevo puede haber esperado el bloqueo.
        if owner != credential_id(authorized_key()):
            raise ValueError('backup_access_credential_inactive')
        if action == 'probe':
            return {'version': 1, 'mode': backup._mode(None)}
        operation = data['operation_id']
        directory = spool / operation
        if os.path.lexists(directory):
            backup._private_dir(directory)
            if capture_owner(backup, directory) not in (None, owner):
                if action == 'status':
                    return {'state': 'missing'}
                raise ValueError('backup_capture_not_ready')
        current = state(backup, directory)
        if current['state'] == 'running' and not running(operation):
            current = {'state': 'failed', 'error': 'backup_capture_interrupted'}
            finish(backup, directory, current)
        if action == 'start':
            return start(backup, spool, directory, current, owner=owner,
                         include_recovery_authority=data.get('include_recovery_authority', False))
        if action == 'status':
            return current
        if action == 'ack':
            if current['state'] not in ('ready', 'complete') or current['sha256'] != data['sha256']:
                raise ValueError('backup_capture_not_ready')
            if current['state'] == 'ready':
                finish(backup, directory, {'state': 'complete', 'sha256': current['sha256']})
            (directory / 'snapshot.tar.gz').unlink(missing_ok=True)
            backup._sync_dir(directory)
            return {'state': 'complete'}
        if current['state'] != 'ready' or data['offset'] >= current['size']:
            raise ValueError('backup_capture_not_ready')
        with backup._regular(directory / 'snapshot.tar.gz') as (stream, info):
            if info.st_uid != os.geteuid() or info.st_mode & 0o077 or info.st_size != current['size']:
                raise ValueError('backup_access_file_untrusted')
            stream.seek(data['offset'])
            block = stream.read(MAX_READ)
        return {'block': base64.b64encode(block).decode('ascii')}


def capture(backup, operation):
    directory = backup._private_dir(SPOOL / operation)
    path = directory / 'snapshot.tar.gz'
    try:
        include_recovery_authority = capture_policy(backup, directory) is True
        with tempfile.TemporaryDirectory(dir=directory, prefix='.snapshot-') as name:
            stage = Path(name)
            result = backup.capture(stage, operation_id=operation, include_recovery_authority=include_recovery_authority)
            if not include_recovery_authority and any(stage.rglob('node-replacement.key')):
                raise ValueError('backup_capture_failed')
            with path.open('xb') as output:
                os.fchmod(output.fileno(), 0o600)
                with tarfile.open(fileobj=output, mode='w:gz', compresslevel=3) as package:
                    for member in sorted(stage.rglob('*')):
                        if member.is_symlink():
                            raise ValueError('backup_access_file_untrusted')
                        if member.is_file():
                            package.add(member, arcname=member.relative_to(stage).as_posix(), recursive=False)
                output.flush()
                os.fsync(output.fileno())
            with path.open('rb') as stream:
                size = os.fstat(stream.fileno()).st_size
                if not 0 < size <= MAX_ARCHIVE:
                    raise ValueError('backup_upload_too_large')
                digest = sha256()
                while block := stream.read(MAX_READ):
                    digest.update(block)
            fields = ('host', 'server_version', 'source_fingerprint', 'created_at', 'snapshot_id')
            result = {field: result[field] for field in fields}
            result.update(state='ready', size=size, sha256=digest.hexdigest(),
                          include_recovery_authority=include_recovery_authority)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        path.unlink(missing_ok=True)
        result = {'state': 'failed', 'error': error_code(error, 'backup_capture_failed')}
    with spool_lock(backup):
        finish(backup, directory, result)


def error_code(error, fallback):
    return str(error) if isinstance(error, ValueError) and ERROR.fullmatch(str(error)) else fallback


def main():
    uid = os.geteuid()
    if uid != 0:
        if sys.argv[1:] or os.environ.get('SSH_ORIGINAL_COMMAND') != SSH_COMMAND:
            raise SystemExit('backup_access_command_invalid')
        # Se comprueba la clave vigente cuando llega la petición, aunque la sesión SSH ya estuviera abierta.
        raw = sys.stdin.buffer.readline(4097)
        owner = require_current_credential(os.environ.get('SSH_USER_AUTH', ''), uid)
        result = subprocess.run(['/usr/bin/sudo', '-n', '--', str(TOOL)], env=COMMAND_ENV,
                                input=owner.encode('ascii') + b'\n' + raw)
        raise SystemExit(result.returncode)
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(COMMAND_ENV)
    sys.dont_write_bytecode = True
    backup = engine()
    args = sys.argv[1:]
    if not args:
        owner = sys.stdin.buffer.readline(65).decode('ascii').removesuffix('\n')
        print(json.dumps(rpc(backup, request(sys.stdin.buffer.readline(4097)), owner=owner)), flush=True)
    elif args == ['--recover'] or len(args) == 2 and args[0] == '--recover' and OPERATION.fullmatch(args[1]):
        backup.resume_pending(capture_only=True, operation_id=args[1] if len(args) == 2 else None)
        if len(args) == 1:
            prune(backup)
    elif len(args) == 2 and args[0] == '--capture' and OPERATION.fullmatch(args[1]):
        capture(backup, args[1])
    else:
        raise ValueError('backup_access_command_invalid')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(error_code(error, 'backup_access_failed')) from None
