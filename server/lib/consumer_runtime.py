"""Instala el código ejecutable del consumidor bajo control de root."""
import argparse
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile


MARKER = '.modulinkr-root-distribution'


def protected(path, owner=0):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return info.st_uid == owner and not stat.S_ISLNK(info.st_mode) and not info.st_mode & 0o022


def ensure_parent(path, owner, *, create=True):
    for parent in (*reversed(path.parents), path):
        if create and not parent.exists() and parent != Path('/'):
            parent.mkdir(mode=0o755)
        if not protected(parent, owner) or not parent.is_dir():
            raise ValueError('consumer_install_parent_untrusted')


def source_files(source):
    files = {path.name: path for path in (source / 'consumer').glob('*.py')}
    if 'consumer_service.py' not in files:
        raise ValueError('consumer_install_source_missing')
    shared = source.parent / 'gateway'
    for name in ('node_locations.py', 'modbus_command.py'):
        files[name] = shared / 'pi-service' / name
    resources = source / 'host_resources.py'
    files['host_resources.py'] = resources if resources.exists() else shared / 'pi-web' / 'host_resources.py'
    return files


def build_venv(path):
    subprocess.run(['/usr/bin/python3', '-I', '-m', 'venv', str(path)], cwd='/', check=True)
    subprocess.run([str(path / 'bin/python3'), '-I', '-m', 'pip', 'install',
                    'paho-mqtt>=2.1,<3', 'psycopg2-binary', 'cryptography>=44,<51'], cwd='/', check=True)


def install_distribution(source, target, *, check_only=False, owner=0, check_parent=ensure_parent, build=build_venv):
    if not target.is_absolute() or '..' in target.parts or target == Path('/'):
        raise ValueError('consumer_install_target_invalid')
    check_parent(target.parent, owner, create=not check_only)
    marker = target / MARKER
    if protected(target, owner) and target.is_dir() and protected(marker, owner) and marker.is_file():
        link = target / '.venv'
        if (not link.is_symlink() or link.lstat().st_uid != owner
                or link.readlink().parent != target.parent or not link.readlink().name.startswith('.modulinkr-venv.')
                or not protected(link.readlink(), owner)):
            raise ValueError('consumer_runtime_untrusted')
        return
    if check_only:
        raise ValueError('consumer_distribution_install_required')
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ValueError('consumer_install_target_invalid')
    files = source_files(source)
    release = Path(tempfile.mkdtemp(prefix='.modulinkr-venv.', dir=target.parent))
    staged = Path(tempfile.mkdtemp(prefix='.modulinkr-code.', dir=target.parent))
    previous = None
    try:
        build(release)
        for name, path in files.items():
            destination = staged / name
            shutil.copyfile(path, destination)
            destination.chmod(0o644)
        (staged / '.venv').symlink_to(release, target_is_directory=True)
        (staged / MARKER).write_text('1\n')
        release.chmod(0o755)
        staged.chmod(0o755)
        if target.exists():
            # La copia histórica queda fuera de las rutas de importación del servicio.
            previous = Path(tempfile.mkdtemp(prefix='.modulinkr-previous.', dir=target.parent)) / 'consumer'
            target.rename(previous)
        try:
            staged.rename(target)
        except OSError:
            if previous:
                previous.rename(target)
            raise
    except BaseException:
        shutil.rmtree(staged, ignore_errors=True)
        shutil.rmtree(release, ignore_errors=True)
        raise
    if previous:
        print('consumer_previous_distribution=' + str(previous))


if __name__ == '__main__':
    os.umask(0o022)
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    install_distribution(args.source, args.target, check_only=args.check)
