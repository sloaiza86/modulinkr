"""Almacenamiento privado para las copias y las restauraciones del Gateway."""

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
from hashlib import file_digest, sha256
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import sys
import tempfile
import time
from urllib.parse import urlsplit

from backup_radio_profile import RADIO_KEY_MEMBER, RADIO_PROFILE_MEMBER, load_radio_profile
from backup_snapshot import GATEWAY_ENCRYPTED_MEMBERS, GATEWAY_MEMBERS, GATEWAY_OPTIONAL_MEMBERS, capture_gateway
from gateway_recovery_link import load_radio_recovery_backup
from server_backup_transport import SERVER_MEMBER, capture_server
from setup_ssh import FINGERPRINT as SSH_FINGERPRINT
from setup_state import viewer_origin

try:
    from backup_archive import BackupArchiveError, ENCRYPTED_MAGIC, create_archive, extract_archive, sync_directory
except ModuleNotFoundError as error:
    if error.name != 'backup_archive':
        raise
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from shared.backup.archive import BackupArchiveError, ENCRYPTED_MAGIC, create_archive, extract_archive, sync_directory


HANDLE = re.compile(r'[0-9a-f]{32}\Z')
ARCHIVE_DIGEST = re.compile(r'[0-9a-f]{64}\Z')
CAPTURE_SUFFIX = re.compile(r'[a-z0-9_]{8}\Z')
UPLOAD_LIFETIME = 3600
MAX_UPLOAD = 32 * 1024**3
DISK_RESERVE = 1024**3


class BackupStoreError(ValueError):
    pass


class BackupIntegrityError(BackupStoreError):
    def __init__(self):
        super().__init__('backup_archive_invalid')


@contextmanager
def open_backup_archive(path, *, integrity=None):
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError as error:
        if integrity is not None:
            raise BackupIntegrityError() from error
        raise
    with os.fdopen(descriptor, 'rb') as archive:
        info = os.fstat(archive.fileno())
        if not stat.S_ISREG(info.st_mode) or (integrity is not None and info.st_size != integrity[0]):
            raise BackupIntegrityError()
        digest = file_digest(archive, 'sha256').digest()
        if integrity is not None and not hmac.compare_digest(digest, integrity[1]):
            raise BackupIntegrityError()
        archive.seek(0)
        yield archive, info.st_size, digest


def _private_directory(path: Path) -> Path:
    created = True
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        created = False
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise BackupStoreError('backup_storage_unavailable')
    if created:
        sync_directory(path.parent)
    return path


def _atomic_json(path: Path, content: dict) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        private = Path(output.name)
        try:
            output.write(json.dumps(content, separators=(',', ':'), allow_nan=False).encode('utf-8'))
            output.flush()
            os.fsync(output.fileno())
            os.replace(private, path)
            sync_directory(path.parent)
        finally:
            private.unlink(missing_ok=True)


def _read_json(path: Path, maximum: int = 32 * 1024) -> dict:
    try:
        with path.open('rb') as source:
            data = source.read(maximum + 1)
            if len(data) > maximum:
                raise ValueError()
            result = json.loads(data)
    except (OSError, ValueError) as error:
        raise BackupStoreError('backup_unknown') from error
    if not isinstance(result, dict):
        raise BackupStoreError('backup_unknown')
    return result


def _digest(owner: str) -> str:
    return sha256(owner.encode('utf-8')).hexdigest()


