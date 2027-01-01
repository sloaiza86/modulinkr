"""Contrato firmado de publicación y descarga de paquetes de ModuLinkr."""

from __future__ import annotations

import base64
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


CATALOG_NAME = 'modulinkr-updates.json'
CATALOG_LIMIT = 128 * 1024
REPOSITORY = 'sloaiza86/modulinkr'
PUBLIC_KEY = Path(os.environ.get('MODULINKR_UPDATE_CATALOG_PUBLIC_KEY') or '/etc/modulinkr/update-catalog.pub')
GATEWAY_STATE = Path('/var/lib/modulinkr-web/updates')
VERSION_DIRECTORY = Path('/opt/modulinkr/update-versions')
TAG = re.compile(r'v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[a-z0-9]+)*')
VERSION = re.compile(r'(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})(?:\+[a-z0-9]{1,32})?')
DIGEST = re.compile(r'[a-f0-9]{64}')
COMMIT = re.compile(r'[a-f0-9]{40}')
COMPONENTS = {
    'gateway': ('gateway.tar.gz', None, 'raspberry-pi'),
    'server': ('server.tar.gz', 64 * 1024 * 1024, 'ubuntu'),
    'nodes': ('nodes.tar.gz', 4 * 1024 * 1024, 'atom-lite'),
    'radio': ('lora-radio.bin', 4 * 1024 * 1024, 'lora-radio-v3'),
}
MAX_AGE = 180 * 86400
MAX_ARCHIVE_FILES = 4096


class UpdateError(Exception):
    pass


