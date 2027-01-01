"""Empaqueta versiones y firma el catálogo que utilizan la VM y el Gateway."""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / 'gateway/service'
WEB = ROOT / 'gateway/web'
sys.path[:0] = [str(SERVICE), str(WEB)]
from verify_viewer_build import ViewerBuildError, validate_viewer_dist
from installer_server import REGISTRATION_FILES
from update_catalog import (CATALOG_NAME, COMPONENTS, MAX_AGE, REPOSITORY, TAG, canonical, engine_names,
                            RUNTIME_MANIFEST, package_matches, runtime_manifest, validate_catalog, verify_catalog, version_number)


def compose_paths(component):
    deployment = ROOT / 'deploy' / component
    paths = [(deployment / name, 'compose/' + name) for name in ('compose.yml', 'compose.updates.yml')]
    if component == 'gateway':
        paths.append((deployment / 'compose.ai-origin.yml', 'compose/compose.ai-origin.yml'))
        paths.append((deployment / 'container-entrypoint.sh', 'compose/container-entrypoint.sh'))
    else:
        paths.append((deployment / 'container_runtime.py', 'container_runtime.py'))
    return paths


def viewer_assets(directory):
    if not (directory / 'index.html').is_file():
        raise ValueError('update_viewer_build_missing')
    assets = []
    for file in directory.rglob('*'):
        parts = file.relative_to(directory).parts
        if not file.is_file() or file.suffix == '.map' or file.name == 'bench-bar.js':
            continue
        if any(part.startswith('.') or part in {'vendor', '__pycache__'} for part in parts):
            continue
        original = re.sub(r' [0-9]+(?=\.[^.]+$)', '', file.name)
        if original != file.name and file.with_name(original).is_file():
            raise ValueError(f'update_viewer_copy_detected {file.name}')
        assets.append(file)
    try:
        validate_viewer_dist(directory)
    except ViewerBuildError as error:
        raise ValueError(str(error)) from error
    return assets


def release_paths(component):
    if component == 'gateway':
        paths = {path: 'service/' + path.name for path in SERVICE.glob('*.py')
                 if path.name not in {'installer_gateway.py', 'installer_server.py', 'update_handoff.py',
                                      'compose_update.py', 'compose_update_worker.py', 'update_install.py'}}
        paths[SERVICE / 'rak_policy.json'] = 'service/rak_policy.json'
        paths[ROOT / 'shared/backup/archive.py'] = 'service/backup_archive.py'
        paths[ROOT / 'server/consumer/durable_queue.py'] = 'service/durable_queue.py'
        paths[ROOT / 'server/api/node_replacement_ticket.py'] = 'service/node_replacement_ticket.py'
        paths.update({path: 'web/' + path.name for path in WEB.glob('*.py')})
        paths[WEB / 'firmware-attempts.es.json'] = 'web/firmware-attempts.es.json'
        paths[WEB / 'static/rak-onboarding.js'] = 'web/static/rak-onboarding.js'
        for file in (WEB / 'static/locales').glob('*.json'):
            if file.is_file() and not file.name.startswith('.'):
                paths[file] = 'web/static/locales/' + file.name
        for file in viewer_assets(WEB / 'frontend/dist'):
            paths[file] = 'web/' + file.relative_to(WEB).as_posix()
    else:
        server = ROOT / 'server'
        paths = {path: 'api/' + path.name for path in (server / 'api').glob('*.py')}
        paths.update({server / name: name for name in sorted(REGISTRATION_FILES)})
        paths.update({path: 'consumer/' + path.name for path in (server / 'consumer').glob('*.py')})
        paths[server / 'api/user-profile-labels.es.json'] = 'api/user-profile-labels.es.json'
        for sql in ('query_access.sql', 'mcp_access.sql'):
            paths[server / 'api' / sql] = 'api/' + sql
        for module, unit in (('api', 'modulinkr-api.service'),
                             ('api', 'modulinkr-alarms.service'),
                             ('api', 'modulinkr-external-mcp.service'),
                             ('api', 'modulinkr-mcp-registration.service'),
                             ('api', 'modulinkr-external-mqtt.service'), ('api', 'modulinkr-query-access.service'),
                             ('consumer', 'modulinkr-monitor.service')):
            paths[server / module / 'systemd' / unit] = 'systemd/' + unit
        paths[SERVICE / 'modbus_command.py'] = 'consumer/modbus_command.py'
        paths[WEB / 'host_resources.py'] = 'consumer/host_resources.py'
        paths[SERVICE / 'update_catalog.py'] = 'update_catalog.py'
        paths[SERVICE / 'setup_tls.py'] = 'setup_tls.py'
        paths[SERVICE / 'certificate_root_transition.py'] = 'certificate_root_transition.py'
        paths[ROOT / 'deploy/server/renew_certificate.py'] = 'renew_certificate.py'
        paths[ROOT / 'deploy/server/backup_restore.py'] = 'server-backup/backup_restore.py'
        paths[ROOT / 'deploy/server/server_backup_capture.py'] = 'server-backup/server_backup_capture.py'
        renewal_unit = 'modulinkr-server-tls-renewal.service'
        paths[server / 'api/systemd' / renewal_unit] = 'systemd/' + renewal_unit
        paths[server / 'db/apply_migrations.sh'] = 'db/apply_migrations.sh'
        paths.update({path: 'db/migrations/' + path.name for path in (server / 'db/migrations').glob('*.sql')})
        paths[SERVICE / 'node_locations.py'] = 'node_locations.py'
        paths = [*paths.items(), (SERVICE / 'node_locations.py', 'consumer/node_locations.py')]
        return paths + compose_paths(component)
    return [*paths.items(), *compose_paths(component)]


