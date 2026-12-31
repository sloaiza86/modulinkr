"""Instala los archivos de ejecución sin incorporar entornos ni datos del origen."""

import os
from contextlib import ExitStack
from pathlib import Path
import shutil
import stat
import sys
import tempfile


SOURCE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
DIRECTORY_FLAGS = SOURCE_FLAGS | os.O_DIRECTORY
NODE_FILES = ('nodo-app.bin', 'nodo-app.bin.sha256', 'nodo-app.bin.version', 'nodo.bin', 'nodo.bin.version')
RETIRED_ASSISTANT_MODULES = {
    'aiapi.py', 'modbus_ai_catalog.py', 'modbus_ai_contract.py',
    'assistant_alternate_profile.py', 'assistant_catalog.py', 'assistant_document_index.py',
    'assistant_documents.py', 'assistant_engine.py', 'assistant_inventory.py',
    'assistant_map_documents.py', 'assistant_map_registry.py', 'assistant_pdf_layout.py',
    'assistant_pdf_signals.py', 'assistant_research.py', 'assistant_table_windows.py',
    'assistant_tables.py',
}
RETIRED_VIEWER_FILES = (
    'index.html', 'login.html', 'app.js', 'components.js', 'identity.js',
    'quarantine.js', 'network-state.js', 'supervision.js', 'style.css',
)


def require_destination(directory):
    directory.mkdir(mode=0o755, exist_ok=True)
    metadata = directory.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o022:
        raise ValueError(f'runtime_directory_unsafe {directory}')


def copy_file(source, target, source_directory=None):
    mode = 0o755 if source.suffix == '.sh' else 0o644
    descriptor = os.open(source, SOURCE_FLAGS, dir_fd=source_directory)
    with os.fdopen(descriptor, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(f'runtime_source_invalid {source}')
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as output:
            temporary = Path(output.name)
            try:
                shutil.copyfileobj(stream, output)
                os.fchmod(output.fileno(), mode)
                output.flush()
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)


def copy_tree(source, target, source_directory=None, *, excluded=()):
    require_destination(target)
    descriptor = os.open(source, DIRECTORY_FLAGS, dir_fd=source_directory)
    try:
        with os.scandir(descriptor) as entries:
            for entry in entries:
                if entry.name.startswith('.') or entry.name == '__pycache__' or entry.name in excluded:
                    continue
                path = Path(entry.name)
                if entry.is_dir(follow_symlinks=False):
                    copy_tree(path, target / path, descriptor, excluded=excluded)
                else:
                    copy_file(path, target / path, descriptor)
    finally:
        os.close(descriptor)


def copy_static_resources(source, destination, *, vendor_only=False):
    # La copia de desarrollo puede conservar bibliotecas de la interfaz anterior.
    require_destination(destination)
    with ExitStack() as opened:
        root = os.open(source, DIRECTORY_FLAGS)
        opened.callback(os.close, root)
        static = os.open('static', DIRECTORY_FLAGS, dir_fd=root)
        opened.callback(os.close, static)
        if not vendor_only:
            copy_file(Path('rak-onboarding.js'), destination / 'rak-onboarding.js', static)
            if 'locales' in os.listdir(static):
                locales = os.open('locales', DIRECTORY_FLAGS, dir_fd=static)
                opened.callback(os.close, locales)
                require_destination(destination / 'locales')
                for name in os.listdir(locales):
                    if name.endswith('.json') and not name.startswith('.'):
                        copy_file(Path(name), destination / 'locales' / name, locales)
            if 'vendor' not in os.listdir(static):
                return
            destination = destination / 'vendor'
            require_destination(destination)
        vendor = os.open('vendor', DIRECTORY_FLAGS, dir_fd=static)
        opened.callback(os.close, vendor)
        tool = Path('esptool-bundle.js')
        if vendor_only or tool.name in os.listdir(vendor):
            copy_file(tool, destination / tool, vendor)


def install_vendor(staging, destination):
    copy_static_resources(staging, destination, vendor_only=True)


def copy_modules(source, target, resources=(), excluded=()):
    require_destination(target)
    for entry in source.iterdir():
        if entry.name in excluded:
            continue
        if (not entry.name.startswith('.') and entry.suffix in {'.py', '.sh'}) or entry.name in resources:
            copy_file(entry, target / entry.name)


