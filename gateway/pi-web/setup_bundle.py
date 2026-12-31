"""Verifica el paquete de instalación y prepara su envío por SSH."""

import base64
from hashlib import sha256
import io
import os
from pathlib import Path, PurePosixPath
import stat
import tarfile

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from setup_state import SetupError


BUNDLE_LIMIT = 96 * 1024 * 1024
EXTRACT_LIMIT = 192 * 1024 * 1024
BUNDLE_DOMAIN = b'modulinkr/server-installation/v1\0'
BOOTSTRAP = 'deploy/server/bootstrap.py'


def _read(path, limit):
    opened = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(opened, 'rb') as stream:
        metadata = os.fstat(stream.fileno())
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid not in (0, os.geteuid())
                or metadata.st_mode & 0o022 or not 0 < metadata.st_size <= limit):
            raise SetupError('setup_artifact_unavailable')
        content = stream.read(limit + 1)
        if len(content) != metadata.st_size:
            raise SetupError('setup_artifact_unavailable')
        return content


def load_bundle(directory, key):
    source = Path(directory)
    try:
        archive = _read(source / 'server-install.tar.gz', BUNDLE_LIMIT)
        signature = _read(source / 'server-install.sig', 64)
        public_key = load_pem_public_key(_read(Path(key), 4096))
        if not isinstance(public_key, Ed25519PublicKey):
            raise ValueError
        public_key.verify(signature, BUNDLE_DOMAIN + sha256(archive).digest())
        names = set()
        size = 0
        with tarfile.open(fileobj=io.BytesIO(archive), mode='r:gz') as bundle:
            for member in bundle:
                name = member.name
                path = PurePosixPath(name)
                if (not member.isfile() or path.is_absolute() or path.as_posix() != name
                        or name != '.dockerignore' and any(part.startswith('.') for part in path.parts) or name in names
                        or len(names) >= 3000 or len(name) > 240):
                    raise ValueError
                names.add(name)
                size += member.size
                if size > EXTRACT_LIMIT:
                    raise ValueError
        if BOOTSTRAP not in names:
            raise ValueError
        return archive
    except (OSError, InvalidSignature, ValueError, tarfile.TarError):
        raise SetupError('setup_artifact_unavailable') from None


def remote_program(archive, configuration, *, probe=False):
    import json

    archive_data = base64.b64encode(archive).decode('ascii')
    inputs = base64.b64encode(json.dumps(configuration, ensure_ascii=True).encode('ascii')).decode('ascii')
    digest = sha256(archive).hexdigest()
    return f"""import base64, hashlib, io, os, pathlib, subprocess, sys, tarfile, tempfile
archive = base64.b64decode({archive_data!r}, validate=True)
if hashlib.sha256(archive).hexdigest() != {digest!r}:
    raise SystemExit('bootstrap_transfer_corrupt')
os.umask(0o077)
with tempfile.TemporaryDirectory(prefix='modulinkr-bootstrap-') as private:
    directory = pathlib.Path(private)
    with tarfile.open(fileobj=io.BytesIO(archive), mode='r:gz') as bundle:
        bundle.extractall(directory, filter='data')
    try:
        result = subprocess.run([sys.executable, '-I', str(directory / {BOOTSTRAP!r}), *{(['--probe'] if probe else [])!r}],
                                cwd=directory, input=base64.b64decode({inputs!r}, validate=True),
                                check=False, timeout=2400)
    except subprocess.TimeoutExpired:
        raise SystemExit('setup_install_status_unknown') from None
    raise SystemExit(result.returncode)
""".encode('ascii')