def package(directory, component):
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / COMPONENTS[component][0]
    if component == 'radio':
        import radio_package
        image = SERVICE / 'lora-radio.bin'
        record = radio_package.distribution_record(ROOT, image)
        radio_package.verify_distribution(ROOT, image, record)
        shutil.copyfile(image, destination)
        shutil.copyfile(record, directory / radio_package.PACKAGE_RECORD)
        radio_package.verify_distribution(ROOT, destination, directory / radio_package.PACKAGE_RECORD)
        return
    if component == 'nodes':
        from node_package import verify_distribution
        verify_distribution(ROOT)
        paths = [(SERVICE / name, name) for name in ('nodo-app.bin', 'nodo.bin')]
    else:
        from update_install import permitted_file
        paths = sorted(release_paths(component), key=lambda item: item[1])
        # Los dos modos comparten el mismo paquete y los módulos comunes se incluyen una sola vez.
        paths[:0] = [(SERVICE / name, 'installer/' + name) for name in engine_names(component, 'compose')]
        for _, name in paths:
            if (not permitted_file(component, name)
                    or re.search(r'\.(?:orig|bak|backup|old|rej|save|sw[op]|tmp)(?:\.|$)', name, re.I)):
                raise ValueError(f'update_path_invalid {name}')
    with tarfile.open(destination, 'w:gz', format=tarfile.USTAR_FORMAT) as archive:
        if component in ('gateway', 'server'):
            # El trabajador puede comprobar el instalador antes de abrir el contenido del producto.
            content = runtime_manifest(component, ROOT)
            marker = tarfile.TarInfo(RUNTIME_MANIFEST)
            marker.size = len(content)
            archive.addfile(marker, io.BytesIO(content))
        for source, relative in paths:
            if source.is_symlink() or not source.is_file():
                raise ValueError(f'update_source_invalid {source}')
            info = archive.gettarinfo(source, arcname=relative)
            info.uid = info.gid = 0
            info.uname = info.gname = ''
            info.mode = 0o644
            with source.open('rb') as stream:
                archive.addfile(info, stream)


