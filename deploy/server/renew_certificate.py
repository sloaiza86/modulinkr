"""Prepara, valida y activa el certificado público compartido por el Servidor."""

from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import stat
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
import time

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.x509.oid import NameOID

import setup_tls


PUBLIC_TARGETS = ('api_server', 'mqtt_server', 'keycloak_server')
FILE_ERRORS = (OSError, ValueError, subprocess.SubprocessError)
TRANSITION_SECONDS = 86400
NATIVE_ACME_STATE = Path('/etc/letsencrypt')
NATIVE_ACME_WEBROOT = Path('/var/www/html')
NATIVE_ACME_USER_CONFIG = Path('/root/.config/letsencrypt/cli.ini')
NATIVE_ACME_LOCK = Path('/var/lib/modulinkr-package-update/lock')
LETS_ENCRYPT = 'https://acme-v02.api.letsencrypt.org/directory'
ACME_UNAVAILABLE = 'setup_acme_provider_unavailable'


def write(path, value, *, preserve=False):
    properties = path.stat() if preserve else None
    with NamedTemporaryFile(dir=path.parent, prefix='.server-tls-', delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(value)
            if properties is not None:
                os.fchown(file.fileno(), properties.st_uid, properties.st_gid)
                os.fchmod(file.fileno(), stat.S_IMODE(properties.st_mode))
            file.flush()
            os.fsync(file.fileno())
            temporary.replace(path)
            descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        finally:
            temporary.unlink(missing_ok=True)


def replace(path, value):
    write(path, value, preserve=True)


def fingerprint(certificate):
    return x509.load_pem_x509_certificate(certificate).fingerprint(hashes.SHA256()).hex()


def details(certificate):
    leaf = x509.load_pem_x509_certificate(certificate)
    names = leaf.issuer.get_attributes_for_oid(NameOID.COMMON_NAME)
    issuer = names[0].value if names else leaf.issuer.rfc4514_string()
    return dict(fingerprint=fingerprint(certificate), issuer=issuer[:128],
                not_after=leaf.not_valid_after_utc.timestamp())


def verify_services(host, certificate, authority, *, seconds=36):
    digest = bytes.fromhex(fingerprint(certificate))
    context = setup_tls.trusted_context(authority.decode())
    stop = time.monotonic() + seconds
    for port in (443, 8444, 8883):
        while True:
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=3) as connection:
                    with context.wrap_socket(connection, server_hostname=host) as channel:
                        if hashlib.sha256(channel.getpeercert(binary_form=True)).digest() == digest:
                            break
            except OSError:
                pass
            if time.monotonic() >= stop:
                raise ValueError('certificate_service_tls_unverified')
            time.sleep(0.5)


def protected_directory(path):
    metadata = path.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o022:
        raise ValueError(ACME_UNAVAILABLE)


def protected_acme_file(path, boundary, *, archive=None, private=False):
    try:
        resolved = path.resolve(strict=True)
    except RuntimeError as error:
        raise ValueError(ACME_UNAVAILABLE) from error
    if not path.parent.is_relative_to(boundary) or (resolved != path and
            (archive is None or not resolved.is_relative_to(archive))):
        raise ValueError(ACME_UNAVAILABLE)
    for parent in {path.parent, resolved.parent}:
        while parent != boundary:
            protected_directory(parent)
            parent = parent.parent
    protected_directory(boundary)
    metadata = resolved.lstat()
    if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.geteuid() or
            metadata.st_mode & (0o077 if private else 0o022) or not 0 < metadata.st_size <= 65536):
        raise ValueError(ACME_UNAVAILABLE)
    return resolved.read_text()


