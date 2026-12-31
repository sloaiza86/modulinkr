"""Prepara un Servidor vacío para recibir una copia ya autenticada."""

from contextlib import contextmanager
import fcntl
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import tarfile
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

import cloud_identity
import setup_tls
from setup_bundle import load_bundle, remote_program
from setup_deployment import PUBLIC_KEY
from setup_ssh import FINGERPRINT
from setup_state import DEFAULT_IDENTITY, SetupError, https_origin


VERSION = re.compile(r'[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}\Z')
SNAPSHOT = re.compile(r'[a-f0-9]{64}\Z')


def _sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


@contextmanager
def _workspace(source, mode, host, origin, recovery_deployment=None):
    snapshot, fingerprint = source.get('snapshot_id'), source.get('target_fingerprint')
    if snapshot is None and fingerprint is None and recovery_deployment is None:
        with tempfile.TemporaryDirectory(prefix='modulinkr-restore-baseline-') as temporary:
            yield Path(temporary), secrets.token_bytes(32), None
        return
    if (not isinstance(snapshot, str) or not SNAPSHOT.fullmatch(snapshot)
            or not isinstance(fingerprint, str) or not FINGERPRINT.fullmatch(fingerprint)):
        raise SetupError('backup_server_destination_mismatch')
    identity = Path(os.environ.get('MODULINKR_IDENTITY_CONFIG') or DEFAULT_IDENTITY)
    parent = cloud_identity.private_directory(identity.parent / 'server-backup-baselines')
    scope = (snapshot, fingerprint, mode, host, origin)
    if recovery_deployment is not None:
        scope += (recovery_deployment,)
    identifier = sha256('\0'.join(scope).encode()).hexdigest()
    directory = cloud_identity.private_directory(parent / identifier)
    if parent.lstat().st_uid != os.geteuid() or directory.lstat().st_uid != os.geteuid():
        raise SetupError('backup_storage_unavailable')
    if recovery_deployment is not None:
        _sync_directory(parent.parent)
        _sync_directory(parent)
    lock = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = directory / 'seed'
        if not os.path.lexists(path):
            cloud_identity.write_atomic(path, secrets.token_bytes(32), mode=0o600)
            os.fsync(lock)
        seed = _read_private(path, 32)
        if len(seed) != 32:
            raise SetupError('backup_storage_unavailable')
        yield directory, seed, lambda: shutil.rmtree(directory)
    finally:
        os.close(lock)


def _read_private(path, limit):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1
                or info.st_mode & 0o077 or not 0 < info.st_size <= limit):
            raise SetupError('backup_storage_unavailable')
        content = stream.read(limit + 1)
        if len(content) != info.st_size:
            raise SetupError('backup_storage_unavailable')
        return content


def _recovery_csr(directory, uid):
    path = directory / 'request.csr'
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'gateway-api-' + uid)])
    try:
        content = _read_private(path, 8192)
    except FileNotFoundError:
        # La clave provisional solo vive hasta que se firma la solicitud.
        request = x509.CertificateSigningRequestBuilder().subject_name(subject).sign(
            ec.generate_private_key(ec.SECP256R1()), hashes.SHA256())
        content = request.public_bytes(serialization.Encoding.PEM)
        cloud_identity.write_atomic(path, content, mode=0o600)
    try:
        request = x509.load_pem_x509_csr(content)
        key = request.public_key()
        if (request.subject != subject or not request.is_signature_valid or request.extensions or
                not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1)):
            raise ValueError()
        csr = content.decode('ascii')
    except ValueError:
        raise SetupError('backup_gateway_identity_invalid') from None
    _sync_directory(directory)
    return csr


def bundle_material() -> bytes:
    directory = Path(os.environ.get('MODULINKR_SETUP_BUNDLE_DIRECTORY', '/opt/modulinkr/install-material'))
    key = PUBLIC_KEY if PUBLIC_KEY.is_file() else Path('/opt/modulinkr/update-catalog.pub')
    return load_bundle(directory, key)


def temporary_server_installer(bundle: bytes, mode: str, host: str, gateway_origin: str, *, source: dict,
                               remote=None, recovery_deployment: str | None = None):
    if (recovery_deployment is not None and (not isinstance(recovery_deployment, str) or
            not re.fullmatch('[0-9a-f]{12}', recovery_deployment) or recovery_deployment == '000000000000')):
        raise SetupError('backup_gateway_identity_invalid')
    try:
        host = setup_tls.normalize_host(host)
        gateway_origin = https_origin(gateway_origin).removesuffix(':443')
        with tarfile.open(fileobj=io.BytesIO(bundle), mode='r:gz') as package:
            member = package.getmember('modulinkr-installation.json')
            if not member.isfile() or not 0 < member.size <= 4096:
                raise ValueError()
            with package.extractfile(member) as metadata:
                version = json.load(metadata)['version']
        if mode not in ('native', 'compose') or not isinstance(version, str) or not VERSION.fullmatch(version):
            raise ValueError()
    except (OSError, KeyError, TypeError, ValueError, tarfile.TarError):
        raise SetupError('backup_server_installation_failed') from None
    if source.get('server_version') != version or source.get('mode') != mode or source.get('host') != host:
        raise SetupError('server_backup_version_mismatch')

    def install(run):
        with _workspace(source, mode, host, gateway_origin, recovery_deployment) as (directory, seed, discard):
            if recovery_deployment is None:
                uid = '02' + sha256(seed + b'gateway').hexdigest()[:10]
                request = cloud_identity.create_request(directory, uid)
                csr = Path(request['csr_file']).read_text()
            else:
                uid = recovery_deployment
                try:
                    csr = _recovery_csr(directory, uid)
                except OSError:
                    raise SetupError('backup_storage_unavailable') from None
            data = {'mode': 'native' if mode == 'native' else 'container', 'host': host,
                    'admin': 'recovery-' + sha256(seed + b'admin').hexdigest()[:12],
                    'password': sha256(seed + b'password').hexdigest(),
                    'uid': uid, 'gateway_origin': gateway_origin, 'csr': csr,
                    'server_certificate': {**setup_tls.EMPTY_CHOICE, 'host': host},
                    'gateway_certificate_mode': 'local'}
            if remote is not None:
                from scheduled_server_backup import prepare, verify_installation
                data['backup_public_key'], peer = prepare(remote, host, data['mode'])
            program = remote_program(bundle, data)
            try:
                result = json.loads(run('run', program, timeout=2450))
            except SetupError:
                raise
            except (TypeError, ValueError):
                raise SetupError('backup_server_installation_failed') from None
            if not isinstance(result, dict) or result.get('api') != f'https://{host}:8444/api/v1':
                raise SetupError('backup_server_installation_failed')
            if remote is not None:
                verify_installation(peer, result.get('backup_access'))
            return discard

    return install