def previous_release(public_key):
    result = subprocess.run(['gh', 'api', f'/repos/{REPOSITORY}/releases?per_page=100'],
                            check=True, capture_output=True)
    for release in json.loads(result.stdout):
        if release['draft'] or release['prerelease'] or not TAG.fullmatch(release['tag_name']):
            continue
        if any(entry['name'] == CATALOG_NAME for entry in release['assets']):
            with tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / CATALOG_NAME
                subprocess.run(['gh', 'release', 'download', release['tag_name'], '--repo', REPOSITORY,
                                '--pattern', CATALOG_NAME, '--output', str(path)], check=True)
                catalog = verify_catalog(path.read_bytes(), public_key, allow_expired=True)
                if catalog.data['tag'] != release['tag_name']:
                    raise ValueError('update_previous_tag_mismatch')
                return catalog.data
    return None


def reuse_radio(directory, tag, package):
    """Se recupera el binario de su publicación original sin cambiar su identidad."""
    import radio_package
    if not package or package['tag'] != tag:
        raise ValueError('update_radio_origin_mismatch')
    # Se comparan también las bajas y altas. La cabecera retirada de la 1.0.0
    # no se incluía en ninguna unidad de compilación de la radio.
    inputs = [radio_package.RADIO / name for name in ('platformio.ini', 'src', 'include', 'lib')]
    inputs.extend(p for p in radio_package.inputs(ROOT) if p.parts[0] == 'shared')
    changes = subprocess.check_output(
        ['git', 'diff', '--name-status', '--no-renames', package['commit'], 'HEAD', '--', *inputs],
        cwd=ROOT, text=True).splitlines()
    if changes and not (tag == 'v1.0.0' and changes == ['D\tgateway/lora-radio/src/oled_symbol.h']):
        raise ValueError('update_radio_sources_changed')
    image = directory / package['asset']
    subprocess.run(['gh', 'release', 'download', tag, '--repo', REPOSITORY, '--pattern', image.name,
                    '--output', str(image)], check=True)
    if not package_matches(image, package):
        raise ValueError('update_radio_image_mismatch')
    record = directory / radio_package.PACKAGE_RECORD
    record.write_bytes(canonical(radio_package.manifest(ROOT, image)))
    if radio_package.verify_distribution(ROOT, image, record) != package['version']:
        raise ValueError('update_radio_version_mismatch')


def sign(directory, tag, commit, metadata, public_key, signing_key, radio_record=None, *, bench=False):
    if not TAG.fullmatch(tag):
        raise ValueError('update_release_tag_invalid')
    key_path = signing_key.resolve(strict=True)
    if key_path.is_relative_to(ROOT) or key_path.stat().st_mode & 0o077:
        raise ValueError('update_catalog_private_key_path_invalid')
    private_key = load_pem_private_key(key_path.read_bytes(), password=None)
    if not isinstance(private_key, Ed25519PrivateKey):
        raise ValueError('update_catalog_private_key_invalid')
    if bench and (not re.fullmatch(r'v\d+\.\d+\.\d+-bench-[a-z0-9-]+', tag)
                  or not isinstance(metadata, dict) or metadata.keys() != {'gateway', 'server'}):
        raise ValueError('update_bench_catalog_invalid')
    previous = None if bench else previous_release(public_key)
    if not isinstance(metadata, dict) or not metadata.keys() <= COMPONENTS.keys() or not (metadata or previous):
        raise ValueError('update_release_components_invalid')
    packages = previous['packages'].copy() if previous else {}
    for component, details in metadata.items():
        if 'reuse' in details:
            if component != 'radio' or details.keys() != {'reuse'} or details['reuse'] == tag:
                raise ValueError('update_reuse_invalid')
            reuse_radio(directory, details['reuse'], packages.get(component))
            continue
        asset, _, target = COMPONENTS[component]
        path = directory / asset
        if component in {'gateway', 'server'}:
            version = details.get('version') or tag[1:].split('-', 1)[0]
        elif component == 'radio':
            import radio_package
            version = radio_package.verify_distribution(
                ROOT, path, radio_record or directory / radio_package.PACKAGE_RECORD)
        else:
            from node_package import verify_package
            version, application_digest = verify_package(ROOT, path, commit)
        old = packages.get(component)
        if not version_number(version) or old and version_number(version) <= version_number(old['version']):
            raise ValueError(f'update_release_version_invalid {component}')
        with path.open('rb') as stream:
            packages[component] = {'version': version, 'commit': commit, 'target': target, 'tag': tag,
                                   'asset': asset, 'size': path.stat().st_size,
                                   'sha256': hashlib.file_digest(stream, 'sha256').hexdigest(),
                                   'requires': details['requires'], 'notes': details['notes']}
        if component == 'nodes':
            packages[component]['application_sha256'] = application_digest
        if component == 'gateway':
            with tarfile.open(path, 'r:gz') as archive:
                entries = archive.getmembers()
                if any(not entry.isfile() or entry.sparse is not None for entry in entries):
                    raise ValueError('update_archive_invalid')
                packages[component].update(unpacked_size=sum(entry.size for entry in entries), file_count=len(entries))
    now = int(time.time())
    sequence = max(now, previous['sequence'] + 1) if previous else now
    schema = 2 if 'unpacked_size' in packages.get('gateway', {}) else 1
    value = validate_catalog({'schema': schema, 'repository': REPOSITORY, 'tag': tag, 'sequence': sequence,
                              'published_at': now, 'expires_at': now + MAX_AGE, 'packages': packages})
    payload = canonical(value)
    envelope = canonical({'payload': base64.b64encode(payload).decode(),
                          'signature': base64.b64encode(private_key.sign(payload)).decode()})
    verify_catalog(envelope, public_key)
    (directory / CATALOG_NAME).write_bytes(envelope)


