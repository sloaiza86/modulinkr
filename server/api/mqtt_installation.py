"""Preparación y activación explícita del broker con identidad individual."""
import argparse
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shlex
import shutil
import socket
import subprocess

from .configuration import Settings
from .consumer_authority import issuer_directory, trust_anchor
from .equipment_authority import trust_files
from .identities import IdentityRegistry
from .mqtt_config import broker_configuration
from .mqtt_consumer_identity import ensure_consumer_identity
from .mqtt_endpoint import endpoint_metadata
from .mqtt_local_server import ensure_local_server
from .mqtt_policy import atomic_public, synchronize


def prepare_apparmor(broker_directory, *, profile_directory='/etc/apparmor.d', control=None, extra_rules=None, plan=None):
    profiles = Path(profile_directory)
    profile = next((profiles / name for name in ('mosquitto', 'usr.sbin.mosquitto')
                    if (profiles / name).is_file()), None)
    if profile is None or (profiles / 'disable' / profile.name).exists():
        return 'not_enabled'
    if control is None:
        parser = shutil.which('apparmor_parser')
        enabled = Path('/sys/module/apparmor/parameters/enabled')
        if not parser or not enabled.is_file() or enabled.read_text().strip() != 'Y':
            return 'not_enabled'
        def control(path):
            subprocess.run([parser, '-r', str(path)], capture_output=True, check=True, timeout=30)
    if '<local/' + profile.name + '>' not in profile.read_text():
        raise ValueError('mqtt_apparmor_local_include_required')
    local = profiles / 'local' / profile.name
    if local.is_symlink() or local.parent.is_symlink():
        raise ValueError('mqtt_apparmor_override_invalid')
    paths = [str(Path(broker_directory) / 'modulinkr-local' / name) for name in ('server.pem', 'server.key')]
    permissions = {str(path): mode for path, mode in (extra_rules or {}).items()}
    if not set(permissions.values()) <= {'r', 'rw'}:
        raise ValueError('mqtt_apparmor_mode_invalid')
    paths.extend(permissions)
    if any(not Path(path).is_absolute() or any(char in path for char in '\x00\n\r"\\*?[]{}') for path in paths):
        raise ValueError('mqtt_apparmor_path_invalid')
    before = local.read_bytes() if local.exists() else None
    text = before.decode() if before is not None else ''
    rules = [f'file "{path}" {permissions.get(path, "r")},' for path in paths]
    missing = [rule for rule in rules if rule not in [line.strip() for line in text.splitlines()]]
    if missing:
        # El perfil de Ubuntu permite certs/, pero no el listener privado situado fuera de esa carpeta.
        updated = text + ('\n' if text and not text.endswith('\n') else '') + '\n'.join(missing) + '\n'
        if plan is not None:
            plan[str(local)] = updated
            return 'pending'
        local.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        atomic_public(local, updated.encode(), mode=0o644)
    elif plan is not None:
        return 'current'
    try:
        control(profile)
    except Exception:
        if missing:
            if before is None:
                local.unlink()
            else:
                atomic_public(local, before, mode=0o644)
        raise
    return 'updated' if missing else 'current'


def read_environment(path):
    path = Path(path)
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError('environment_permissions_invalid')
    values = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, separator, raw = line.partition('=')
        if not separator or not re.fullmatch('[A-Z][A-Z0-9_]*', key):
            raise ValueError('environment_entry_invalid')
        parsed = shlex.split(raw, comments=False)
        values[key] = parsed[0] if len(parsed) == 1 else raw
    return values


def update_environment(path, values, remove=()):
    original = Path(path).read_text()
    result, written = [], set()
    for line in original.splitlines():
        key = line.partition('=')[0]
        if key in remove:
            continue
        if key in values:
            if key not in written:
                result.append(key + '=' + shlex.quote(str(values[key])))
                written.add(key)
        else:
            result.append(line)
    result.extend(key + '=' + shlex.quote(str(value)) for key, value in values.items() if key not in written)
    atomic_public(path, ('\n'.join(result) + '\n').encode(), mode=0o600)


