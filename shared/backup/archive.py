"""Formato de copias de ModuLinkr, con cifrado opcional y extracción en preparación."""

from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import gzip
import hashlib
import io
import json
import math
import os
import re
import shutil
import stat
import tarfile
import tempfile
import zlib


SCHEMA_VERSION = 1
MANIFEST_NAME = 'manifest.json'
COMPONENTS = frozenset({'gateway', 'server'})
CHUNK_SIZE = 1024 * 1024
MAX_MANIFEST_BYTES = CHUNK_SIZE
MAX_MEMBERS = 4096
MAX_TOTAL_BYTES = 1024 ** 4
MAX_PAX_BYTES = 512
ENCRYPTED_MAGIC = b'MODULINKR-BACKUP\x01'
SALT_SIZE = 16
NONCE_PREFIX_SIZE = 8
TAG_SIZE = 16
MAX_PASSPHRASE_BYTES = 4096
SIGNATURE_CONTEXT = b'ModuLinkr backup manifest version 1\0'
_MEMBER_SEGMENT = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,98}')
_SHA256 = re.compile(r'[0-9a-f]{64}')
_ED25519_SIGNATURE = re.compile(r'[0-9a-f]{128}')
_INVALID = 'backup_invalid'


class BackupArchiveError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _read_exact(source, size):
    data = source.read(size)
    if len(data) != size:
        raise BackupArchiveError(_INVALID)
    return data


def _passphrase(value):
    if value is None:
        return None
    if not isinstance(value, bytes) or not 1 <= len(value) <= MAX_PASSPHRASE_BYTES:
        raise BackupArchiveError('backup_invalid_passphrase')
    return value


def _cipher(salt, passphrase):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    return AESGCM(Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=3).derive(passphrase))


class _EncryptedWriter:
    def __init__(self, target, passphrase):
        self.target = target
        salt = os.urandom(SALT_SIZE)
        self.prefix = os.urandom(NONCE_PREFIX_SIZE)
        self.header = ENCRYPTED_MAGIC + salt + self.prefix
        self.cipher = _cipher(salt, passphrase)
        self.index = 0
        self.buffer = bytearray()
        self.target.write(self.header)

    def _write_chunk(self):
        number = self.index.to_bytes(4, 'big')
        size = len(self.buffer).to_bytes(4, 'big')
        encrypted = self.cipher.encrypt(self.prefix + number, bytes(self.buffer), self.header + number + size)
        self.target.write(size)
        self.target.write(encrypted)
        self.index += 1
        self.buffer.clear()

    def write(self, data):
        remaining = memoryview(data)
        while remaining:
            length = min(len(remaining), CHUNK_SIZE - len(self.buffer))
            self.buffer.extend(remaining[:length])
            remaining = remaining[length:]
            if len(self.buffer) == CHUNK_SIZE:
                self._write_chunk()
        return len(data)

    def finish(self):
        if self.buffer:
            self._write_chunk()
        # El bloque final autentica el final de la copia y detecta el truncado.
        self._write_chunk()


class _EncryptedReader(io.RawIOBase):
    def __init__(self, source, passphrase):
        super().__init__()
        self.source = source
        salt = _read_exact(source, SALT_SIZE)
        self.prefix = _read_exact(source, NONCE_PREFIX_SIZE)
        self.header = ENCRYPTED_MAGIC + salt + self.prefix
        self.cipher = _cipher(salt, passphrase)
        self.chunk = b''
        self.offset = 0
        self.index = 0
        self.short_chunk = False
        self.finished = False

    def readable(self):
        return True

    def _next_chunk(self):
        from cryptography.exceptions import InvalidTag

        size_bytes = _read_exact(self.source, 4)
        size = int.from_bytes(size_bytes, 'big')
        if size > CHUNK_SIZE or (size and self.short_chunk) or self.index >= 2 ** 32:
            raise BackupArchiveError(_INVALID)
        number = self.index.to_bytes(4, 'big')
        try:
            self.chunk = self.cipher.decrypt(
                self.prefix + number,
                _read_exact(self.source, size + TAG_SIZE),
                self.header + number + size_bytes,
            )
        except InvalidTag:
            raise BackupArchiveError('backup_authentication_failed') from None
        self.index += 1
        self.offset = 0
        self.short_chunk = size < CHUNK_SIZE
        self.finished = size == 0
        if self.finished and self.source.read(1):
            raise BackupArchiveError(_INVALID)

    def readinto(self, target):
        if not target or self.finished:
            return 0
        if self.offset == len(self.chunk):
            self._next_chunk()
        count = min(len(target), len(self.chunk) - self.offset)
        target[:count] = self.chunk[self.offset:self.offset + count]
        self.offset += count
        return count


