"""Emisión y renovación local de la identidad del consumidor MQTT."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from .certificate_policy import client_certificate_timing
from .configuration import Settings
from .consumer_authority import authority as consumer_authority, authority_root, issue as issue_consumer
from .identities import IdentityRegistry, gateway_uid_for_deployment
from .issuer import StepIssuer, certificate_subject, validate_certificate, validate_request
from .mqtt_policy import atomic_public
from .pki import write_new


def consumer_request(key, uid):
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, certificate_subject(uid, 'consumer_mqtt'))])
    return x509.CertificateSigningRequestBuilder().subject_name(subject).sign(
        key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()


def issue_consumer_certificate(settings, csr, uid):
    certificate = issue_consumer(settings, csr, uid)
    if certificate is None:
        issuer = StepIssuer(settings)
        try:
            certificate = issuer.issue(csr, uid, 'consumer_mqtt')
        finally:
            issuer.close()
    return certificate


def validate_consumer_certificate(settings, path, key, uid):
    request = validate_request(consumer_request(key, uid), uid, 'consumer_mqtt')
    certificate = validate_certificate(path.read_text(), request, uid, 'consumer_mqtt')
    issuer, _ = consumer_authority(settings)
    if issuer:
        certificate.verify_directly_issued_by(issuer)
    result = subprocess.run(['openssl', 'verify', '-purpose', 'sslclient', '-CAfile', str(authority_root(settings)),
        '-untrusted', str(path), str(path)], capture_output=True, timeout=10, check=False)
    if result.returncode:
        raise ValueError('consumer_certificate_chain_invalid')
    return certificate


def ensure_consumer_identity(settings, directory, *, owner=None, now=None, broker_ca=None, force=False):
    now = time.time() if now is None else now
    path = Path(directory)
    repository = Path(__file__).resolve().parents[2]
    if path.is_symlink() or path.resolve() == repository or repository in path.resolve().parents:
        raise ValueError('consumer_identity_outside_source_required')
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.stat().st_mode & (0o027 if owner else 0o077):
        raise ValueError('consumer_identity_directory_must_be_private')
    if not Path(settings.registry_path).is_file():
        raise ValueError('gateway_registry_required')
    registry = IdentityRegistry(settings.registry_path)
    with registry.connection() as conn:
        gateways = conn.execute("SELECT DISTINCT device_uid,deployment_id FROM certificates WHERE purpose='gateway_api' AND revoked_at IS NULL AND expires_at>?", (now,)).fetchall()
        if len(gateways) != 1 or gateways[0]['device_uid'] != gateway_uid_for_deployment(conn, gateways[0]['deployment_id']):
            raise ValueError('single_gateway_registration_required')
        uid = gateways[0]['deployment_id']
    private = path / 'client.key'
    if private.exists():
        if private.is_symlink() or private.stat().st_mode & (0o037 if owner else 0o077) or private.stat().st_size > 16384:
            raise ValueError('consumer_private_key_invalid')
        key = serialization.load_pem_private_key(private.read_bytes(), None)
    else:
        key = ec.generate_private_key(ec.SECP256R1())
        write_new(private, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    csr = consumer_request(key, uid)
    parsed = validate_request(csr, uid, 'consumer_mqtt')
    certificate_path = path / 'client.pem'
    renew = True
    if certificate_path.is_file():
        current = x509.load_pem_x509_certificate(certificate_path.read_bytes())
        with registry.connection() as conn:
            row = conn.execute('SELECT revoked_at FROM certificates WHERE fingerprint=?', (current.fingerprint(hashes.SHA256()).hex(),)).fetchone()
        if row is None or row['revoked_at'] is not None:
            raise ValueError('consumer_identity_not_authorized')
        consumer_issuer, _ = consumer_authority(settings)
        renew = (force or now >= client_certificate_timing(current)['renewal_at'] or
                 (consumer_issuer is not None and current.issuer != consumer_issuer.subject))
        if not renew and consumer_issuer is not None:
            try:
                current.verify_directly_issued_by(consumer_issuer)
            except (ValueError, InvalidSignature):
                renew = True
        if not renew:
            validate_certificate(certificate_path.read_text(), parsed, uid, 'consumer_mqtt')
            registry.authenticate(certificate_path.read_text())
    if renew:
        certificate = issue_consumer_certificate(settings, csr, uid)
        candidate = path / 'candidate.pem'
        atomic_public(candidate, certificate.encode(), mode=0o644)
        try:
            validate_consumer_certificate(settings, candidate, key, uid)
            registry.register(certificate, uid, uid, 'consumer_mqtt')
            registry.bind_mqtt(uid, uid, 'consumer_mqtt', 0)
            atomic_public(certificate_path, certificate.encode(), mode=0o644)
        finally:
            candidate.unlink(missing_ok=True)
    endpoint = json.loads(Path(settings.mqtt_endpoint_file).read_text())
    atomic_public(path / 'broker-ca.pem', broker_ca if broker_ca is not None else endpoint['server_ca'].encode(), mode=0o644)
    certificate = x509.load_pem_x509_certificate(certificate_path.read_bytes())
    metadata = {'device_uid': uid, 'deployment_id': uid, 'purpose': 'consumer_mqtt',
        'fingerprint': certificate.fingerprint(hashes.SHA256()).hex(), 'expires_at': certificate.not_valid_after_utc.isoformat()}
    atomic_public(path / 'metadata.json', (json.dumps(metadata) + '\n').encode(), mode=0o644)
    if owner:
        for item in [path, *path.iterdir()]:
            if item.is_symlink(): raise ValueError('consumer_identity_symlink_rejected')
            os.chown(item, 0, owner[1], follow_symlinks=False)
        path.chmod(0o750)
        private.chmod(0o640)
    return metadata


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', default='/etc/modulinkr/mqtt-consumer')
    parser.add_argument('--local-server', default='/etc/mosquitto/modulinkr-local')
    args = parser.parse_args(argv)
    if os.geteuid() != 0:
        parser.error('root_required')
    import pwd
    user = pwd.getpwnam('modulinkr-consumer')
    try:
        state = Path('/var/lib/modulinkr-server-certificates/mqtt')
        if state.is_dir() and Path('/etc/modulinkr/mqtt-mtls.enabled').is_file():
            from .mqtt_certificate_operations import MqttCertificateOperations
            MqttCertificateOperations('native', state).auto_renew()
            print(Path(args.directory, 'metadata.json').read_text())
            return
        import grp
        from .mqtt_local_server import ensure_local_server
        local = ensure_local_server(args.local_server, group=grp.getgrnam('mosquitto').gr_gid)
        before = Path(args.directory, 'client.pem').read_bytes() if Path(args.directory, 'client.pem').is_file() else b''
        metadata = ensure_consumer_identity(Settings.from_environment(), args.directory, owner=(user.pw_uid, user.pw_gid),
            broker_ca=Path(local['certificate']).read_bytes())
        if Path('/etc/modulinkr/mqtt-mtls.enabled').is_file():
            if local['changed']:
                subprocess.run(['systemctl', 'reload', 'mosquitto.service'], capture_output=True, check=True, timeout=30)
            if local['changed'] or before != Path(args.directory, 'client.pem').read_bytes():
                subprocess.run(['systemctl', 'restart', 'modulinkr-consumer.service'], capture_output=True, check=True, timeout=30)
        print(json.dumps(metadata))
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError):
        parser.exit(1, 'ERROR: mqtt_consumer_identity_failed\n')


if __name__ == '__main__': main()
