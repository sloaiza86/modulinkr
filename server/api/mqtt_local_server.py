"""Identidad TLS del listener privado del consumidor, fijada mediante archivo local."""
from datetime import datetime, timedelta, timezone
import ipaddress
from pathlib import Path
import ssl
import subprocess

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .mqtt_policy import atomic_public
from .pki import write_new


def ensure_local_server(directory, *, group=None, now=None, force=False, trust=None):
    now = datetime.now(timezone.utc) if now is None else now
    path = Path(directory)
    repository = Path(__file__).resolve().parents[2]
    if path.is_symlink() or repository == path.resolve() or repository in path.resolve().parents:
        raise ValueError('mqtt_server_identity_outside_source_required')
    path.mkdir(parents=True, mode=0o750, exist_ok=True)
    if path.stat().st_mode & 0o027:
        raise ValueError('mqtt_server_identity_directory_invalid')
    private, certificate_path = path / 'server.key', path / 'server.pem'
    if private.exists():
        if private.is_symlink() or private.stat().st_mode & 0o037:
            raise ValueError('mqtt_server_key_permissions_invalid')
        key = serialization.load_pem_private_key(private.read_bytes(), None)
    else:
        key = ec.generate_private_key(ec.SECP256R1())
        write_new(private, key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    changed = True
    if certificate_path.is_file():
        certificate = x509.load_pem_x509_certificate(certificate_path.read_bytes())
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate_path, private)
        if (certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca or
                set(certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value) != {ExtendedKeyUsageOID.SERVER_AUTH}):
            raise ValueError('mqtt_local_server_profile_invalid')
        if certificate.issuer == certificate.subject:
            certificate.verify_directly_issued_by(certificate)
            changed = force or now >= certificate.not_valid_after_utc - timedelta(days=90)
        else:
            if not trust or not Path(trust).is_file():
                raise ValueError('mqtt_local_server_trust_required')
            subprocess.run(['openssl', 'verify', '-purpose', 'sslserver', '-verify_hostname', 'localhost',
                            '-CAfile', str(trust), '-untrusted', str(certificate_path), str(certificate_path)],
                           capture_output=True, check=True, timeout=10)
            changed = False
    if changed:
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
        certificate = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost'),
                x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), critical=False)
            .sign(key, hashes.SHA256()))
        atomic_public(certificate_path, certificate.public_bytes(serialization.Encoding.PEM), mode=0o644)
    if group is not None:
        import os
        os.chown(path, 0, group, follow_symlinks=False)
        os.chown(private, 0, group, follow_symlinks=False)
        path.chmod(0o750)
        private.chmod(0o640)
    return {'certificate': str(certificate_path), 'key': str(private), 'changed': changed}
