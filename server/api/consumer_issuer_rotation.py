"""Rotación recuperable de la emisora del consumidor MQTT privado."""

from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import stat
import subprocess
import time

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .consumer_authority import authority, authority_root, crl, issue_for_authority, issuer_directory, trust_anchor
from .identities import IdentityRegistry
from .issuer import validate_certificate, validate_request
from .mqtt_certificate_operations import REQUEST_ID, descriptor
from .mqtt_consumer_identity import consumer_request
from .mqtt_policy import atomic_public, consumer_issuer_lock, consumer_revocations, consumer_rotation_pending, issued_by


TARGET = 'consumer_mqtt_issuer'
CLIENT = 'consumer_mqtt'
MODE = 'organization_manual'
FINGERPRINT = re.compile('[0-9a-f]{64}')
SINGLE_CERTIFICATE = re.compile(rb'-----BEGIN CERTIFICATE-----\r?\n[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----')
CONSTRAINTS = x509.BasicConstraints(ca=True, path_length=0)
USAGE = x509.KeyUsage(False, False, False, False, False, True, True, False, False)
PURPOSES = x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH])


def fingerprint(certificate):
    return certificate.fingerprint(hashes.SHA256()).hex()


def sync_directory(path):
    descriptor_fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor_fd)
    finally:
        os.close(descriptor_fd)


def persist(path, payload, *, mode=0o600, group=None):
    atomic_public(path, payload, mode=mode, group=group)
    sync_directory(path.parent)


def save_json(path, value):
    persist(path, json.dumps(value, separators=(',', ':')).encode())


def remove(path):
    path.unlink(missing_ok=True)
    sync_directory(path.parent)


def single_certificate(value):
    pem = value.encode().strip() if isinstance(value, str) else value.strip()
    if len(pem) > 32768 or SINGLE_CERTIFICATE.fullmatch(pem) is None:
        raise ValueError('consumer_issuer_certificate_format_invalid')
    return x509.load_pem_x509_certificate(pem)


def key_bytes(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def new_request(request_id, key):
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'ModuLinkr MQTT Consumer CA ' + request_id)])
    return (x509.CertificateSigningRequestBuilder().subject_name(subject)
            .add_extension(CONSTRAINTS, critical=True).add_extension(USAGE, critical=True)
            .add_extension(PURPOSES, critical=False).sign(key, hashes.SHA256()))


def validate_authority(certificate, root, request, key):
    now = datetime.now(UTC)
    try:
        if (not request.is_signature_valid or certificate.subject != request.subject or
                certificate.public_key() != key.public_key() or request.public_key() != key.public_key()):
            raise ValueError('consumer_issuer_request_mismatch')
        root_constraints = root.extensions.get_extension_for_class(x509.BasicConstraints).value
        try:
            root_usage = root.extensions.get_extension_for_class(x509.KeyUsage).value
        except x509.ExtensionNotFound:
            root_usage = None
        if (not root_constraints.ca or root_constraints.path_length == 0 or
                (root_usage is not None and not root_usage.key_cert_sign) or
                not root.not_valid_before_utc <= now < root.not_valid_after_utc or root.subject != root.issuer):
            raise ValueError('consumer_issuer_root_invalid')
        root.verify_directly_issued_by(root)
        try:
            certificate.verify_directly_issued_by(root)
        except (ValueError, InvalidSignature):
            raise ValueError('consumer_issuer_chain_invalid') from None
        basic = certificate.extensions.get_extension_for_class(x509.BasicConstraints)
        usage = certificate.extensions.get_extension_for_class(x509.KeyUsage)
        purposes = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        if (basic.value != CONSTRAINTS or not basic.critical or not usage.value.key_cert_sign or not usage.value.crl_sign or
                purposes != PURPOSES or not certificate.not_valid_before_utc <= now < certificate.not_valid_after_utc or
                certificate.not_valid_after_utc > root.not_valid_after_utc):
            raise ValueError('consumer_issuer_profile_invalid')
    except (x509.ExtensionNotFound, x509.DuplicateExtension, InvalidSignature, UnsupportedAlgorithm) as error:
        raise ValueError('consumer_issuer_profile_invalid') from error


