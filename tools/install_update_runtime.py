"""Renueva los auxiliares del anfitrión antes de aplicar una actualización firmada."""
import argparse
import base64
import fcntl
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import tarfile
import time
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'gateway/service'))
from update_catalog import (CATALOG_LIMIT, CATALOG_NAME, GATEWAY_PORT_HELPER, RUNTIME_MANIFEST, UpdateError,
                            canonical, download_verified, runtime_digest, runtime_paths, runtime_target,
                            verify_catalog, version_number, write_bytes)
from update_install import direct_input, input_file, load_input, protected_directory, safe_target

LIBEXEC = Path('/usr/local/libexec')
STATE = Path('/var/lib')
RUN = Path('/run')
SYSTEMD = Path('/etc/systemd/system')
APP = Path('/opt/modulinkr')
KEY = Path('/etc/modulinkr/update-catalog.pub')


def systemctl(*args):
    subprocess.run(['/usr/bin/systemctl', *args], check=True, timeout=90, stdin=subprocess.DEVNULL)


def worker_status(endpoint):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(4)
        client.connect(str(endpoint))
        client.sendall(b'{"action":"status"}\n')
        with client.makefile('rb') as stream:
            response = json.loads(stream.readline(16385))
    if not isinstance(response, dict) or response.get('busy') is not False:
        raise UpdateError('update_operation_busy')


