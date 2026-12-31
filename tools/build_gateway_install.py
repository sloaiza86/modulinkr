"""Empaqueta el instalador nativo del Gateway para Debian y Ubuntu."""

from argparse import ArgumentParser
import gzip
from hashlib import file_digest, sha256
import io
import json
from pathlib import Path
import re
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from build_install_bundle import install_source, load_bundle
from node_package import public_key_bytes, verify_package as verify_node
from radio_package import verify_distribution as verify_radio
from release_packages import release_paths, SERVICE, WEB


def sources():
    for path, target in release_paths('gateway'):
        if not target.startswith('compose/') and install_source(Path(target)):
            yield path, 'gateway/' + target
    for name in ('lora-radio.bin', 'update-catalog.pub', 'bacnet-requirements.txt',
                 'installer/install.sh', 'installer/lib/common.sh', 'installer/lib/gateway.sh',
                 'installer/lib/install_runtime.py', 'installer/lib/runtime.sh', 'installer/lib/web.sh',
                 'systemd/modulinkr-package-recovery.service', 'systemd/modulinkr-package-update.service'):
        yield SERVICE / name, 'gateway/pi-service/' + name
    for name in ('get_net', 'set_ai', 'set_db', 'set_lora_port', 'set_mqtt', 'set_net', 'set_wifi',
                 'install_api_identity', 'install_bacnet', 'install_gateway_diagnostics', 'install_maintenance',
                 'install_network_config', 'install_package_updates', 'install_radio_firmware',
                 'install_viewer_renewal', 'install_web_helpers', 'install_wifi_recovery'):
        yield SERVICE / (name + '.sh'), 'gateway/pi-service/' + name + '.sh'
    yield WEB / 'static/vendor/esptool-bundle.js', 'gateway/pi-web/static/vendor/esptool-bundle.js'
    yield ROOT / 'deploy/gateway/install-native.sh', 'install.sh'


def node_files(nodes, revision):
    # Se empaqueta la misma copia que se verifica, sin depender de los binarios del árbol.
    with tempfile.TemporaryDirectory() as work:
        checked = Path(work) / 'nodes.tar.gz'
        with nodes.open('rb') as source:
            data = source.read(3 * 1024 * 1024 + 1)
        if len(data) > 3 * 1024 * 1024:
            raise ValueError('update_node_package_invalid')
        checked.write_bytes(data)
        version, digest = verify_node(ROOT, checked, revision)
        with tarfile.open(checked, mode='r:gz') as package:
            yield 'nodo-app.bin', package.extractfile('nodo-app.bin').read()
            yield 'nodo.bin', package.extractfile('nodo.bin').read()
        yield 'nodo-app.bin.sha256', digest.encode()
        yield 'nodo-app.bin.version', version.encode()
        yield 'nodo.bin.version', version.encode()


def build(destination, version, materials, nodes, revision):
    if not re.fullmatch(r'(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})', version):
        raise ValueError('install_bundle_version_invalid')
    verify_radio(ROOT)
    files = {'gateway/pi-service/' + name: data for name, data in node_files(nodes, revision)}
    files['firmware-release.pem'] = public_key_bytes()
    files['VERSION'] = (version + '\n').encode()
    if materials:
        data = load_bundle(materials, SERVICE / 'update-catalog.pub')
        with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as archive:
            if json.load(archive.extractfile('modulinkr-installation.json'))['version'] != version:
                raise ValueError('server_install_version_mismatch')
        files['install-material/server-install.tar.gz'] = data
        files['install-material/server-install.sig'] = (materials / 'server-install.sig').read_bytes()

    for path, name in sources():
        if name in files or path.is_symlink() or not path.is_file() or path.resolve() != path:
            raise ValueError(f'gateway_install_source_invalid {name}')
        files[name] = path
    vendor = files['gateway/pi-web/static/vendor/esptool-bundle.js']
    if sha256(vendor.read_bytes()).hexdigest() != 'ac4fab0d5613f4ee784f62b666c03d3d94572d5aa9f8c52ac6fb704208a2c911':
        raise ValueError('esptool_js_0_4_5_invalid')

    hashes = []
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        output = Path(directory) / 'gateway.tar.gz'
        with output.open('xb') as raw, gzip.GzipFile(filename='', fileobj=raw, mode='wb', mtime=0) as zipped:
            with tarfile.open(fileobj=zipped, mode='w', format=tarfile.USTAR_FORMAT) as archive:
                for name in [*sorted(files), 'SHA256SUMS']:
                    if name == 'SHA256SUMS':
                        content = ''.join(hashes).encode()
                    else:
                        source = files[name]
                        content = source.read_bytes() if isinstance(source, Path) else source
                        hashes.append(f'{sha256(content).hexdigest()}  {name}\n')
                    member = tarfile.TarInfo(name)
                    member.mode = 0o755 if name.endswith('.sh') else 0o644
                    member.size = len(content)
                    archive.addfile(member, io.BytesIO(content))
        destination.hardlink_to(output)
    with destination.open('rb') as stream:
        print(f'{file_digest(stream, "sha256").hexdigest()}  {destination.name}')


if __name__ == '__main__':
    parser = ArgumentParser()
    parser.add_argument('destination', type=Path)
    parser.add_argument('--version', required=True)
    parser.add_argument('--nodes', type=Path, required=True)
    parser.add_argument('--revision', required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--server-material', type=Path)
    group.add_argument('--gateway-only', action='store_true')
    args = parser.parse_args()
    build(args.destination, args.version, args.server_material, args.nodes, args.revision)
