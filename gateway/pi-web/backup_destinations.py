"""Lectura y entrega de copias en destinos remotos autenticados."""

from base64 import b64encode
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import errno
import ftplib
import hashlib
import hmac
from io import BytesIO
import ipaddress
import logging
import ntpath
import os
from pathlib import Path
import posixpath
import re
from shutil import copyfileobj
import ssl
import stat
from threading import Timer
from typing import BinaryIO, Callable
from unicodedata import category
from uuid import uuid4

from backup_store import open_backup_archive


PORTS = {'sftp': 22, 'ftps': 21, 'smb': 445}
HOST = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*')
FINGERPRINT = re.compile(r'SHA256:[A-Za-z0-9+/]{43}')
BACKUP_NAME = re.compile(r'modulinkr-(?:gateway|server)-[0-9a-f]{32}\.(?:mlbackup|tar\.gz)')
SMB_RESERVED = re.compile(r'(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?', re.IGNORECASE)
TIMEOUT = 15
SMB_CONNECTION_TIMEOUT = 30
BLOCK_SIZE = 1024 * 1024
MAX_BACKUP_DIRECTORY_ENTRIES = 1000
INVALID = 'backup_destination_invalid'
UNAVAILABLE = 'backup_destination_unavailable'
AUTHENTICATION = 'backup_destination_authentication_failed'
TRUST = 'backup_destination_trust_failed'
FOLDER = 'backup_destination_folder_unavailable'
TRANSFER = 'backup_destination_transfer_failed'
EXISTS = 'backup_destination_already_exists'
UNSUPPORTED = 'backup_destination_unsupported'
CANCELLED = 'backup_destination_transfer_cancelled'
LIST_TOO_LARGE = 'backup_destination_listing_too_large'


class BackupDestinationError(ValueError):
    pass


class BackupStageCollision(BackupDestinationError):
    def __init__(self):
        super().__init__(EXISTS)


class BackupNameCollision(BackupDestinationError):
    def __init__(self):
        super().__init__(EXISTS)


def _text(value, maximum):
    if (not isinstance(value, str) or not 1 <= len(value) <= maximum
            or any(category(character) in {'Cc', 'Cf', 'Cs'} for character in value)):
        raise BackupDestinationError(INVALID)
    return value


def _host(value):
    hostname = _text(value, 253).lower()
    if hostname.startswith('[') and hostname.endswith(']') and ':' in hostname:
        hostname = hostname[1:-1]
    if '%' not in hostname:
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            pass
        else:
            if address.is_unspecified or address.is_multicast:
                raise BackupDestinationError(INVALID)
            return str(address)
    if not HOST.fullmatch(hostname):
        raise BackupDestinationError(INVALID)
    return hostname


def _path(value, kind):
    path = _text(value, 1024)
    if not path.startswith('/') or '\\' in path:
        raise BackupDestinationError(INVALID)
    if path == '/' and kind != 'smb':
        return path
    parts = path.removesuffix('/')[1:].split('/')
    if any(part in ('', '.', '..') for part in parts):
        raise BackupDestinationError(INVALID)
    if kind == 'smb' and any(re.search(r'[<>:"|?*]', part) or part.endswith((' ', '.'))
                             or SMB_RESERVED.fullmatch(part) for part in parts):
        raise BackupDestinationError(INVALID)
    return '/' + '/'.join(parts)


def validate_destination(value: object) -> dict:
    if not isinstance(value, dict):
        raise BackupDestinationError(INVALID)
    kind = value.get('kind')
    if not isinstance(kind, str) or kind not in PORTS:
        raise BackupDestinationError(INVALID)
    fields = {'kind', 'host', 'port', 'path', 'username', 'credential'}
    if kind == 'sftp':
        fields.add('host_fingerprint')
    if value.keys() - fields:
        raise BackupDestinationError(INVALID)
    port = value.get('port', PORTS[kind])
    if type(port) is not int or not 1 <= port <= 65535:
        raise BackupDestinationError(INVALID)
    result = {
        'kind': kind,
        'host': _host(value.get('host')),
        'port': port,
        'path': _path(value.get('path'), kind),
        'username': _text(value.get('username'), 256),
        'credential': _text(value.get('credential'), 1024),
    }
    if kind == 'sftp':
        fingerprint = _text(value.get('host_fingerprint'), 50)
        if not FINGERPRINT.fullmatch(fingerprint):
            raise BackupDestinationError(INVALID)
        result['host_fingerprint'] = fingerprint
    return result


