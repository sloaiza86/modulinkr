"""Prepara la raíz de publicación del Atom y firma su aplicación OTA."""

import os
from pathlib import Path
import stat
import subprocess
import sys


DEFAULT_PUBLIC_KEY = Path.home() / '.config' / 'modulinkr' / 'firmware-release.pem'
PUBLIC_KEY_DER_PREFIX = bytes.fromhex('3059301306072a8648ce3d020106082a8648ce3d030107034200')
SIGNATURE_BYTES = 68
MAX_ARTIFACT_BYTES = 1280 * 1024


def public_point(path, *, private=False):
    args = ['openssl', 'pkey', '-in', str(path), '-pubout', '-outform', 'DER']
    if not private:
        args.append('-pubin')
    try:
        result = subprocess.run(args, stdin=subprocess.DEVNULL, check=True, capture_output=True).stdout
    except (OSError, subprocess.CalledProcessError):
        raise ValueError('firmware_release_key_invalid') from None
    if (len(result) != len(PUBLIC_KEY_DER_PREFIX) + 65
            or not result.startswith(PUBLIC_KEY_DER_PREFIX + b'\x04')):
        raise ValueError('firmware_release_key_requires_p256')
    return result[len(PUBLIC_KEY_DER_PREFIX):]


def generate(project):
    sys.path.insert(0, str(project.parent / 'tools'))
    from node_package import build_marker

    configured_path = os.environ.get('MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY')
    path = Path(configured_path).expanduser() if configured_path else DEFAULT_PUBLIC_KEY
    configured = bool(configured_path) or path.exists()
    point = public_point(path) if configured else bytes(65)
    output = project / '.pio/generated'
    output.mkdir(parents=True, exist_ok=True)
    header = output / 'firmware_release_key.h'
    octets = ', '.join(f'0x{value:02X}' for value in point)
    source = ('#pragma once\n#include <cstdint>\nnamespace firmware_release_key {\n'
              f'inline constexpr char source[] = "{build_marker(project.parent)}";\n'
              f'inline constexpr bool configured = {str(configured).lower()};\n'
              f'inline constexpr uint8_t point[65] = {{{octets}}};\n'
              '}\n')
    if not header.exists() or header.read_text() != source:
        header.write_text(source)
    return output


def sign(project, espsecure, interpreter, image, output):
    configured_key = os.environ.get('MODULINKR_FIRMWARE_RELEASE_SIGNING_KEY')
    if not configured_key:
        raise ValueError('firmware_release_signing_key_missing')
    try:
        key = Path(configured_key).expanduser().resolve(strict=True)
        info = key.stat()
    except OSError:
        raise ValueError('firmware_release_signing_key_unavailable') from None
    if key.is_relative_to(project.parent.parent) or not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
        raise ValueError('firmware_release_signing_key_requires_private_external_file')
    data = image.read_bytes()
    if not 0 < len(data) <= MAX_ARTIFACT_BYTES - SIGNATURE_BYTES:
        raise ValueError('firmware_release_image_size_invalid')
    if public_point(key, private=True) not in data:
        raise ValueError('firmware_release_signing_key_mismatch')
    try:
        subprocess.run([interpreter, espsecure, 'sign_data', '--version', '1', '--keyfile',
                        str(key), '--output', str(output), str(image)], check=True,
                       stdin=subprocess.DEVNULL, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        raise ValueError('firmware_release_signing_failed') from None
    signed = output.read_bytes()
    if len(signed) != len(data) + SIGNATURE_BYTES or not signed.startswith(data + bytes(4)):
        raise ValueError('firmware_release_output_invalid')


if 'Import' in globals():
    Import('env')
    env.Append(CPPPATH=[str(generate(Path(env.subst('$PROJECT_DIR'))))])
elif __name__ == '__main__':
    try:
        sign(Path(__file__).resolve().parents[1], sys.argv[1], sys.argv[2],
             Path(sys.argv[3]), Path(sys.argv[4]))
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None
