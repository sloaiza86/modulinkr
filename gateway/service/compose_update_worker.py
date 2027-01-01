"""Ofrece al visor un socket local para actualizaciones firmadas de Compose."""

import argparse
from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import shutil
import socketserver
import stat
import subprocess
import tempfile
import threading
import time

import httpx

import update_handoff
from compose_update import ComposeUpdate
from update_catalog import (CATALOG_LIMIT, CATALOG_NAME, DIGEST, UpdateError, canonical, download_verified,
                            check_install_minute, matched, package_stamp, valid_worker_request, verify_catalog, write_bytes)
from update_install import safe_target
from update_space import SpaceRequired


MAX_REQUEST = 256
READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
UPDATE_ROOT = Path('/var/lib/modulinkr-compose-updates')
CHECK_REQUIREMENTS = '''
import json, sys
sys.path[:0] = ['/opt/modulinkr/web', '/opt/modulinkr/service']
import update_gateway
from update_catalog import unsatisfied
raise SystemExit(bool(unsatisfied({'requires': json.loads(sys.argv[1])}, update_gateway.installed_versions())))
'''


def read_json(path):
    try:
        with path.open('rb') as stream:
            raw = stream.read(16385)
        value = json.loads(raw) if len(raw) <= 16384 else None
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


@contextmanager
def directory_parts(root, *parts):
    descriptors = []
    flags = READ_FLAGS | os.O_DIRECTORY
    try:
        descriptors.append(os.open(root, flags))
        for part in parts:
            descriptors.append(os.open(part, flags, dir_fd=descriptors[-1]))
        yield descriptors[-1]
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


@contextmanager
def regular_file(directory, filename, maximum):
    with os.fdopen(os.open(filename, READ_FLAGS, dir_fd=directory), 'rb') as file:
        metadata = os.fstat(file.fileno())
        if not stat.S_ISREG(metadata.st_mode) or not 0 < metadata.st_size <= maximum:
            raise UpdateError('update_input_invalid')
        yield file


class Packages:
    def __init__(self, component, source, public_key, distribution_socket=None):
        self.component = component
        self.source = Path(source)
        self.public_key = Path(public_key)
        self.distribution_socket = Path(distribution_socket) if distribution_socket else None

    def managed(self):
        return self.distribution_socket.is_socket() if self.distribution_socket else self.source.is_dir()

    def package(self, raw, digest):
        catalog = verify_catalog(raw, self.public_key)
        package = catalog.data['packages'].get(self.component)
        if not package or package['sha256'] != digest:
            raise UpdateError('update_package_changed')
        return catalog, package

    def publication(self, root, digest):
        with directory_parts(root) as directory:
            with regular_file(directory, CATALOG_NAME, CATALOG_LIMIT) as stream:
                return self.package(stream.read(CATALOG_LIMIT + 1), digest)

    def verify_existing(self, root, digest, target, *, gateway=False, check_space=None):
        _, package = self.publication(root, digest)
        if gateway:
            folders = ('packages', digest)
        else:
            folders = ()
        with directory_parts(root, *folders) as directory:
            if gateway:
                with regular_file(directory, CATALOG_NAME, CATALOG_LIMIT) as stream:
                    _, staged = self.package(stream.read(CATALOG_LIMIT + 1), digest)
                if staged != package:
                    raise UpdateError('update_package_changed')
                if check_space is not None:
                    check_space(package)
            with regular_file(directory, package['asset'], package['size']) as stream:
                download_verified(iter(lambda: stream.read(128 * 1024), b''), package, target)
        return package

    def download(self, digest, root):
        with httpx.Client(transport=httpx.HTTPTransport(uds=str(self.distribution_socket)),
                          base_url='http://localhost', trust_env=False, timeout=httpx.Timeout(630, connect=3)) as client:
            response = client.get('/catalog')
            response.raise_for_status()
            catalog, package = self.package(canonical(response.json()['catalog']), digest)
            response = client.get(f'/packages/{self.component}/{digest}')
            response.raise_for_status()
            if response.json().get('sha256') != digest:
                raise UpdateError('update_package_changed')
        with directory_parts(self.source) as directory:
            with regular_file(directory, digest, package['size']) as stream:
                download_verified(iter(lambda: stream.read(128 * 1024), b''), package, root / package['asset'])
        write_bytes(root / CATALOG_NAME, catalog.raw)
        return catalog, package