@contextmanager
def _regular_file(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise BackupArchiveError('backup_source_not_regular')
        yield source, info


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class _DigestReader:
    def __init__(self, source):
        self.source = source
        self.digest = hashlib.sha256()

    def read(self, size):
        data = self.source.read(size)
        self.digest.update(data)
        return data


def _copy(source, size, output=None):
    reader = _DigestReader(source)
    while size:
        chunk = reader.read(min(size, CHUNK_SIZE))
        if not chunk:
            raise BackupArchiveError(_INVALID)
        if output is not None:
            output.write(chunk)
        size -= len(chunk)
    return reader.digest.hexdigest()


def _directory_parts(name):
    if not isinstance(name, str) or len(name) > 240:
        raise BackupArchiveError(_INVALID)
    parts = name.split('/')
    if len(parts) < 2 or len(parts) > 12 or any(not _MEMBER_SEGMENT.fullmatch(part) for part in parts):
        raise BackupArchiveError(_INVALID)
    return parts


def _validate_names(members, components):
    if not 1 <= len(members) <= MAX_MEMBERS:
        raise BackupArchiveError(_INVALID)
    files = set()
    directories = {}
    present = set()
    for name in members:
        parts = _directory_parts(name)
        if parts[0] not in components:
            raise BackupArchiveError(_INVALID)
        present.add(parts[0])
        key = name.casefold()
        if key in files or key in directories:
            raise BackupArchiveError(_INVALID)
        files.add(key)
        for length in range(1, len(parts)):
            directory = '/'.join(parts[:length])
            key = directory.casefold()
            if key in files or directories.setdefault(key, directory) != directory:
                raise BackupArchiveError(_INVALID)
    if present != set(components):
        raise BackupArchiveError(_INVALID)


def _validate_components(components):
    if not isinstance(components, dict) or not components or components.keys() - COMPONENTS:
        raise BackupArchiveError(_INVALID)
    for version in components.values():
        if not isinstance(version, str) or not 1 <= len(version) <= 120 or not version.isprintable():
            raise BackupArchiveError(_INVALID)


def _unique_object(fields):
    result = {}
    for key, value in fields:
        if key in result:
            raise BackupArchiveError(_INVALID)
        result[key] = value
    return result


def _reject_json_constant(_value):
    raise BackupArchiveError(_INVALID)


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise BackupArchiveError(_INVALID)
    return number


def _validate_manifest(raw):
    try:
        manifest = json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_json_constant,
                              parse_float=_finite_float)
        if (not isinstance(manifest, dict)
                or manifest.keys() - {'signature'} != {'schema_version', 'created_at', 'components', 'members', 'metadata'}
                or type(manifest['schema_version']) is not int
                or manifest['schema_version'] != SCHEMA_VERSION
                or not isinstance(manifest['created_at'], str)
                or not isinstance(manifest['members'], dict)
                or not isinstance(manifest['metadata'], dict)):
            raise BackupArchiveError(_INVALID)
        date = datetime.fromisoformat(manifest['created_at'])
        if date.tzinfo is None or date.astimezone(timezone.utc).isoformat() != manifest['created_at']:
            raise BackupArchiveError(_INVALID)
    except BackupArchiveError:
        raise
    except (UnicodeError, ValueError, RecursionError):
        raise BackupArchiveError(_INVALID) from None
    _validate_components(manifest['components'])
    _validate_names(manifest['members'], manifest['components'])
    if 'signature' in manifest and (not isinstance(manifest['signature'], str)
                                    or not _ED25519_SIGNATURE.fullmatch(manifest['signature'])):
        raise BackupArchiveError('backup_signature_invalid')
    total = 0
    for member in manifest['members'].values():
        if (not isinstance(member, dict) or set(member) != {'size', 'sha256'}
                or type(member['size']) is not int or member['size'] < 0
                or not isinstance(member['sha256'], str) or not _SHA256.fullmatch(member['sha256'])):
            raise BackupArchiveError(_INVALID)
        total += member['size']
        if total > MAX_TOTAL_BYTES:
            raise BackupArchiveError('backup_size_exceeded')
    return manifest


def _encode_manifest(manifest):
    return json.dumps(manifest, allow_nan=False, sort_keys=True, separators=(',', ':')).encode()


def _signature_input(manifest):
    fields = {key: value for key, value in manifest.items() if key != 'signature'}
    return SIGNATURE_CONTEXT + _encode_manifest(fields)


def _sign_manifest(manifest, signing_key):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if not isinstance(signing_key, Ed25519PrivateKey):
        raise BackupArchiveError('backup_signing_key_invalid')
    manifest['signature'] = signing_key.sign(_signature_input(manifest)).hex()


