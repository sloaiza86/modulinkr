"""Recambio de emisora de equipos con la raíz del despliegue y confianza compartida durante el cambio."""
import grp
from http.client import HTTPResponse
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import stat
import subprocess
import tempfile
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from certificate_root_transition import sign as sign_transition

from .consumer_authority import crl, trust_anchor
from .consumer_issuer_rotation import (
    CONSTRAINTS, PURPOSES, USAGE, key_bytes, persist, remove, save_json, single_certificate, validate_authority,
)
from .equipment_authority import (
    active_file, active_identity, custody, fingerprint, issue, managed_issuers, policy_lock, private_key,
    publication_directory, step_intermediate, step_retirement_file, trust_files,
)
from .identities import IdentityRegistry
from .mqtt_certificate_operations import REQUEST_ID, descriptor
from .mqtt_installation import read_environment
from .mqtt_policy import issued_by


TARGET = 'equipment_mqtt_issuer'
MODE = 'organization_manual'


class EquipmentIssuerRotation:
    def __init__(self, mqtt):
        self.mqtt = mqtt
        self.settings = mqtt.settings
        self.state = mqtt.state / 'equipment-issuer'
        self.directory = custody(self.settings)
        self.marker = active_file(self.settings)
        self.pending = self.state / 'pending.json'
        broker = mqtt.broker.parent
        native = mqtt.platform != 'compose'
        self.anchor = broker / ('certs/clients-ca.pem' if native else 'client-ca.pem')
        self.crl = broker / ('certs/clients.crl.pem' if native else 'clients.crl.pem')
        self.api_trust = Path(self.settings.ca_root).parent / 'client_ca.pem'
        self.step = step_intermediate(self.settings)

    def capabilities(self):
        if ('mqtt_local_server' not in self.mqtt.capabilities() or not self.anchor.is_file()
                or not self.crl.is_file() or not self.step.is_file() or not self.api_trust.is_file()
                or not (self.anchor.parent / 'consumer-ca.pem').is_file()):
            return {}
        try:
            current = active_identity(self.settings) or single_certificate(self.step.read_bytes())
            return {TARGET: fingerprint(current)}
        except (ValueError, OSError):
            return {}

    def modes(self):
        return {TARGET: [MODE]} if self.capabilities() else {}

    def current_mode(self, target):
        if target == TARGET and self.capabilities():
            return MODE if self.marker.is_file() else 'modulinkr_private'
        return None

    def current_root(self):
        active = active_identity(self.settings)
        if active:
            path = self.directory / fingerprint(active) / 'root.pem'
            if path.is_file():
                return single_certificate(path.read_bytes())
        return single_certificate(Path(self.settings.ca_root).read_bytes())

    def work(self, target, request_id):
        if target != TARGET or not REQUEST_ID.fullmatch(request_id):
            raise ValueError('certificate_operation_invalid')
        return self.state / request_id

    def material(self, target, request_id):
        return (self.work(target, request_id) / 'issuer.csr').read_text()

    def make_request(self, work, request_id):
        work.mkdir(mode=0o700, parents=True, exist_ok=True)
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'ModuLinkr Equipment CA ' + request_id)])
        request = (x509.CertificateSigningRequestBuilder().subject_name(subject)
            .add_extension(CONSTRAINTS, critical=True).add_extension(USAGE, critical=True)
            .add_extension(PURPOSES, critical=False).sign(key, hashes.SHA256()))
        persist(work / 'issuer-key.pem', key_bytes(key))
        persist(work / 'issuer.csr', request.public_bytes(serialization.Encoding.PEM))

    def validate(self, work, certificate, root):
        key = serialization.load_pem_private_key((work / 'issuer-key.pem').read_bytes(), None)
        request = x509.load_pem_x509_csr((work / 'issuer.csr').read_bytes())
        try:
            validate_authority(certificate, root, request, key)
        except ValueError as error:
            raise ValueError('equipment_issuer_profile_invalid') from error
        info = descriptor(certificate.public_bytes(serialization.Encoding.PEM))
        info['root_fingerprint'] = fingerprint(root)
        info['root_requires_approval'] = info['root_fingerprint'] != fingerprint(self.current_root())
        return info, key

    def deployment(self):
        registry = IdentityRegistry(self.settings.registry_path)
        with registry.connection() as connection:
            deployments = connection.execute("SELECT DISTINCT deployment_id FROM certificates WHERE purpose='gateway_api' "
                "AND revoked_at IS NULL AND expires_at>?", (time.time(),)).fetchall()
        if len(deployments) != 1:
            raise ValueError('certificate_service_scope_unavailable')
        return deployments[0]['deployment_id']

    def transition_proofs(self, root):
        path = Path(self.settings.ca_root)
        initial = single_certificate(path.read_bytes())
        issuers = [(certificate, generation) for certificate, generation in managed_issuers(self.settings).values()]
        uid = self.deployment()
        proofs = {}
        for issuer, generation in issuers:
            previous = single_certificate((generation / 'root.pem').read_bytes()) if (generation / 'root.pem').is_file() else initial
            if fingerprint(previous) != fingerprint(root) and issuer.not_valid_after_utc.timestamp() > time.time():
                proofs[fingerprint(issuer)] = sign_transition(uid, previous, root, issuer, private_key(generation, issuer))
        if fingerprint(initial) != fingerprint(root):
            issuer = single_certificate(self.step.read_bytes())
            if issuer.not_valid_after_utc.timestamp() > time.time():
                directory = self.step.parent.parent
                secret = (directory / 'intermediate-password').read_bytes().strip()
                key = serialization.load_pem_private_key((directory / 'secrets/intermediate_ca_key').read_bytes(), password=secret)
                proofs[fingerprint(issuer)] = sign_transition(uid, initial, root, issuer, key)
        return proofs

    @staticmethod
    def tls_request(root, client, key, host):
        context = ssl.create_default_context(cafile=str(root))
        context.load_cert_chain(client, key)
        with socket.create_connection(('127.0.0.1', 8444), timeout=3) as connection:
            with context.wrap_socket(connection, server_hostname=host) as stream:
                stream.sendall(f'GET /api/v1/identity HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n'.encode())
                response = HTTPResponse(stream)
                response.begin()
                # La sonda prueba TLS. La API exige luego una identidad registrada.
                if response.status != 403 or 'application/json' not in str(response.headers.get('Content-Type')):
                    raise ValueError('equipment_issuer_api_unverified')
                report = json.loads(response.read(4096))
                if report.get('error') != {'code': 'client_certificate_not_authorized'}:
                    raise ValueError('equipment_issuer_api_unverified')

    def probe(self, work, issuer, issuer_key):
        endpoint = json.loads(Path(self.settings.mqtt_endpoint_file).read_text())
        uid = self.deployment()
        key = ec.generate_private_key(ec.SECP256R1())
        def issuance(purpose):
            subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, purpose.replace('_', '-') + '-' + uid)])
            request = x509.CertificateSigningRequestBuilder().subject_name(subject).sign(key, hashes.SHA256())
            return issue(request.public_bytes(serialization.Encoding.PEM).decode(), uid, purpose, issuer, issuer_key).encode()
        if self.mqtt.platform == 'compose':
            server = Path('/etc/modulinkr/server-tls/server.pem')
        else:
            server = Path(read_environment('/etc/modulinkr/broker.env')['MODULINKR_BROKER_CERT'])
        with tempfile.TemporaryDirectory(prefix='probe-', dir=work) as directory:
            root = Path(directory)
            persist(root / 'key.pem', key_bytes(key))
            persist(root / 'client.pem', issuance('gateway_probe_mqtt'))
            persist(root / 'api.pem', issuance('gateway_api'))
            persist(root / 'root.pem', endpoint['server_ca'].encode())
            deadline = time.monotonic() + 25
            while True:
                reason = 'equipment_issuer_broker_unverified'
                try:
                    self.mqtt.verify_mqtt(server, root / 'client.pem', root / 'key.pem',
                        port=endpoint['port'], hostname=endpoint['host'], server_ca=root / 'root.pem')
                    reason = 'equipment_issuer_api_unverified'
                    self.tls_request(root / 'root.pem', root / 'api.pem', root / 'key.pem', endpoint['host'])
                    return
                except (OSError, ValueError):
                    if time.monotonic() >= deadline:
                        raise ValueError(reason) from None
                    time.sleep(1)

    def reload_proxy(self):
        if self.mqtt.platform == 'compose':
            persist(Path('/etc/modulinkr/server-tls/generation'), str(time.time_ns()).encode())
        else:
            subprocess.run(['systemctl', 'reload', 'nginx.service'], check=True, timeout=45, capture_output=True)

    def open_publications(self):
        directory = publication_directory(self.settings)
        directory.mkdir(mode=0o750, exist_ok=True)
        metadata = directory.lstat()
        if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_mode & 0o022:
            raise ValueError('equipment_issuer_publication_invalid')
        os.chown(directory, 0, grp.getgrnam('modulinkr-api').gr_gid)
        directory.chmod(0o750)
        return directory

    def recover_pending(self):
        if not self.pending.is_file():
            return
        pending = json.loads(self.pending.read_text())
        work = self.work(TARGET, pending['request_id'])
        active = active_identity(self.settings)
        if active is None or fingerprint(active) != pending['candidate']:
            persist(self.anchor, (work / 'previous-anchor.pem').read_bytes(), mode=0o644)
            persist(self.crl, (work / 'previous-crl.pem').read_bytes(), mode=0o640, group=grp.getgrnam('mosquitto').gr_gid)
            persist(self.api_trust, (work / 'previous-api-ca.pem').read_bytes(), mode=0o644)
            self.reload_proxy()
            self.mqtt.signal('broker', 'restart')
            path = self.directory / pending['candidate']
            if path.is_dir():
                shutil.rmtree(path)
            publication = publication_directory(self.settings) / (pending['candidate'] + '.json')
            if publication.is_file():
                remove(publication)
        remove(self.pending)

    def recover(self):
        if publication_directory(self.settings).exists():
            self.open_publications()
        if self.pending.is_file():
            with policy_lock(self.settings):
                self.recover_pending()

    def activate(self, work, candidate, certificate, key, authority_root):
        encoded = certificate.public_bytes(serialization.Encoding.PEM)
        root_pem = authority_root.public_bytes(serialization.Encoding.PEM)
        root = self.directory / candidate['fingerprint']
        with policy_lock(self.settings):
            self.recover_pending()
            self.directory.mkdir(mode=0o700, exist_ok=True)
            try:
                anchor, revocations = self.anchor.read_bytes(), self.crl.read_bytes()
                api_trust = self.api_trust.read_bytes()
                persist(work / 'previous-anchor.pem', anchor)
                persist(work / 'previous-crl.pem', revocations)
                persist(work / 'previous-api-ca.pem', api_trust)
                proofs = self.transition_proofs(authority_root)
                save_json(self.pending, dict(request_id=work.name, candidate=candidate['fingerprint']))
                root.mkdir(mode=0o700)
                persist(root / 'issuer.pem', encoded)
                persist(root / 'issuer-key.pem', key_bytes(key))
                persist(root / 'root.pem', root_pem)
                publications = self.open_publications()
                payload = json.dumps(dict(issuer_root=root_pem.decode(), transitions=proofs)).encode()
                persist(publications / (candidate['fingerprint'] + '.json'), payload, mode=0o644)
                persist(self.anchor, anchor.rstrip() + b'\n' + trust_anchor(root / 'issuer.pem'), mode=0o644)
                persist(self.crl, revocations.rstrip() + b'\n' + crl(certificate, key, []), mode=0o640,
                        group=grp.getgrnam('mosquitto').gr_gid)
                certificates = x509.load_pem_x509_certificates(api_trust)
                if fingerprint(authority_root) not in [fingerprint(item) for item in certificates]:
                    persist(self.api_trust, api_trust.rstrip() + b'\n' + root_pem, mode=0o644)
                    self.reload_proxy()
                self.mqtt.signal('broker', 'restart')
                self.probe(work, certificate, key)
                persist(self.marker, encoded, mode=0o644)
                remove(self.pending)
            except Exception:
                if self.pending.is_file():
                    self.recover_pending()
                raise

    def operate(self, action, target, request_id, expected_fingerprint, *, mode=None, certificate=None,
                ca_bundle=None, approved_root_sha256=None):
        work = self.work(target, request_id)
        self.recover()
        current = self.capabilities().get(TARGET)
        if current is None or current != expected_fingerprint:
            raise ValueError('certificate_fingerprint_changed')
        if action == 'stage':
            if mode not in (None, MODE):
                raise ValueError('certificate_mode_invalid')
            self.make_request(work, request_id)
            return {'state': 'awaiting_certificate', 'candidate': None}
        if action == 'upload':
            leaf, root = single_certificate(certificate), single_certificate(ca_bundle)
            info, _ = self.validate(work, leaf, root)
            persist(work / 'issuer.pem', leaf.public_bytes(serialization.Encoding.PEM))
            persist(work / 'root.pem', root.public_bytes(serialization.Encoding.PEM))
            (work / 'validated.json').unlink(missing_ok=True)
            return {'state': 'staged', 'candidate': info}
        leaf = single_certificate((work / 'issuer.pem').read_bytes())
        root = single_certificate((work / 'root.pem').read_bytes())
        info, key = self.validate(work, leaf, root)
        evidence = dict(candidate=info['fingerprint'], previous=expected_fingerprint)
        if action == 'validate':
            if info['root_requires_approval'] and approved_root_sha256 != info['root_fingerprint']:
                raise ValueError('issuer_root_approval_required')
            save_json(work / 'validated.json', evidence)
            return {'state': 'validated', 'candidate': info}
        if action != 'install' or json.loads((work / 'validated.json').read_text()) != evidence:
            raise ValueError('certificate_candidate_not_validated')
        self.activate(work, info, leaf, key, root)
        return {'state': 'completed', 'candidate': info}

    def expire(self, request_id):
        self.recover()
        work = self.work(TARGET, request_id)
        if work.is_dir():
            shutil.rmtree(work)

    def retire_unused(self):
        # Se conserva una emisora anterior mientras quede una identidad con vigencia en esa cadena.
        if not self.marker.is_file() or time.time() - self.marker.stat().st_mtime < 86400:
            return
        with policy_lock(self.settings):
            self.recover_pending()
            current = fingerprint(active_identity(self.settings))
            previous = [
                (certificate, generation / 'retired', generation / 'root.pem')
                for digest, (certificate, generation) in managed_issuers(self.settings).items() if digest != current
            ]
            foundational = Path(self.settings.ca_root)
            primary = single_certificate(self.step.read_bytes())
            previous.append((primary, step_retirement_file(self.settings), foundational))
            registry = IdentityRegistry(self.settings.registry_path)
            with registry.connection() as connection:
                certificates = connection.execute(
                    "SELECT certificate FROM certificates WHERE purpose!='consumer_mqtt' AND revoked_at IS NULL AND expires_at>?",
                    (time.time(),)).fetchall()
            for issuer, marker, _ in previous:
                if not marker.is_file() and all(not issued_by(row[0], issuer) for row in certificates):
                    persist(marker, b'retired\n')
            root = self.current_root()
            trusted = {fingerprint(root): root}
            for _, marker, path in previous:
                if not marker.is_file():
                    root = single_certificate((path if path.is_file() else foundational).read_bytes())
                    trusted[fingerprint(root)] = root
            ca_bundle = b''.join(root.public_bytes(serialization.Encoding.PEM) for root in trusted.values())
            if ca_bundle != self.api_trust.read_bytes():
                persist(self.api_trust, ca_bundle, mode=0o644)
                self.reload_proxy()
            anchors = b''.join(trust_anchor(path) for path in trust_files(self.settings, self.step))
            if anchors != self.anchor.read_bytes():
                persist(self.anchor, anchors, mode=0o644)
                self.mqtt.signal('broker', 'restart')
