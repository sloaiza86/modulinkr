"""Ejecuta la composición del Servidor en un anfitrión con Docker y Compose."""

import json
import os
import platform
from pathlib import Path
import re
import shutil

from bootstrap import ROOT, STATE, artifact_version, install_step, installation_owner, run, write_private

SOURCE = Path('/opt/modulinkr-container-source')
IMAGE_RECORD = Path('/opt/modulinkr-compose/server-image')


def prepared_image(compose):
    """Comprueba la imagen del paquete verificado antes de iniciar el Servidor."""
    try:
        IMAGE_RECORD.lstat()
    except FileNotFoundError:
        return False

    from install_compose_updates import checked_path
    record = checked_path(IMAGE_RECORD).read_text().split()
    architecture = {'aarch64': 'arm64', 'x86_64': 'amd64'}.get(platform.machine())
    if (len(record) != 4 or record[:3] != [artifact_version(), 'linux', architecture]
            or not re.fullmatch('sha256:[0-9a-f]{64}', record[3])):
        raise ValueError('bootstrap_image_incompatible')
    images = run([*compose, 'config', '--images'], cwd=SOURCE, timeout=30)
    if set(images.split()) != {'modulinkr/server:local'}:
        raise ValueError('bootstrap_image_incompatible')
    loaded = run(['docker', 'image', 'inspect', '--format', '{{.Os}} {{.Architecture}} {{.Id}}',
                  'modulinkr/server:local'], cwd=SOURCE, timeout=30)
    if loaded.split() != record[1:]:
        raise ValueError('bootstrap_image_incompatible')
    return True


def install_container(data):
    ownership = installation_owner(data)
    marker = STATE / 'compose-installation.json'
    if marker.exists():
        if json.loads(marker.read_text()) != ownership:
            raise ValueError('bootstrap_installation_conflict')
    else:
        if SOURCE.exists() or SOURCE.is_symlink():
            raise ValueError('bootstrap_existing_server_requires_link')
        write_private(marker, json.dumps(ownership))
    if not SOURCE.exists():
        candidate = SOURCE.with_suffix('.staging')
        if candidate.exists():
            shutil.rmtree(candidate)
        shutil.copytree(ROOT, candidate, symlinks=False)
        candidate.rename(SOURCE)
    if SOURCE.is_symlink() or SOURCE.stat().st_uid != 0 or SOURCE.stat().st_mode & 0o022:
        raise ValueError('bootstrap_directory_untrusted')

    environment = STATE / 'compose.env'
    if not environment.exists():
        variables = {name: os.environ[name] for name in ('MODULINKR_SERVER_BIND', 'MODULINKR_SERVER_IMAGE',
                                                        'MODULINKR_PUBLIC_TLS_PROBE_PORT')
                     if name in os.environ}
        if any(not re.fullmatch(r'[A-Za-z0-9_./:\[\]-]+', value) for value in variables.values()):
            raise ValueError('bootstrap_compose_environment_invalid')
        port = variables.get('MODULINKR_PUBLIC_TLS_PROBE_PORT')
        if port and (not re.fullmatch('[1-9][0-9]{3,4}', port) or int(port) > 65535
                     or int(port) < 1024 or int(port) in (2222, 8444, 8883, 8884, 8885)):
            raise ValueError('bootstrap_compose_environment_invalid')
        if data['mode'] == 'cohosted':
            variables['MODULINKR_COHOSTED'] = '1'
        write_private(environment, ''.join(f'{name}={value}\n' for name, value in variables.items()))
    compose_file = SOURCE / 'deploy/server/compose.yml'
    files = [compose_file]
    shared = 'MODULINKR_COHOSTED=1' in environment.read_text().splitlines()
    if shared != (data['mode'] == 'cohosted'):
        raise ValueError('bootstrap_installation_conflict')
    if shared:
        files.append(compose_file.with_name('compose.cohosted.yml'))
    if any(line.startswith('MODULINKR_PUBLIC_TLS_PROBE_PORT=') for line in environment.read_text().splitlines()):
        files.append(compose_file.with_name('compose.public-tls-probe.yml'))
    compose = ['docker', 'compose', '--project-directory', SOURCE / 'deploy/server',
               '--env-file', environment]
    for file in files:
        compose.extend(('-f', file))
    run(['docker', 'compose', 'version'], cwd=SOURCE, timeout=30)
    with install_step('container_image'):
        if not prepared_image(compose):
            run([*compose, 'build', 'entry'], cwd=SOURCE, timeout=1200)
        run([*compose, 'up', '-d', '--no-build', '--pull', 'never', 'entry'], cwd=SOURCE)
    job = [*compose, '--profile', 'bootstrap', 'run', '--rm', '--no-deps', '-T', 'bootstrap']
    payload = json.dumps({**data, 'version': artifact_version()})
    with install_step('data_services'):
        run([*job, 'prepare'], cwd=SOURCE, data=payload, timeout=300)
        run([*compose, 'up', '-d', 'database', 'authority'], cwd=SOURCE)
        run([*job, 'database-initialize'], cwd=SOURCE, timeout=180)
    with install_step('keycloak'):
        run([*compose, 'up', '--wait', '--wait-timeout', '1200', 'identity'], cwd=SOURCE, timeout=1230)
    with install_step('container_services'):
        result = json.loads(run([*job, 'complete'], cwd=SOURCE, data=payload, timeout=600))
        run([*compose, 'up', '--wait', '--wait-timeout', '120', 'proxy', 'broker', 'api', 'alarms', 'external-mcp',
             'mcp-registration', 'external-mqtt', 'query-access', 'monitor', 'consumer', 'maintenance', 'tls-renewal'], cwd=SOURCE)
    with install_step('container_services'):
        run(['apt-get', 'install', '-y', 'python3-venv'], cwd=SOURCE, timeout=600)
        updates = ['python3', '-I', SOURCE / 'deploy/install_compose_updates.py', 'server']
        for file in files:
            updates.extend(('--compose-file', file))
        run([*updates, '--env-file', environment], cwd=SOURCE, timeout=900)
    return result