def public_keyfile(broker, current_key):
    if broker.get('MODULINKR_BROKER_BOOTSTRAP_CA') and not broker.get('MODULINKR_BROKER_KEY'):
        raise ValueError('mqtt_public_key_required')
    return broker.get('MODULINKR_BROKER_KEY') or current_key


def configure_client_trust(settings, directory, client_ca, intermediate):
    consumer_issuer = issuer_directory(settings) / 'certificate.pem'
    if not consumer_issuer.is_file():
        atomic_public(client_ca, Path(settings.ca_root).read_bytes(), mode=0o644)
        return None
    consumer_ca = directory / 'consumer-ca.pem'
    anchors = b''.join(trust_anchor(path) for path in trust_files(settings, intermediate))
    atomic_public(client_ca, anchors, mode=0o644)
    atomic_public(consumer_ca, trust_anchor(consumer_issuer), mode=0o644)
    return consumer_ca, directory / 'consumer.crl.pem'


def prepare(settings, broker_environment, consumer_environment, broker_directory, *, mosquitto_group=None, consumer_owner=None,
        intermediate='/var/lib/modulinkr-pki/certs/intermediate_ca.crt', policy_state='/var/lib/modulinkr-mqtt-policy/state.json'):
    broker = read_environment(broker_environment)
    consumer = read_environment(consumer_environment)
    host = broker['MODULINKR_BROKER_ADDR']
    port = int(broker.get('MODULINKR_BROKER_TLS_PORT', '8883'))
    certificate = Path(broker['MODULINKR_BROKER_CERT'])
    configuration = Path(broker_directory) / 'conf.d/modulinkr.conf'
    text = configuration.read_text()
    keys = re.findall(r'^keyfile\s+(\S+)\s*$', text, re.MULTILINE)
    if len(keys) not in (1, 2) or re.findall(r'^listener\s+(\d+)(?:\s+\S+)?\s*$', text, re.MULTILINE) not in ([str(port)], [str(port), '8884']):
        raise ValueError('mqtt_existing_configuration_requires_review')
    key = public_keyfile(broker, keys[0])
    try:
        endpoint = endpoint_metadata(host, port, certificate)
    except ValueError:
        endpoint = endpoint_metadata(host, port, certificate, certificate.parent / 'ca.crt')
    atomic_public(settings.mqtt_endpoint_file, (json.dumps(endpoint) + '\n').encode(), mode=0o644)
    consumer_directory = Path(consumer_environment).parent / 'mqtt-consumer'
    local_trust_file = consumer_directory / 'broker-ca.pem'
    local = ensure_local_server(Path(broker_directory) / 'modulinkr-local', group=mosquitto_group, trust=local_trust_file)
    metadata = ensure_consumer_identity(settings, consumer_directory, owner=consumer_owner,
        broker_ca=Path(local['certificate']).read_bytes() if local['changed'] or not local_trust_file.is_file()
        else local_trust_file.read_bytes())
    registry = IdentityRegistry(settings.registry_path)
    for username in {broker.get('MODULINKR_MQTT_USER'), consumer.get('MODULINKR_MQTT_USER')} - {None, ''}:
        registry.remember_retained_source(username, metadata['deployment_id'])
    certificates = Path(broker_directory) / 'certs'
    certificates.mkdir(parents=True, exist_ok=True)
    client_ca = certificates / 'clients-ca.pem'
    local_trust = configure_client_trust(settings, certificates, client_ca, intermediate)
    acl, crl = Path(broker_directory) / 'modulinkr.acl', certificates / 'clients.crl.pem'
    Path(policy_state).parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    synchronize(settings, acl, crl, intermediate, policy_state,
        group=mosquitto_group, status_path=settings.mqtt_policy_status_file,
        consumer_crl_path=local_trust[1] if local_trust else None)
    candidate = broker_configuration(port, certificate, key, client_ca, acl, crl,
        local_listener=(8884, local['certificate'], local['key']), local_trust=local_trust)
    atomic_public(Path(broker_directory) / 'modulinkr-mtls.conf.pending', candidate.encode(), mode=0o600)
    try:
        machine = Path('/etc/machine-id').read_text().strip()
    except OSError:
        machine = socket.gethostname()
    client_id = consumer.get('MODULINKR_MQTT_CLIENT_ID') or 'ml-cons-' + hashlib.sha256(
        (machine + consumer['MODULINKR_MQTT_HOST'] + consumer.get('MODULINKR_DB_NAME', 'modulinkr')).encode()).hexdigest()[:12]
    updates = {'MODULINKR_MQTT_CLIENT_ID': client_id}
    if 'MODULINKR_MQTT_AUTHENTICATION' not in consumer:
        updates['MODULINKR_MQTT_AUTHENTICATION'] = 'password'
    update_environment(consumer_environment, updates)
    return {'host': host, 'port': port, 'deployment_id': metadata['deployment_id'],
        'consumer_directory': str(consumer_directory), 'local_server_changed': local['changed']}