def verify_images(source, stage):
    root = source.parents[1]
    sys.path[:0] = [str(source), str(source.parent / 'pi-web'), str(root / 'tools')]
    try:
        from firmware_images import verify_node_pair
        sources = None
        if (root / 'nodo/src/main.cpp').is_file():
            from node_package import source_digest
            sources = source_digest(root)
        return verify_node_pair(stage, sources=sources)
    finally:
        del sys.path[:3]


def install_node_images(source, destination):
    if not any(os.path.lexists(source / name) for name in NODE_FILES):
        return
    # Solo se publican los archivos comprobados, aunque el origen cambie durante la instalación.
    with tempfile.TemporaryDirectory(dir=destination) as directory:
        stage = Path(directory)
        for name in NODE_FILES:
            copy_file(source / name, stage / name)
        version, digest = verify_images(source, stage)
        installed = []
        try:
            for name in NODE_FILES:
                if os.path.lexists(destination / name):
                    os.link(destination / name, stage / (name + '.previous'), follow_symlinks=False)
                os.replace(stage / name, destination / name)
                installed.append(name)
        except OSError:
            for name in reversed(installed):
                previous = stage / (name + '.previous')
                if os.path.lexists(previous):
                    os.replace(previous, destination / name)
                else:
                    (destination / name).unlink()
            raise
        print(f'node_package version={version} application_sha256={digest}')


def install(source, destination, web_distribution):
    if web_distribution:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        try:
            from verify_viewer_build import validate_viewer_dist
            validate_viewer_dist(web_distribution)
        finally:
            sys.path.pop(0)
    require_destination(destination)
    install_node_images(source, destination)
    service_resources = {'bacnet-requirements.txt', 'lora-radio.bin', 'rak_policy.json'}
    copy_modules(source, destination, service_resources)
    archive = source.parents[1] / 'shared' / 'backup' / 'archive.py'
    if archive.is_file():
        copy_file(archive, destination / 'backup_archive.py')
    inbox = source.parents[1] / 'server' / 'consumer' / 'durable_queue.py'
    if inbox.is_file():
        copy_file(inbox, destination / inbox.name)
    ticket = source.parents[1] / 'server' / 'api' / 'node_replacement_ticket.py'
    if ticket.is_file():
        copy_file(ticket, destination / 'node_replacement_ticket.py')
    web_source, web_target = source.parent / 'pi-web', destination.parent / 'pi-web'
    require_destination(web_target)
    copy_file(web_source / 'firmwaremeta.py', web_target / 'firmwaremeta.py')
    if web_distribution:
        copy_modules(web_source, web_target, {'firmware-attempts.es.json'}, RETIRED_ASSISTANT_MODULES)
        copy_static_resources(web_source, web_target / 'static')
        relative = web_distribution.relative_to(web_source)
        if relative != Path('frontend/dist'):
            raise ValueError('runtime_web_distribution_invalid')
        require_destination(web_target / relative.parent)
        copy_tree(web_distribution, web_target / relative, excluded={'bench-bar.js'})
        for name in RETIRED_VIEWER_FILES:
            (web_target / 'static' / name).unlink(missing_ok=True)
        (web_target / relative / 'bench-bar.js').unlink(missing_ok=True)
        cache = web_target / '__pycache__'
        for name in RETIRED_ASSISTANT_MODULES:
            module = web_target / name
            module.unlink(missing_ok=True)
            module.with_suffix('.pyc').unlink(missing_ok=True)
            if cache.is_dir() and not cache.is_symlink():
                for cached in cache.glob(module.stem + '.*.pyc'):
                    cached.unlink()
        assets = web_target / relative / 'assets'
        if assets.is_dir():
            require_destination(assets)
            for chunk in assets.glob('*.js'):
                if chunk.is_symlink() or not chunk.is_file():
                    continue
                contents = chunk.read_bytes()
                if b'/api/ai/sessions' in contents or b'/api/ia/modbus/' in contents:
                    for suffix in ('', '.gz', '.map', '.map.gz'):
                        (assets / (chunk.name + suffix)).unlink(missing_ok=True)


if __name__ == '__main__':
    os.umask(0o022)
    install(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]) if sys.argv[3] else None)
