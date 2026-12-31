"""Prepara e instala paquetes firmados del Servidor mediante un socket local."""

import json
import os
from pathlib import Path
import re
import socketserver
import subprocess
import threading
import time

from update_catalog import (CATALOG_LIMIT, UpdateError, canonical, check_install_minute, package_stamp,
                            valid_worker_request, write_bytes)


SOCKET = Path('/run/modulinkr-server-operations/updates.sock')
STATE = Path('/var/lib/modulinkr-package-update/server-status.json')
PREPARED = STATE.with_name('server-prepared.json')
CACHE = Path('/var/lib/modulinkr-updates')
TRANSFER = CACHE / 'server-download-progress.json'
VERSION = Path('/opt/modulinkr/update-versions/server')
INSTALLER = Path('/usr/local/libexec/modulinkr-updates/update_install.py')
PYTHON = '/opt/modulinkr/api/.venv/bin/python'
DIGEST = re.compile(r'[a-f0-9]{64}\Z')
MAX_REQUEST = 256
DISTRIBUTION = Path('/run/modulinkr-updates/api.sock')


def read_file(path, limit=16384):
    try:
        with path.open('rb') as stream:
            if stream.seek(0, os.SEEK_END) > limit:
                return ''
            stream.seek(0)
            return stream.read().decode().strip()
    except (OSError, ValueError):
        return ''


def read_record(path, limit=16384):
    try:
        value = json.loads(read_file(path, limit))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def prepared_digest():
    receipt = read_record(PREPARED, CATALOG_LIMIT + 4096)
    digest = receipt.get('sha256')
    expiry = receipt.get('expires_at')
    if type(expiry) is int and expiry > time.time() and isinstance(digest, str) and DIGEST.fullmatch(digest):
        stamp = package_stamp(CACHE / digest)
        if stamp is not None and stamp == receipt.get('stamp'):
            return digest
    return None


class Worker(socketserver.UnixStreamServer):
    def __init__(self):
        self.operation = threading.Lock()
        self.pending = None
        super().__init__(str(SOCKET), Handler)

    def run_update(self, action, digest, scheduled_at=None):
        arguments = [PYTHON, '-E', '-s', '-B', str(INSTALLER), 'server', '--sha256', digest]
        if action == 'download':
            arguments.append('--download-only')
        try:
            if scheduled_at is not None:
                check_install_minute(scheduled_at)
                arguments.extend(['--scheduled-at', str(scheduled_at)])
            result = subprocess.run(arguments, stdin=subprocess.DEVNULL, timeout=3700, check=False)
            if result.returncode:
                print(f'event=updates.server_worker_failed returncode={result.returncode}', flush=True)
                self.record_failure()
        except UpdateError as error:
            self.record_failure(str(error))
        except (OSError, subprocess.SubprocessError):
            print('event=updates.server_worker_failed', flush=True)
            self.record_failure()
        finally:
            self.pending = None
            self.operation.release()

    def record_failure(self, code='update_operation_failed'):
        progress = read_record(STATE)
        if (progress.get('updated_at', 0) >= self.pending['updated_at']
                and progress.get('phase') in {'failed', 'rolled_back', 'recovery_required'}):
            return
        failed = {**self.pending, 'phase': 'failed', 'code': code, 'updated_at': time.time()}
        write_bytes(STATE, canonical(failed), 0o644)

    def status(self):
        progress = read_record(STATE)
        pending = self.pending
        if pending is not None and not is_current_progress(progress, pending):
            progress = pending
        if progress.get('phase') == 'downloading':
            transfer = read_record(TRANSFER)
            if transfer.get('sha256') == progress.get('sha256') and transfer.get('updated_at', 0) >= progress.get('updated_at', 0):
                progress = dict(progress, received=transfer.get('received'), size=transfer.get('size'))
        managed = DISTRIBUTION.is_socket()
        return {'managed': managed, 'separate_operations': managed, 'installed': read_file(VERSION) or None,
                'prepared_sha256': prepared_digest(), 'busy': self.operation.locked(), 'progress': progress or None}

    def submit(self, action, digest, scheduled_at=None):
        if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
            return {'error': 'update_request_invalid'}
        if not DISTRIBUTION.is_socket():
            return {'error': 'update_server_management_unavailable'}
        if not self.operation.acquire(blocking=False):
            return {'error': 'update_server_busy'}
        if action == 'install' and prepared_digest() != digest:
            self.operation.release()
            return {'error': 'update_package_not_downloaded'}
        self.pending = {'component': 'server', 'action': action, 'sha256': digest,
                        'phase': 'downloading' if action == 'download' else 'preparing', 'updated_at': time.time()}
        thread = threading.Thread(target=self.run_update, args=(action, digest, scheduled_at), daemon=True, name='server-update')
        try:
            thread.start()
        except BaseException:
            self.pending = None
            self.operation.release()
            raise
        return {'accepted': True}


def is_current_progress(progress, pending):
    return (progress.get('action') == pending['action'] and progress.get('sha256') == pending['sha256']
            and progress.get('updated_at', 0) >= pending['updated_at'])


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(3)
        try:
            raw = self.rfile.readline(MAX_REQUEST + 1)
            if len(raw) > MAX_REQUEST or not raw.endswith(b'\n'):
                return
            body = json.loads(raw)
            if body == {'action': 'status'}:
                result = self.server.status()
            elif valid_worker_request(body):
                result = self.server.submit(body['action'], body['sha256'], body.get('scheduled_at'))
            else:
                result = {'error': 'update_request_invalid'}
            self.wfile.write(json.dumps(result, separators=(',', ':')).encode() + b'\n')
        except (OSError, ValueError):
            return


if __name__ == '__main__':
    if os.geteuid() != 0 or SOCKET.is_symlink():
        raise SystemExit('server_update_worker_configuration_invalid')
    SOCKET.unlink(missing_ok=True)
    with Worker() as worker:
        SOCKET.chmod(0o660)
        worker.serve_forever()
