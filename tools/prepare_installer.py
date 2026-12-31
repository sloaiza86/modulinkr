"""Reúne los binarios verificados en una copia limpia para Linux, Compose y Raspberry Pi."""

from argparse import ArgumentParser
from pathlib import Path, PurePosixPath
import shutil
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_gateway_install import ROOT, SERVICE, WEB, load_bundle, node_files
from node_package import verify_distribution
from radio_package import RECORD, verify_distribution as verify_radio
from release_packages import viewer_assets


def stage(material, revision):
    if (material / 'source-commit.txt').read_text().strip() != revision:
        raise ValueError('install_revision_mismatch')
    load_bundle(material, SERVICE / 'update-catalog.pub')
    verify_radio(ROOT, material / 'lora-radio.bin', material / 'radio-distribution.json')
    nodes = dict(node_files(material / 'nodes.tar.gz', revision))
    files = {ROOT / RECORD: material / 'radio-distribution.json',
             SERVICE / 'lora-radio.bin': material / 'lora-radio.bin'}
    dist = WEB / 'frontend/dist'
    for path in (dist, *files, *(SERVICE / name for name in nodes)):
        if path.exists() or path.resolve() != path:
            raise ValueError('install_clean_tree_required')

    # Se extraen solo los archivos normales de la interfaz, sin seguir enlaces del paquete.
    prefix = PurePosixPath('pi-web/frontend/dist')
    with tarfile.open(material / 'gateway.tar.gz', 'r:gz') as package:
        for item in package:
            name = PurePosixPath(item.name)
            if not name.is_relative_to(prefix):
                continue
            if not item.isfile() or '..' in name.parts or name.as_posix() != item.name:
                raise ValueError('install_viewer_member_invalid')
            target = dist / name.relative_to(prefix)
            target.parent.mkdir(parents=True, exist_ok=True)
            with package.extractfile(item) as source, target.open('xb') as output:
                shutil.copyfileobj(source, output)
    viewer_assets(dist)
    for target, source in files.items():
        with source.open('rb') as stream, target.open('xb') as output:
            shutil.copyfileobj(stream, output)
    for name, data in nodes.items():
        with (SERVICE / name).open('xb') as output:
            output.write(data)
    verify_distribution(ROOT)
    verify_radio(ROOT)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('material', type=Path)
    parser.add_argument('--revision', required=True)
    args = parser.parse_args()
    stage(args.material, args.revision)
