"""Emisión local reservada a la identidad del consumidor MQTT."""
from datetime import UTC, datetime, timedelta
from pathlib import Path
import subprocess

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .certificate_policy import CLIENT_VALIDITY_DAYS
from .issuer import validate_request


def initialize(directory, root, root_key):
    directory.mkdir(mode=0o700)
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'ModuLinkr MQTT Consumer Issuing CA')])
    now = datetime.now(UTC)
    certificate = (x509.CertificateBuilder().subject_name(subject).issuer_name(root.subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(min(now + timedelta(days=1825), root.not_valid_after_utc))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()), critical=False)
        .sign(root_key, hashes.SHA256()))
    from .pki import write_new
    write_new(directory / 'key.pem', key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    write_new(directory / 'certificate.pem', certificate.public_bytes(serialization.Encoding.PEM), 0o644)


def issuer_directory(settings):
    return Path(settings.ca_root).parent / 'consumer-issuer'


def authority_root(settings):
    custom = issuer_directory(settings) / 'root.pem'
    if custom.is_symlink():
        raise ValueError('consumer_issuer_permissions_invalid')
    return custom if custom.is_file() else Path(settings.ca_root)


def authority(settings, *, private=False):
    directory = issuer_directory(settings)
    certificate_path = directory / 'certificate.pem'
    if not directory.exists():
        return None, None
    if directory.is_symlink() or directory.stat().st_mode & 0o077 or certificate_path.is_symlink():
        raise ValueError('consumer_issuer_permissions_invalid')
    certificate = x509.load_pem_x509_certificate(certificate_path.read_bytes())
    root = x509.load_pem_x509_certificate(authority_root(settings).read_bytes())
    certificate.verify_directly_issued_by(root)
    usage = certificate.extensions.get_extension_for_class(x509.KeyUsage).value
    basic = certificate.extensions.get_extension_for_class(x509.BasicConstraints).value
    purposes = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    now = datetime.now(UTC)
    if not (basic.ca and basic.path_length == 0 and usage.key_cert_sign and usage.crl_sign and
            set(purposes) == {ExtendedKeyUsageOID.CLIENT_AUTH} and
            certificate.not_valid_before_utc <= now < certificate.not_valid_after_utc):
        raise ValueError('consumer_issuer_invalid')
    if not private:
        return certificate, None
    key_path = directory / 'key.pem'
    if key_path.is_symlink() or key_path.stat().st_mode & 0o077:
        raise ValueError('consumer_issuer_key_permissions_invalid')
    key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    if key.public_key() != certificate.public_key():
        raise ValueError('consumer_issuer_key_mismatch')
    return certificate, key


def issue(settings, csr, uid):
    issuer, key = authority(settings, private=True)
    if issuer is None:
        return None
    return issue_for_authority(csr, uid, issuer, key)


def issue_for_authority(csr, uid, issuer, key):
    request = validate_request(csr, uid, 'consumer_mqtt')
    now = datetime.now(UTC)
    certificate = (x509.CertificateBuilder().subject_name(request.subject).issuer_name(issuer.subject)
        .public_key(request.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(min(now + timedelta(days=CLIENT_VALIDITY_DAYS), issuer.not_valid_after_utc))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256()))
    return (certificate.public_bytes(serialization.Encoding.PEM) +
            issuer.public_bytes(serialization.Encoding.PEM)).decode()


def trust_anchor(certificate):
    # OpenSSL admite una emisora intermedia como ancla si se indica su finalidad explícitamente.
    result = subprocess.run(['openssl', 'x509', '-addtrust', 'clientAuth', '-trustout'],
        input=Path(certificate).read_bytes(), check=True, capture_output=True, timeout=10)
    return result.stdout


def crl(issuer, key, revoked, now=None):
    now = now or datetime.now(UTC)
    builder = (x509.CertificateRevocationListBuilder().issuer_name(issuer.subject)
        .last_update(now).next_update(now + timedelta(hours=24))
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), critical=False))
    for entry in revoked:
        builder = builder.add_revoked_certificate(x509.RevokedCertificateBuilder()
            .serial_number(int(entry['serial'])).revocation_date(datetime.fromtimestamp(entry['revoked_at'], UTC)).build())
    return builder.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)
