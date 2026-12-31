"""Verifica artefactos OTA del Atom con una raíz de publicación local."""

from pathlib import Path
import os
import stat

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils


PUBLIC_KEY_PATH = Path('/etc/modulinkr-firmware-release.pem')
SIGNATURE_BYTES = 68
MAX_ARTIFACT_BYTES = 1280 * 1024


def public_key_pem():
    try:
        descriptor = os.open(PUBLIC_KEY_PATH, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, 'rb') as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                return b''
            return source.read(4097)
    except OSError:
        return b''


def verify(data, public_key=None):
    """Comprueba el bloque de firma ECDSA del formato espsecure versión 1."""
    if not SIGNATURE_BYTES < len(data) <= MAX_ARTIFACT_BYTES:
        return False
    block = data[-SIGNATURE_BYTES:]
    if block[:4] != bytes(4):
        return False
    if public_key is None:
        public_key = public_key_pem()
    if not 0 < len(public_key) <= 4096:
        return False
    try:
        key = serialization.load_pem_public_key(public_key)
        if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
            return False
        signature = utils.encode_dss_signature(int.from_bytes(block[4:36], 'big'),
                                               int.from_bytes(block[36:], 'big'))
        key.verify(signature, memoryview(data)[:-SIGNATURE_BYTES], ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError):
        return False
    return True