def _manifest_digest(manifest: dict) -> str:
    canonical = json.dumps(manifest, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
    return sha256(canonical).hexdigest()


@contextmanager
def _lock_upload(path: Path, lock: int):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(descriptor, lock)
        if not os.path.samestat(os.fstat(descriptor), path.lstat()):
            raise BackupStoreError('backup_unknown')
        yield
    finally:
        os.close(descriptor)


def gateway_dns_origin(value: str) -> str | None:
    try:
        origin = viewer_origin(value)
    except ValueError:
        raise BackupStoreError('backup_gateway_identity_invalid') from None
    return None if re.fullmatch(r'[0-9.]+', urlsplit(origin).hostname) else origin


def archive_passphrase(value: object) -> bytes | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise BackupStoreError('backup_passphrase_invalid')
    try:
        encoded = value.encode('utf-8')
    except UnicodeError as error:
        raise BackupStoreError('backup_passphrase_invalid') from error
    if not 1 <= len(encoded) <= 4096:
        raise BackupStoreError('backup_passphrase_invalid')
    return encoded


def _verify_gateway_recovery(stage, manifest, *, encrypted):
    try:
        context = load_radio_recovery_backup(stage)
        if context is None:
            return
        scope = manifest['metadata']
        if ((context.invitation.deployment, context.invitation.gateway) !=
                (scope.get('deployment_id'), scope.get('gateway_uid'))
                or encrypted != (context.radio_key is not None)
                or not {RADIO_PROFILE_MEMBER, RADIO_KEY_MEMBER} <= manifest['members'].keys()):
            raise BackupIntegrityError()
        key = bytes.fromhex(load_radio_profile(stage, recovery_key='').key)
        if not any(key) or encrypted and not any(hmac.compare_digest(key, candidate)
                                                 for candidate in (context.previous_key, context.radio_key)):
            raise BackupIntegrityError()
    except BackupIntegrityError:
        raise
    except (OSError, ValueError) as error:
        raise BackupIntegrityError() from error


class BackupStore:
    def __init__(self, directory: Path):
        self.directory = _private_directory(directory)
        self.exports = _private_directory(self.directory / 'exports')
        self.uploads = _private_directory(self.directory / 'uploads')
        self.server_receipts = _private_directory(self.directory / 'server-receipts')
        self._clean_captures()

    def _clean_captures(self):
        try:
            with _lock_upload(self.directory, fcntl.LOCK_EX | fcntl.LOCK_NB):
                for root, prefix in ((self.directory, '.snapshot-'), (self.exports, '.capture-')):
                    removed = False
                    for path in root.glob(prefix + '*'):
                        if not CAPTURE_SUFFIX.fullmatch(path.name.removeprefix(prefix)):
                            continue
                        try:
                            info = path.lstat()
                            if stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077:
                                shutil.rmtree(path)
                                removed = True
                        except FileNotFoundError:
                            continue
                    if removed:
                        sync_directory(root)
        except BlockingIOError:
            return

    def _path(self, directory: Path, handle: str) -> Path:
        if not isinstance(handle, str) or not HANDLE.fullmatch(handle):
            raise BackupStoreError('backup_unknown')
        path = directory / handle
        if path.is_symlink() or not path.is_dir():
            raise BackupStoreError('backup_unknown')
        return path

    def create(self, component: str, version: str, passphrase: bytes | None,
               capture, *, metadata: dict, identifier: str | None = None) -> dict:
        # Cada captura protege sus etapas privadas frente a la limpieza de otra instancia.
        with _lock_upload(self.directory, fcntl.LOCK_SH):
            return self._create(component, version, passphrase, capture, metadata, identifier)

    def _create(self, component, version, passphrase, capture, metadata, identifier):
        automatic_server = component == 'server' and identifier is not None
        if identifier is None:
            identifier = secrets.token_hex(16)
        elif not HANDLE.fullmatch(identifier):
            raise BackupStoreError('backup_unknown')
        staging = Path(tempfile.mkdtemp(dir=self.exports, prefix='.capture-'))
        try:
            with tempfile.TemporaryDirectory(dir=self.directory, prefix='.snapshot-') as temp:
                captured = capture(Path(temp))
                if component == 'server':
                    files, source = captured
                    version = source['server_version']
                    metadata = {**metadata, 'backup_fingerprint': source['source_fingerprint'], 'server_host': source['host']}
                else:
                    files = captured
                if passphrase is None and GATEWAY_ENCRYPTED_MEMBERS.intersection(files):
                    raise BackupStoreError('backup_passphrase_required')
                manifest = create_archive(staging / 'archive', files, components={component: version},
                                          passphrase=passphrase, metadata=metadata)
            with open_backup_archive(staging / 'archive') as (_, size, digest):
                _atomic_json(staging / 'archive-integrity.json', {'sha256': digest.hex()})
            entry = dict(backup_id=identifier, component=component, encrypted=passphrase is not None,
                         created_at=datetime.now(timezone.utc).isoformat(timespec='seconds'), size_bytes=size)
            if component == 'server':
                entry.update(metadata)
            if automatic_server:
                origin = source.get('ssh_fingerprint')
                if not isinstance(origin, str) or not SSH_FINGERPRINT.fullmatch(origin):
                    raise BackupIntegrityError()
                _atomic_json(staging / 'server-capture.json', {'sha256': source['sha256'], 'host': source['host'],
                                                               'ssh_fingerprint': origin, 'version': version,
                                                               'manifest_created_at': manifest['created_at'],
                                                               'manifest_digest': _manifest_digest(manifest)})
            _atomic_json(staging / 'backup.json', entry)
            os.rename(staging, self.exports / identifier)
            sync_directory(self.exports)
            return entry
        finally:
            if staging.is_dir():
                shutil.rmtree(staging)

    def create_gateway(self, version: str, passphrase: bytes | None, *, database: Path,
                       preferences: Path, deployment_id: str, gateway_uid: str, public_origin: str | None = None,
                       identifier: str | None = None) -> dict:
        metadata = {'deployment_id': deployment_id, 'gateway_uid': gateway_uid}
        if public_origin is not None:
            origin = gateway_dns_origin(public_origin)
            if origin:
                metadata['public_origin'] = origin
        return self.create('gateway', version, passphrase,
                           lambda stage: capture_gateway(stage, database=database, preferences=preferences,
                                                         include_radio_profile=True, include_radio_key=True,
                                                         deployment_id=deployment_id, gateway_uid=gateway_uid,
                                                         include_pending=passphrase is not None,
                                                         include_radio_recovery_keys=passphrase is not None),
                           metadata=metadata, identifier=identifier)

    def create_server(self, passphrase: bytes | None, remote, mode: str) -> dict:
        return self.create('server', '', passphrase, lambda stage: capture_server(
            remote, mode, stage, include_recovery_authority=passphrase is not None), metadata={})

    def list(self) -> list[dict]:
        entries = (_read_json(path / 'backup.json') for path in self.exports.iterdir()
                   if HANDLE.fullmatch(path.name) and not path.is_symlink() and path.is_dir())
        return sorted(entries, key=lambda item: item['created_at'], reverse=True)

    def download(self, identifier: str) -> tuple[Path, dict]:
        path = self._path(self.exports, identifier)
        return path / 'archive', _read_json(path / 'backup.json')

    @contextmanager
    def using_export(self, identifier: str, *, exclusive=False):
        path = self._path(self.exports, identifier)
        mode = fcntl.LOCK_EX | fcntl.LOCK_NB if exclusive else fcntl.LOCK_SH
        try:
            with _lock_upload(path, mode):
                archive = path / 'archive'
                if not stat.S_ISREG(archive.lstat().st_mode):
                    raise BackupStoreError('backup_unknown')
                yield archive, _read_json(path / 'backup.json')
        except FileNotFoundError as error:
            raise BackupStoreError('backup_unknown') from error

    def archive_integrity(self, archive: Path, record: dict):
        try:
            evidence = _read_json(archive.parent / 'archive-integrity.json', maximum=256)
        except BackupStoreError as error:
            raise BackupIntegrityError() from error
        digest = evidence.get('sha256')
        size = record.get('size_bytes')
        if not isinstance(digest, str) or not ARCHIVE_DIGEST.fullmatch(digest) or type(size) is not int or size <= 0:
            raise BackupIntegrityError()
        return size, bytes.fromhex(digest)

    def discard_scheduled(self, identifier: str) -> None:
        if not HANDLE.fullmatch(identifier):
            raise BackupStoreError('backup_unknown')
        path = self.exports / identifier
        if path.is_symlink():
            raise BackupStoreError('backup_storage_unavailable')
        self._forget_server_receipt(identifier)
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            return
        sync_directory(self.exports)

    def retain_server_receipt(self, identifier, record):
        path = self._path(self.exports, identifier)
        marker = path / 'server-capture.json'
        protected = self.server_receipts / (identifier + '.json')
        if not marker.is_file():
            return False
        if not os.path.lexists(protected):
            receipt = _read_json(marker)
            _atomic_json(protected, {'receipt': receipt, 'record': record})
        return True

    def server_receipt_retained(self, identifier, *, source=None):
        if (not isinstance(identifier, str) or not HANDLE.fullmatch(identifier)
                or not os.path.lexists(self.server_receipts / (identifier + '.json'))):
            return False
        if source is not None:
            try:
                self._retained_server_receipt(identifier, *source)
            except BackupStoreError:
                return False
        return True

    def _retained_server_receipt(self, identifier, host, ssh_fingerprint, *, allow_missing_origin=False):
        if not self.server_receipt_retained(identifier):
            raise BackupStoreError('backup_unknown')
        saved = _read_json(self.server_receipts / (identifier + '.json'))
        return self._validate_server_receipt(identifier, saved.get('receipt'), saved.get('record'), host, ssh_fingerprint,
                                             allow_missing_origin=allow_missing_origin)

    def _forget_server_receipt(self, identifier):
        try:
            (self.server_receipts / (identifier + '.json')).unlink()
        except FileNotFoundError:
            return
        sync_directory(self.server_receipts)

    def acknowledge_server_captures(self, host, ssh_fingerprint, callback) -> None:
        for marker in self.exports.glob('*/server-capture.json'):
            identifier = marker.parent.name
            if not HANDLE.fullmatch(identifier) or marker.parent.is_symlink():
                continue
            try:
                receipt = _read_json(marker)
                archive, record = self.download(identifier)
            except (BackupStoreError, FileNotFoundError):
                continue
            if (not ssh_fingerprint or receipt.get('ssh_fingerprint') != ssh_fingerprint or receipt['host'] != host
                    or record['component'] != 'server' or receipt.get('integrity_blocked')):
                continue
            try:
                integrity = self.archive_integrity(archive, record)
                with open_backup_archive(archive, integrity=integrity):
                    # La publicación del directorio puede haber quedado pendiente tras un corte.
                    sync_directory(self.exports)
                    acknowledged = callback(identifier, receipt['sha256'], host, ssh_fingerprint=ssh_fingerprint)
            except BackupIntegrityError:
                # El Servidor conserva su copia temporal si el paquete local perdió su integridad.
                _atomic_json(marker, {**receipt, 'integrity_blocked': True})
                continue
            except FileNotFoundError:
                continue
            if acknowledged:
                self._forget_server_receipt(identifier)
                marker.unlink(missing_ok=True)
                sync_directory(marker.parent)

    def _server_capture_metadata(self, path, host, ssh_fingerprint, *, allow_missing_origin=False):
        receipt = _read_json(path / 'server-capture.json')
        record = _read_json(path / 'backup.json')
        return self._validate_server_receipt(path.name, receipt, record, host, ssh_fingerprint,
                                             allow_missing_origin=allow_missing_origin)

    @staticmethod
    def _validate_server_receipt(identifier, receipt, record, host, ssh_fingerprint, *, allow_missing_origin=False):
        if not isinstance(receipt, dict) or not isinstance(record, dict):
            raise BackupStoreError('backup_unknown')
        if allow_missing_origin:
            if host is None:
                host = receipt.get('host')
            if ssh_fingerprint is None:
                ssh_fingerprint = receipt.get('ssh_fingerprint')
        source_digest = receipt.get('sha256')
        if (not isinstance(host, str) or not host or receipt.get('host') != host
                or not isinstance(ssh_fingerprint, str) or not SSH_FINGERPRINT.fullmatch(ssh_fingerprint)
                or receipt.get('ssh_fingerprint') != ssh_fingerprint
                or record.get('component') != 'server' or record.get('backup_id') != identifier
                or record.get('server_host') != host or type(record.get('encrypted')) is not bool
                or not isinstance(source_digest, str) or not ARCHIVE_DIGEST.fullmatch(source_digest)):
            raise BackupStoreError('backup_unknown')
        return receipt, record

    def _blocked_server_capture(self, path, host, ssh_fingerprint):
        receipt, record = self._server_capture_metadata(path, host, ssh_fingerprint)
        if receipt.get('integrity_blocked') is not True:
            raise BackupStoreError('backup_unknown')
        return receipt, record

    def encrypted_server_captures_awaiting_ack(self, host, ssh_fingerprint):
        # La guarda conserva la contraseña si todavía no se puede descartar un origen pendiente.
        for marker in self.server_receipts.glob('*.json'):
            try:
                _, record = self._retained_server_receipt(marker.stem, host, ssh_fingerprint, allow_missing_origin=True)
            except BackupStoreError:
                continue
            if record['encrypted']:
                yield marker.stem
        for marker in self.exports.glob('*/server-capture.json'):
            try:
                path = self._path(self.exports, marker.parent.name)
                _, record = self._server_capture_metadata(path, host, ssh_fingerprint, allow_missing_origin=True)
            except BackupStoreError:
                continue
            if record['encrypted']:
                yield path.name

    def server_capture_needs_repair(self, identifier, host, ssh_fingerprint):
        try:
            self._blocked_server_capture(self._path(self.exports, identifier), host, ssh_fingerprint)
        except BackupStoreError:
            return False
        return True

    def blocked_server_captures(self, host, ssh_fingerprint):
        blocked = []
        for marker in self.server_receipts.glob('*.json'):
            identifier = marker.stem
            if os.path.lexists(self.exports / identifier):
                continue
            try:
                receipt, record = self._retained_server_receipt(identifier, host, ssh_fingerprint)
            except BackupStoreError:
                continue
            blocked.append((identifier, receipt['sha256'], record['encrypted']))
        for marker in self.exports.glob('*/server-capture.json'):
            try:
                path = self._path(self.exports, marker.parent.name)
                receipt, record = self._blocked_server_capture(path, host, ssh_fingerprint)
            except BackupStoreError:
                continue
            blocked.append((path.name, receipt['sha256'], record['encrypted']))
        return blocked

    def close_server_repair(self, identifier, host, ssh_fingerprint):
        if self.server_receipt_retained(identifier) and not os.path.lexists(self.exports / identifier):
            self._retained_server_receipt(identifier, host, ssh_fingerprint)
            self._forget_server_receipt(identifier)
            return
        path = self._path(self.exports, identifier)
        with _lock_upload(path, fcntl.LOCK_EX):
            self._blocked_server_capture(path, host, ssh_fingerprint)
            self._forget_server_receipt(identifier)
            (path / 'server-capture.json').unlink()
            sync_directory(path)

    def _prepare_server_repair(self, workspace, receipt, record, passphrase, capture):
        if record['encrypted'] != (passphrase is not None):
            raise BackupIntegrityError()
        original_metadata = dict(backup_fingerprint=record['backup_fingerprint'], server_host=record['server_host'])
        try:
            created_at = datetime.fromisoformat(receipt.get('manifest_created_at', record['created_at']))
        except (TypeError, ValueError):
            raise BackupIntegrityError() from None
        with tempfile.TemporaryDirectory(dir=workspace) as directory:
            stage = Path(directory)
            files, source = capture(stage)
            if (files != {SERVER_MEMBER: stage / SERVER_MEMBER}
                    or source.get('host') != receipt['host'] or source.get('sha256') != receipt['sha256']
                    or source.get('source_fingerprint') != record['backup_fingerprint']
                    or source.get('ssh_fingerprint') != receipt['ssh_fingerprint']
                    or source.get('server_version') != receipt['version']):
                raise BackupIntegrityError()
            with open_backup_archive(files[SERVER_MEMBER]) as (_, _, digest):
                if not hmac.compare_digest(digest.hex(), receipt['sha256']):
                    raise BackupIntegrityError()
            manifest = create_archive(workspace / 'archive', files, components={'server': source.get('server_version')},
                                      passphrase=passphrase, metadata=original_metadata, created_at=created_at)
        manifest_digest = _manifest_digest(manifest)
        if 'manifest_digest' in receipt and receipt['manifest_digest'] != manifest_digest:
            raise BackupIntegrityError()
        with open_backup_archive(workspace / 'archive') as (_, size, digest):
            repair = dict(size=size, sha256=digest.hex(), source_sha256=receipt['sha256'],
                          preservation_id=secrets.token_hex(16), manifest_digest=manifest_digest)
        _atomic_json(workspace / 'repair.json', repair)
        return repair

    def repair_server_capture(self, identifier, host, ssh_fingerprint, passphrase, capture):
        if self.server_receipt_retained(identifier) and not os.path.lexists(self.exports / identifier):
            return self._repair_missing_server_capture(identifier, host, ssh_fingerprint, passphrase, capture)
        path = _private_directory(self._path(self.exports, identifier))
        archive = path / 'archive'
        workspace = path / '.server-repair'
        with _lock_upload(path, fcntl.LOCK_EX):
            receipt, record = self._blocked_server_capture(path, host, ssh_fingerprint)
            if os.path.lexists(workspace / 'repair.json'):
                _private_directory(workspace)
                repair = _read_json(workspace / 'repair.json', maximum=1024)
            else:
                try:
                    with open_backup_archive(archive, integrity=self.archive_integrity(archive, record)):
                        pass
                except BackupIntegrityError:
                    if os.path.lexists(workspace):
                        shutil.rmtree(_private_directory(workspace))
                    repair = self._prepare_server_repair(_private_directory(workspace), receipt, record, passphrase, capture)
                else:
                    # La publicación pudo terminar antes de desbloquear el recibo del Servidor.
                    receipt.pop('integrity_blocked')
                    _atomic_json(path / 'server-capture.json', receipt)
                    return record
            size, digest, preserved_id = (repair.get(field) for field in ('size', 'sha256', 'preservation_id'))
            if (repair.get('source_sha256') != receipt['sha256'] or type(size) is not int or size <= 0
                    or 'manifest_digest' in receipt and repair.get('manifest_digest') != receipt['manifest_digest']
                    or not isinstance(digest, str) or not ARCHIVE_DIGEST.fullmatch(digest)
                    or not isinstance(preserved_id, str) or not HANDLE.fullmatch(preserved_id)):
                raise BackupIntegrityError()
            integrity = size, bytes.fromhex(digest)
            candidate = workspace / 'archive'
            if os.path.lexists(candidate):
                with open_backup_archive(candidate, integrity=integrity):
                    pass
                if os.path.lexists(archive):
                    damaged = _private_directory(self.directory / 'damaged')
                    preserved = damaged / f'{identifier}-{preserved_id}'
                    original = archive.lstat()
                    if not stat.S_ISREG(original.st_mode):
                        raise BackupIntegrityError()
                    if not os.path.lexists(preserved):
                        os.link(archive, preserved, follow_symlinks=False)
                    if not os.path.samestat(original, preserved.lstat()):
                        raise BackupIntegrityError()
                    # Se asegura la copia separada antes de sustituir el archivo publicado.
                    sync_directory(damaged)
                os.replace(candidate, archive)
                sync_directory(path)
                sync_directory(workspace)
            with open_backup_archive(archive, integrity=integrity):
                _atomic_json(path / 'backup.json', {**record, 'size_bytes': size})
                _atomic_json(path / 'archive-integrity.json', {'sha256': digest})
            shutil.rmtree(workspace)
            sync_directory(path)
            receipt.pop('integrity_blocked')
            _atomic_json(path / 'server-capture.json', receipt)
            return {**record, 'size_bytes': size}

    def _repair_missing_server_capture(self, identifier, host, ssh_fingerprint, passphrase, capture):
        receipt, record = self._retained_server_receipt(identifier, host, ssh_fingerprint)
        with _lock_upload(self.directory, fcntl.LOCK_SH):
            with tempfile.TemporaryDirectory(dir=self.exports, prefix='.capture-') as directory:
                staging = Path(directory)
                repaired = self._prepare_server_repair(staging, receipt, record, passphrase, capture)
                record = {**record, 'size_bytes': repaired['size']}
                _atomic_json(staging / 'archive-integrity.json', {'sha256': repaired['sha256']})
                _atomic_json(staging / 'backup.json', record)
                receipt.pop('integrity_blocked', None)
                _atomic_json(staging / 'server-capture.json', receipt)
                (staging / 'repair.json').unlink()
                sync_directory(staging)
                destination = self.exports / identifier
                if os.path.lexists(destination):
                    raise BackupIntegrityError()
                os.rename(staging, destination)
                sync_directory(self.exports)
        return record

    @contextmanager
    def receive(self, owner: str):
        identifier = secrets.token_hex(16)
        path = _private_directory(self.uploads / identifier)
        try:
            with _lock_upload(path, fcntl.LOCK_EX):
                with (path / 'archive').open('xb') as output:
                    os.fchmod(output.fileno(), 0o600)
                    yield identifier, output
                    output.flush()
                    os.fsync(output.fileno())
                with (path / 'archive').open('rb') as source:
                    header = source.read(len(ENCRYPTED_MAGIC))
                if header != ENCRYPTED_MAGIC and not header.startswith(b'\x1f\x8b'):
                    raise BackupStoreError('backup_archive_invalid')
                _atomic_json(path / 'upload.json', dict(owner=_digest(owner),
                             expires_at=time.time() + UPLOAD_LIFETIME, encrypted=header == ENCRYPTED_MAGIC))
        except BaseException:
            shutil.rmtree(path)
            raise

    def upload_limit(self, *, copies: int = 1) -> int:
        usable = max(0, shutil.disk_usage(self.directory).free - DISK_RESERVE)
        return min(MAX_UPLOAD, usable // copies)

    def _upload(self, owner: str, identifier: str) -> tuple[Path, dict]:
        path = self._path(self.uploads, identifier)
        entry = _read_json(path / 'upload.json')
        if not hmac.compare_digest(entry['owner'], _digest(owner)):
            raise BackupStoreError('backup_unknown')
        if time.time() >= entry['expires_at']:
            raise BackupStoreError('backup_session_expired')
        return path, entry

    def upload_status(self, owner: str, identifier: str) -> dict:
        _, entry = self._upload(owner, identifier)
        return {'upload_id': identifier, 'encrypted': entry['encrypted']}

    def inspect(self, owner: str, identifier: str, component: str, passphrase: bytes | None) -> dict:
        path = self._path(self.uploads, identifier)
        try:
            with _lock_upload(path, fcntl.LOCK_EX | fcntl.LOCK_NB):
                return self._inspect(owner, identifier, component, passphrase)
        except BlockingIOError:
            raise BackupStoreError('backup_restore_running') from None
        except FileNotFoundError:
            raise BackupStoreError('backup_unknown') from None

    def _inspect(self, owner: str, identifier: str, component: str, passphrase: bytes | None) -> dict:
        path, entry = self._upload(owner, identifier)
        if entry['encrypted'] and passphrase is None:
            raise BackupStoreError('backup_passphrase_required')
        if component not in ('gateway', 'server'):
            raise BackupStoreError('backup_component_mismatch')
        directory = Path(tempfile.mkdtemp(dir=path, prefix='.verify-'))
        try:
            stage = directory / 'data'
            required = GATEWAY_MEMBERS if component == 'gateway' else {SERVER_MEMBER}
            allowed = required | GATEWAY_OPTIONAL_MEMBERS if component == 'gateway' else required
            if component == 'gateway' and entry['encrypted']:
                allowed |= GATEWAY_ENCRYPTED_MEMBERS
            manifest = extract_archive(path / 'archive', stage, passphrase=passphrase, allowed_members=allowed,
                                       maximum_output_bytes=self.upload_limit(), expected_component=component)
            if not required <= manifest['members'].keys():
                raise BackupStoreError('backup_archive_invalid')
            if component == 'gateway':
                _verify_gateway_recovery(stage, manifest, encrypted=entry['encrypted'])
            result = dict(upload_id=identifier, component=component, created_at=manifest['created_at'],
                          version=manifest['components'][component])
            manifest_digest = _manifest_digest(manifest)
        except BackupArchiveError as error:
            shutil.rmtree(directory)
            code = 'backup_passphrase_invalid' if entry['encrypted'] else 'backup_archive_invalid'
            if error.code == 'backup_output_too_large':
                code = 'backup_upload_too_large'
            elif error.code == 'backup_component_mismatch':
                code = error.code
            raise BackupStoreError(code) from error
        except BaseException:
            shutil.rmtree(directory)
            raise
        # Si falla la sincronización tras el reemplazo, el recibo puede apuntar ya a esta extracción.
        _atomic_json(path / 'verified.json', dict(result=result, stage=directory.name, metadata=manifest['metadata'],
                                                manifest_digest=manifest_digest))
        for old in path.glob('.verify-*'):
            if old != directory:
                shutil.rmtree(old, ignore_errors=True)
        return result

    def _verified_record(self, owner: str, identifier: str, component: str) -> tuple[Path, dict]:
        path, _ = self._upload(owner, identifier)
        entry = _read_json(path / 'verified.json')
        if entry['result']['component'] != component:
            raise BackupStoreError('backup_component_mismatch')
        return path / entry['stage'] / 'data', entry

    def verified(self, owner: str, identifier: str, component: str) -> tuple[Path, dict]:
        stage, entry = self._verified_record(owner, identifier, component)
        return stage, entry['metadata']

    @contextmanager
    def using_verified(self, owner: str, identifier: str, component: str):
        path = self._path(self.uploads, identifier)
        with _lock_upload(path, fcntl.LOCK_SH):
            stage, entry = self._verified_record(owner, identifier, component)
            yield stage, entry['metadata'], entry.get('manifest_digest')

    def clean_uploads(self) -> None:
        deadline = time.time() - 2 * UPLOAD_LIFETIME
        for path in self.uploads.iterdir():
            if not HANDLE.fullmatch(path.name):
                continue
            try:
                info = path.lstat()
                if not stat.S_ISDIR(info.st_mode) or info.st_mtime >= deadline:
                    continue
                with _lock_upload(path, fcntl.LOCK_EX | fcntl.LOCK_NB):
                    if path.lstat().st_mtime < deadline:
                        shutil.rmtree(path)
            except (BlockingIOError, FileNotFoundError):
                continue