def activate(consumer_environment, broker_directory, marker, *, control):
    directory = Path(broker_directory)
    target = directory / 'conf.d/modulinkr.conf'
    candidate = directory / 'modulinkr-mtls.conf.pending'
    if not candidate.is_file():
        raise ValueError('mqtt_preparation_required')
    previous, consumer_previous = target.read_bytes(), Path(consumer_environment).read_bytes()
    previously_active = Path(marker).is_file()
    try:
        atomic_public(target, candidate.read_bytes(), mode=0o644)
        identity = Path(consumer_environment).parent / 'mqtt-consumer'
        update_environment(consumer_environment, {
            'MODULINKR_MQTT_HOST': 'localhost', 'MODULINKR_MQTT_PORT': 8884,
            'MODULINKR_MQTT_AUTHENTICATION': 'client_certificate', 'MODULINKR_MQTT_TLS': 1,
            'MODULINKR_MQTT_CAFILE': identity / 'broker-ca.pem',
            'MODULINKR_MQTT_CERTFILE': identity / 'client.pem', 'MODULINKR_MQTT_KEYFILE': identity / 'client.key',
        }, remove=('MODULINKR_MQTT_USER','MODULINKR_MQTT_PASS','MODULINKR_MQTT_TLS_INSECURE'))
        control('restart', 'mosquitto.service')
        control('restart', 'modulinkr-consumer.service')
        control('is-active', 'mosquitto.service')
        control('is-active', 'modulinkr-consumer.service')
        atomic_public(marker, b'client_certificate\n', mode=0o644)
    except Exception:
        atomic_public(target, previous, mode=0o644)
        atomic_public(consumer_environment, consumer_previous, mode=0o600)
        if not previously_active:
            Path(marker).unlink(missing_ok=True)
        control('restart', 'mosquitto.service')
        control('restart', 'modulinkr-consumer.service')
        raise


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--activate', action='store_true')
    args = parser.parse_args(argv)
    if os.geteuid() != 0:
        parser.error('root_required')
    try:
        consumer = pwd.getpwnam('modulinkr-consumer')
        result = prepare(Settings.from_environment(), '/etc/modulinkr/broker.env', '/etc/modulinkr/consumer.env',
            '/etc/mosquitto', mosquitto_group=grp.getgrnam('mosquitto').gr_gid,
            consumer_owner=(consumer.pw_uid, consumer.pw_gid))
        result['apparmor'] = prepare_apparmor('/etc/mosquitto')
        if args.activate:
            def control(action, service):
                subprocess.run(['systemctl', action, service], capture_output=True, check=True, timeout=45)
            activate('/etc/modulinkr/consumer.env', '/etc/mosquitto', '/etc/modulinkr/mqtt-mtls.enabled', control=control)
        print(json.dumps({**result, 'state': 'active' if args.activate else 'prepared'}))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        parser.exit(1, 'ERROR: mqtt_security_installation_failed\n')


if __name__ == '__main__': main()
