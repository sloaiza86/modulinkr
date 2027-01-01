"""Segunda instancia de Mosquitto, con ACL y proceso distintos de los de ingesta."""
from __future__ import annotations

import json
import os
from pathlib import Path
import pwd
import re
import secrets
import subprocess
import sys
import time

from .external_mqtt import BRIDGE, CLIENT, PORT, PREFIX, mqtt_topic, password_hash, short_id

ROOT = Path('/run/modulinkr-external-mqtt')
POLICY = ROOT / 'policy'
SOCKET = ROOT / 'broker' / 'local.sock'
HEALTH = ROOT / 'health.json'
COMPOSE_HEALTH = Path('/var/lib/modulinkr/external-mqtt/health.json')


def configuration(certificate, key, *, directory=ROOT, port=PORT, bind=''):
    paths = (certificate, key, directory)
    if any(not Path(p).is_absolute() or not re.fullmatch(r'[/a-zA-Z0-9._-]+', str(p)) for p in paths):
        raise ValueError('external_mqtt_path_invalid')
    return f"""allow_anonymous false
allow_zero_length_clientid false
persistence false
retain_available false
max_packet_size 4096
message_size_limit 2048
max_queued_messages 100
max_inflight_messages 16
log_type error
log_type warning
password_file {directory}/policy/passwd
acl_file {directory}/policy/acl

listener {port}{' ' + bind if bind else ''}
use_username_as_clientid true
max_connections 128
max_qos 1
certfile {certificate}
keyfile {key}
tls_version tlsv1.2

listener 0 {directory}/broker/local.sock
use_username_as_clientid true
max_connections 1
max_qos 1
"""


def access_files(clients, password):
    passwords = [BRIDGE + ':' + password_hash(password)]
    acl = [f'user {BRIDGE}', f'topic read {PREFIX}/+/commands/+',
           f'topic write {PREFIX}/+/measurements/+', f'topic write {PREFIX}/+/results/+',
           'topic read +/set/+/+', 'topic write +/data/+/+', 'topic write +/result/+/+']
    for client_id, client in sorted(clients.items()):
        paths = client.get('paths')
        valid = CLIENT.fullmatch(client_id) if paths is None else short_id(client_id)
        if not valid or not re.fullmatch(r'\$7\$\d+\$[a-zA-Z0-9+/=]+\$[a-zA-Z0-9+/=]+', client['digest']):
            raise ValueError('external_mqtt_policy_invalid')
        passwords.append(client_id + ':' + client['digest'])
        acl.append('user ' + client_id)
        for key in client['read_points']:
            acl.append('topic read ' + mqtt_topic(client_id, 'measurements', key, paths))
        for key in client['write_points']:
            acl.append('topic write ' + mqtt_topic(client_id, 'commands', key, paths))
            acl.append('topic read ' + mqtt_topic(client_id, 'results', key, paths))
    return '\n'.join(passwords) + '\n', '\n'.join(acl) + '\n'


def save(path, text, mode=0o640):
    temporary = path.with_name('.' + secrets.token_hex(12))
    try:
        with temporary.open('x') as output:
            output.write(text)
        if path.parent == POLICY:
            os.chown(temporary, -1, POLICY.stat().st_gid)
        temporary.chmod(mode)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def policy_files(clients):
    password = secrets.token_urlsafe(32)
    hashes, acl = access_files(clients, password)
    save(POLICY / 'passwd', hashes)
    save(POLICY / 'acl', acl)
    save(POLICY / 'generation', secrets.token_hex(16))
    return password


def health_ok(path, now, *, require_disabled=False):
    try:
        status = json.loads(path.read_text())
        return (0 <= now - status['checked_at'] < 15 and
                (status['enabled'] is False or (not require_disabled and status['connected'] is True)))
    except (OSError, KeyError, TypeError, ValueError):
        return False