def verify_viewer_package(directory, reference, commit):
    """Coteja la revisión firmada y todos los archivos del visor con la compilación revisada."""
    catalog = verify_catalog((directory / CATALOG_NAME).read_bytes(), SERVICE / 'update-catalog.pub')
    package = catalog.data['packages'].get('gateway')
    if not package or package['commit'] != commit:
        raise ValueError('update_viewer_revision_mismatch')
    archive = directory / package['asset']
    if not package_matches(archive, package):
        raise ValueError('update_viewer_archive_mismatch')
    prefix = 'web/frontend/dist/'
    expected = {prefix + path.relative_to(reference).as_posix(): path for path in viewer_assets(reference)}
    count = len(expected)
    with tarfile.open(archive, 'r:gz') as stream:
        for member in stream:
            if not member.name.startswith(prefix):
                continue
            path = expected.pop(member.name, None)
            if path is None or not member.isfile() or member.size != path.stat().st_size:
                raise ValueError(f'update_viewer_file_mismatch {member.name}')
            with stream.extractfile(member) as content, path.open('rb') as original:
                if hashlib.file_digest(content, 'sha256').digest() != hashlib.file_digest(original, 'sha256').digest():
                    raise ValueError(f'update_viewer_file_mismatch {member.name}')
    if expected:
        raise ValueError(f'update_viewer_file_missing {min(expected)}')
    return count


def main():
    parser = argparse.ArgumentParser()
    subcommands = parser.add_subparsers(dest='command', required=True)
    packages = subcommands.add_parser('package')
    packages.add_argument('directory', type=Path)
    packages.add_argument('components', nargs='+', choices=COMPONENTS)
    viewer = subcommands.add_parser('verify-viewer')
    viewer.add_argument('directory', type=Path)
    viewer.add_argument('reference', type=Path)
    viewer.add_argument('commit')
    catalog = subcommands.add_parser('sign')
    catalog.add_argument('directory', type=Path)
    catalog.add_argument('tag')
    catalog.add_argument('commit')
    catalog.add_argument('metadata', type=Path)
    catalog.add_argument('public_key', type=Path)
    catalog.add_argument('signing_key', type=Path)
    catalog.add_argument('--radio-record', type=Path)
    catalog.add_argument('--bench', action='store_true')
    args = parser.parse_args()
    if args.command == 'verify-viewer':
        count = verify_viewer_package(args.directory, args.reference, args.commit)
        print(f'viewer_package commit={args.commit} files={count}')
    elif args.command == 'package':
        for component in args.components:
            package(args.directory, component)
    else:
        sign(args.directory, args.tag, args.commit, json.loads(args.metadata.read_bytes()),
             args.public_key, args.signing_key, args.radio_record, bench=args.bench)


if __name__ == '__main__':
    main()
