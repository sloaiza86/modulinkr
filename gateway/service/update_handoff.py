"""Selecciona el instalador del paquete ya autenticado por el trabajador del anfitrión."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

import update_catalog as catalog
from update_catalog import (DIGEST, RUNTIME_MANIFEST, UpdateError, canonical, engine_names, matched,
                            runtime_digest, runtime_header, write_bytes)
from update_space import SpaceRequired


def private(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise UpdateError('update_runtime_directory_untrusted')
    return path


def fingerprint(directory, names):
    files = {}
    for name in names:
        path = directory / name
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise UpdateError('update_runtime_file_untrusted')
        files[name] = path.read_bytes()
    return runtime_digest(files)


def checked(root, digest, names):
    if not matched(DIGEST, digest):
        raise UpdateError('update_runtime_invalid')
    directory = private(root / digest)
    if {p.name for p in directory.iterdir()} != set(names) or fingerprint(directory, names) != digest:
        raise UpdateError('update_runtime_mismatch')
    return directory


def member(archive, name, maximum):
    entry = archive.next()
    if (not entry or entry.name != name or not entry.isfile() or entry.sparse is not None
            or not 0 < entry.size <= maximum):
        raise UpdateError('update_runtime_invalid')
    return archive.extractfile(entry).read()


def prepare(archive, root, digest, names, component, mode):
    # La lista y el orden proceden del trabajador instalado. No se extraen rutas del paquete.
    with tempfile.TemporaryDirectory(dir=root) as work:
        candidate = Path(work) / digest
        candidate.mkdir(mode=0o700)
        for name in names:
            write_bytes(candidate / name, member(archive, 'installer/' + name, 1024 * 1024))
        checked(Path(work), digest, names)
        run(candidate, component, mode, 'probe')
        candidate.rename(root / digest)


def selection(root):
    path = root / 'selected.json'
    if not path.exists():
        return {'current': None, 'previous': None}
    private(root)
    if not stat.S_ISREG(path.lstat().st_mode):
        raise UpdateError('update_runtime_file_untrusted')
    record = json.loads(path.read_bytes())
    if (not catalog.layout(record, {'current', 'previous'})
            or any(v is not None and not matched(DIGEST, v) for v in record.values())):
        raise UpdateError('update_runtime_invalid')
    return record


def select(root, current, previous):
    write_bytes(root / 'selected.json', canonical(dict(current=current, previous=previous)))


@contextmanager
def installer(component, mode, state, artifact, package):
    """Solo acepta la copia privada que acaba de superar download_verified."""
    names = engine_names(component, mode)
    if package['asset'] != catalog.COMPONENTS[component][0]:
        raise UpdateError('update_package_changed')
    root = state / ('installer-' + component)
    before = selection(root)
    try:
        with tarfile.open(artifact, 'r:gz') as archive:
            header = runtime_header(component, member(archive, RUNTIME_MANIFEST, 512))
            if component == 'gateway' and mode == 'native':
                catalog.require_port_helper(header['port'])
            digest = header['engines'][mode]
            selected = None
            if digest != fingerprint(catalog.RUNTIME_DIRECTORY, names):
                root.mkdir(mode=0o700, exist_ok=True)
                private(root)
                if not (root / digest).exists():
                    prepare(archive, root, digest, names, component, mode)
                selected = checked(root, digest, names)
    except (OSError, tarfile.TarError, subprocess.SubprocessError) as error:
        raise UpdateError('update_runtime_invalid') from error

    current = digest if selected else None
    if current == before['current']:
        yield selected
        return
    select(root, current, before['current'])
    try:
        yield selected
    except BaseException:
        # Si se interrumpió la instalación, se necesita el mismo código para leer su diario.
        journal = state / ('transaction.json' if mode == 'compose' else f'pending-{component}/journal.json')
        if not journal.exists():
            select(root, before['current'], before['previous'])
        raise
    for entry in root.iterdir():
        if matched(DIGEST, entry.name) and entry.name not in (current, before['current']):
            shutil.rmtree(entry, ignore_errors=True)


def run(directory, component, mode, action, *, controller=None, artifact=None, package=None, progress=None, boot=False):
    request = dict(component=component, mode=mode, action=action, artifact=str(artifact), package=package, boot=boot)
    if controller:
        request.update(compose=controller.compose, state=str(controller.state))
    cmd = [sys.executable, '-IB', '-c', 'import sys; sys.path.insert(0,sys.argv[1]); '
           'from update_handoff import worker; worker()', str(directory)]
    # El trabajador conserva el bloqueo y la solicitud. El hijo importa solo la edición seleccionada.
    if action == 'probe':
        subprocess.run(cmd, input=canonical(request), check=True, timeout=30, stdout=subprocess.DEVNULL)
        return
    result = {}
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        child.stdin.write(canonical(request))
        child.stdin.close()
        for line in child.stdout:
            if line.startswith(b'installer:'):
                result = json.loads(line[10:])
                if progress and 'phase' in result:
                    progress(result['phase'])
    if child.returncode or 'result' not in result:
        if result.get('space'):
            raise SpaceRequired(**result['space'])
        raise UpdateError(result.get('error', 'update_install_failed'))
    return result['result']


def resume(directory, component, mode, artifact, package, *, controller=None, progress=None):
    run(directory, component, mode, 'install', controller=controller, artifact=artifact,
        package=package, progress=progress)


def recover(component, mode, state, *, controller=None, boot=False):
    root = state / ('installer-' + component)
    current = selection(root)['current'] if (controller or (state / ('pending-' + component) / 'journal.json').is_file()) else None
    if current:
        directory = checked(root, current, engine_names(component, mode))
        return run(directory, component, mode, 'recover', controller=controller, boot=boot)
    if controller:
        return controller.recover()
    from update_install import Transaction
    Transaction(component).restore(boot=boot)


def report(**fields):
    print('installer:' + canonical(fields).decode(), flush=True)


def worker():
    from update_install import Transaction, install_verified

    request = json.load(sys.stdin)
    component = request['component']
    compose = request['mode'] == 'compose'
    catalog.installer_policy(component)
    if component == 'gateway':
        from verify_viewer_build import validate_viewer_dist, verify_viewer_build
    if compose:
        from compose_update import ComposeUpdate
    if request['action'] == 'probe':
        return
    result = None
    try:
        if compose:
            controller = ComposeUpdate(component, request['compose'], request['state'])
        if request['action'] == 'recover':
            if compose:
                result = controller.recover()
            else:
                Transaction(component).restore(boot=request['boot'])
        elif request['action'] == 'install':
            artifact = Path(request['artifact'])
            if compose:
                controller.install_verified(artifact, request['package'], lambda phase: report(phase=phase))
            else:
                install_verified(component, artifact, request['package'])
        else:
            raise UpdateError('update_request_invalid')
    except UpdateError as error:
        report(error=str(error), space=getattr(error, 'space', None))
        raise SystemExit(1) from None
    report(result=result)