class Operations:
    def __init__(self, controller, packages):
        self.controller = controller
        self.packages = packages
        self.state = controller.state
        self.receipt = self.state / 'prepared.json'
        self.progress_file = self.state / 'status.json'
        self.lock = threading.Lock()

    def version(self):
        version = self.controller.stored_version()
        if version is not None or self.lock.locked():
            return version
        version = self.controller.active_version()
        if version is not None:
            write_bytes(self.controller.version, version.encode())
        return version

    def prepared_package(self, digest):
        receipt = read_json(self.receipt) or {}
        if receipt.get('sha256') != digest:
            raise UpdateError('update_package_not_downloaded')
        expiry = receipt.get('expires_at')
        if type(expiry) is not int or expiry <= time.time():
            raise UpdateError('update_package_not_downloaded')
        _, package = self.packages.publication(self.packages.source, digest)
        root = self.state / ('prepared-' + digest)
        stamp = package_stamp(root / package['asset'], package['size'])
        catalog_stamp = package_stamp(root / CATALOG_NAME)
        if (stamp is None or stamp != receipt.get('stamp') or catalog_stamp is None
                or catalog_stamp != receipt.get('catalog_stamp')):
            raise UpdateError('update_package_not_downloaded')
        return root

    def status(self):
        managed = self.packages.managed()
        prepared = None
        if managed and self.packages.component == 'server':
            receipt = read_json(self.receipt) or {}
            digest = receipt.get('sha256')
            if matched(DIGEST, digest):
                with suppress(OSError, UpdateError, ValueError):
                    self.prepared_package(digest)
                    prepared = digest
        progress = read_json(self.progress_file)
        busy = self.lock.locked()
        if busy and progress and progress.get('phase') == 'downloading':
            remote = read_json(self.packages.source / 'server-download-progress.json') or {}
            received, size = remote.get('received'), remote.get('size')
            measured_at = remote.get('updated_at')
            if (remote.get('sha256') == progress.get('sha256')
                    and type(measured_at) in (int, float) and measured_at >= progress['updated_at']
                    and type(received) is int and type(size) is int and size > 0 and 0 <= received <= size):
                progress.update(received=received, size=size)
        return {'managed': managed, 'separate_operations': managed, 'installed': self.version(),
                'prepared_sha256': prepared, 'busy': busy, 'progress': progress}

    def publish(self, action, digest, phase, *, version=None, code=None, space=None):
        write_bytes(self.progress_file, canonical({'component': self.packages.component, 'action': action,
                    'sha256': digest, 'phase': phase, 'version': version, 'code': code, 'updated_at': time.time(),
                    **({'space': space} if space else {})}))

    def check_download(self, digest):
        if self.packages.component != 'gateway' or not matched(DIGEST, digest):
            return {'error': 'update_request_invalid'}
        try:
            _, package = self.packages.publication(self.packages.source, digest)
            self.controller.check_gateway_space(package, download=self.packages.source)
            return {'accepted': True}
        except SpaceRequired as error:
            return {'error': str(error), 'space': error.space}
        except (OSError, ValueError, UpdateError, KeyError, subprocess.SubprocessError):
            return {'error': 'update_space_unavailable'}

    def submit(self, action, digest, scheduled_at=None):
        if action not in ('download', 'install') or not matched(DIGEST, digest):
            return {'error': 'update_request_invalid'}
        if not self.packages.managed() or action == 'download' and self.packages.component != 'server':
            return {'error': 'update_service_unavailable'}
        if self.controller.journal.exists():
            return {'error': 'update_recovery_incomplete'}
        if not self.lock.acquire(blocking=False):
            return {'error': 'update_operation_busy'}
        try:
            self.publish(action, digest, 'downloading' if action == 'download' else 'preparing')
            worker = threading.Thread(target=self.run, args=(action, digest, scheduled_at), daemon=True)
            worker.start()
        except BaseException:
            self.lock.release()
            raise
        return {'accepted': True}

    def run(self, action, digest, scheduled_at=None):
        version = None
        try:
            with tempfile.TemporaryDirectory(dir=self.state) as workspace:
                if action == 'download':
                    version = self.prepare(digest, Path(workspace))
                else:
                    check_install_minute(scheduled_at)
                    target = Path(workspace) / 'signed-package'
                    package = self.install_input(digest, target)
                    version = package['version']
                    if self.packages.component == 'gateway' and package['requires']:
                        self.controller.run_compose('exec', '-T', 'gateway', 'python', '-I', '-c',
                                                    CHECK_REQUIREMENTS, canonical(package['requires']).decode())
                    check_install_minute(scheduled_at)
                    self.controller.apply(target, package, lambda phase: self.publish(action, digest, phase, version=version))
            self.publish(action, digest, 'completed', version=version)
        except (UpdateError, OSError, ValueError, subprocess.SubprocessError, httpx.HTTPError, KeyError) as error:
            code = str(error) if isinstance(error, UpdateError) else 'update_install_failed'
            phase = 'failed'
            if self.controller.journal.exists():
                try:
                    phase = update_handoff.recover(self.packages.component, 'compose', self.state,
                                                   controller=self.controller)
                except (OSError, ValueError, UpdateError, subprocess.SubprocessError, KeyError):
                    phase = 'recovery_required'
            if phase == 'completed':
                version = self.controller.stored_version()
                code = None
            self.publish(action, digest, phase, version=version, code=code,
                         space=error.space if isinstance(error, SpaceRequired) else None)
        finally:
            self.lock.release()

    def prepare(self, digest, workspace):
        temporary = workspace / 'download'
        temporary.mkdir()
        catalog, package = self.packages.download(digest, temporary)
        destination = self.state / ('prepared-' + digest)
        if destination.is_dir():
            shutil.rmtree(destination)
        temporary.rename(destination)
        stamp = package_stamp(destination / package['asset'], package['size'])
        catalog_stamp = package_stamp(destination / CATALOG_NAME)
        if stamp is None or catalog_stamp is None:
            raise UpdateError('update_package_not_downloaded')
        receipt = {'sha256': digest, 'stamp': stamp, 'catalog_stamp': catalog_stamp, 'expires_at': catalog.data['expires_at']}
        write_bytes(self.receipt, canonical(receipt))
        for previous in self.state.glob('prepared-*'):
            if previous != destination and previous.is_dir():
                shutil.rmtree(previous)
        return package['version']

    def install_input(self, digest, target):
        if self.packages.component == 'gateway':
            return self.packages.verify_existing(self.packages.source, digest, target, gateway=True,
                                                 check_space=self.controller.check_gateway_space)
        return self.packages.verify_existing(self.prepared_package(digest), digest, target)


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(3)
        try:
            raw = self.rfile.readline(MAX_REQUEST + 1)
            if len(raw) > MAX_REQUEST or not raw.endswith(b'\n'):
                return
            message = json.loads(raw)
            operations = self.server.operations
            if message == {'action': 'status'}:
                result = operations.status()
            elif isinstance(message, dict) and message.keys() == {'action', 'sha256'} and message['action'] == 'space':
                result = operations.check_download(message['sha256'])
            elif valid_worker_request(message):
                result = operations.submit(message['action'], message['sha256'], message.get('scheduled_at'))
            else:
                result = {'error': 'update_request_invalid'}
            self.wfile.write(canonical(result) + b'\n')
        except (OSError, ValueError, TypeError):
            return


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('component', choices=('gateway', 'server'))
    parser.add_argument('--state', type=Path)
    parser.add_argument('--socket', type=Path, required=True)
    parser.add_argument('--gid', type=int, required=True)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--public-key', type=Path, required=True)
    parser.add_argument('--distribution-socket', type=Path)
    parser.add_argument('--compose-file', type=Path, required=True, action='append')
    parser.add_argument('--env-file', type=Path)
    args = parser.parse_args()

    if os.geteuid() != 0 or (args.component == 'server') != bool(args.distribution_socket) or args.gid <= 0:
        raise SystemExit('update_compose_configuration_invalid')
    os.umask(0o077)
    state = args.state or UPDATE_ROOT / args.component
    state.mkdir(parents=True, mode=0o700, exist_ok=True)
    metadata = state.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid or metadata.st_mode & 0o077:
        raise SystemExit('update_compose_configuration_invalid')
    compose = ['--project-name', f'modulinkr-{args.component}', '--project-directory', str(args.compose_file[0].parent)]
    for path in args.compose_file:
        if path.resolve(strict=True) != path:
            raise SystemExit('update_compose_configuration_invalid')
        compose.extend(('--file', str(safe_target(path))))
    if args.env_file:
        if args.env_file.resolve(strict=True) != args.env_file:
            raise SystemExit('update_compose_configuration_invalid')
        compose.extend(('--env-file', str(safe_target(args.env_file))))
    controller = ComposeUpdate(args.component, compose, state)
    packages = Packages(args.component, args.source, args.public_key, args.distribution_socket)
    operations = Operations(controller, packages)
    current = read_json(operations.progress_file) or {}
    if controller.journal.exists():
        try:
            recovered = update_handoff.recover(args.component, 'compose', state, controller=controller)
        except (OSError, ValueError, UpdateError, subprocess.SubprocessError, KeyError):
            recovered = 'recovery_required'
        version = controller.stored_version() if recovered == 'completed' else current.get('version')
        operations.publish('install', current.get('sha256'), recovered, version=version)
    elif current.get('phase') in {'downloading', 'preparing', 'installing', 'checking_boot', 'migrating'}:
        operations.publish(current.get('action'), current.get('sha256'), 'failed', version=current.get('version'),
                           code='update_operation_interrupted')
    if args.socket.is_symlink() or args.socket.exists() and not args.socket.is_socket():
        raise SystemExit('update_compose_configuration_invalid')
    args.socket.unlink(missing_ok=True)
    try:
        with socketserver.UnixStreamServer(str(args.socket), Handler) as service:
            service.operations = operations
            os.chown(args.socket, 0, args.gid)
            args.socket.chmod(0o660)
            service.serve_forever()
    finally:
        with suppress(FileNotFoundError):
            args.socket.unlink()


if __name__ == '__main__':
    main()