def canonical(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'), sort_keys=True).encode()


def matched(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def valid_worker_request(message):
    if not isinstance(message, dict) or message.get('action') not in ('download', 'install'):
        return False
    if message.keys() == {'action', 'sha256'}:
        return True
    due = message.get('scheduled_at')
    return (message.keys() == {'action', 'sha256', 'scheduled_at'} and message['action'] == 'install'
            and type(due) is int and 0 < due < 2**53 and due % 60 == 0)


def clock_synchronized():
    # Como en gateway_service, modes=0 solo consulta el estado del reloj de Linux.
    # Los dos equipos pueden coincidir en la hora y estar desfasados a la vez.
    import ctypes
    try:
        status = ctypes.CDLL(None).adjtimex(ctypes.create_string_buffer(512))
        return 0 <= status < 5  # TIME_ERROR indica que el reloj no está sincronizado.
    except (AttributeError, OSError):
        return False


def check_install_minute(due):
    if due is None:
        return
    if not clock_synchronized():
        raise UpdateError('update_schedule_unavailable')
    if not due <= time.time() < due + 60:
        raise UpdateError('update_schedule_missed')


RUNTIME_MANIFEST = 'update-runtime.json'
RUNTIME_DIRECTORY = Path(__file__).resolve().parent
COMMON_RUNTIME = ('update_handoff.py', 'update_install.py', 'update_catalog.py', 'update_space.py', 'verify_viewer_build.py')
COMPOSE_RUNTIME = ('compose_update_worker.py', 'compose_update.py', *COMMON_RUNTIME)
GATEWAY_PORT_HELPER = 'set_lora_port.sh'


def installer_policy(component):
    if component == 'gateway':
        import installer_gateway
        return installer_gateway
    if component == 'server':
        import installer_server
        return installer_server
    raise UpdateError('update_component_invalid')


def engine_names(component, mode):
    if component not in ('server', 'gateway') or mode not in ('native', 'compose'):
        raise UpdateError('update_component_invalid')
    names = ['update_handoff.py', 'update_install.py', 'update_catalog.py', 'update_space.py', f'installer_{component}.py']
    if component == 'gateway':
        names.append('verify_viewer_build.py')
    if mode == 'compose':
        names.append('compose_update.py')
    return tuple(names)


def runtime_target(directory, name):
    if name == GATEWAY_PORT_HELPER:
        return directory.parent / 'modulinkr-web' / name
    return directory / name


def runtime_paths(component, mode, *, source=None):
    """Relaciona los módulos del instalador con las copias que ejecuta el anfitrión."""
    service = source / 'gateway/service' if source else RUNTIME_DIRECTORY
    names = COMPOSE_RUNTIME if mode == 'compose' else COMMON_RUNTIME
    files = {name: service / name for name in (*names, f'installer_{component}.py')}
    if component == 'gateway' and mode == 'native':
        files[GATEWAY_PORT_HELPER] = (service / GATEWAY_PORT_HELPER if source else
                                      runtime_target(service, GATEWAY_PORT_HELPER))
    if component == 'server':
        api = source / 'server/api' if source else RUNTIME_DIRECTORY / 'api'
        if mode == 'compose':
            files.update({'api/' + path.name: path for path in api.glob('*.py') if not path.name.startswith('.')})
        else:
            name = 'server_update_worker.py'
            files[name] = (api if source else RUNTIME_DIRECTORY) / name
    return files


def runtime_digest(files):
    return hashlib.sha256(canonical({name: hashlib.sha256(content).hexdigest()
                                     for name, content in files.items()})).hexdigest()


def runtime_manifest(component, root):
    # El mantenimiento comprueba el conjunto del anfitrión. La instalación normal solo usa su motor.
    marker = {'component': component, 'engines': {}}
    for mode in ('native', 'compose'):
        paths = runtime_paths(component, mode, source=root)
        contents = {name: path.read_bytes() for name, path in paths.items()}
        marker[mode] = runtime_digest(contents)
        marker['engines'][mode] = runtime_digest({name: contents[name] for name in engine_names(component, mode)})
    if component == 'gateway':
        marker['port'] = hashlib.sha256((root / 'gateway/service' / GATEWAY_PORT_HELPER).read_bytes()).hexdigest()
    return canonical(marker)


def runtime_header(component, data):
    fields = {'native', 'compose', 'component', 'engines'}
    if component == 'gateway':
        fields.add('port')
    try:
        value = json.loads(data)
    except ValueError as error:
        raise UpdateError('update_runtime_invalid') from error
    if (len(data) > 512 or not layout(value, fields) or value['component'] != component
            or not layout(value['engines'], {'native', 'compose'})
            or not all(matched(DIGEST, value[k]) for k in fields - {'component', 'engines'})
            or not all(matched(DIGEST, digest) for digest in value['engines'].values())):
        raise UpdateError('update_runtime_invalid')
    return value


def require_port_helper(expected):
    helper = runtime_target(RUNTIME_DIRECTORY, GATEWAY_PORT_HELPER)
    info = helper.lstat()
    if (helper.parent.is_symlink() or not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o755
            or hashlib.sha256(helper.read_bytes()).hexdigest() != expected):
        raise UpdateError('update_runtime_mismatch')


def require_runtime(component, mode, staging):
    """Comprueba además los trabajadores y las herramientas después del mantenimiento del anfitrión."""
    manifest = staging / RUNTIME_MANIFEST
    try:
        if manifest.stat().st_size > 512:
            raise UpdateError('update_runtime_invalid')
        marker = runtime_header(component, manifest.read_bytes())
        paths = runtime_paths(component, mode)
        if GATEWAY_PORT_HELPER in paths:
            require_port_helper(marker['port'])
        if (any(path.is_symlink() for path in paths.values())
                or marker[mode] != runtime_digest({name: path.read_bytes() for name, path in paths.items()})):
            raise UpdateError('update_runtime_mismatch')
    except OSError as error:
        raise UpdateError('update_runtime_invalid') from error
    manifest.unlink()


def require_engine(component, mode, staging):
    manifest = staging / RUNTIME_MANIFEST
    try:
        if manifest.stat().st_size > 512:
            raise UpdateError('update_runtime_invalid')
        expected = runtime_header(component, manifest.read_bytes())
        names = engine_names(component, mode)
        paths = {name: RUNTIME_DIRECTORY / name for name in names}
        if (any(path.is_symlink() for path in paths.values())
                or expected['engines'][mode] != runtime_digest({name: path.read_bytes() for name, path in paths.items()})):
            raise UpdateError('update_runtime_mismatch')
    except (OSError, ValueError) as error:
        raise UpdateError('update_runtime_invalid') from error
    manifest.unlink()


def version_number(version):
    if not matched(VERSION, version):
        return None
    return tuple(map(int, VERSION.fullmatch(version).groups()))


def layout(value, fields):
    return isinstance(value, dict) and value.keys() == fields


def _validate_catalog_header(catalog, now, *, allow_expired):
    if now is None:
        now = int(time.time())
    if not layout(catalog, {'schema', 'repository', 'tag', 'sequence', 'published_at', 'expires_at', 'packages'}):
        raise UpdateError('update_catalog_invalid')
    if (type(catalog['schema']) is not int or catalog['schema'] not in (1, 2) or catalog['repository'] != REPOSITORY
            or not matched(TAG, catalog['tag'])):
        raise UpdateError('update_catalog_invalid')
    sequence, published, expires = (catalog[name] for name in ('sequence', 'published_at', 'expires_at'))
    if (any(type(number) is not int for number in (sequence, published, expires)) or not 0 < sequence < 2**53
            or not 0 < published <= now + 300 or not published < expires <= published + MAX_AGE):
        raise UpdateError('update_catalog_invalid')
    if expires <= now and not allow_expired:
        raise UpdateError('update_catalog_expired')


def validate_catalog(catalog, now=None, *, allow_expired=False):
    _validate_catalog_header(catalog, now, allow_expired=allow_expired)
    packages = catalog['packages']
    if not isinstance(packages, dict) or not packages or not packages.keys() <= COMPONENTS.keys():
        raise UpdateError('update_catalog_invalid')
    for name, package in packages.items():
        asset, size, target = COMPONENTS[name]
        fields = {'version', 'commit', 'target', 'tag', 'asset', 'size', 'sha256', 'requires', 'notes'}
        if name == 'gateway':
            if catalog['schema'] == 2:
                fields.update(('unpacked_size', 'file_count'))
                if (type(package) is not dict or type(package.get('unpacked_size')) is not int
                        or not 0 < package['unpacked_size'] < 2**53
                        or type(package.get('file_count')) is not int or not 0 < package['file_count'] <= MAX_ARCHIVE_FILES):
                    raise UpdateError('update_package_invalid')
            else:
                # El catálogo anterior solo declara el tamaño comprimido. Se conserva su contrato de lectura.
                size = 128 * 1024 * 1024
        if name == 'nodes':
            fields.add('application_sha256')
        if not layout(package, fields):
            raise UpdateError('update_package_invalid')
        if (not version_number(package['version']) or not matched(COMMIT, package['commit'])
                or package['target'] != target or not matched(TAG, package['tag'])
                or package['asset'] != asset or type(package['size']) is not int or not 0 < package['size'] < 2**53
                or size is not None and package['size'] > size
                or not matched(DIGEST, package['sha256'])):
            raise UpdateError('update_package_invalid')
        if name == 'nodes' and not matched(DIGEST, package['application_sha256']):
            raise UpdateError('update_package_invalid')
        requires, notes = package['requires'], package['notes']
        if (not isinstance(requires, dict) or name == 'server' and requires
                or not requires.keys() <= COMPONENTS.keys() - {name}
                or name != 'nodes' and 'nodes' in requires
                or any(not version_number(version) for version in requires.values())
                or not isinstance(notes, list) or len(notes) > 12
                or any(not isinstance(note, str) or not note.strip() or len(note) > 500 for note in notes)):
            raise UpdateError('update_package_invalid')

    def visit(name, ancestors):
        if name in ancestors:
            raise UpdateError('update_dependencies_circular')
        for dependency, minimum in packages[name]['requires'].items():
            if dependency not in packages or version_number(packages[dependency]['version']) < version_number(minimum):
                raise UpdateError('update_dependency_unavailable')
            visit(dependency, ancestors | {name})

    for name in packages:
        visit(name, set())
    return catalog


@dataclass(frozen=True)
class CatalogReference:
    sequence: int
    digest: str


@dataclass(frozen=True)
class VerifiedCatalog:
    raw: bytes
    data: dict

    @property
    def sequence(self):
        return self.data['sequence']

    @property
    def digest(self):
        return hashlib.sha256(self.raw).hexdigest()


def _authenticated_catalog(raw, public_key):
    if len(raw) > CATALOG_LIMIT:
        raise UpdateError('update_catalog_invalid')
    try:
        envelope = json.loads(raw)
        if not layout(envelope, {'payload', 'signature'}):
            raise ValueError()
        payload = base64.b64decode(envelope['payload'], validate=True)
        signature = base64.b64decode(envelope['signature'], validate=True)
        key = load_pem_public_key(Path(PUBLIC_KEY if public_key is None else public_key).read_bytes())
        if not isinstance(key, Ed25519PublicKey):
            raise ValueError()
        key.verify(signature, payload)
        catalog = json.loads(payload)
        if payload != canonical(catalog):
            raise ValueError()
    except (OSError, ValueError, InvalidSignature, TypeError, RecursionError):
        raise UpdateError('update_catalog_untrusted') from None
    return canonical(envelope), catalog


def verify_catalog(raw, public_key=None, now=None, *, allow_expired=False):
    envelope, catalog = _authenticated_catalog(raw, public_key)
    return VerifiedCatalog(envelope, validate_catalog(catalog, now, allow_expired=allow_expired))


def stored_catalog_reference(path: Path):
    """Conserva el límite de versión aunque los paquetes guardados ya no sean compatibles."""
    try:
        with path.open('rb') as stream:
            raw = stream.read(CATALOG_LIMIT + 1)
    except FileNotFoundError:
        return None
    envelope, catalog = _authenticated_catalog(raw, None)
    _validate_catalog_header(catalog, None, allow_expired=True)
    return CatalogReference(catalog['sequence'], hashlib.sha256(envelope).hexdigest())


def require_newer_catalog(candidate, previous):
    if previous and (candidate.sequence < previous.sequence
                     or candidate.sequence == previous.sequence and candidate.digest != previous.digest):
        raise UpdateError('update_catalog_older')


def unsatisfied(package, versions):
    return [name for name, minimum in package['requires'].items()
            if (version_number(versions.get(name)) or ()) < version_number(minimum)]


@contextmanager
def atomic_output(path, mode=0o600):
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            yield stream
            os.fchmod(stream.fileno(), mode)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temporary, path)
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            temporary.unlink(missing_ok=True)


def write_bytes(path, contents, mode=0o600):
    with atomic_output(path, mode) as stream:
        stream.write(contents)


def download_verified(chunks, package, path, mode=0o600, progress=None):
    digest = hashlib.sha256()
    size = 0
    with atomic_output(path, mode) as destination:
        for chunk in chunks:
            size += len(chunk)
            if size > package['size']:
                raise UpdateError('update_package_size_invalid')
            digest.update(chunk)
            destination.write(chunk)
            if progress is not None:
                progress(size, package['size'])
        if size != package['size']:
            raise UpdateError('update_package_size_invalid')
        if digest.hexdigest() != package['sha256']:
            raise UpdateError('update_package_hash_invalid')


def package_stamp(path, size=None):
    try:
        info = Path(path).lstat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or (size is not None and info.st_size != size):
        return None
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def package_matches(path, package):
    try:
        with Path(path).open('rb') as stream:
            return (os.fstat(stream.fileno()).st_size == package['size']
                    and hashlib.file_digest(stream, 'sha256').hexdigest() == package['sha256'])
    except OSError:
        return False


def check_node_requirements(connection, digest, *, state=GATEWAY_STATE):
    if not matched(DIGEST, digest):
        raise UpdateError('update_package_hash_invalid')
    receipt = state / 'firmware-requirements' / (digest + '.json')
    try:
        raw = receipt.read_bytes()
    except FileNotFoundError:
        return
    catalog = verify_catalog(raw)
    package = catalog.data['packages'].get('nodes')
    if not package or package['application_sha256'] != digest:
        raise UpdateError('update_package_invalid')
    observed = {}
    if 'gateway' in package['requires']:
        observed['gateway'] = (VERSION_DIRECTORY / 'gateway').read_text().strip()
    if 'server' in package['requires']:
        server = json.loads((state / 'observation.json').read_bytes())
        if not server.get('error'):
            observed['server'] = server.get('server_version')
    if 'radio' in package['requires']:
        radio = connection.execute('SELECT version,ts FROM radio_identity WHERE id=1').fetchone()
        if radio and 0 <= time.time() - radio[1] < 60:
            observed['radio'] = radio[0]
    if unsatisfied(package, observed):
        raise UpdateError('update_dependency_required')