def _filename(filename):
    if not isinstance(filename, str) or not BACKUP_NAME.fullmatch(filename):
        raise BackupDestinationError(INVALID)
    return filename


def _file_metadata(info):
    if info is None or info.st_mode is None or not stat.S_ISREG(info.st_mode):
        return None
    size = info.st_size
    if type(size) is not int or size <= 0:
        return None
    modified = getattr(info, 'st_mtime', None)
    try:
        modified_at = datetime.fromtimestamp(modified, timezone.utc).isoformat(timespec='seconds')
    except (TypeError, ValueError, OverflowError, OSError):
        modified_at = None
    return size, modified_at


def _ftp_entry(line):
    facts, _, name = line.lstrip().partition(' ')
    values = dict(part.lower().split('=', 1) for part in facts.split(';') if '=' in part)
    size = values.get('size', '')
    if values.get('type') != 'file' or not re.fullmatch(r'[0-9]{1,20}', size) or int(size) <= 0:
        return name, None
    modified = values.get('modify', '').partition('.')[0]
    try:
        modified_at = datetime.strptime(modified, '%Y%m%d%H%M%S').replace(tzinfo=timezone.utc).isoformat()
    except ValueError:
        modified_at = None
    return name, (int(size), modified_at)


def _remote_digest(source, size):
    digest = hashlib.sha256()
    remaining = size
    while block := source.read(min(remaining + 1, BLOCK_SIZE)):
        remaining -= len(block)
        if remaining < 0:
            raise BackupDestinationError(EXISTS)
        digest.update(block)
    if remaining:
        raise BackupDestinationError(EXISTS)
    return digest.digest()


def _best_effort_remove(remove, name):
    try:
        remove(name)
    except Exception:
        # Se conserva el error de la operación que creó el archivo temporal.
        pass


@dataclass(frozen=True)
class _FileDestination:
    lstat: Callable
    open_read: Callable
    create: Callable
    rename: Callable
    unlink: Callable
    scan: Callable

    def _stat(self, name):
        try:
            return self.lstat(name)
        except OSError as error:
            if error.errno == errno.ENOENT:
                return None
            raise

    def stage_exists(self, name):
        info = self._stat(name)
        if info is None:
            return False
        if info.st_mode is None or not stat.S_ISREG(info.st_mode):
            raise BackupStageCollision()
        return True

    def digest(self, name, size):
        info = self._stat(name)
        if info is None:
            return None
        if info.st_mode is None or not stat.S_ISREG(info.st_mode) or info.st_size != size:
            raise BackupDestinationError(EXISTS)
        with self.open_read(name) as source:
            return _remote_digest(source, size)

    def entries(self, accept):
        for name, info in self.scan(accept):
            metadata = _file_metadata(info)
            if metadata is not None:
                yield name, metadata

    def info(self, name):
        return _file_metadata(self._stat(name))

    def read(self, name, receive):
        with self.open_read(name) as source:
            while block := source.read(BLOCK_SIZE):
                receive(block)

    def write(self, name, source, on_create=None):
        target = self.create(name)
        try:
            with target as output:
                if on_create is not None:
                    on_create()
                copyfileobj(source, output, BLOCK_SIZE)
        except Exception:
            _best_effort_remove(self.unlink, name)
            raise

    def remove(self, name):
        try:
            self.unlink(name)
        except OSError as error:
            if error.errno != errno.ENOENT:
                raise


class _FTPSClient(ftplib.FTP_TLS):
    def ntransfercmd(self, cmd, rest=None):
        if not self._prot_p:
            raise BackupDestinationError(TRUST)
        connection, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        try:
            connection = self.context.wrap_socket(connection, server_hostname=self.host, session=self.sock.session)
        except Exception:
            connection.close()
            raise
        return connection, size


@dataclass
class _FTPSUploadSource:
    source: BinaryIO
    on_create: Callable
    opened: bool = False

    def read(self, size=-1):
        # storbinary pide el primer bloque después de que el servidor acepte STOR.
        if not self.opened:
            self.opened = True
            self.on_create()
        return self.source.read(size)


