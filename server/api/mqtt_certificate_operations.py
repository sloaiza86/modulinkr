"""Preparación, comprobación y activación de certificados del MQTT privado."""
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import signal
import socket
import ssl
import subprocess
import time
from uuid import uuid4

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .certificate_policy import client_certificate_timing
from .configuration import Settings
from .errors import ApiError
from .identities import IdentityRegistry
from .mqtt_consumer_identity import consumer_request, issue_consumer_certificate, validate_consumer_certificate
from .mqtt_local_server import ensure_local_server
from .mqtt_policy import atomic_public


TARGETS = ('mqtt_local_server', 'consumer_mqtt')
COMPOSE_STATE = Path('/var/lib/modulinkr')
COMPOSE_CONTROL = COMPOSE_STATE / 'mqtt-control'
REQUEST_ID = re.compile(r'[a-f0-9]{32}\Z')


def descriptor(pem):
    certificate = x509.load_pem_x509_certificate(pem)
    names = certificate.issuer.get_attributes_for_oid(NameOID.COMMON_NAME)
    return dict(fingerprint=certificate.fingerprint(hashes.SHA256()).hex(),
                issuer=(names[0].value if names else certificate.issuer.rfc4514_string())[:128],
                not_after=certificate.not_valid_after_utc.timestamp())


def compose_signal(service, action):
    COMPOSE_CONTROL.mkdir(mode=0o700, exist_ok=True)
    atomic_public(COMPOSE_CONTROL / (service + '.control'),
                  f'{action} {time.time_ns()}\n'.encode(), mode=0o600)


def serve_mqtt(argv, service, user, *, environment=None, public_generation=None):
    control = COMPOSE_CONTROL / (service + '.control')
    account = pwd.getpwnam(user)
    options = dict(user=account.pw_uid, group=account.pw_gid, extra_groups=os.getgrouplist(user, account.pw_gid))
    process = None
    stopping = False

    def stop(number, _frame):
        nonlocal stopping
        stopping = True
        if process is not None and process.poll() is None:
            process.send_signal(number)

    def read(path):
        return path.read_text().strip() if path and path.is_file() else ''

    for event in (signal.SIGTERM, signal.SIGINT):
        signal.signal(event, stop)
    current, generation = read(control), read(public_generation)
    while not stopping:
        if service == 'consumer':
            atomic_public(COMPOSE_STATE / 'consumer/runtime-started', str(time.time()).encode(), mode=0o644)
        process = subprocess.Popen([str(part) for part in argv], env=environment, **options)
        with process:
            while process.poll() is None:
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    message, new_generation = read(control), read(public_generation)
                    if message != current and message.startswith('restart '):
                        current, generation = message, new_generation
                        process.terminate()
                        try:
                            process.wait(timeout=15)
                        except subprocess.TimeoutExpired:
                            process.kill()
                        break
                    if message != current or generation != new_generation:
                        process.send_signal(signal.SIGHUP)
                        current, generation = message, new_generation
            else:
                raise SystemExit(process.returncode)


