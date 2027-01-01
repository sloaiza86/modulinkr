"""Configuración de la fuente NTP del sistema en instalaciones nativas."""
import ipaddress
import os
from pathlib import Path
import subprocess
import tempfile

from network_profile import NetworkInputError, hostname


def server_name(value):
    if not isinstance(value, str) or not value.strip() or '%' in value:
        raise NetworkInputError('server', 'network_time_server_invalid')
    value = value.strip()
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        if hostname(value) and not value.rsplit('.', 1)[-1].isdigit():
            return value.lower()
    else:
        if not (ip.is_multicast or ip.is_unspecified or ip.is_loopback):
            return str(ip)
    raise NetworkInputError('server', 'network_time_server_invalid')


def command(*args):
    return subprocess.run(args, text=True, capture_output=True, timeout=4)


def write_config(path, data):
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            temporary.chmod(0o644)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


class SystemTime:
    def __init__(self, base=Path('/etc'), run=command):
        self.run = run
        self.service = self.path = None
        if run('/usr/bin/systemctl', 'is-active', '--quiet', 'systemd-timesyncd.service').returncode == 0:
            self.service = 'systemd-timesyncd.service'
            self.path = base / 'systemd/timesyncd.conf.d/90-modulinkr.conf'
        elif run('/usr/bin/systemctl', 'is-active', '--quiet', 'chrony.service').returncode == 0:
            config = base / 'chrony/chrony.conf'
            if config.is_file() and any(line.split('#')[0].split() == ['sourcedir', '/etc/chrony/sources.d']
                                        for line in config.read_text().splitlines()):
                self.service = 'chrony.service'
                self.path = base / 'chrony/sources.d/modulinkr.sources'

    def contents(self, server):
        if self.service == 'chrony.service':
            return f'server {server} iburst prefer\n'.encode()
        return f'[Time]\nNTP=\nNTP={server}\n'.encode()

    def status(self):
        server = ''
        if self.path and self.path.exists():
            data = self.path.read_bytes()
            line = data.decode().strip().splitlines()[-1]
            server = line.split()[1] if self.service == 'chrony.service' else line.removeprefix('NTP=')
            if data != self.contents(server_name(server)):
                raise ValueError('unexpected_time_configuration')
        result = self.run('/usr/bin/timedatectl', 'show', '-p', 'NTPSynchronized', '--value')
        synced = {'yes': True, 'no': False}.get(result.stdout.strip()) if not result.returncode else None
        return dict(available=bool(self.path), server=server, synchronized=synced)

    def reload(self):
        if self.service == 'chrony.service':
            return self.run('/usr/bin/chronyc', 'reload', 'sources').returncode == 0
        return self.run('/usr/bin/systemctl', 'restart', self.service).returncode == 0

    def save(self, payload):
        server = '' if payload.get('server') == '' else server_name(payload.get('server'))
        if not self.path:
            raise NetworkInputError('server', 'network_time_unavailable')
        current = self.status()
        if current['server'] == server:
            return current
        old = self.path.read_bytes() if self.path.exists() else None
        write_config(self.path, self.contents(server) if server else None)
        try:
            if not self.reload():
                raise RuntimeError('time_service_reload_failed')
            return self.status()
        except Exception:
            write_config(self.path, old)
            if not self.reload():
                raise RuntimeError('time_service_recovery_failed') from None
            raise NetworkInputError('server', 'network_time_save_failed') from None
