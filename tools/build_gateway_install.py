"""Empaqueta el instalador nativo del Gateway para Debian y Ubuntu."""

from argparse import ArgumentParser
from hashlib import file_digest, sha256
import io
import json
import os
from pathlib import Path
import re
import subprocess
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

    build_packages(destination, version, files)


def build_packages(destination, version, files):
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination) as directory:
        root = Path(directory) / 'root'
        payload = root / 'usr/lib/modulinkr-gateway'
        control = root / 'DEBIAN/control'
        control.parent.mkdir(parents=True)
        hashes = []
        for name, source in sorted(files.items()):
            content = source.read_bytes() if isinstance(source, Path) else source
            target = payload / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            target.chmod(0o755 if name.endswith('.sh') else 0o644)
            hashes.append(f'{sha256(content).hexdigest()}  {name}\n')
        manifest = payload / 'SHA256SUMS'
        manifest.write_text(''.join(hashes))
        manifest.chmod(0o644)
        for folder in (root, *root.rglob('*')):
            if folder.is_dir():
                folder.chmod(0o755)

        # APT instala las dependencias. El alta se ejecuta después en una terminal privada.
        for arch in ('amd64', 'arm64'):
            control.write_text(f"""Package: modulinkr-gateway
Version: {version}
Architecture: {arch}
Section: net
Priority: optional
Maintainer: ModuLinkr <42628434+sloaiza86@users.noreply.github.com>
Depends: python3 (>= 3.11), python3-venv, python3-serial, python3-cryptography,
 network-manager, dnsmasq-base, nftables, iw, iproute2, python3-dbus,
 ca-certificates, openssh-client, sudo, curl, unzip, openssl, systemd, util-linux
Description: ModuLinkr Gateway installer for Debian and Ubuntu
""")
            control.chmod(0o644)
            output = Path(directory) / f'modulinkr-gateway_{version}_{arch}.deb'
            subprocess.run(['dpkg-deb', '--root-owner-group', '-Zxz', '-z1', '--build', root, output],
                           env={**os.environ, 'SOURCE_DATE_EPOCH': '0'}, check=True)
            (destination / output.name).hardlink_to(output)
            with output.open('rb') as stream:
                print(f'{file_digest(stream, "sha256").hexdigest()}  {output.name}')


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
