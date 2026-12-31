"""Vincula la imagen de radio distribuida a sus fuentes y a la versión compilada."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
RADIO = Path('gateway/lora-radio')
IMAGE = Path('gateway/pi-service/lora-radio.bin')
RECORD = RADIO / 'distribution.json'
PACKAGE_RECORD = 'radio-distribution.json'
MIN_PROFILE_VERSION = (0, 5, 12)
sys.path.insert(0, str(ROOT / 'gateway/pi-web'))
from firmwaremeta import comparison, distribution_version, image_version, release_number


def inputs(root):
    files = [RADIO / 'platformio.ini']
    for directory in ('src', 'include', 'lib'):
        for path in (root / RADIO / directory).rglob('*'):
            if not path.is_file():
                continue
            relative = path.relative_to(root)
            # Se impide publicar un inventario contaminado sin omitir posibles entradas de compilación.
            if any(part == '.impeccable' or part.endswith('~') or part.startswith(('.#', '#'))
                   or re.search(r'\.(?:orig|bak|backup|old|rej|save|sw[op]|tmp)(?:\.|$)', part, re.I)
                   for part in relative.parts):
                raise ValueError('radio_input_invalid')
            if not path.name.startswith('.'):
                files.append(relative)
    files.extend(Path('shared') / name for name in
                 ('diagnostic_log.h', 'firmware_identity.h', 'serial_startup_delay.h'))
    return sorted(files)


def digest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'radio_input_invalid {path}')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest(root, image):
    return {'version': image_version(image), 'image_sha256': digest(image),
            'sources': {str(p): digest(root / p) for p in inputs(root)}}


def distribution_record(root, image):
    companion = image.with_name(PACKAGE_RECORD)
    return companion if companion.exists() or companion.is_symlink() else root / RECORD


def verify_distribution(root, image=None, record=None):
    """Se comprueba la radio completa, incluida la versión que admite el perfil por USB."""
    image = root / IMAGE if image is None else image
    record = distribution_record(root, image) if record is None else record
    if image.name != IMAGE.name or record.is_symlink() or not record.is_file():
        raise ValueError('radio_distribution_input_invalid')
    version = distribution_version(image, root / RADIO / 'src/main.cpp', root / IMAGE)
    if (release_number(version) or ()) < MIN_PROFILE_VERSION:
        raise ValueError('radio_setup_firmware_required')
    if json.loads(record.read_bytes()) != manifest(root, image):
        raise ValueError('radio_distribution_mismatch')
    return version


def record(root, application, merged):
    version = distribution_version(application, root / RADIO / 'src/main.cpp', root / IMAGE)
    data = manifest(root, merged)
    if version != data['version'] or merged.read_bytes()[0x10000:] != application.read_bytes():
        raise ValueError('radio_merged_application_mismatch')
    path = root / RECORD
    if path.exists():
        previous = json.loads(path.read_text())
        if previous != data and comparison(previous['version'], version) != 'different':
            raise ValueError('radio_distribution_mismatch')
    staged = merged.with_name(RECORD.name)
    staged.write_text(json.dumps(data, indent=2) + '\n')
    merged.replace(root / IMAGE)
    staged.replace(path)


def prepare(root, application):
    # La huella ELF puede cambiar entre compilaciones del mismo código.
    # Solo se conserva la imagen original si también coinciden todas sus entradas.
    # La primera compilación desde fuentes no incorpora binarios ni inventarios anteriores.
    if not any(path.exists() or path.is_symlink() for path in (root / IMAGE, root / RECORD)):
        subprocess.run(['bash', root / RADIO / 'make_dist.sh'], check=True)
        version = verify_distribution(root)
        if version != image_version(application) or (root / IMAGE).read_bytes()[0x10000:] != application.read_bytes():
            raise ValueError('radio_merged_application_mismatch')
        print(f"radio_package build={version} version={version} sha256={digest(root / IMAGE)}")
        return
    previous = json.loads((root / RECORD).read_text())
    built = image_version(application)
    change = comparison(previous['version'], built)
    if change == 'different':
        if previous['image_sha256'] != digest(root / IMAGE):
            raise ValueError('radio_distribution_mismatch')
        subprocess.run(['bash', root / RADIO / 'make_dist.sh'], check=True)
        previous = json.loads((root / RECORD).read_text())
    elif change != 'current':
        raise ValueError('radio_build_version_invalid')
    if previous != manifest(root, root / IMAGE) or built.split('+')[0] != previous['version'].split('+')[0]:
        raise ValueError('radio_distribution_mismatch')
    print(f"radio_package build={built} version={previous['version']} sha256={previous['image_sha256']}")


if __name__ == '__main__':
    action, *paths = sys.argv[1:]
    if action == 'verify':
        print(verify_distribution(ROOT, *map(Path, paths)))
    else:
        {'prepare': prepare, 'record': record}[action](ROOT, *map(Path, paths))