class ConsumerIssuerRotation:
    def __init__(self, mqtt):
        self.mqtt = mqtt
        self.settings = mqtt.settings
        self.active = issuer_directory(self.settings)
        self.pending = consumer_rotation_pending(self.settings)
        self.state = mqtt.state / 'consumer-issuer'
        broker = mqtt.broker.parent
        if mqtt.platform != 'compose':
            broker /= 'certs'
        self.anchor = broker / 'consumer-ca.pem'
        self.crl = broker / 'consumer.crl.pem'

    def capabilities(self):
        if CLIENT not in self.mqtt.capabilities() or not self.anchor.is_file() or not self.crl.is_file():
            return {}
        try:
            current, _ = authority(self.settings)
        except (ValueError, OSError, InvalidSignature, x509.ExtensionNotFound):
            return {}
        return {TARGET: fingerprint(current)} if current else {}

    def modes(self):
        return {TARGET: [MODE]} if self.capabilities() else {}

    def current_mode(self, target):
        if target == TARGET and self.capabilities():
            configured = single_certificate(Path(self.settings.ca_root).read_bytes())
            active = single_certificate(authority_root(self.settings).read_bytes())
            return 'modulinkr_private' if fingerprint(configured) == fingerprint(active) else MODE
        return None

    def _work(self, target, request_id):
        if target != TARGET or not REQUEST_ID.fullmatch(request_id):
            raise ValueError('certificate_operation_invalid')
        return self.state / request_id

    def material(self, target, request_id):
        return (self._work(target, request_id) / 'authority.csr').read_text()

    def _approval_needed(self, root):
        return fingerprint(root) != fingerprint(single_certificate(Path(self.settings.ca_root).read_bytes()))

    def _read_candidate(self, work):
        key_path = work / 'authority.key'
        if key_path.is_symlink() or key_path.stat().st_mode & 0o077:
            raise ValueError('consumer_issuer_key_permissions_invalid')
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        leaf_path, root_path = work / 'authority.pem', work / 'root.pem'
        issuer = single_certificate(leaf_path.read_bytes())
        root = single_certificate(root_path.read_bytes())
        request = x509.load_pem_x509_csr((work / 'authority.csr').read_bytes())
        validate_authority(issuer, root, request, key)
        return issuer, root, key

    def _issue_candidate(self, work, issuer, key, uid):
        _, client_key_path = self.mqtt.files(CLIENT)
        if client_key_path.is_symlink() or client_key_path.stat().st_mode & 0o037:
            raise ValueError('consumer_private_key_invalid')
        client_key = serialization.load_pem_private_key(client_key_path.read_bytes(), password=None)
        request = consumer_request(client_key, uid)
        payload = issue_for_authority(request, uid, issuer, key)
        leaf = validate_certificate(payload, validate_request(request, uid, CLIENT), uid, CLIENT)
        leaf.verify_directly_issued_by(issuer)
        candidate = work / 'client.pem'
        persist(candidate, payload.encode())
        result = subprocess.run(['openssl', 'verify', '-purpose', 'sslclient',
            '-CAfile', str(work / 'root.pem'), '-untrusted', str(work / 'authority.pem'), str(candidate)],
            capture_output=True, timeout=10, check=False)
        if result.returncode:
            raise ValueError('consumer_certificate_chain_invalid')
        return payload, fingerprint(leaf)

    def operate(self, action, target, request_id, expected_fingerprint, *,
                mode=None, certificate=None, ca_bundle=None, approved_root_sha256=None):
        work = self._work(target, request_id)
        with self.mqtt.lock():
            self.mqtt.recover_pending()
            if self.pending.exists():
                self.recover_pending()
            if self.capabilities().get(TARGET) != expected_fingerprint:
                raise ValueError('certificate_fingerprint_changed')
            state_path = work / 'operation.json'
            if action == 'stage':
                if mode != MODE:
                    raise ValueError('certificate_operation_invalid')
                work.mkdir(mode=0o700, parents=True, exist_ok=True)
                sync_directory(self.state)
                sync_directory(self.state.parent)
                if not state_path.is_file():
                    key = ec.generate_private_key(ec.SECP256R1())
                    persist(work / 'authority.key', key_bytes(key))
                    persist(work / 'authority.csr', new_request(request_id, key).public_bytes(serialization.Encoding.PEM))
                    save_json(state_path, {'previous': expected_fingerprint, 'state': 'awaiting_certificate'})
                return {'state': 'awaiting_certificate'}
            state = json.loads(state_path.read_text())
            if state['previous'] != expected_fingerprint:
                raise ValueError('certificate_fingerprint_changed')
            if action == 'upload' and state['state'] in ('awaiting_certificate', 'staged'):
                return self._upload(work, state, certificate, ca_bundle)
            if action in ('validate', 'install') and state['state'] in ('staged', 'validated'):
                return self._validate_or_install(work, state, action, approved_root_sha256)
            raise ValueError('certificate_candidate_state_invalid')

    def _upload(self, work, state, certificate, ca_bundle):
        issuer = single_certificate(certificate)
        root = single_certificate(ca_bundle)
        key = serialization.load_pem_private_key((work / 'authority.key').read_bytes(), password=None)
        request = x509.load_pem_x509_csr((work / 'authority.csr').read_bytes())
        validate_authority(issuer, root, request, key)
        persist(work / 'authority.pem', issuer.public_bytes(serialization.Encoding.PEM))
        persist(work / 'root.pem', root.public_bytes(serialization.Encoding.PEM))
        candidate = dict(descriptor(issuer.public_bytes(serialization.Encoding.PEM)),
                         root_fingerprint=fingerprint(root), root_requires_approval=self._approval_needed(root))
        state = dict(previous=state['previous'], state='staged', candidate=candidate)
        save_json(work / 'operation.json', state)
        return {'state': state['state'], 'candidate': candidate}

    def _validate_or_install(self, work, state, action, approved_root_sha256):
        issuer, root, key = self._read_candidate(work)
        candidate = state['candidate']
        if (fingerprint(issuer), fingerprint(root)) != (candidate['fingerprint'], candidate['root_fingerprint']):
            raise ValueError('certificate_candidate_changed')
        active, _ = self.mqtt.files(CLIENT)
        uid = self.mqtt.uid(active.read_bytes())
        if action == 'validate':
            if ((self._approval_needed(root) or approved_root_sha256 is not None) and
                    approved_root_sha256 != fingerprint(root)):
                raise ValueError('consumer_issuer_root_approval_required')
            self._issue_candidate(work, issuer, key, uid)
            save_json(work / 'operation.json', dict(state, state='validated', approved_root=fingerprint(root)))
            return {'state': 'validated', 'candidate': candidate}
        if state['state'] != 'validated' or state['approved_root'] != fingerprint(root):
            raise ValueError('certificate_candidate_state_invalid')
        with consumer_issuer_lock(self.settings):
            self._install(work, issuer, root, key, uid, state['previous'])
        return {'state': 'completed', 'candidate': candidate}

    def _files(self):
        client, _ = self.mqtt.files(CLIENT)
        return {'issuer.pem': self.active / 'certificate.pem', 'issuer.key': self.active / 'key.pem',
                'root.pem': self.active / 'root.pem', 'chain.pem': self.active / 'chain.pem',
                'anchor.pem': self.anchor, 'crl.pem': self.crl, 'client.pem': client,
                'metadata.json': self.mqtt.consumer / 'metadata.json'}

    @staticmethod
    def _publish(path, value, source=None):
        existing = (source or path).stat()
        persist(path, value, mode=stat.S_IMODE(existing.st_mode), group=existing.st_gid)

    def _save_previous(self, work):
        backup = work / 'previous'
        backup.mkdir(mode=0o700, exist_ok=True)
        sync_directory(work)
        for name, path in self._files().items():
            if path.is_symlink():
                raise ValueError('consumer_rotation_symlink_rejected')
            if not path.exists() and name in ('root.pem', 'chain.pem'):
                remove(backup / name)
            else:
                metadata = path.stat()
                persist(backup / name, path.read_bytes())
                os.chmod(backup / name, stat.S_IMODE(metadata.st_mode))
                os.chown(backup / name, -1, metadata.st_gid)
        sync_directory(backup)
        return backup

    def _check_broker(self, candidate, rejected=None):
        server, _ = self.mqtt.files('mqtt_local_server')
        _, key = self.mqtt.files(CLIENT)
        trust = self.mqtt.consumer / 'broker-ca.pem'
        deadline = time.monotonic() + 25
        while True:
            try:
                self.mqtt.verify_mqtt(server, candidate, key, server_ca=trust)
                if rejected is None:
                    return
                try:
                    self.mqtt.verify_mqtt(server, rejected, key, server_ca=trust)
                except (ssl.SSLError, ValueError) as error:
                    if isinstance(error, ssl.SSLError) or str(error) == 'mqtt_client_certificate_not_accepted':
                        self.mqtt.verify_mqtt(server, candidate, key, server_ca=trust)
                        return
            except (OSError, ValueError):
                pass
            if time.monotonic() >= deadline:
                raise ValueError('consumer_issuer_broker_verification_failed')
            time.sleep(1)

    def _install(self, work, issuer, root, key, uid, expected_fingerprint):
        previous, previous_key = authority(self.settings, private=True)
        if fingerprint(previous) != expected_fingerprint:
            raise ValueError('certificate_fingerprint_changed')
        payload, client_fingerprint = self._issue_candidate(work, issuer, key, uid)
        registry = IdentityRegistry(self.settings.registry_path)
        with registry.connection() as connection:
            rows = connection.execute("SELECT fingerprint,certificate FROM certificates "
                                      "WHERE purpose='consumer_mqtt' AND revoked_at IS NULL").fetchall()
        retiring = [row['fingerprint'] for row in rows if issued_by(row['certificate'], previous)]
        backup = self._save_previous(work)
        revoked = [row for row in consumer_revocations(self.settings) if issued_by(row['certificate'], previous)]
        previous_crl = crl(previous, previous_key, revoked)
        next_crl = crl(issuer, key, [])
        next_anchor = trust_anchor(work / 'authority.pem')
        previous_anchor = trust_anchor(backup / 'issuer.pem')
        journal = {'request_id': work.name, 'state': 'installing', 'retiring': retiring,
                   'client_fingerprint': client_fingerprint}
        save_json(self.pending, journal)
        try:
            self._publish(self.anchor, previous_anchor + next_anchor)
            self._publish(self.crl, previous_crl + next_crl)
            self.mqtt.signal('broker', 'restart')
            self._check_broker(work / 'client.pem')
            self._check_broker(backup / 'client.pem')
            self._publish(self.active / 'certificate.pem', issuer.public_bytes(serialization.Encoding.PEM))
            persist(self.active / 'root.pem', root.public_bytes(serialization.Encoding.PEM))
            persist(self.active / 'key.pem', key_bytes(key))
            remove(self.active / 'chain.pem')
            client, _ = self.mqtt.files(CLIENT)
            self._publish(client, payload.encode())
            self.mqtt.publish_consumer_metadata(payload.encode(), uid)
            self.mqtt.reconnect(CLIENT)
            self._publish(self.anchor, next_anchor)
            self._publish(self.crl, next_crl)
            self.mqtt.signal('broker', 'restart')
            self._check_broker(client, rejected=backup / 'client.pem')
            self.mqtt.reconnect(CLIENT)
            registry.register(payload, uid, uid, CLIENT)
            journal['state'] = 'committed'
            save_json(self.pending, journal)
        except Exception:
            self._recover_locked()
            raise
        self._finish(work, journal, registry)

    def _finish(self, work, journal, registry):
        with registry.connection() as connection:
            connection.executemany("UPDATE certificates SET revoked_at=? WHERE fingerprint=? "
                "AND purpose='consumer_mqtt' AND revoked_at IS NULL",
                ((time.time(), item) for item in journal['retiring']))
        status = work / 'operation.json'
        save_json(status, dict(json.loads(status.read_text()), state='completed'))
        remove(self.pending)
        remove(work / 'authority.key')
        shutil.rmtree(work / 'previous')

    def _recover_locked(self):
        if not self.pending.is_file():
            return
        journal = json.loads(self.pending.read_text())
        work = self._work(TARGET, journal['request_id'])
        registry = IdentityRegistry(self.settings.registry_path)
        if journal['state'] == 'committed':
            self._finish(work, journal, registry)
            return
        if journal['state'] != 'installing':
            raise ValueError('consumer_issuer_recovery_invalid')
        backup = work / 'previous'
        for name, path in self._files().items():
            source = backup / name
            if not source.exists() and name in ('root.pem', 'chain.pem'):
                remove(path)
            else:
                self._publish(path, source.read_bytes(), source)
        registry.revoke(journal['client_fingerprint'])
        self.mqtt.signal('broker', 'restart')
        self._check_broker(self.mqtt.files(CLIENT)[0], rejected=work / 'client.pem')
        self.mqtt.reconnect(CLIENT)
        remove(self.pending)
        shutil.rmtree(backup)

    def recover_pending(self):
        if self.pending.is_file():
            with consumer_issuer_lock(self.settings):
                self._recover_locked()

    def recover(self):
        with self.mqtt.lock():
            self.recover_pending()

    def expire(self, request_id):
        work = self._work(TARGET, request_id)
        with self.mqtt.lock():
            self.recover_pending()
            if work.is_dir():
                shutil.rmtree(work)