def _verify_manifest(manifest, verification_key):
    signature = manifest.get('signature')
    if verification_key is None:
        if signature is not None:
            raise BackupArchiveError('backup_verification_key_required')
        return
    if signature is None:
        raise BackupArchiveError('backup_signature_required')

    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if not isinstance(verification_key, Ed25519PublicKey):
        raise BackupArchiveError('backup_verification_key_invalid')
    try:
        verification_key.verify(bytes.fromhex(signature), _signature_input(manifest))
    except InvalidSignature:
        raise BackupArchiveError('backup_signature_invalid') from None


def _tar_info(name, size):
    info = tarfile.TarInfo(name)
    info.mode = 0o600
    info.size = size
    return info


def _write_members(target, files, raw_manifest, members):
    with gzip.GzipFile(filename='', mode='wb', fileobj=target, mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w|', format=tarfile.PAX_FORMAT, copybufsize=CHUNK_SIZE) as tar:
            tar.addfile(_tar_info(MANIFEST_NAME, len(raw_manifest)), io.BytesIO(raw_manifest))
            for name in sorted(files):
                member = members[name]
                with _regular_file(files[name]) as (source, info):
                    if info.st_size != member['size']:
                        raise BackupArchiveError('backup_source_changed')
                    reader = _DigestReader(source)
                    try:
                        tar.addfile(_tar_info(name, member['size']), reader)
                    except (EOFError, ValueError):
                        raise BackupArchiveError('backup_source_changed') from None
                    if reader.digest.hexdigest() != member['sha256'] or source.read(1):
                        raise BackupArchiveError('backup_source_changed')


def create_archive(destination, files, *, components, passphrase=None, created_at=None, metadata=None, signing_key=None):
    """Crea una copia de archivos preparados y publica el resultado completo sin sobrescribir."""
    passphrase = _passphrase(passphrase)
    destination = Path(destination)
    if not isinstance(files, Mapping) or not isinstance(components, Mapping):
        raise BackupArchiveError(_INVALID)
    components = dict(components)
    _validate_components(components)
    _validate_names(files, components)
    date = datetime.now(timezone.utc) if created_at is None else created_at
    if not isinstance(date, datetime) or date.utcoffset() is None:
        raise BackupArchiveError(_INVALID)
    members = {}
    total = 0
    for name, path in files.items():
        with _regular_file(path) as (source, info):
            total += info.st_size
            if total > MAX_TOTAL_BYTES:
                raise BackupArchiveError('backup_size_exceeded')
            members[name] = {'size': info.st_size, 'sha256': _copy(source, info.st_size)}
    manifest = {
        'schema_version': SCHEMA_VERSION,
        'created_at': date.astimezone(timezone.utc).isoformat(),
        'components': components,
        'members': members,
        'metadata': {} if metadata is None else metadata,
    }
    try:
        if signing_key is not None:
            _sign_manifest(manifest, signing_key)
        raw_manifest = _encode_manifest(manifest)
    except BackupArchiveError:
        raise
    except (TypeError, ValueError, RecursionError):
        raise BackupArchiveError(_INVALID) from None
    if len(raw_manifest) > MAX_MANIFEST_BYTES:
        raise BackupArchiveError('backup_size_exceeded')
    manifest = _validate_manifest(raw_manifest)
    if signing_key is not None:
        _verify_manifest(manifest, signing_key.public_key())
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.backup-', delete=False) as output:
            temporary = output.name
            target = output if passphrase is None else _EncryptedWriter(output, passphrase)
            _write_members(target, files, raw_manifest, members)
            if passphrase is not None:
                target.finish()
            output.flush()
            os.fsync(output.fileno())
        os.link(temporary, destination)
    finally:
        if temporary is not None:
            os.unlink(temporary)
    sync_directory(destination.parent)
    return manifest


@contextmanager
def _archive_stream(path, passphrase):
    passphrase = _passphrase(passphrase)
    with _regular_file(path) as (source, _):
        if source.read(len(ENCRYPTED_MAGIC)) == ENCRYPTED_MAGIC:
            if passphrase is None:
                raise BackupArchiveError('backup_passphrase_required')
            with io.BufferedReader(_EncryptedReader(source, passphrase)) as decrypted:
                with gzip.GzipFile(fileobj=decrypted, mode='rb') as stream:
                    yield stream
        else:
            source.seek(0)
            with gzip.GzipFile(fileobj=source, mode='rb') as stream:
                yield stream


def _raw_tar_header(stream):
    header = _read_exact(stream, tarfile.BLOCKSIZE)
    if header[257:265] != tarfile.POSIX_MAGIC:
        raise BackupArchiveError(_INVALID)
    return tarfile.TarInfo.frombuf(header, 'ascii', 'strict')


def _pax_fields(data):
    # Sólo se admiten los atributos generados para rutas largas y archivos grandes.
    fields = {}
    while data:
        length_text, separator, _ = data.partition(b' ')
        if not separator or not re.fullmatch(rb'[1-9][0-9]{0,2}', length_text):
            raise BackupArchiveError(_INVALID)
        length = int(length_text)
        if not len(length_text) + 3 < length <= len(data) or data[length - 1:length] != b'\n':
            raise BackupArchiveError(_INVALID)
        key, separator, value = data[len(length_text) + 1:length - 1].partition(b'=')
        if not separator or key not in (b'path', b'size') or key in fields:
            raise BackupArchiveError(_INVALID)
        fields[key] = value
        data = data[length:]
    return fields


def _member_header(stream):
    info = _raw_tar_header(stream)
    fields = {}
    if info.type == tarfile.XHDTYPE:
        if not 1 <= info.size <= MAX_PAX_BYTES or info.linkname:
            raise BackupArchiveError(_INVALID)
        fields = _pax_fields(_read_exact(stream, info.size))
        _read_padding(stream, info.size)
        info = _raw_tar_header(stream)
    if info.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or info.size < 0 or info.linkname:
        raise BackupArchiveError(_INVALID)
    if b'path' in fields:
        info.name = fields[b'path'].decode('ascii')
    if b'size' in fields:
        if not re.fullmatch(rb'[0-9]{1,13}', fields[b'size']):
            raise BackupArchiveError(_INVALID)
        info.size = int(fields[b'size'])
    return info


def _read_padding(stream, size):
    padding = -size % tarfile.BLOCKSIZE
    if padding and any(_read_exact(stream, padding)):
        raise BackupArchiveError(_INVALID)


def _consume(source, destination, passphrase, allowed_members, verification_key, maximum_output_bytes,
             expected_component):
    try:
        with _archive_stream(source, passphrase) as stream:
            info = _member_header(stream)
            if info.name != MANIFEST_NAME or not 1 <= info.size <= MAX_MANIFEST_BYTES:
                raise BackupArchiveError(_INVALID)
            manifest = _validate_manifest(_read_exact(stream, info.size))
            _verify_manifest(manifest, verification_key)
            if expected_component is not None and manifest['components'].keys() != {expected_component}:
                raise BackupArchiveError('backup_component_mismatch')
            _read_padding(stream, info.size)
            remaining = manifest['members'].copy()
            if allowed_members is not None and remaining.keys() - set(allowed_members):
                raise BackupArchiveError('backup_unexpected_member')
            if sum(member['size'] for member in remaining.values()) > maximum_output_bytes:
                raise BackupArchiveError('backup_output_too_large')
            while remaining:
                info = _member_header(stream)
                member = remaining.pop(info.name, None)
                if member is None or info.size != member['size']:
                    raise BackupArchiveError(_INVALID)
                if destination is None:
                    digest = _copy(stream, info.size)
                else:
                    path = destination.joinpath(*info.name.split('/'))
                    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                    with os.fdopen(descriptor, 'wb') as output:
                        digest = _copy(stream, info.size, output)
                        if digest == member['sha256']:
                            output.flush()
                            os.fsync(output.fileno())
                if digest != member['sha256']:
                    raise BackupArchiveError('backup_checksum_mismatch')
                _read_padding(stream, info.size)
            # Los dos bloques de fin pueden cruzar al registro siguiente antes del relleno.
            markers = 2 * tarfile.BLOCKSIZE
            tail_size = markers + (-(stream.tell() + markers) % tarfile.RECORDSIZE)
            tail = stream.read(tail_size + 1)
            if len(tail) != tail_size or any(tail):
                raise BackupArchiveError(_INVALID)
            return manifest
    except (gzip.BadGzipFile, EOFError, UnicodeError, tarfile.HeaderError, zlib.error):
        raise BackupArchiveError(_INVALID) from None


def inspect_archive(source, *, passphrase=None, allowed_members=None, verification_key=None,
                    maximum_output_bytes=MAX_TOTAL_BYTES, expected_component=None):
    """Verifica la copia. Una clave pública de confianza obliga a validar su firma Ed25519."""
    return _consume(source, None, passphrase, allowed_members, verification_key, maximum_output_bytes,
                    expected_component)


def extract_archive(source, destination, *, passphrase=None, allowed_members=None, verification_key=None,
                    maximum_output_bytes=MAX_TOTAL_BYTES, expected_component=None):
    """Extrae a un directorio nuevo y privado. Si falla la validación, retira los archivos preparados."""
    def fail_walk(error):
        raise error

    destination = Path(destination)
    destination.mkdir(mode=0o700)
    try:
        manifest = _consume(source, destination, passphrase, allowed_members, verification_key, maximum_output_bytes,
                            expected_component)
        for directory, _, _ in os.walk(destination, topdown=False, onerror=fail_walk):
            sync_directory(directory)
        sync_directory(destination.parent)
        return manifest
    except BaseException:
        shutil.rmtree(destination)
        raise