def native_webroot_lineage(profile, host, authority):
    config = json.loads(protected_acme_file(profile, profile.parent))
    roots = setup_tls.pem_blocks(authority.decode())
    if (not isinstance(config, dict) or config.keys() != {'lineage', 'root_sha256'} or
            not isinstance(config['lineage'], str) or
            not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,252}', config['lineage']) or
            not setup_tls.public_name(host) or len(roots) != 1 or
            config['root_sha256'] != fingerprint(roots[0])):
        raise ValueError(ACME_UNAVAILABLE)
    protected_directory(NATIVE_ACME_WEBROOT.parent)
    for path in (NATIVE_ACME_WEBROOT, NATIVE_ACME_WEBROOT / '.well-known',
                 NATIVE_ACME_WEBROOT / '.well-known/acme-challenge'):
        if path == NATIVE_ACME_WEBROOT or path.exists() or path.is_symlink():
            protected_directory(path)
    for path in (NATIVE_ACME_STATE / 'cli.ini', NATIVE_ACME_USER_CONFIG):
        if path.exists() or path.is_symlink():
            options = protected_acme_file(path, path.parent)
            if any(not re.fullmatch(r'\s*(?:#.*|max-log-backups\s*=\s*0|preconfigured-renewal\s*=\s*True)?\s*', line)
                   for line in options.splitlines()):
                raise ValueError(ACME_UNAVAILABLE)
    name = config['lineage']
    archive = NATIVE_ACME_STATE / 'archive' / name
    live = NATIVE_ACME_STATE / 'live' / name
    renewal = protected_acme_file(NATIVE_ACME_STATE / 'renewal' / (name + '.conf'), NATIVE_ACME_STATE)
    files = {'archive_dir': archive, 'cert': live / 'cert.pem', 'privkey': live / 'privkey.pem',
             'chain': live / 'chain.pem', 'fullchain': live / 'fullchain.pem'}
    if (re.search(r'''(?mi)^\s*['"]?(?:pre|post|deploy|renew)[_-]hook['"]?\s*=''', renewal) or
            any(re.findall(rf'(?m)^\s*{field}\s*=\s*(\S+)\s*$', renewal) != [str(path)]
                for field, path in files.items())):
        raise ValueError(ACME_UNAVAILABLE)
    return name, live, archive


def native_webroot_material(host, live, archive, aliases=()):
    chain = protected_acme_file(live / 'fullchain.pem', NATIVE_ACME_STATE, archive=archive)
    key = protected_acme_file(live / 'privkey.pem', NATIVE_ACME_STATE, archive=archive, private=True)
    leaf = x509.load_pem_x509_certificate(chain.encode())
    try:
        names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound as error:
        raise ValueError(ACME_UNAVAILABLE) from error
    if set(names) != {x509.DNSName(name) for name in (host, *aliases)}:
        raise ValueError(ACME_UNAVAILABLE)
    return chain, key