class MqttCertificateOperations:
    def __init__(self, platform, state_dir, *, settings=None):
        self.platform = platform
        self.state = Path(state_dir)
        self.settings = settings or Settings.from_environment()
        self.consumer = Path('/etc/modulinkr/mqtt-consumer')
        self.broker = (COMPOSE_STATE / 'broker/local' if platform == 'compose'
                       else Path('/etc/mosquitto/modulinkr-local'))
        self.status = (COMPOSE_STATE / 'consumer/status.json' if platform == 'compose'
                       else Path('/var/lib/modulinkr-consumer/status.json'))

    def files(self, target):
        directory, name = (self.consumer, 'client') if target == 'consumer_mqtt' else (self.broker, 'server')
        return directory / (name + '.pem'), directory / (name + '.key')

    def capabilities(self):
        if not Path('/etc/modulinkr/mqtt-mtls.enabled').is_file():
            return {}
        try:
            return {target: descriptor(self.files(target)[0].read_bytes())['fingerprint'] for target in TARGETS}
        except (ValueError, OSError):
            return {}

    def modes(self):
        supported = self.capabilities()
        modes = {'mqtt_local_server': ['local', 'organization_manual'], 'consumer_mqtt': ['modulinkr_private']}
        return {target: modes[target] for target in supported}

    def current_mode(self, target):
        if target == 'consumer_mqtt':
            return 'modulinkr_private'
        try:
            leaf = x509.load_pem_x509_certificate(self.files(target)[0].read_bytes())
            if leaf.subject != leaf.issuer:
                return 'organization_manual'
            leaf.verify_directly_issued_by(leaf)
            return 'local'
        except (OSError, ValueError, InvalidSignature):
            return None

    @contextmanager
    def lock(self):
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(self.state / 'lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)

    def uid(self, active):
        registry = IdentityRegistry(self.settings.registry_path)
        with registry.connection() as connection:
            row = connection.execute(
                "SELECT device_uid,deployment_id FROM certificates WHERE fingerprint=? AND purpose='consumer_mqtt' AND revoked_at IS NULL",
                (descriptor(active)['fingerprint'],)).fetchone()
        if row is None or row['device_uid'] != row['deployment_id']:
            raise ValueError('consumer_identity_not_authorized')
        return row['device_uid']

    def prepare(self, target, active, key_path, work, candidate):
        if target == 'consumer_mqtt':
            key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
            uid = self.uid(active)
            certificate = issue_consumer_certificate(self.settings, consumer_request(key, uid), uid)
            atomic_public(candidate, certificate.encode(), mode=0o600)
        else:
            local = work / 'local'
            local.mkdir(mode=0o700, exist_ok=True)
            temporary_key = local / 'server.key'
            try:
                atomic_public(temporary_key, key_path.read_bytes(), mode=0o600)
                server = ensure_local_server(local, force=True)
                atomic_public(candidate, Path(server['certificate']).read_bytes(), mode=0o600)
            finally:
                temporary_key.unlink(missing_ok=True)
                (local / 'server.pem').unlink(missing_ok=True)
                local.rmdir()

    def stage_request(self, key_path, work):
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
        san = x509.SubjectAlternativeName([x509.DNSName('localhost'), x509.IPAddress(ipaddress.ip_address('127.0.0.1'))])
        request = (x509.CertificateSigningRequestBuilder().subject_name(subject).add_extension(san, critical=False)
                   .sign(key, hashes.SHA256()))
        atomic_public(work / 'request.pem', request.public_bytes(serialization.Encoding.PEM), mode=0o600)

    def material(self, target, request_id):
        if target != 'mqtt_local_server' or not REQUEST_ID.fullmatch(request_id):
            raise ValueError('certificate_request_unavailable')
        request = self.state / request_id / 'request.pem'
        if not request.is_file():
            raise ValueError('certificate_request_unavailable')
        return request.read_text()

    def upload(self, work, certificate, ca_bundle, key):
        if not (isinstance(certificate, str) and isinstance(ca_bundle, str) and
                0 < len(certificate) <= 32768 and 0 < len(ca_bundle) <= 32768 and (work / 'request.pem').is_file()):
            raise ValueError('certificate_upload_invalid')
        chain = x509.load_pem_x509_certificates(certificate.encode())
        roots = x509.load_pem_x509_certificates(ca_bundle.encode())
        if len(chain) > 8 or len(roots) > 8:
            raise ValueError('certificate_chain_invalid')
        for root in roots:
            if not root.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
                raise ValueError('certificate_chain_invalid')
            root.verify_directly_issued_by(root)
        pending, trust = work / 'upload.pem', work / 'upload-ca.pem'
        try:
            atomic_public(pending, b''.join(item.public_bytes(serialization.Encoding.PEM) for item in chain), mode=0o600)
            atomic_public(trust, b''.join(item.public_bytes(serialization.Encoding.PEM) for item in roots), mode=0o600)
            self.validate_server(pending, key, trust)
            pending.replace(work / 'candidate.pem')
            trust.replace(work / 'candidate-ca.pem')
        finally:
            pending.unlink(missing_ok=True)
            trust.unlink(missing_ok=True)

    @staticmethod
    def validate_server(candidate, key_path, trust):
        certificate = x509.load_pem_x509_certificate(candidate.read_bytes())
        usage = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        san = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        if (certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca or
                set(usage) != {ExtendedKeyUsageOID.SERVER_AUTH} or
                'localhost' not in san.get_values_for_type(x509.DNSName) or
                ipaddress.ip_address('127.0.0.1') not in san.get_values_for_type(x509.IPAddress)):
            raise ValueError('mqtt_local_server_profile_invalid')
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(candidate, key_path)
        subprocess.run(['openssl', 'verify', '-purpose', 'sslserver', '-verify_hostname', 'localhost',
                        '-CAfile', str(trust), '-untrusted', str(candidate), str(candidate)],
                       check=True, capture_output=True, timeout=10)

    def validate(self, target, active, key_path, candidate):
        if target == 'consumer_mqtt':
            key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
            validate_consumer_certificate(self.settings, candidate, key, self.uid(active))
            # El broker valida la emisora y el perfil en el listener privado vigente.
            self.verify_mqtt(self.broker / 'server.pem', candidate, key_path, server_ca=self.consumer / 'broker-ca.pem')
        else:
            trust = candidate.with_name('candidate-ca.pem')
            self.validate_server(candidate, key_path, trust if trust.is_file() else candidate)

    @staticmethod
    def verify_mqtt(server, client, key, *, port=8884, server_ca=None, hostname='localhost'):
        context = ssl.create_default_context(cafile=str(server_ca or server))
        context.load_cert_chain(client, key)
        expected = descriptor(server.read_bytes())['fingerprint']
        with socket.create_connection(('127.0.0.1', port), timeout=3) as channel:
            with context.wrap_socket(channel, server_hostname=hostname) as tls:
                leaf = x509.load_der_x509_certificate(tls.getpeercert(binary_form=True))
                if leaf.fingerprint(hashes.SHA256()).hex() != expected:
                    raise ValueError('mqtt_server_certificate_not_active')
                client_id = b'modulinkr-cert-check'
                packet = b'\x00\x04MQTT\x04\x02\x00\x05\x00' + bytes([len(client_id)]) + client_id
                tls.sendall(b'\x10' + bytes([len(packet)]) + packet)
                with tls.makefile('rb') as result:
                    if result.read(4) != b'\x20\x02\x00\x00':
                        raise ValueError('mqtt_client_certificate_not_accepted')
                tls.sendall(b'\xe0\x00')

    def signal(self, service, action):
        if self.platform == 'compose':
            compose_signal(service, action)
        else:
            unit = 'mosquitto' if service == 'broker' else 'modulinkr-consumer'
            subprocess.run(['systemctl', action, unit + '.service'], check=True, timeout=45, capture_output=True)

    def reconnect(self, target):
        client, key = self.files('consumer_mqtt')
        server, _ = self.files('mqtt_local_server')
        if target == 'mqtt_local_server':
            self.signal('broker', 'restart')
        start = time.time()
        self.signal('consumer', 'restart')
        end = time.monotonic() + 35
        while time.monotonic() < end:
            try:
                self.verify_mqtt(server, client, key, server_ca=self.consumer / 'broker-ca.pem')
                state = json.loads(self.status.read_text())
                if state['started_at'] >= start and state['mqtt_connected'] is True:
                    return
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(1)
        raise ValueError('mqtt_consumer_reconnection_unverified')

    def restore(self, target, old, trust=None):
        certificate, _ = self.files(target)
        atomic_public(certificate, old, mode=0o644)
        if target == 'mqtt_local_server':
            atomic_public(self.consumer / 'broker-ca.pem', trust, mode=0o644)
        else:
            self.publish_consumer_metadata(old, self.uid(old))
        self.reconnect(target)

    def recover_pending(self):
        from .consumer_issuer_rotation import ConsumerIssuerRotation
        ConsumerIssuerRotation(self).recover_pending()
        journal = self.state / 'pending.json'
        if not journal.is_file():
            return
        state = json.loads(journal.read_text())
        target, request_id = state['target'], state['request_id']
        if target not in TARGETS or not REQUEST_ID.fullmatch(request_id):
            raise ValueError('mqtt_certificate_recovery_invalid')
        saved = self.state / request_id / 'previous.pem'
        trust = saved.with_name('previous-ca.pem')
        self.restore(target, saved.read_bytes(), trust.read_bytes() if trust.is_file() else None)
        journal.unlink()
        saved.unlink(missing_ok=True)
        trust.unlink(missing_ok=True)

    def recover(self):
        with self.lock():
            self.recover_pending()

    def publish_consumer_metadata(self, payload, uid):
        certificate = x509.load_pem_x509_certificate(payload)
        metadata = dict(device_uid=uid, deployment_id=uid, purpose='consumer_mqtt',
                        fingerprint=descriptor(payload)['fingerprint'], expires_at=certificate.not_valid_after_utc.isoformat())
        atomic_public(self.consumer / 'metadata.json', (json.dumps(metadata) + '\n').encode(), mode=0o644)

    def activate(self, target, work, active, certificate, candidate):
        previous = work / 'previous.pem'
        trusted = work / 'previous-ca.pem'
        journal = self.state / 'pending.json'
        atomic_public(previous, active, mode=0o600)
        if target == 'mqtt_local_server':
            atomic_public(trusted, (self.consumer / 'broker-ca.pem').read_bytes(), mode=0o600)
        atomic_public(journal, json.dumps(dict(target=target, request_id=work.name)).encode(), mode=0o600)
        try:
            payload = candidate.read_bytes()
            if target == 'consumer_mqtt':
                uid = self.uid(active)
                registry = IdentityRegistry(self.settings.registry_path)
                registry.register(payload.decode(), uid, uid, 'consumer_mqtt')
            atomic_public(certificate, payload, mode=0o644)
            if target == 'mqtt_local_server':
                next_trust = work / 'candidate-ca.pem'
                new_trust = next_trust.read_bytes() if next_trust.is_file() else payload
                atomic_public(self.consumer / 'broker-ca.pem', new_trust.rstrip() + b'\n' + trusted.read_bytes(), mode=0o644)
            else:
                self.publish_consumer_metadata(payload, uid)
            self.reconnect(target)
            if target == 'mqtt_local_server':
                atomic_public(self.consumer / 'broker-ca.pem', new_trust, mode=0o644)
        except (OSError, ValueError, ApiError, subprocess.SubprocessError):
            self.recover_pending()
            raise
        journal.unlink()
        previous.unlink(missing_ok=True)
        trusted.unlink(missing_ok=True)

    def operate(self, action, target, request_id, expected_fingerprint, *, mode=None, certificate=None, ca_bundle=None):
        if target not in TARGETS or action not in ('stage', 'upload', 'validate', 'install') or not REQUEST_ID.fullmatch(request_id):
            raise ValueError('certificate_operation_invalid')
        with self.lock():
            self.recover_pending()
            installed, key = self.files(target)
            active = installed.read_bytes()
            if descriptor(active)['fingerprint'] != expected_fingerprint:
                raise ValueError('certificate_active_changed')
            work = self.state / request_id
            candidate = work / 'candidate.pem'
            validated = work / 'validated.json'
            work.mkdir(mode=0o700, exist_ok=True)
            if action == 'stage':
                validated.unlink(missing_ok=True)
                if mode == 'organization_manual' and target == 'mqtt_local_server':
                    self.stage_request(key, work)
                    return dict(state='awaiting_certificate', candidate=None, reason=None)
                if mode not in (None, 'local' if target == 'mqtt_local_server' else 'modulinkr_private'):
                    raise ValueError('certificate_mode_invalid')
                try:
                    self.prepare(target, active, key, work, candidate)
                except ApiError as error:
                    raise ValueError(error.detail) from error
                state = 'staged'
            elif action == 'upload' and target == 'mqtt_local_server':
                try:
                    self.upload(work, certificate, ca_bundle, key)
                except (InvalidSignature, x509.ExtensionNotFound, subprocess.CalledProcessError) as error:
                    raise ValueError('certificate_chain_invalid') from error
                validated.unlink(missing_ok=True)
                state = 'staged'
            else:
                if not candidate.is_file():
                    raise ValueError('certificate_candidate_missing')
                try:
                    self.validate(target, active, key, candidate)
                except (InvalidSignature, x509.ExtensionNotFound, subprocess.CalledProcessError) as error:
                    raise ValueError('certificate_chain_invalid') from error
                except ApiError as error:
                    raise ValueError(error.detail) from error
                evidence = dict(target=target, previous=expected_fingerprint,
                                candidate=descriptor(candidate.read_bytes())['fingerprint'])
                if action == 'validate':
                    atomic_public(validated, json.dumps(evidence).encode(), mode=0o600)
                    state = 'validated'
                else:
                    if not validated.is_file() or json.loads(validated.read_text()) != evidence:
                        raise ValueError('certificate_candidate_not_validated')
                    self.activate(target, work, active, installed, candidate)
                    state = 'completed'
            return dict(state=state, candidate=descriptor(candidate.read_bytes()), reason=None)

    def expire(self, request_id):
        if not REQUEST_ID.fullmatch(request_id):
            raise ValueError('certificate_operation_invalid')
        work = self.state / request_id
        with self.lock():
            self.recover_pending()
            if work.is_dir():
                for path in work.iterdir():
                    path.unlink()
                work.rmdir()

    def auto_renew(self):
        for target, fingerprint in self.capabilities().items():
            certificate = x509.load_pem_x509_certificate(self.files(target)[0].read_bytes())
            if target == 'mqtt_local_server':
                due = (certificate.issuer == certificate.subject and
                       datetime.now(UTC) + timedelta(days=90) >= certificate.not_valid_after_utc)
            else:
                due = time.time() >= client_certificate_timing(certificate)['renewal_at']
            if due:
                request_id = uuid4().hex
                for action in ('stage', 'validate', 'install'):
                    self.operate(action, target, request_id, fingerprint)
                self.expire(request_id)