class HostRuntime:
    def __init__(self, component, mode):
        self.component, self.mode = component, mode
        self.sources = runtime_paths(component, mode, source=ROOT)
        self.home = LIBEXEC / 'modulinkr-updates'
        self.state = STATE / 'modulinkr-package-update'
        self.version = APP / 'update-versions' / component
        self.key = KEY
        self.units = []
        self.pending = self.state / ('pending-' + component) / 'journal.json'
        self.entries = ['update_install.py']
        if mode == 'compose':
            self.home = LIBEXEC / 'modulinkr-compose-updates' / component
            self.state = STATE / 'modulinkr-compose-updates' / component
            self.pending = self.state / 'transaction.json'
            self.version = self.state / 'installed-version'
            self.key = self.home / 'catalog.pub'
            self.python = self.home / 'venv/bin/python'
            self.endpoint = RUN / 'modulinkr-compose-updates' / component / 'control.sock'
            self.units = [f'modulinkr-compose-updates-{component}.service']
            self.entries = ['compose_update_worker.py']
            if component == 'server':
                distribution = 'modulinkr-compose-update-distribution.service'
                if (SYSTEMD / distribution).is_file():
                    self.units.insert(0, distribution)
                self.entries.append('api/update_distribution.py')
        else:
            self.python = APP / ('web' if component == 'gateway' else 'api') / '.venv/bin/python'
            if component == 'gateway' and not self.python.is_file():
                legacy = APP / ('pi-' + 'web') / '.venv/bin/python'
                if legacy.is_file() and safe_target(self.version).read_text().strip() == '0.65.23':
                    self.python = legacy
            if component == 'server':
                self.units = ['modulinkr-server-operations.service']
                self.endpoint = RUN / 'modulinkr-server-operations/updates.sock'
                self.entries.append('server_update_worker.py')
        self.backup = self.home / ('.runtime-' + component + '.json')

    def candidate(self, directory, commit, installed):
        raw = load_input(directory / CATALOG_NAME, CATALOG_LIMIT)
        package = verify_catalog(raw, safe_target(self.key)).data['packages'].get(self.component)
        if not package or package['commit'] != commit:
            raise UpdateError('update_runtime_revision_mismatch')
        if installed and version_number(package['version']) <= version_number(installed):
            raise UpdateError('update_package_older')
        # Solo se lee la copia local cuya huella figura en el catálogo firmado.
        with TemporaryDirectory(dir=self.home) as stage:
            copy = Path(stage) / 'package'
            with input_file(directory / package['asset'], package['size']) as source:
                download_verified(iter(lambda: source.read(131072), b''), package, copy)
            with tarfile.open(copy, 'r:gz') as archive:
                entry = archive.next()
                if not entry or entry.name != RUNTIME_MANIFEST or not entry.isfile() or not 0 < entry.size <= 512:
                    raise UpdateError('update_runtime_invalid')
                expected = json.loads(archive.extractfile(entry).read())
        # La lista de destinos se determina en el instalador, nunca desde el archivo recibido.
        files = {name: path.read_bytes() for name, path in self.sources.items()}
        if (not isinstance(expected, dict) or expected.keys() != {'native', 'compose'}
                or expected[self.mode] != runtime_digest(files)):
            raise UpdateError('update_runtime_mismatch')
        for name, content in files.items():
            if name == GATEWAY_PORT_HELPER:
                subprocess.run(['/bin/bash', '-p', '-n'], input=content, check=True, timeout=30)
            else:
                compile(content, name, 'exec')
        return files

    @staticmethod
    def file_mode(name):
        return 0o755 if name == GATEWAY_PORT_HELPER else 0o644

    def snapshot(self):
        if self.mode == 'compose' and self.component == 'server':
            protected_directory(self.home / 'api')
            if any('api/' + p.name not in self.sources for p in (self.home / 'api').glob('*.py')):
                raise UpdateError('update_runtime_layout_unknown')
        result = {}
        for name in self.sources:
            path = safe_target(runtime_target(self.home, name))
            if path.exists():
                if stat.S_IMODE(path.stat().st_mode) != self.file_mode(name):
                    raise UpdateError('update_runtime_file_untrusted')
                result[name] = path.read_bytes()
        return result

    def publish(self, files):
        # Sin puntos de entrada no se puede arrancar una combinación parcial tras un corte.
        for name in self.entries:
            safe_target(self.home / name).unlink(missing_ok=True)
        for name in sorted(self.sources, key=lambda item: item in self.entries):
            path = safe_target(runtime_target(self.home, name))
            if name in files:
                write_bytes(path, files[name], self.file_mode(name))
            else:
                path.unlink(missing_ok=True)
        if self.snapshot() != files:
            raise UpdateError('update_runtime_mismatch')

    def probe(self):
        modules = ['update_install', 'verify_viewer_build']
        if self.mode == 'compose':
            modules.append('compose_update_worker')
            if self.component == 'server':
                modules.append('api.update_distribution')
        elif self.component == 'server':
            modules.append('server_update_worker')
        subprocess.run([self.python, '-IB', '-c',
                        'import sys,importlib; sys.path.insert(0,sys.argv[1]); '
                        '[importlib.import_module(name) for name in sys.argv[2:]]',
                        self.home, *modules], check=True, timeout=30, stdin=subprocess.DEVNULL)

    def stop(self, restoring):
        if not self.units:
            return
        # Se cierra la entrada a solicitudes nuevas antes de consultar la última operación.
        paused = self.endpoint.with_name('.runtime-paused')
        if self.endpoint.parent.exists():
            protected_directory(self.endpoint.parent)
        if os.path.lexists(self.endpoint):
            if self.endpoint.is_symlink() or not self.endpoint.is_socket() or os.path.lexists(paused):
                raise UpdateError('update_runtime_socket_invalid')
            self.endpoint.rename(paused)
        if os.path.lexists(paused):
            if paused.is_symlink() or not paused.is_socket():
                raise UpdateError('update_runtime_socket_invalid')
            try:
                worker_status(paused)
            except ConnectionRefusedError:
                if not restoring:
                    paused.rename(self.endpoint)
                    raise
            except BaseException:
                paused.rename(self.endpoint)
                raise
        elif not restoring:
            raise UpdateError('update_runtime_worker_unavailable')
        try:
            systemctl('stop', *reversed(self.units))
        except Exception:
            if paused.exists() and not self.endpoint.exists():
                paused.rename(self.endpoint)
            self.start()
            raise
        paused.unlink(missing_ok=True)

    def start(self):
        for unit in self.units:
            systemctl('start', unit)
            systemctl('is-active', '--quiet', unit)
        if self.units:
            for _ in range(50):
                try:
                    worker_status(self.endpoint)
                    return
                except (FileNotFoundError, ConnectionRefusedError):
                    time.sleep(.1)
            raise UpdateError('update_runtime_start_failed')

    def saved(self, installed):
        record = json.loads(safe_target(self.backup).read_bytes())
        if record['installed'] != installed or record['mode'] != self.mode or record['component'] != self.component:
            raise UpdateError('update_runtime_version_changed')
        files = {name: base64.b64decode(data, validate=True) for name, data in record['files'].items()}
        if (not files.keys() <= self.sources.keys() or not set(self.entries) <= files.keys()
                or runtime_digest(files) != record['digest']):
            raise UpdateError('update_runtime_backup_invalid')
        return files

    def change(self, directory=None, commit=None):
        protected_directory(self.home)
        protected_directory(self.state)
        lock = self.state / ('lock' if self.mode == 'native' else 'runtime.lock')
        with safe_target(lock).open('a') as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if self.mode == 'native':
                other = (self.home / 'server_update_worker.py' if self.component == 'gateway'
                         else SYSTEMD / 'modulinkr-package-update.service')
                if other.exists():
                    raise UpdateError('update_runtime_shared_directory')
            if self.pending.exists() or (self.state / 'postgres-review').exists():
                raise UpdateError('update_recovery_incomplete')
            installed = safe_target(self.version).read_text().strip() if self.version.exists() else None
            if installed is not None and not version_number(installed):
                raise UpdateError('update_runtime_version_invalid')
            restoring = directory is None
            desired = self.saved(installed) if restoring else self.candidate(directory, commit, installed)
            previous = self.snapshot()
            if not restoring:
                if not set(self.entries) <= previous.keys():
                    raise UpdateError('update_recovery_incomplete')
                if self.backup.exists():
                    record = json.loads(safe_target(self.backup).read_bytes())
                    if record['installed'] == installed and previous != self.saved(installed) and previous != desired:
                        raise UpdateError('update_recovery_incomplete')
                if previous != desired:
                    # Se guarda el código anterior antes de detener los servicios por si se interrumpe la operación.
                    record = dict(component=self.component, mode=self.mode, installed=installed,
                                  digest=runtime_digest(previous),
                                  files={k: base64.b64encode(v).decode() for k, v in previous.items()})
                    write_bytes(safe_target(self.backup), canonical(record))
            self.stop(restoring)
            changed = False
            starting = False
            try:
                current = safe_target(self.version).read_text().strip() if self.version.exists() else None
                if self.pending.exists() or current != installed:
                    raise UpdateError('update_recovery_incomplete')
                if previous != desired:
                    changed = True
                    self.publish(desired)
                self.probe()
                starting = True
                self.start()
            except Exception:
                if starting and self.units:
                    systemctl('stop', *reversed(self.units))
                if changed and not restoring:
                    self.publish(previous)
                if not restoring or not changed:
                    self.start()
                raise
            if restoring:
                self.backup.unlink()

    def upgrade(self, directory, commit):
        if self.mode != 'native':
            raise UpdateError('update_request_invalid')
        catalog, _, digest = direct_input(self.component, directory, commit)
        self.change(directory, commit)
        try:
            # Se ejecuta el actualizador verificado en el anfitrión, que vuelve a validar el paquete.
            subprocess.run([self.python, '-EBs', self.home / 'update_install.py', self.component,
                            '--release', directory, '--commit', commit, '--sha256', digest],
                           stdin=subprocess.DEVNULL, check=True)
            if safe_target(self.version).read_text().strip() != catalog.data['packages'][self.component]['version']:
                raise UpdateError('update_health_check_failed')
        except BaseException:
            if self.backup.exists() and not self.pending.exists() and not (self.state / 'postgres-review').exists():
                self.change()
            raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('refresh', 'restore', 'upgrade'))
    parser.add_argument('mode', choices=('native', 'compose'))
    parser.add_argument('component', choices=('gateway', 'server'))
    parser.add_argument('--release', type=Path)
    parser.add_argument('--commit')
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit('update_root_required')
    if ((args.action != 'restore') != bool(args.release and args.commit)
            or args.action == 'restore' and (args.release or args.commit)):
        parser.error('update_runtime_arguments_invalid')
    host = HostRuntime(args.component, args.mode)
    if args.action == 'upgrade':
        host.upgrade(args.release, args.commit)
    else:
        host.change(args.release, args.commit)
    print(f'update_runtime action={args.action} component={args.component} mode={args.mode}')


if __name__ == '__main__':
    main()