class _FTPSDestination:
    def __init__(self, client):
        self.client = client

    def _exists(self, name):
        found = False

        def entry(value):
            nonlocal found
            if value.rsplit('/', 1)[-1].casefold() == name.casefold():
                found = True

        # El código 550 de FTP también indica falta de permisos. Se confirma la ausencia al listar la carpeta.
        try:
            self.client.retrlines('NLST', entry)
        except ftplib.error_perm as error:
            if not str(error).startswith('550'):
                raise
            for value, _ in self.client.mlsd():
                entry(value)
        return found

    def stage_exists(self, name):
        self.client.voidcmd('TYPE I')
        try:
            return self.client.size(name) is not None
        except ftplib.error_perm as error:
            if not str(error).startswith(('500', '502', '504', '550')):
                raise
            return self._exists(name)

    def digest(self, name, size):
        digest = hashlib.sha256()
        remaining = size

        def chunk(block):
            nonlocal remaining
            remaining -= len(block)
            if remaining < 0:
                raise BackupDestinationError(EXISTS)
            digest.update(block)

        try:
            self.client.retrbinary('RETR ' + name, chunk, blocksize=BLOCK_SIZE)
        except ftplib.error_perm as error:
            if str(error).startswith('550') and not self._exists(name):
                return None
            raise
        if remaining:
            raise BackupDestinationError(EXISTS)
        return digest.digest()

    def entries(self, accept):
        entries = []

        def append(line):
            name, metadata = _ftp_entry(line)
            if accept(name) and metadata is not None:
                entries.append((name, metadata))

        try:
            self.client.retrlines('MLSD', append)
        except ftplib.error_perm as error:
            if str(error).startswith(('500', '501', '502', '504')):
                raise BackupDestinationError(UNSUPPORTED) from None
            raise
        return entries

    def info(self, name):
        try:
            response = self.client.sendcmd('MLST ' + name)
        except ftplib.error_perm as error:
            if str(error).startswith('550'):
                return None
            if not str(error).startswith(('500', '501', '502', '504')):
                raise
            return dict(self.entries(_listing_filter(lambda candidate: candidate == name))).get(name)
        for line in response.splitlines():
            filename, metadata = _ftp_entry(line)
            if filename.rsplit('/', 1)[-1] == name and metadata is not None:
                return metadata
        return None

    def read(self, name, receive):
        self.client.retrbinary('RETR ' + name, receive, blocksize=BLOCK_SIZE)

    def write(self, name, source, on_create=None):
        upload = source if on_create is None else _FTPSUploadSource(source, on_create)
        try:
            self.client.storbinary('STOR ' + name, upload, blocksize=BLOCK_SIZE)
        except Exception:
            if on_create is None or upload.opened:
                _best_effort_remove(self.remove, name)
            raise

    def rename(self, old, new):
        # El renombre FTP carece de una opción atómica para rechazar una colisión.
        if self._exists(new):
            raise BackupDestinationError(EXISTS)
        self.client.rename(old, new)

    def remove(self, name):
        try:
            self.client.delete(name)
        except ftplib.error_perm as error:
            if not BACKUP_NAME.fullmatch(name) or not str(error).startswith('550') or self._exists(name):
                raise


@contextmanager
def _ftps(destination):
    context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    with closing(_FTPSClient(context=context, timeout=TIMEOUT)) as client:
        try:
            client.connect(destination['host'], destination['port'])
        except (ftplib.Error, OSError, EOFError):
            raise BackupDestinationError(UNAVAILABLE) from None
        try:
            client.auth()
        except (ftplib.Error, ssl.SSLError):
            raise BackupDestinationError(TRUST) from None
        try:
            client.login(destination['username'], destination['credential'])
        except ftplib.error_perm:
            raise BackupDestinationError(AUTHENTICATION) from None
        try:
            client.prot_p()
        except ftplib.Error:
            raise BackupDestinationError(TRUST) from None
        try:
            client.cwd(destination['path'])
        except ftplib.error_perm:
            raise BackupDestinationError(FOLDER) from None
        yield _FTPSDestination(client)


