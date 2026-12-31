"""Custodia y perfil de las emisoras de identidades del Gateway y los supernodos."""
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import fcntl
import json
import os
from pathlib import Path
import re
import stat

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtendedKeyUsageOID

from .certificate_policy import CLIENT_VALIDITY_DAYS
from .errors import ApiError
from .issuer import validate_certificate, validate_request


PURPOSES = frozenset(('gateway_api', 'gateway_mqtt', 'gateway_probe_mqtt', 'supernode_mqtt'))
FINGERPRINT = re.compile('[0-9a-f]{64}')
NATIVE_PKI = Path('/var/lib/modulinkr-pki')


def fingerprint(certificate):
    return certificate.fingerprint(hashes.SHA256()).hex()


def custody(settings):
    return Path(settings.ca_root).parent / 'equipment-issuers'


@contextmanager
def policy_lock(settings):
    descriptor = os.open(custody(settings).with_suffix('.lock'), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def active_file(settings):
    return Path(settings.ca_root).parent / 'equipment-issuer-active.pem'


def publication_directory(settings):
    return Path(settings.ca_root).parent / 'equipment-issuer-publications'


def step_retirement_file(settings):
    return Path(settings.ca_root).parent / 'equipment-step-retired'


def step_intermediate(settings):
    default = NATIVE_PKI / 'certs/intermediate_ca.crt'
    return Path(getattr(settings, 'equipment_step_intermediate', default))


def protected(path, directory=False):
    info = path.lstat()
    correct_type = stat.S_ISDIR if directory else stat.S_ISREG
    if not correct_type(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError('equipment_issuer_storage_invalid')
    return path


def managed_issuers(settings):
    directory = custody(settings)
    if not directory.exists():
        return {}
    result = {}
    for generation in protected(directory, directory=True).iterdir():
        if not FINGERPRINT.fullmatch(generation.name):
            continue
        certificate_file = protected(protected(generation, directory=True) / 'issuer.pem')
        certificate = x509.load_pem_x509_certificate(certificate_file.read_bytes())
        if fingerprint(certificate) != generation.name:
            raise ValueError('equipment_issuer_storage_invalid')
        location = generation / 'root.pem'
        root_path = protected(location) if location.is_file() else Path(settings.ca_root)
        root = x509.load_pem_x509_certificate(root_path.read_bytes())
        certificate.verify_directly_issued_by(root)
        result[generation.name] = (certificate, generation)
    return result


def active_identity(settings):
    active = active_file(settings)
    if active.is_symlink():
        raise ValueError('equipment_issuer_storage_invalid')
    return x509.load_pem_x509_certificate(active.read_bytes()) if active.is_file() else None


def certificate_publication(settings, certificate):
    chain = x509.load_pem_x509_certificates(certificate.encode())
    if len(chain) < 2:
        return None, {'issuer_root': Path(settings.ca_root).read_text(), 'transitions': {}}
    issuer = fingerprint(chain[1])
    path = publication_directory(settings) / (issuer + '.json')
    if not path.is_file():
        return issuer, {'issuer_root': Path(settings.ca_root).read_text(), 'transitions': {}}
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_mode & 0o022 or metadata.st_size > 131072:
        raise ValueError('equipment_issuer_publication_invalid')
    return issuer, json.loads(path.read_text())


def issuer_response(settings, certificate, previous=None):
    _, current = certificate_publication(settings, certificate)
    result = {'issuer_root': current['issuer_root']}
    if previous:
        old_issuer, old = certificate_publication(settings, previous)
        if old['issuer_root'] != result['issuer_root']:
            witness = current['transitions'].get(old_issuer)
            if not witness:
                raise ApiError(409, 'issuer_root_transition_unavailable')
            result['issuer_root_transition'] = witness
    return result


def previous_certificate(registry, expected, uid, deployment, purpose):
    if expected is None:
        return None
    with registry.connection() as connection:
        row = connection.execute(
            'SELECT certificate FROM certificates WHERE fingerprint=? AND device_uid=? AND deployment_id=? '
            'AND purpose=? AND revoked_at IS NULL',
            (expected, uid, deployment, purpose)).fetchone()
    if row is None:
        raise ApiError(403, 'equipment_issuer_identity_required')
    return row['certificate']

def private_key(generation, certificate):
    key = serialization.load_pem_private_key(protected(generation / 'issuer-key.pem').read_bytes(), password=None)
    if key.public_key() != certificate.public_key():
        raise ValueError('equipment_issuer_key_mismatch')
    return key


def trust_files(settings, intermediate):
    paths = [generation / 'issuer.pem' for _, generation in managed_issuers(settings).values()
             if not (generation / 'retired').is_file()]
    if not step_retirement_file(settings).is_file():
        paths.insert(0, Path(intermediate))
    return paths


def issue(pem, uid, purpose, issuer, key):
    if purpose not in PURPOSES:
        raise ValueError('equipment_issuer_purpose_invalid')
    csr = validate_request(pem, uid, purpose)
    now = datetime.now(UTC)
    if not issuer.not_valid_before_utc <= now < issuer.not_valid_after_utc:
        raise ValueError('equipment_issuer_expired')
    certificate = (x509.CertificateBuilder().subject_name(csr.subject).issuer_name(issuer.subject)
        .public_key(csr.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(min(now + timedelta(days=CLIENT_VALIDITY_DAYS), issuer.not_valid_after_utc))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256()))
    return (certificate.public_bytes(serialization.Encoding.PEM) + issuer.public_bytes(serialization.Encoding.PEM)).decode()


def issue_local(settings, pem, uid, purpose):
    active = active_identity(settings)
    if active is None:
        raise ValueError('equipment_issuer_unavailable')
    issuer, generation = managed_issuers(settings)[fingerprint(active)]
    try:
        return issue(pem, uid, purpose, issuer, private_key(generation, issuer))
    except ApiError as error:
        raise ValueError(error.detail) from error


def remote_certificate(settings, pem, uid, purpose, csr):
    active = active_identity(settings)
    if active is None:
        return None
    from .certificate_operation_routes import worker_call
    response = worker_call(dict(action='issue_equipment', csr=pem, device_uid=uid, purpose=purpose))
    certificate = response.get('certificate')
    if not isinstance(certificate, str) or len(certificate) > 32768:
        raise ApiError(502, 'issuer_certificate_invalid')
    leaf = validate_certificate(certificate, csr, uid, purpose)
    for issuer in (active, active_identity(settings)):
        if issuer:
            try:
                leaf.verify_directly_issued_by(issuer)
                return certificate
            except (ValueError, InvalidSignature):
                continue
    raise ApiError(502, 'issuer_certificate_invalid')
