"""Construye el paquete de instalación separado de los paquetes de actualización."""

from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import io
import json
import gzip
import re
import sys
import tarfile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / 'gateway/service'), str(ROOT / 'gateway/web')]
from setup_bundle import BUNDLE_DOMAIN, BOOTSTRAP, load_bundle
from setup_state import SetupError


def install_source(relative):
    for part in relative.parts:
        if (part in {'__pycache__', 'tests', 'embedded_validation', 'META-INF'}
                or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', part)
                or re.search(r'\.(?:orig|bak|backup|old|rej|save|sw[op]|tmp)(?:\.|$)', part, re.I)):
            return False
    return True


def contents():
    roots = (
        ('server', ('.py', '.sh', '.sql', '.json', '.service', '.timer', '.java')),
        ('deploy/server', ('.py', '.sh', '.yml', '.conf', '.json')),
    )
    for name, suffixes in roots:
        for path in (ROOT / name).rglob('*'):
            relative = path.relative_to(ROOT)
            if path.suffix in suffixes and install_source(relative) and not path.is_symlink() and path.is_file():
                yield path, relative.as_posix()
    # Solo se necesitan las dos listas de dependencias y los dos proveedores registrados de Keycloak.
    includes = (
        'server/requirements-mcp.txt', 'server/api/requirements.txt',
        'server/keycloak/embedded/resources/META-INF/services/org.keycloak.email.EmailTemplateProviderFactory',
        'server/keycloak/embedded/resources/META-INF/services/org.keycloak.forms.login.LoginFormsProviderFactory',
        'deploy/server/Dockerfile', 'deploy/install_compose_updates.py', 'tools/install_package_updates.sh',
        'tools/install_update_runtime.py',
        'gateway/service/compose_update.py', 'gateway/service/compose_update_worker.py',
        'gateway/service/install_package_updates.sh',
        'gateway/service/set_lora_port.sh',
        'gateway/service/installer_gateway.py', 'gateway/service/installer_server.py',
        'gateway/service/update_handoff.py', 'gateway/service/update_catalog.py', 'gateway/service/update_install.py',
        'gateway/service/update_space.py', 'gateway/service/verify_viewer_build.py',
        'gateway/service/node_locations.py', 'gateway/service/modbus_command.py',
        'gateway/service/setup_tls.py', 'gateway/service/certificate_root_transition.py',
        '.dockerignore', 'gateway/service/update-catalog.pub', 'gateway/web/host_resources.py',
        'shared/backup/equipment_registry_command.py', 'shared/backup/equipment_registry_custody.py',
    )
    for name in includes:
        yield ROOT / name, name
    for path in (ROOT / 'gateway/service/systemd').glob('*.service'):
        relative = path.relative_to(ROOT)
        if install_source(relative):
            yield path, relative.as_posix()


def build(output, version):
    if not re.fullmatch(r'(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})', version):
        raise ValueError('install_bundle_version_invalid')
    output.parent.mkdir(parents=True, exist_ok=True)
    paths = dict((name, path) for path, name in contents())
    if BOOTSTRAP not in paths:
        raise ValueError('install_bundle_entrypoint_missing')
    with output.open('xb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', filename='', mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w', format=tarfile.USTAR_FORMAT) as bundle:
            metadata = json.dumps({'schema': 1, 'version': version, 'architectures': ['amd64', 'arm64']},
                                  separators=(',', ':'), sort_keys=True).encode()
            # El contexto de Compose se construye a partir del mismo paquete que la instalación nativa.
            for name, payload in (('modulinkr-installation.json', metadata), ('VERSION', (version + '\n').encode())):
                member = tarfile.TarInfo(name)
                member.size = len(payload)
                bundle.addfile(member, io.BytesIO(payload))
            for name, path in sorted(paths.items()):
                if path.is_symlink() or not path.is_file():
                    raise ValueError('install_bundle_source_invalid')
                member = bundle.gettarinfo(str(path), arcname=name)
                member.uid = member.gid = member.mtime = 0
                member.uname = member.gname = ''
                member.mode = 0o644
                with path.open('rb') as stream:
                    bundle.addfile(member, stream)


def sign(bundle, key, destination):
    key = key.resolve(strict=True)
    if key.is_relative_to(ROOT) or key.stat().st_mode & 0o077:
        raise ValueError('install_signing_key_path_invalid')
    private = load_pem_private_key(key.read_bytes(), password=None)
    if not isinstance(private, Ed25519PrivateKey):
        raise ValueError('install_signing_key_invalid')
    with bundle.open('rb') as contents, destination.open('xb') as signature:
        signature.write(private.sign(BUNDLE_DOMAIN + sha256(contents.read()).digest()))


def main():
    parser = ArgumentParser()
    actions = parser.add_subparsers(dest='action', required=True)
    create = actions.add_parser('build')
    create.add_argument('destination', type=Path)
    create.add_argument('--version', required=True)
    auth = actions.add_parser('sign')
    auth.add_argument('bundle', type=Path)
    auth.add_argument('signing_key', type=Path)
    auth.add_argument('destination', type=Path)
    verify = actions.add_parser('verify')
    verify.add_argument('directory', type=Path)
    verify.add_argument('public_key', type=Path)
    args = parser.parse_args()
    if args.action == 'build':
        build(args.destination, args.version)
    elif args.action == 'sign':
        sign(args.bundle, args.signing_key, args.destination)
    else:
        try:
            load_bundle(args.directory, args.public_key)
        except SetupError as error:
            raise SystemExit(str(error)) from None


if __name__ == '__main__':
    main()
