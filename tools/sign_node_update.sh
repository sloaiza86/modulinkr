#!/usr/bin/env bash
# Firma la aplicación Atom y prepara sus imágenes para LoRa y USB.
set -euo pipefail
input="$1"
target="$2"
key="$3"
revision="$4"
root="$(cd "$(dirname "$0")/.." && pwd)"
temporary="$(mktemp -d "${TMPDIR:-/tmp}/modulinkr-node-package.XXXXXXXX")"
trap 'rm -rf -- "$temporary"' EXIT
python - "$input/firmware.bin" "$key" "$root" "$revision" <<'PY'
from pathlib import Path
import sys
from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePrivateKey, SECP256R1
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_private_key, load_pem_public_key

image, key_file, root = map(Path, sys.argv[1:4])
sys.path.insert(0, str(root / 'tools'))
from node_package import REVISION, public_key_bytes, source_digest
revision = sys.argv[4]
if not REVISION.fullmatch(revision):
    raise SystemExit('update_node_revision_invalid')
unsigned = image.read_bytes()
if f'MLNODE:{source_digest(root)}:{revision}\0'.encode() not in unsigned:
    raise SystemExit('update_node_source_mismatch')
key = load_pem_private_key(key_file.read_bytes(), password=None)
if not isinstance(key, EllipticCurvePrivateKey) or not isinstance(key.curve, SECP256R1):
    raise SystemExit('update_node_key_invalid')
public = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
trusted = load_pem_public_key(public_key_bytes())
if trusted != key.public_key() or public not in unsigned:
    raise SystemExit('update_node_key_does_not_match_build')
PY
python -m espsecure sign-data --version 1 --keyfile "$key" \
    --output "$temporary/nodo-app.bin" "$input/firmware.bin"
python -m esptool --chip esp32 merge-bin --output "$temporary/nodo.bin" \
    0x1000 "$input/bootloader.bin" 0x8000 "$input/partitions.bin" \
    0xE000 "$input/boot_app0.bin" 0x10000 "$temporary/nodo-app.bin"
python - "$temporary" "$root" "$revision" <<'PY'
from pathlib import Path
import sys
import tarfile

source, root = map(Path, sys.argv[1:3])
sys.path.insert(0, str(root / 'tools'))
from node_package import verify_package
target = source / 'nodes.tar.gz'
with tarfile.open(target, 'w:gz', format=tarfile.USTAR_FORMAT) as archive:
    for name in ('nodo-app.bin', 'nodo.bin'):
        entry = archive.gettarinfo(source / name, arcname=name)
        entry.uid = entry.gid = entry.mtime = 0
        entry.uname = entry.gname = ''
        entry.mode = 0o644
        with (source / name).open('rb') as binary:
            archive.addfile(entry, binary)
version, digest = verify_package(root, target, sys.argv[3])
print(f'node_package version={version} application_sha256={digest}')
PY
install -m 0644 "$temporary/nodes.tar.gz" "$target/nodes.tar.gz"