class PublicCertificateOperations:
    def __init__(self, platform, state_dir, *, trust=None):
        self.platform = platform
        self.directory = Path(state_dir)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        managed = platform == 'compose'
        if managed:
            base = Path('/etc/modulinkr/server-tls')
            self.leaf, self.key, self.root = (base / name for name in ('server.pem', 'server.key', 'service-ca.pem'))
            self.marker, self.provider = base / 'generation', base / 'acme-host'
            self.acme = base.parent / 'bootstrap/acme'
            self.hostname, self.local_ca_key = base / 'host', self.acme.parent / 'service-ca.key'
            self.paths = ((self.leaf,), (self.key,), (self.root,))
        else:
            base, broker = Path('/etc/modulinkr-bootstrap'), Path('/etc/mosquitto/certs')
            self.leaf, self.key, self.root = (base / name for name in ('tls.pem', 'tls.key', 'tls-ca.pem'))
            self.marker, self.provider, self.acme = None, base / 'renewal-host', base / 'acme'
            self.hostname, self.local_ca_key = base / 'service-host', broker / 'ca.key'
            self.paths = ((self.leaf, broker / 'server.crt'), (self.key, broker / 'server.key'),
                          (self.root, broker / 'ca.crt'))
        self.endpoint = Path('/etc/modulinkr/mqtt-endpoint.json')
        self.journal = self.directory / 'activation'
        self.mode_file = self.directory / 'issuer-mode'
        self.trust = trust
        self.probe = None
        self.probe_port = os.environ.get('MODULINKR_PUBLIC_TLS_PROBE_PORT')
        self.client_ca = Path('/etc/modulinkr/pki/client_ca.pem')

    def _host(self):
        marker = self.provider if self.provider.is_file() else self.hostname
        if self.platform == 'native' and not marker.is_file():
            host = json.loads(Path('/var/lib/modulinkr-bootstrap/installation.json').read_text())['host']
        else:
            host = marker.read_text().strip()
        return setup_tls.normalize_host(host)

    def _local_issuer(self):
        try:
            info = self.local_ca_key.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o037:
                return None
            issuer = x509.load_pem_x509_certificate(self.root.read_bytes())
            signer = serialization.load_pem_private_key(self.local_ca_key.read_bytes(), password=None)
            if (isinstance(signer, RSAPrivateKey)
                    and issuer.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
                    == signer.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)):
                return issuer, signer
        except (OSError, ValueError, TypeError):
            pass
        return None

    def _webroot_profile(self):
        if self.platform != 'native' or self.provider.is_file():
            return None
        path = self.hostname.with_name('webroot-acme.json')
        return path if path.exists() or path.is_symlink() else None

    def current_mode(self, _target):
        if self.mode_file.is_file():
            return self.mode_file.read_text().strip()
        if self.provider.is_file() or self._webroot_profile() is not None:
            return 'public_acme'
        return 'local' if self._local_issuer() is not None else 'organization_manual'

    def capabilities(self):
        if self.journal.exists():
            return {}
        try:
            current = fingerprint(self.leaf.read_bytes())
            self._host()
            if any(not path.is_file() for pair in self.paths for path in pair) or not self.endpoint.is_file():
                return {}
            if self.platform == 'native' and any(fingerprint(path.read_bytes()) != current for path in self.paths[0]):
                return {}
            if self.current_mode('api_server') == 'public_acme':
                profile = self._webroot_profile()
                if profile is None:
                    setup_tls.viewer_policy(self._host(), '000000000000')
                else:
                    host, _, live, archive = self._webroot_lineage(profile)
                    native_webroot_material(host, live, archive, self._aliases())
                if not shutil.which('certbot'):
                    return {}
        except FILE_ERRORS:
            return {}
        return dict.fromkeys(PUBLIC_TARGETS, current)

    def modes(self):
        modes = [self.current_mode('api_server')]
        if self._probe_port() and 'organization_manual' not in modes:
            modes.append('organization_manual')
        return {target: modes for target in self.capabilities()}

    def _probe_port(self):
        if self.trust is None or not self.probe_port:
            return None
        try:
            port = int(self.probe_port)
        except ValueError:
            return None
        return port if str(port) == self.probe_port and 1024 <= port <= 65535 and port not in (2222, 8444, 8883, 8884, 8885) else None

    def _start_probe(self, path, plan):
        from api.public_trust_probe import PublicTrustProbe

        if self.probe and self.probe.listener.request_id == plan['request_id'] and self.probe.thread.is_alive():
            return
        self._stop_probe()
        bind = os.environ.get('MODULINKR_PUBLIC_TLS_PROBE_BIND', '0.0.0.0')
        if not isinstance(ipaddress.ip_address(bind), ipaddress.IPv4Address):
            raise ValueError('certificate_service_trust_probe_unavailable')
        self.probe = PublicTrustProbe((bind, plan['probe_port']), path / 'certificate.pem', path / 'key.pem',
                                     self.client_ca, plan['request_id'], plan['expires_at'], self.trust.observe)

    def _stop_probe(self):
        if self.probe:
            self.probe.close()
            self.probe = None

    def resume_probe(self):
        if self.trust is None:
            return
        plan = self.trust.current()
        if not plan:
            return
        path = self._candidate_path(plan['request_id'])
        try:
            matches_candidate = (self._probe_port() == plan['probe_port']
                                 and self.capabilities().get('api_server') == plan['expected_fingerprint']
                                 and fingerprint((path / 'certificate.pem').read_bytes()) == plan['candidate_fingerprint'])
        except (OSError, ValueError):
            matches_candidate = False
        if not matches_candidate:
            self.trust.finish(plan['request_id'])
            return
        try:
            self._start_probe(path, plan)
        except (OSError, ValueError):
            print('event=server.public_trust_probe_unavailable', flush=True)

    def _prepare_transition(self, path, values, request_id, deployment_id, expected, approved_root):
        port = self._probe_port()
        if not port or not deployment_id:
            raise ValueError('certificate_service_trust_change_required')
        root = fingerprint(values[2])
        if root != approved_root:
            raise ValueError('issuer_root_approval_required')
        previous = self.trust.current()
        plan = dict(request_id=request_id, deployment_id=deployment_id,
                    expected_fingerprint=expected, candidate_fingerprint=fingerprint(values[0]),
                    old_ca=self.root.read_text(), next_ca=values[2].decode(), next_root_fingerprint=root,
                    probe_port=port, expires_at=int(time.time()) + TRANSITION_SECONDS)
        if previous and previous['request_id'] == request_id:
            plan['expires_at'] = previous['expires_at']
        self.trust.publish(plan)
        try:
            self._start_probe(path, plan)
        except (OSError, ValueError) as error:
            self.trust.finish(request_id)
            raise ValueError('certificate_service_trust_probe_unavailable') from error

    def _reload(self):
        if self.marker is None:
            subprocess.run(['nginx', '-t'], check=True, timeout=10)
            subprocess.run(['systemctl', 'restart', 'nginx.service', 'mosquitto.service'], check=True, timeout=30)
        else:
            write(self.marker, (secrets.token_hex(12) + '\n').encode())

    def recover(self):
        if not self.journal.is_dir():
            return
        paths = [path for pair in self.paths for path in pair] + [self.endpoint]
        if not (self.journal / 'ready').is_file():
            shutil.rmtree(self.journal)
            return
        if not (self.journal / 'verified').is_file():
            for index, path in enumerate(paths):
                replace(path, (self.journal / str(index)).read_bytes())
            if (self.journal / 'mode-managed').is_file():
                previous = self.journal / 'previous-mode'
                if previous.is_file():
                    write(self.mode_file, previous.read_bytes())
                else:
                    self.mode_file.unlink(missing_ok=True)
            self._reload()
            try:
                verify_services(self._host(), self.leaf.read_bytes(), self.root.read_bytes())
            except FILE_ERRORS:
                raise ValueError('certificate_service_recovery_unverified') from None
        shutil.rmtree(self.journal)

    def _apply(self, values, expected, mode=None):
        if self.journal.exists():
            self.recover()
        if fingerprint(self.leaf.read_bytes()) != expected:
            raise ValueError('certificate_fingerprint_changed')
        endpoint = json.loads(self.endpoint.read_text())
        endpoint['server_ca'] = values[2].decode()
        files = {path: value for pair, value in zip(self.paths, values) for path in pair}
        files[self.endpoint] = (json.dumps(endpoint) + '\n').encode()
        self.journal.mkdir(mode=0o700)
        try:
            for index, path in enumerate(files):
                write(self.journal / str(index), path.read_bytes())
            if mode:
                if self.mode_file.is_file():
                    write(self.journal / 'previous-mode', self.mode_file.read_bytes())
                write(self.journal / 'mode-managed', b'\n')
            write(self.journal / 'ready', b'\n')
            for path, value in files.items():
                replace(path, value)
            self._reload()
            verify_services(self._host(), values[0], values[2])
            if mode:
                write(self.mode_file, (mode + '\n').encode())
            write(self.journal / 'verified', b'\n')
        except FILE_ERRORS:
            self.recover()
            raise
        self.recover()

    def _candidate_path(self, request_id):
        return self.directory / request_id

    def _trusted_material(self, certificate, key, supplied=None, *, allow_transition=False):
        root = self.root.read_bytes()
        if supplied is not None:
            supplied_roots = setup_tls.pem_blocks(supplied)
            supplied_ids = {fingerprint(block) for block in supplied_roots}
            configured_ids = {fingerprint(block) for block in setup_tls.pem_blocks(root.decode())}
            if not supplied_ids <= configured_ids:
                if not allow_transition or not self._probe_port() or len(supplied_roots) != 1:
                    raise ValueError('certificate_service_trust_change_required')
                authority = x509.load_pem_x509_certificate(supplied_roots[0])
                try:
                    authority.verify_directly_issued_by(authority)
                    if not authority.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
                        raise ValueError()
                except (ValueError, TypeError, InvalidSignature, UnsupportedAlgorithm, x509.ExtensionNotFound) as error:
                    raise ValueError('certificate_candidate_root_invalid') from error
                root = authority.public_bytes(serialization.Encoding.PEM)
        host = self._host()
        values = setup_tls.check_material(host, certificate, key, root.decode())
        for alias in self._aliases():
            setup_tls.check_material(alias, certificate, key, root.decode())
        blocks = setup_tls.pem_blocks(values[0].decode())
        with TemporaryDirectory(prefix='modulinkr-cert-verify-') as directory:
            leaf, chain, trusted = (Path(directory) / name for name in ('leaf.pem', 'chain.pem', 'root.pem'))
            leaf.write_bytes(blocks[0])
            chain.write_bytes(b''.join(blocks[1:]))
            trusted.write_bytes(root)
            try:
                ipaddress.ip_address(host)
            except ValueError:
                name_check = '-verify_hostname'
            else:
                name_check = '-verify_ip'
            command = ['verify', '-trusted', trusted, '-purpose', 'sslserver', name_check, host]
            if len(blocks) > 1:
                command.extend(('-untrusted', chain))
            setup_tls.openssl(*command, leaf, reason='certificate_service_trust_change_required')
        return values[0], values[1], root

    def _read_candidate(self, path):
        return self._trusted_material((path / 'certificate.pem').read_text(), (path / 'key.pem').read_text(),
                                      (path / 'authority.pem').read_text(), allow_transition=True)

    def _candidate(self, values):
        candidate = details(values[0])
        if values[2] != self.root.read_bytes():
            candidate.update(root_fingerprint=fingerprint(values[2]), root_requires_approval=True)
        return candidate

    def _webroot_lineage(self, profile):
        if self.hostname.with_name('public-certbot-owner').exists():
            raise ValueError(ACME_UNAVAILABLE)
        host = self._host()
        name, live, archive = native_webroot_lineage(profile, host, self.root.read_bytes())
        return host, name, live, archive

    def _aliases(self):
        path = self.hostname.with_name('service-aliases.json')
        return tuple(setup_tls.normalize_host(item) for item in json.loads(path.read_text())) if path.exists() else ()

    def address_material(self, host, request_id):
        """Conserva la autoridad de confianza y la serie ACME anterior."""
        current = self._trusted_material(self.leaf.read_text(), self.key.read_text())
        try:
            setup_tls.check_material(host, *(v.decode() for v in current))
            return current, {}
        except ValueError:
            mode = self.current_mode('api_server')
            if mode == 'local':
                return self._issue_local(host), {}
            if mode != 'public_acme' or not setup_tls.public_name(host):
                raise ValueError('server_address_certificate_invalid') from None
        names = list(dict.fromkeys((host, self._host(), *self._aliases())))
        binary = shutil.which('certbot')
        if (not binary or not re.fullmatch('[a-f0-9]{32}', request_id)
                or not all(setup_tls.public_name(name) for name in names)):
            raise ValueError(ACME_UNAVAILABLE)
        profile = self._webroot_profile()
        args = [binary, 'certonly', '--non-interactive', '--no-directory-hooks', '--agree-tos']
        if profile:
            self._webroot_lineage(profile)
            lineage = 'modulinkr-' + request_id
            if any((NATIVE_ACME_STATE / directory / (lineage + suffix)).exists()
                   for directory, suffix in (('live', ''), ('archive', ''), ('renewal', '.conf'))):
                raise ValueError(ACME_UNAVAILABLE)
            args += ['--server', LETS_ENCRYPT, '--config-dir', str(NATIVE_ACME_STATE),
                     '--cert-name', lineage, '--webroot', '--webroot-map',
                     json.dumps(dict.fromkeys(names, str(NATIVE_ACME_WEBROOT)))]
            updates = {profile: json.dumps(dict(lineage=lineage, root_sha256=fingerprint(self.root.read_bytes()))).encode()}
        else:
            setup_tls.viewer_policy(host, '000000000000')
            workspace = self.acme / request_id
            workspace.mkdir(mode=0o700)
            args += ['--config', str(setup_tls.ACME_CONFIG), '--cert-name', 'modulinkr-server',
                     '--config-dir', str(workspace / 'accounts'), '--work-dir', str(workspace / 'work'),
                     '--logs-dir', str(workspace / 'logs'), '--preferred-challenges', 'dns']
            for name in names:
                args.extend(('-d', name))
            updates = {self.hostname.with_name('service-acme-id'): request_id.encode()}
        subprocess.run(args, capture_output=True, check=True, timeout=230,
                       env={**os.environ, 'HOME': '/root', 'XDG_CONFIG_HOME': '/root/.config'})
        if profile:
            chain, key = native_webroot_material(host, NATIVE_ACME_STATE / 'live' / lineage,
                                                 NATIVE_ACME_STATE / 'archive' / lineage, names[1:])
        else:
            live = workspace / 'accounts/live/modulinkr-server'
            chain, key = (live / 'fullchain.pem').read_text(), (live / 'privkey.pem').read_text()
        return self._trusted_material(chain, key), updates

    def _issue_webroot(self, profile, expected, manual):
        protected_directory(NATIVE_ACME_LOCK.parent)
        with os.fdopen(os.open(NATIVE_ACME_LOCK, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as lock:
            metadata = os.fstat(lock.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o022:
                raise ValueError(ACME_UNAVAILABLE)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError('certificate_operation_busy') from None
            host, name, live, archive = self._webroot_lineage(profile)
            current = self.leaf.read_bytes()
            if fingerprint(current) != expected:
                raise ValueError('certificate_fingerprint_changed')
            chain, key = native_webroot_material(host, live, archive, self._aliases())
            if fingerprint(chain.encode()) == expected:
                binary = shutil.which('certbot')
                if not binary:
                    raise ValueError(ACME_UNAVAILABLE)
                command = [binary, 'certonly', '--non-interactive', '--server', LETS_ENCRYPT,
                           '--config-dir', str(NATIVE_ACME_STATE), '--cert-name', name, '--webroot',
                           '--webroot-map', json.dumps(dict.fromkeys((host, *self._aliases()), str(NATIVE_ACME_WEBROOT))),
                           '--no-directory-hooks',
                           '--force-renewal' if manual else '--keep-until-expiring']
                try:
                    subprocess.run(command, capture_output=True, check=True, timeout=230,
                                   env={**os.environ, 'HOME': '/root', 'XDG_CONFIG_HOME': '/root/.config'})
                except (OSError, subprocess.SubprocessError):
                    raise ValueError('setup_acme_issuance_failed') from None
                chain, key = native_webroot_material(host, live, archive, self._aliases())
            candidate = chain.encode()
            if fingerprint(candidate) == expected:
                return None
            if details(candidate)['not_after'] < details(current)['not_after']:
                raise ValueError('certificate_candidate_changed')
            return self._trusted_material(chain, key)

    def _issue_acme(self, expected, *, manual=False):
        profile = self._webroot_profile()
        if profile is not None:
            return self._issue_webroot(profile, expected, manual)
        workspace = self.acme
        marker = self.hostname.with_name('service-acme-id')
        if marker.exists():
            identifier = marker.read_text()
            if not re.fullmatch('[0-9a-f]{32}', identifier):
                raise ValueError(ACME_UNAVAILABLE)
            workspace = workspace / identifier
        values = setup_tls.server_material({'host': self._host()}, workspace, renew=True)
        if manual and fingerprint(values[0]) == expected:
            values = setup_tls.server_material({'host': self._host()}, workspace, renew=True, force=True)
        if fingerprint(values[0]) != expected:
            return self._trusted_material(values[0].decode(), values[1].decode())
        return None

    def _subject(self):
        leaf = x509.load_pem_x509_certificate(self.leaf.read_bytes())
        key = serialization.load_pem_private_key(self.key.read_bytes(), password=None)
        names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        return leaf.subject, names, key

    def _issue_local(self, additional_host=None):
        issuer, ca_key = self._local_issuer() or (None, None)
        if not issuer or not ca_key:
            raise ValueError('certificate_service_issuer_unavailable')
        subject, names, key = self._subject()
        if additional_host:
            try:
                name = x509.IPAddress(ipaddress.ip_address(additional_host))
            except ValueError:
                name = x509.DNSName(additional_host)
            names = x509.SubjectAlternativeName([*names, name])
        now = datetime.now(timezone.utc)
        prior = x509.load_pem_x509_certificate(self.leaf.read_bytes())
        duration = max(prior.not_valid_after_utc - prior.not_valid_before_utc, timedelta(days=397))
        end = min(now + duration, issuer.not_valid_after_utc)
        if end <= now:
            raise ValueError('certificate_service_issuer_expiring')
        certificate = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer.subject).public_key(key.public_key())
                       .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5)).not_valid_after(end)
                       .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                       .add_extension(x509.KeyUsage(True, False, isinstance(key, RSAPrivateKey), False, False,
                                                     False, False, None, None), critical=True)
                       .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                       .add_extension(names, critical=False)
                       .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                       .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer.public_key()), critical=False)
                       .sign(ca_key, hashes.SHA256()))
        return self._trusted_material(certificate.public_bytes(serialization.Encoding.PEM).decode(), self.key.read_text())

    def material(self, _target, request_id):
        return (self._candidate_path(request_id) / 'request.csr').read_text()

    def operate(self, action, target, request_id, expected_fingerprint, *, mode=None, certificate=None,
                ca_bundle=None, approved_root_sha256=None, deployment_id=None):
        if self.capabilities().get(target) != expected_fingerprint:
            raise ValueError('certificate_fingerprint_changed')
        path = self._candidate_path(request_id)
        selected = mode or self.current_mode(target)
        if selected not in self.modes().get(target, []):
            raise ValueError('certificate_issuer_mode_changed')
        if action == 'stage' and selected == 'organization_manual':
            subject, names, key = self._subject()
            csr = (x509.CertificateSigningRequestBuilder().subject_name(subject)
                   .add_extension(names, critical=False).sign(key, hashes.SHA256()))
            path.mkdir(mode=0o700, exist_ok=True)
            write(path / 'request.csr', csr.public_bytes(serialization.Encoding.PEM))
            return dict(state='awaiting_certificate', candidate=None)
        if action in ('stage', 'upload'):
            if action == 'upload':
                request = x509.load_pem_x509_csr(self.material(target, request_id).encode())
                leaf = x509.load_pem_x509_certificate(certificate.encode())
                try:
                    requested = request.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
                    actual = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
                except x509.ExtensionNotFound:
                    raise ValueError('certificate_candidate_name_mismatch') from None
                if (leaf.subject != request.subject or leaf.public_key() != request.public_key()
                        or frozenset(actual) != frozenset(requested)):
                    raise ValueError('certificate_candidate_name_mismatch')
                values = self._trusted_material(certificate, self.key.read_text(), ca_bundle, allow_transition=True)
            elif selected == 'public_acme':
                values = self._issue_acme(expected_fingerprint, manual=True)
            else:
                values = self._issue_local()
            if values is None or fingerprint(values[0]) == expected_fingerprint:
                raise ValueError('certificate_service_already_current')
            path.mkdir(mode=0o700, exist_ok=True)
            for name, value in zip(('certificate.pem', 'key.pem', 'authority.pem'), values):
                write(path / name, value)
            return dict(state='staged', candidate=self._candidate(values))
        values = self._read_candidate(path)
        candidate = self._candidate(values)
        if candidate['fingerprint'] == expected_fingerprint or candidate['not_after'] <= time.time():
            raise ValueError('certificate_candidate_changed')
        if action == 'validate':
            if candidate.get('root_requires_approval'):
                self._prepare_transition(path, values, request_id, deployment_id, expected_fingerprint, approved_root_sha256)
            return dict(state='validated', candidate=candidate)
        if candidate.get('root_requires_approval'):
            with self.trust.activation(request_id) as transition:
                if (transition['candidate_fingerprint'] != candidate['fingerprint']
                        or transition['next_root_fingerprint'] != candidate['root_fingerprint']
                        or transition['expected_fingerprint'] != expected_fingerprint):
                    raise ValueError('certificate_candidate_changed')
                self._apply(values, expected_fingerprint, selected)
        else:
            self._apply(values, expected_fingerprint, selected)
        self.expire(request_id)
        return dict(state='completed', candidate=candidate)

    def expire(self, request_id):
        path = self._candidate_path(request_id)
        if self.trust:
            self.trust.finish(request_id)
        if self.probe and self.probe.listener.request_id == request_id:
            self._stop_probe()
        if path.exists():
            shutil.rmtree(path)

    def auto_renew(self):
        active = self.capabilities().get('api_server')
        if active and self.current_mode('api_server') == 'public_acme' and setup_tls.due_for_renewal(self.leaf):
            values = self._issue_acme(active)
            if values is not None:
                self._apply(values, active)
                print('event=server.tls_certificate_renewed', flush=True)
