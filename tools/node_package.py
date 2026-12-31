"""Coteja la aplicación firmada, la imagen USB y las entradas de la compilación del Atom."""

import hashlib
import os
from pathlib import Path
import re
import sys
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parents[1]
REVISION = re.compile(r'[a-f0-9]{40}')


def inputs(root):
    paths = [Path(name) for name in (
        'nodo/platformio.ini', 'nodo/tools/firmware_release.py', 'nodo/tools/generate_rak_policy.py',
        'tools/node_package.py', 'gateway/pi-service/rak_policy.json', 'gateway/pi-service/rak_firmware.py',
        'shared/diagnostic_log.h', 'shared/firmware_identity.h', 'shared/firmware_network_wire.h',
        'shared/serial_startup_delay.h',
    )]
    for folder in ('src', 'lib', 'include'):
        paths.extend(path.relative_to(root) for path in (root / 'nodo' / folder).rglob('*')
                     if path.is_file() and not any(part.startswith('.') for part in path.relative_to(root).parts)
                     and '__pycache__' not in path.parts)
    return sorted(paths)


def source_digest(root):
    # Se incluyen las rutas relativas para detectar tanto cambios como altas y bajas.
    digest = hashlib.sha256()
    for name in inputs(root):
        path = root / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f'update_node_input_invalid {name}')
        digest.update(name.as_posix().encode() + b'\0')
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def build_marker(root):
    revision = os.environ.get('MODULINKR_NODE_SOURCE_REVISION', 'local')
    if revision != 'local' and not REVISION.fullmatch(revision):
        raise ValueError('update_node_revision_invalid')
    return f'MLNODE:{source_digest(root)}:{revision}'


def public_key_bytes():
    """Devuelve únicamente la clave pública de publicación en formato PEM."""
    from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePublicKey, SECP256R1
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_public_key

    service = str(ROOT / 'gateway/pi-service')
    if service not in sys.path:
        sys.path.insert(0, service)
    from firmware_release import public_key_pem

    key_path = os.environ.get('MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY')
    content = Path(key_path).expanduser().read_bytes() if key_path else public_key_pem()
    if not 0 < len(content) <= 4096:
        raise ValueError('update_node_public_key_missing')
    key = load_pem_public_key(content)
    if not isinstance(key, EllipticCurvePublicKey) or not isinstance(key.curve, SECP256R1):
        raise ValueError('update_node_public_key_invalid')
    return key.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)


def _verify(root, directory, commit):
    # Las dependencias de verificación solo se cargan al empaquetar. El
    # compilador puede generar candidatos sin claves ni acceso a credenciales.
    key = public_key_bytes()
    web = str(ROOT / 'gateway/pi-web')
    if web not in sys.path:
        sys.path.insert(0, web)
    from firmware_images import verify_node_pair

    source = (root / 'nodo/src/main.cpp').read_text()
    version = re.search(r'^#define MODULINKR_FIRMWARE_VERSION "([^"\n]+)"', source, re.MULTILINE)
    if not version:
        raise ValueError('update_node_version_missing')
    return verify_node_pair(directory, public_key=key, expected_version=version[1],
                            sources=source_digest(root), revision=commit, sidecars=commit is None)


def verify_distribution(root, directory=None):
    """Comprueba el conjunto local y sus archivos de versión y resumen."""
    return _verify(root, directory or root / 'gateway/pi-service', None)


def verify_package(root, path, commit):
    """Lee únicamente los dos archivos del paquete, en el orden que espera el Gateway."""
    if not isinstance(commit, str) or not REVISION.fullmatch(commit):
        raise ValueError('update_node_revision_invalid')
    with tempfile.TemporaryDirectory() as work, tarfile.open(path, 'r:gz') as archive:
        directory = Path(work)
        for name, limit in (('nodo-app.bin', 1280 * 1024), ('nodo.bin', 1280 * 1024 + 0x10000)):
            entry = archive.next()
            if not entry or entry.name != name or not entry.isfile() or not 0 < entry.size <= limit:
                raise ValueError('update_node_package_invalid')
            with archive.extractfile(entry) as stream:
                (directory / name).write_bytes(stream.read())
        if archive.next() is not None:
            raise ValueError('update_node_package_invalid')
        return _verify(root, directory, commit)