def _sftp_client():
    try:
        import paramiko
    except ImportError:
        raise BackupDestinationError(UNSUPPORTED) from None
    return paramiko


def _smb_client():
    try:
        import smbclient
        from smbprotocol.exceptions import LogonFailure, SMBAuthenticationError, SMBException
    except ImportError:
        raise BackupDestinationError(UNSUPPORTED) from None
    return smbclient, (LogonFailure, SMBAuthenticationError), SMBException


def require_destination_support(kind):
    if kind == 'sftp':
        _sftp_client()
    elif kind == 'smb':
        _smb_client()


@contextmanager
def _sftp(destination):
    paramiko = _sftp_client()

    class VerifiedKey(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            digest = b64encode(hashlib.sha256(key.asbytes()).digest()).decode('ascii').rstrip('=')
            if not hmac.compare_digest('SHA256:' + digest, destination['host_fingerprint']):
                raise BackupDestinationError(TRUST)

    with paramiko.SSHClient() as client:
        channel = 'modulinkr.backup_destination.sftp'
        logging.getLogger(channel).setLevel(logging.CRITICAL + 1)
        client.set_log_channel(channel)
        client.set_missing_host_key_policy(VerifiedKey())
        try:
            client.connect(destination['host'], destination['port'], username=destination['username'],
                           password=destination['credential'], timeout=TIMEOUT, banner_timeout=TIMEOUT,
                           auth_timeout=TIMEOUT, channel_timeout=TIMEOUT, allow_agent=False, look_for_keys=False)
        except paramiko.AuthenticationException:
            raise BackupDestinationError(AUTHENTICATION) from None
        except (paramiko.SSHException, OSError, EOFError):
            raise BackupDestinationError(UNAVAILABLE) from None
        try:
            with _open_sftp(client, paramiko.SFTPClient) as sftp:
                folder = destination['path']
                _require_directory(sftp.stat, folder)

                def path(name):
                    return posixpath.join(folder, name)

                def create(name):
                    target = sftp.open(path(name), 'wbx')
                    target.set_pipelined(True)
                    return target

                def scan(accept):
                    for entry in sftp.listdir_iter(folder, read_aheads=1):
                        if accept(entry.filename):
                            yield entry.filename, entry

                yield _FileDestination(lstat=lambda name: sftp.lstat(path(name)),
                                       open_read=lambda name: sftp.open(path(name), 'rb'), create=create,
                                       rename=lambda old, new: sftp.rename(path(old), path(new)),
                                       unlink=lambda name: sftp.remove(path(name)), scan=scan)
        except paramiko.SSHException:
            raise BackupDestinationError(TRANSFER) from None


@contextmanager
def _open_sftp(client, sftp_client):
    with client.get_transport().open_session(timeout=TIMEOUT) as channel:
        channel.settimeout(TIMEOUT)
        # La petición de subsistema no utiliza el tiempo de espera del socket de Paramiko.
        deadline = Timer(TIMEOUT, channel.close)
        deadline.daemon = True
        deadline.start()
        try:
            channel.invoke_subsystem('sftp')
            sftp = sftp_client(channel)
        finally:
            deadline.cancel()
        with sftp:
            yield sftp


@contextmanager
def _smb(destination):
    smbclient, authentication_errors, transport_error = _smb_client()

    # Se evita registrar el intercambio de autenticación de la biblioteca de transporte.
    for channel in ('smbclient', 'smbprotocol', 'spnego'):
        logging.getLogger(channel).setLevel(logging.CRITICAL + 1)
    cache = {}
    options = dict(connection_cache=cache, port=destination['port'], encrypt=True,
                   auth_protocol='ntlm', require_signing=True, connection_timeout=SMB_CONNECTION_TIMEOUT)
    host = destination['host']
    folder = '\\\\' + host + destination['path'].replace('/', '\\')
    try:
        try:
            smbclient.register_session(host, username=destination['username'], password=destination['credential'],
                                       **options)
        except authentication_errors:
            raise BackupDestinationError(AUTHENTICATION) from None
        except (transport_error, OSError):
            raise BackupDestinationError(UNAVAILABLE) from None

        # La cuenta se entrega solo al servidor configurado. Los archivos reutilizan su sesión cifrada.
        def path(name):
            return ntpath.join(folder, name)

        try:
            _require_directory(lambda name: smbclient.stat(name, **options), folder)
        except transport_error:
            raise BackupDestinationError(FOLDER) from None

        def scan(accept):
            for entry in smbclient.scandir(folder, **options):
                if accept(entry.name):
                    try:
                        info = smbclient.stat(path(entry.name), follow_symlinks=False, **options)
                    except FileNotFoundError:
                        continue
                    yield entry.name, info

        yield _FileDestination(lstat=lambda name: smbclient.stat(path(name), follow_symlinks=False, **options),
                               open_read=lambda name: smbclient.open_file(path(name), mode='rb', **options),
                               create=lambda name: smbclient.open_file(path(name), mode='xb', **options),
                               rename=lambda old, new: smbclient.rename(path(old), path(new), **options),
                               unlink=lambda name: smbclient.remove(path(name), **options), scan=scan)
    except transport_error:
        raise BackupDestinationError(TRANSFER) from None
    finally:
        smbclient.reset_connection_cache(fail_on_error=False, connection_cache=cache)


def _require_directory(read_stat, folder):
    try:
        mode = read_stat(folder).st_mode
    except OSError:
        raise BackupDestinationError(FOLDER) from None
    if mode is None or not stat.S_ISDIR(mode):
        raise BackupDestinationError(FOLDER)


@contextmanager
def _connect(destination):
    configuration = validate_destination(destination)
    transports = {'sftp': _sftp, 'ftps': _ftps, 'smb': _smb}
    try:
        with transports[configuration['kind']](configuration) as transport:
            yield transport
    except BackupDestinationError:
        raise
    except ssl.SSLCertVerificationError:
        raise BackupDestinationError(TRUST) from None
    except (ftplib.Error, OSError, EOFError, ValueError):
        raise BackupDestinationError(TRANSFER) from None


def _same_backup(transport, filename, expected, size, *, mismatch=EXISTS):
    try:
        digest = transport.digest(filename, size)
    except BackupDestinationError as error:
        if str(error) == EXISTS:
            raise BackupDestinationError(mismatch) from None
        raise
    if digest is None:
        return False
    if not hmac.compare_digest(digest, expected):
        raise BackupDestinationError(mismatch)
    return True


def _published_backup(transport, filename, expected, size):
    try:
        return _same_backup(transport, filename, expected, size)
    except BackupDestinationError as error:
        if str(error) != EXISTS:
            raise
        raise BackupNameCollision() from None


def _publish_verified(transport, temporary, filename, archive, size, expected, on_create=None):
    transport.write(temporary, archive, on_create=on_create)
    try:
        if not _same_backup(transport, temporary, expected, size, mismatch=TRANSFER):
            raise BackupDestinationError(TRANSFER)
        transport.rename(temporary, filename)
    except Exception:
        _best_effort_remove(transport.remove, temporary)
        raise


def _stage_name(token):
    if not isinstance(token, str) or not re.fullmatch(r'[0-9a-f]{32}', token):
        raise BackupDestinationError(TRANSFER)
    # El nombre queda visible en NLST incluso si el servidor no implementa SIZE.
    return f'modulinkr-upload-{token}.part'


def _publish_complete_stage(transport, temporary, filename, expected, size):
    try:
        if not _same_backup(transport, temporary, expected, size):
            return False
    except BackupDestinationError as error:
        if str(error) != EXISTS:
            raise
        return False
    transport.rename(temporary, filename)
    return True


def _publish_new_stage(transport, temporary, filename, archive, size, expected, on_create):
    if transport.stage_exists(temporary):
        raise BackupStageCollision()
    _publish_verified(transport, temporary, filename, archive, size, expected, on_create)


def upload_backup(destination: dict, source: Path, filename: str, *, prepare_stage=None, integrity=None) -> None:
    _filename(filename)
    with open_backup_archive(source, integrity=integrity) as (archive, size, expected):
        with _connect(destination) as transport:
            if _published_backup(transport, filename, expected, size):
                return
            if prepare_stage is None:
                temporary = f'.modulinkr-upload-{uuid4().hex}.part'
                _publish_verified(transport, temporary, filename, archive, size, expected)
                return
            token, owned, on_create = prepare_stage(expected.hex())
            temporary = _stage_name(token)
            if not owned:
                _publish_new_stage(transport, temporary, filename, archive, size, expected, on_create)
                return
            if not transport.stage_exists(temporary):
                token, _, on_create = prepare_stage(expected.hex(), renew=True)
                _publish_new_stage(transport, _stage_name(token), filename, archive, size, expected, on_create)
                return
            if _publish_complete_stage(transport, temporary, filename, expected, size):
                return

        # Una lectura FTP demasiado larga puede dejar una respuesta pendiente en la conexión anterior.
        with _connect(destination) as transport:
            if _published_backup(transport, filename, expected, size):
                return
            previous_stage_present = transport.stage_exists(temporary)
            token, _, on_create = prepare_stage(expected.hex(), renew=True)
            if previous_stage_present:
                transport.remove(temporary)
            _publish_new_stage(transport, _stage_name(token), filename, archive, size, expected, on_create)


def remove_backup(destination: dict, filename: str, *, source: Path, integrity=None) -> bool:
    _filename(filename)
    with open_backup_archive(source, integrity=integrity) as (_, size, expected), _connect(destination) as transport:
        try:
            present = _published_backup(transport, filename, expected, size)
        except BackupNameCollision:
            return False
        if present:
            transport.remove(filename)
        return True


def verify_backup(destination: dict, filename: str, *, integrity) -> bool:
    _filename(filename)
    size, expected = integrity
    with _connect(destination) as transport:
        try:
            return _published_backup(transport, filename, expected, size)
        except BackupNameCollision:
            return False


def _listing_filter(accept):
    count = 0

    def filtered(name):
        nonlocal count
        count += 1
        if count > MAX_BACKUP_DIRECTORY_ENTRIES:
            raise BackupDestinationError(LIST_TOO_LARGE)
        return accept(name)

    return filtered


def list_backups(destination: dict, component: str) -> list[dict]:
    if component not in ('gateway', 'server'):
        raise BackupDestinationError('backup_component_mismatch')
    prefix = f'modulinkr-{component}-'
    accept = _listing_filter(lambda name: isinstance(name, str) and name.startswith(prefix) and BACKUP_NAME.fullmatch(name))
    with _connect(destination) as transport:
        entries = {name: metadata for name, metadata in transport.entries(accept)}
    result = [dict(filename=name, size_bytes=size, modified_at=modified) for name, (size, modified) in entries.items()]
    return sorted(result, key=lambda entry: (entry['modified_at'] or '', entry['filename']), reverse=True)


def download_backup(destination: dict, filename: str, output: BinaryIO, *, max_bytes: int,
                    cancelled: Callable[[], bool] | None = None) -> int:
    _filename(filename)
    if type(max_bytes) is not int or max_bytes < 0:
        raise BackupDestinationError(INVALID)
    if max_bytes == 0:
        raise BackupDestinationError('backup_upload_too_large')

    def check_cancelled():
        if cancelled is not None and cancelled():
            raise BackupDestinationError(CANCELLED)

    received = 0
    check_cancelled()
    with _connect(destination) as transport:
        entry = transport.info(filename)
        if entry is None:
            raise BackupDestinationError('backup_unknown')
        size = entry[0]
        if size > max_bytes:
            raise BackupDestinationError('backup_upload_too_large')

        def receive(block):
            nonlocal received
            check_cancelled()
            end = received + len(block)
            if end > max_bytes:
                raise BackupDestinationError('backup_upload_too_large')
            if end > size:
                raise BackupDestinationError(TRANSFER)
            try:
                if output.write(block) != len(block):
                    raise OSError()
            except OSError:
                raise BackupDestinationError('backup_storage_unavailable') from None
            received = end

        check_cancelled()
        transport.read(filename, receive)
        check_cancelled()
        if received != size:
            raise BackupDestinationError(TRANSFER)
    return received


def test_destination(destination: dict) -> None:
    with _connect(destination) as transport:
        temporary = f'.modulinkr-check-{uuid4().hex}.part'
        renamed = f'.modulinkr-check-{uuid4().hex}.part'
        content = b'ModuLinkr\n'
        _publish_verified(transport, temporary, renamed, BytesIO(content), len(content), hashlib.sha256(content).digest())
        transport.remove(renamed)