def native_keys():
    text = Path('/etc/mosquitto/conf.d/modulinkr.conf').read_text()
    def first(field):
        return re.findall(r'^' + field + r'\s+(\S+)\s*$', text, re.MULTILINE)[0]
    return Path(first('certfile')), Path(first('keyfile'))


def prepare_native_policy(plan=None):
    from .mqtt_installation import prepare_apparmor
    rules = {ROOT / 'mosquitto.conf': 'r', ROOT / 'policy/passwd': 'r',
             ROOT / 'policy/acl': 'r', ROOT / 'broker/local.sock': 'rw'}
    for path in native_keys():
        if not path.is_file():
            raise ValueError('external_mqtt_tls_unavailable')
        rules[path] = 'r'
    return prepare_apparmor('/etc/mosquitto', extra_rules=rules, plan=plan)


def stop(process):
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def current_generation(certificate, key):
    marker = POLICY / 'generation'
    try:
        if not 0 <= time.time() - marker.stat().st_mtime < 12:
            return None
        return (marker.read_text(), certificate.stat().st_mtime_ns, key.stat().st_mtime_ns)
    except OSError:
        return None


def serve(compose):
    os.umask(0o077)
    broker = pwd.getpwnam('modulinkr-external')
    worker = pwd.getpwnam('modulinkr-api')
    cert, key = ((Path('/etc/modulinkr/server-tls/server.pem'), Path('/etc/modulinkr/server-tls/server.key'))
                 if compose else native_keys())
    for directory, owner, group, mode in ((ROOT, 0, 0, 0o755), (POLICY, worker.pw_uid, broker.pw_gid, 0o2750),
            (SOCKET.parent, broker.pw_uid, broker.pw_gid, 0o750)):
        directory.mkdir(exist_ok=True)
        if directory.is_symlink():
            raise ValueError('external_mqtt_directory_invalid')
        os.chown(directory, owner, group)
        directory.chmod(mode)
    (POLICY / 'generation').unlink(missing_ok=True)
    health = COMPOSE_HEALTH if compose else HEALTH
    if compose:
        health.parent.mkdir(exist_ok=True, mode=0o755)
        health.parent.chmod(0o755)
    save(health, '{}', 0o644)
    os.chown(health, worker.pw_uid, worker.pw_gid)
    config = ROOT / 'mosquitto.conf'
    save(config, configuration(cert, key), 0o644)
    # El trabajador puede consultar la base de datos. El broker solo recibe hashes y permisos.
    child = subprocess.Popen([sys.executable, '-m', 'api.external_mqtt_worker', str(health)],
                             user=worker.pw_uid, group=worker.pw_gid,
                             extra_groups=[*os.getgrouplist(worker.pw_name, worker.pw_gid), broker.pw_gid])
    os.initgroups(broker.pw_name, broker.pw_gid)
    os.setgid(broker.pw_gid)
    os.setuid(broker.pw_uid)
    os.umask(0o007)
    instance = generation = None
    try:
        while child.poll() is None:
            current = current_generation(cert, key)
            if current != generation or instance and instance.poll() is not None:
                stop(instance)
                instance = None
                generation = current
                SOCKET.unlink(missing_ok=True)
                if current is not None:
                    instance = subprocess.Popen(['/usr/sbin/mosquitto', '-c', config])
                    time.sleep(0.5)
            if instance and SOCKET.is_socket():
                try:
                    if SOCKET.stat().st_mode & 0o777 != 0o660:
                        SOCKET.chmod(0o660)
                except FileNotFoundError:
                    # El broker retira el socket al cerrar un listener fallido.
                    pass
            time.sleep(0.2)
    finally:
        stop(instance)
    raise RuntimeError('external_mqtt_worker_stopped')


if __name__ == '__main__':
    if '--health' in sys.argv:
        if not health_ok(COMPOSE_HEALTH, time.time()):
            raise SystemExit(1)
        Path('/var/lib/modulinkr/health-external_mqtt').touch(mode=0o644)
    else:
        serve('--compose' in sys.argv)
