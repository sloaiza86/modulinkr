"""Transporte SSH para la instalación acotada del Servidor."""

from base64 import b64decode, b64encode
from contextlib import contextmanager
from hashlib import sha256
import hmac
import ipaddress
import os
from pathlib import Path
import re
import selectors
from shlex import quote
import subprocess
import tempfile
import threading
import time

from setup_state import SESSION_LIFETIME, SetupError


HOST = re.compile(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*\Z')
USER = re.compile(r'[a-z_][a-z0-9_-]{0,31}\Z')
FINGERPRINT = re.compile(r'SHA256:[A-Za-z0-9+/]{43}\Z')
KEY_ALGORITHMS = ('ssh-ed25519', 'ecdsa-sha2-nistp256', 'ecdsa-sha2-nistp384', 'ecdsa-sha2-nistp521', 'ssh-rsa')
COMMANDS = {
    'run': '/usr/bin/python3 -I -',
    'check': '/usr/bin/true',
    'docker': '/usr/bin/docker compose version',
}
SUDO_PROMPT = b'MODULINKR_SUDO_PASSWORD> '
PROGRAM_READY = b'MODULINKR_INSTALL_READY\n'
RUN_AUTHENTICATED = (
    'LC_ALL=C /usr/bin/sudo -S -p ' + quote(SUDO_PROMPT.decode()) + ' -- /usr/bin/python3 -I -c '
    + quote(f'import os; os.write(1, {PROGRAM_READY!r}); os.execv("/usr/bin/python3", ["/usr/bin/python3", "-I", "-"])')
)


def host_address(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 253:
        raise SetupError('setup_request_invalid')
    try:
        address = ipaddress.ip_address(value.strip('[]'))
        if address.is_unspecified or address.is_multicast or address.is_loopback or address.is_link_local:
            raise SetupError('setup_request_invalid')
        return str(address)
    except SetupError:
        raise
    except ValueError:
        if not HOST.fullmatch(value):
            raise SetupError('setup_request_invalid') from None
        return value.lower()


def host_keys(rows):
    keys = {}
    for row in rows.splitlines():
        parts = row.split()
        if len(parts) != 3 or parts[1] not in KEY_ALGORITHMS or len(parts[2]) > 8192:
            continue
        try:
            binary = b64decode(parts[2], validate=True)
            size = int.from_bytes(binary[:4], 'big')
            if binary[4:4 + size] != parts[1].encode('ascii'):
                continue
        except (ValueError, UnicodeError):
            continue
        fingerprint = 'SHA256:' + b64encode(sha256(binary).digest()).decode('ascii').rstrip('=')
        keys[fingerprint] = (parts[1], parts[2])
    return keys


def matching_key(rows, expected):
    for fingerprint, key in host_keys(rows).items():
        if hmac.compare_digest(fingerprint, expected):
            return key
    raise SetupError('setup_host_unverified')


def scan_host(host):
    try:
        discovery = subprocess.run(
            ['ssh-keyscan', '-T', '5', '-t', 'ed25519,ecdsa,rsa', '--', host],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=9, check=False, text=True,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise SetupError('setup_server_unreachable') from None
    return discovery.stdout


def discover_host(host, remembered):
    keys = host_keys(scan_host(host))
    if not keys:
        raise SetupError('setup_server_unreachable')
    fingerprint = remembered if remembered in keys else min(keys, key=lambda value: KEY_ALGORITHMS.index(keys[value][0]))
    algorithm = keys[fingerprint][0]
    return {'host': host, 'port': 22, 'algorithm': algorithm, 'fingerprint': fingerprint,
            'trust': 'known' if remembered == fingerprint else 'changed' if remembered else 'new'}


def _run_authenticated(argv, password, program, timeout, **options):
    # El programa recibe su entrada solo después de que sudo arranca Python.
    deadline = time.monotonic() + timeout
    output, errors = bytearray(), bytearray()
    answered = False
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options) as process:
        try:
            with selectors.DefaultSelector() as streams:
                streams.register(process.stdout, selectors.EVENT_READ, output)
                streams.register(process.stderr, selectors.EVENT_READ, errors)
                while streams.get_map() and PROGRAM_READY not in output:
                    ready = streams.select(max(0, deadline - time.monotonic()))
                    if not ready:
                        raise subprocess.TimeoutExpired(argv, timeout)
                    for source, _ in ready:
                        data = os.read(source.fd, 16384)
                        if not data:
                            streams.unregister(source.fileobj)
                        source.data.extend(data)
                    prompts = errors.count(SUDO_PROMPT)
                    if prompts and not answered:
                        process.stdin.write(password + b'\n')
                        process.stdin.flush()
                        answered = True
                    elif prompts > 1 and process.stdin is not None:
                        process.stdin.close()
                        process.stdin = None
            started = PROGRAM_READY in output
            rest, stderr = process.communicate(input=program if started else None,
                                               timeout=max(0, deadline - time.monotonic()))
            if not started and process.returncode == 0:
                raise SetupError('setup_request_failed')
            return subprocess.CompletedProcess(argv, process.returncode,
                                               bytes(output).replace(PROGRAM_READY, b'', 1) + rest,
                                               bytes(errors) + stderr)
        except BaseException:
            process.kill()
            process.wait()
            raise


class InstallAccess:
    """Conserva la clave y la comprobación SSH durante la sesión de alta."""

    def __init__(self):
        self.lock = threading.Lock()
        self.token = self.keys = self.checked = self.expiry = None

    def _forget(self):
        if self.expiry is not None:
            self.expiry.cancel()
        self.token = self.keys = self.checked = self.expiry = None

    def expire(self, token):
        with self.lock:
            if token == self.token:
                self._forget()

    def public_key(self, token):
        with self.lock:
            if token != self.token:
                self._forget()
                with tempfile.TemporaryDirectory(prefix='modulinkr-key-') as directory:
                    path = Path(directory) / 'install'
                    try:
                        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'modulinkr-install',
                                        '-f', str(path)], capture_output=True, timeout=8, check=True)
                    except (OSError, subprocess.SubprocessError):
                        raise SetupError('setup_ssh_key_unavailable') from None
                    self.keys = (path.read_bytes(), path.with_suffix('.pub').read_text(encoding='ascii').strip())
                self.token = token
                self.expiry = threading.Timer(SESSION_LIFETIME, self.expire, args=(token,))
                self.expiry.daemon = True
                self.expiry.start()
            return self.keys[1]

    def destination(self, token, payload, fingerprint):
        with self.lock:
            if token != self.token:
                raise SetupError('setup_ssh_key_unavailable')
            key = self.keys[0]
        remote = Remote(payload['address'], payload['sshUser'], key, fingerprint, payload['sudoPassword'])
        with remote.connect() as command:
            command('check', timeout=20)
            if payload['mode'] in ('container', 'cohosted'):
                command('docker', timeout=30)
        with self.lock:
            if token != self.token:
                raise SetupError('setup_session_required')
            self.checked = (payload['mode'], remote)

    def checked_remote(self, token, payload):
        with self.lock:
            if token == self.token and self.checked is not None:
                mode, remote = self.checked
                if mode == payload['mode'] and (remote.host, remote.username, remote.fingerprint) == (
                        host_address(payload['address']), payload['sshUser'], payload['sshFingerprint']):
                    return remote
        raise SetupError('setup_ssh_check_required')

    def release(self, token, remote):
        with self.lock:
            if token == self.token and self.checked is not None and self.checked[1] is remote:
                self.checked = None


class Remote:
    def __init__(self, host, username, private_key, fingerprint, sudo_password=''):
        self.host = host_address(host)
        if (not isinstance(username, str) or not USER.fullmatch(username)
                or not isinstance(fingerprint, str) or not FINGERPRINT.fullmatch(fingerprint)
                or not isinstance(sudo_password, str) or len(sudo_password) > 1024
                or any(character in sudo_password for character in '\r\n\0')):
            raise SetupError('setup_request_invalid')
        self.username = username
        self.private_key = private_key
        self.sudo_password = sudo_password
        self.fingerprint = fingerprint

    @contextmanager
    def connect(self):
        key, blob = matching_key(scan_host(self.host), self.fingerprint)
        with tempfile.TemporaryDirectory(prefix='modulinkr-ssh-') as private:
            private = Path(private)
            host_key = private / 'known_hosts'
            host_key.write_text(f'modulinkr-install {key} {blob}\n')
            host_key.chmod(0o600)
            identity = private / 'identity'
            identity.touch(mode=0o600)
            identity.write_bytes(self.private_key)
            yield lambda action, payload=None, timeout=60: self._run(
                action, payload, timeout, host_key, identity, key,
            )

    def _run(self, action, payload, timeout, host_key, identity, key):
        command = 'LC_ALL=C /usr/bin/sudo -n -- ' + COMMANDS[action]
        data = payload or b''
        if self.sudo_password:
            if action == 'run':
                command = RUN_AUTHENTICATED
            else:
                command = "LC_ALL=C /usr/bin/sudo -S -p '' -- " + COMMANDS[action]
                data = self.sudo_password.encode('utf-8') + b'\n'
        algorithms = 'rsa-sha2-512,rsa-sha2-256' if key == 'ssh-rsa' else key
        settings = {
            'UserKnownHostsFile': str(host_key), 'GlobalKnownHostsFile': '/dev/null',
            'HostKeyAlias': 'modulinkr-install', 'StrictHostKeyChecking': 'yes',
            'HostKeyAlgorithms': algorithms, 'UpdateHostKeys': 'no', 'VerifyHostKeyDNS': 'no',
            'PreferredAuthentications': 'publickey', 'PubkeyAuthentication': 'yes', 'PasswordAuthentication': 'no',
            'KbdInteractiveAuthentication': 'no', 'BatchMode': 'yes', 'ConnectTimeout': '8',
            'IdentitiesOnly': 'yes', 'IdentityAgent': 'none', 'ForwardAgent': 'no',
            'ClearAllForwardings': 'yes', 'PermitLocalCommand': 'no', 'RequestTTY': 'no',
            'ServerAliveInterval': '10', 'ServerAliveCountMax': '3',
        }
        options = [item for name, value in settings.items() for item in ('-o', f'{name}={value}')]
        argv = ['ssh', '-F', '/dev/null', *options, '-i', str(identity), '-l', self.username, '--', self.host, command]
        process_options = dict(cwd=host_key.parent, env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C'},
                               start_new_session=True)
        try:
            if self.sudo_password and action == 'run':
                result = _run_authenticated(argv, self.sudo_password.encode('utf-8'), data, timeout, **process_options)
            else:
                result = subprocess.run(argv, input=data, capture_output=True, timeout=timeout, check=False, **process_options)
        except (OSError, subprocess.TimeoutExpired):
            raise SetupError('setup_install_status_unknown' if action == 'run' else 'setup_server_unreachable') from None
        if result.returncode:
            failure = (result.stderr or b'').lower()
            if action == 'run':
                reason = failure.strip().rsplit(b'\n', 1)[-1].removeprefix(SUDO_PROMPT.lower())
                if re.fullmatch(b'setup_(?:acme|certificate)_[a-z_]+|setup_install_status_unknown|bootstrap_stage:[a-z_]+:[a-z_]+|(?:server_)?backup_[a-z_]+', reason):
                    raise SetupError(reason.decode())
            if b'host key verification failed' in failure or b'remote host identification has changed' in failure:
                raise SetupError('setup_host_unverified')
            if b'not in the sudoers' in failure or b'not allowed to' in failure or b'may not run sudo' in failure:
                raise SetupError('setup_privilege_required')
            if self.sudo_password and (b'incorrect password' in failure or b'sorry, try again' in failure):
                raise SetupError('setup_sudo_password_invalid')
            if b'sudo: a password is required' in failure:
                raise SetupError('setup_sudo_unavailable' if self.sudo_password else 'setup_sudo_password_required')
            if result.returncode == 255:
                if b'permission denied' in failure:
                    raise SetupError('setup_ssh_key_denied')
                raise SetupError('setup_install_status_unknown' if action == 'run' else 'setup_server_unreachable')
            if action == 'docker':
                raise SetupError('setup_docker_required')
            raise SetupError('setup_request_failed')
        return result.stdout
