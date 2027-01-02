"""Captura y recupera el estado del Servidor en una instalación compatible."""

import argparse
import base64
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
import grp
import hashlib
import hmac
from itertools import groupby
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time


DATABASES = ('modulinkr', 'modulinkr_identity')
MODES = ('native', 'compose')
RUNTIME_CHECKS = ('postgresql', 'keycloak', 'api', 'mqtt')
EQUIPMENT_RECOVERY = 'equipment-recovery.json'
EQUIPMENT_SUSPENDED = 'suspended'
EQUIPMENT_REENROLLED = 'gateway_reenrolled'
EQUIPMENT_ERROR = 'server_backup_trust_recovery_required'
EQUIPMENT_FIELDS = ('snapshot_id', 'deployment_id', 'device_uid', 'api_fingerprint', 'mqtt_fingerprint')
EQUIPMENT_REGISTRY_PROOF = 'equipment-registry-proof.json'
EQUIPMENT_REGISTRY_ACTIVATIONS = 'equipment-registry-activations'
EQUIPMENT_REGISTRY_PINS = Path('/etc/modulinkr/equipment-registry-trust')
EQUIPMENT_REGISTRY_CHALLENGE_TTL = 300
EQUIPMENT_REGISTRY_RADIO_FIELDS = ('anchor_operation', 'previous_gateway_uid', 'radio_generation',
                                   'radio_profile_sha256', 'gateway_uid_is_new')
MANIFEST = 'server.json'
SIGNATURE = 'server.sig'
PUBLIC_KEY = 'server.pub'
SIGNING_DOMAIN = b'modulinkr/server-backup/v1\x00'
SCHEMA = 1
MAX_METADATA = 1024 * 1024
MAX_FILE = 1024 ** 4
PATH_SEGMENT = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,98}\Z')
HEX = re.compile(r'[0-9a-f]{64}\Z')
EQUIPMENT_UID = re.compile(r'[0-9a-f]{12}\Z')
DEPLOYMENT_SCHEMA = re.compile(r'ml_[0-9a-f]{12}\Z')
RESTORE_OPERATION = re.compile(r'[0-9a-f]{32}\Z')
VERSION = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.+-]{0,39}\Z')
HOST = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\Z')
VERIFIER = re.compile(r'SCRAM-SHA-256\$[1-9][0-9]*:[A-Za-z0-9+/]+=*\$[A-Za-z0-9+/]+=*:[A-Za-z0-9+/]+=*\Z')
ACCOUNTS = {'root', 'adm', 'postgres', 'mosquitto', 'modulinkr-api', 'modulinkr-pki',
            'modulinkr-keycloak', 'modulinkr-consumer', 'modulinkr-updates', 'www-data'}
SOCKET = '/var/run/postgresql'
FILE_DIR = 'files/'
DB_PATHS = tuple('db/' + name + '.dump' for name in DATABASES)
ROLES_PATH = 'db/roles.json'
IDENTITY_STATE = 'var/lib/modulinkr-keycloak/'
IDENTITY_CONFIG = 'etc/modulinkr-keycloak/'
PRIV_CONFIG = 'etc/modulinkr/'
INSTALLED_SERVER_RELEASE = 'opt/modulinkr/update-versions/server'
MODE_CONFIG = {
    'native': ('etc/modulinkr-bootstrap', 'var/lib/modulinkr-api', 'var/lib/modulinkr-pki',
               INSTALLED_SERVER_RELEASE),
    'compose': ('etc/modulinkr/bootstrap', 'var/lib/modulinkr/api', 'var/lib/modulinkr/pki',
                'var/lib/modulinkr/server-version'),
}
ROLE_NAMES = {
    'native': ('modulinkr', 'modulinkr_ro', 'modulinkr-api', 'modulinkr_identity'),
    'compose': ('modulinkr_consumer', 'modulinkr-api', 'modulinkr_identity'),
}
NATIVE_SERVICES = (
    'modulinkr-mqtt-policy.timer', 'modulinkr-mqtt-consumer-identity.timer',
    'modulinkr-certificate-inventory.timer', 'modulinkr-server-tls-renewal.timer',
    'modulinkr-mqtt-policy.service', 'modulinkr-mqtt-consumer-identity.service',
    'modulinkr-certificate-inventory.service', 'modulinkr-server-tls-renewal.service',
    'modulinkr-server-operations.service', 'modulinkr-update-distribution.service',
    'modulinkr-external-mcp.service', 'modulinkr-mcp-registration.service',
    'modulinkr-external-mqtt.service', 'modulinkr-query-access.service',
    'modulinkr-monitor.service', 'modulinkr-consumer.service', 'modulinkr-alarms.service',
    'nginx.service', 'modulinkr-api.service', 'modulinkr-keycloak.service',
    'mosquitto.service', 'modulinkr-pki.service',
)
COMPOSE_SERVICES = ('external-mcp', 'mcp-registration', 'external-mqtt', 'query-access', 'maintenance', 'tls-renewal', 'consumer', 'monitor', 'alarms',
                    'proxy', 'api', 'identity', 'broker', 'authority')
COMPOSE_HOST = Path('/opt/modulinkr-container-source/deploy/server')
COMPOSE_UPDATE_STATE = Path('/var/lib/modulinkr-compose-updates/server')
COMPOSE_UPDATE_UNIT = Path('/etc/systemd/system/modulinkr-compose-updates-server.service')
COMPOSE_CAPTURE_LABEL = 'com.modulinkr.backup.capture'
COMPOSE_CAPTURE_PERMITS = 'compose-capture-permits'
CONTAINER_CAPTURE_PERMITS = Path('/run/modulinkr-backup-capture-permits')
NATIVE_UPDATE_STATE = Path('/var/lib/modulinkr-package-update')
BOOTSTRAP_STATE = Path('/var/lib/modulinkr-bootstrap')
CONTROL_DIR = Path('/var/lib/modulinkr-backup')
CONTAINER_CONTROL_DIR = Path('/var/lib/modulinkr/backup-control')
HISTORY_MIGRATIONS = ('017_replacement_history_readers.sql', '018_replacement_catalog_receipts.sql',
                      '019_server_availability.sql', '020_node_health_identity.sql', '021_node_activation.sql')
INSTALLED_MIGRATIONS = Path('/opt/modulinkr/db/migrations')
QUERY_ACCESS_POLICY = Path('/opt/modulinkr/api/query_access.sql')
# La revocación elimina también las solicitudes vinculadas a la concesión recuperada.
# Se actúa solo sobre la candidata, antes de intercambiar las bases.
MCP_RESTORE_POLICY = """DO $restore$
BEGIN
    IF to_regclass('modulinkr_mcp.service') IS NOT NULL THEN
        UPDATE modulinkr_mcp.service SET enabled=false;
        DELETE FROM modulinkr_mcp.clients;
        IF EXISTS (SELECT FROM modulinkr_mcp.commands) THEN
            RAISE EXCEPTION 'mcp_restore_commands_pending';
        END IF;
    END IF;
END $restore$;"""


class BackupError(ValueError):
    pass


def _command(*argv, input=None, stream=None, output=subprocess.PIPE, timeout=120,
             failure='server_backup_command_failed', forward_error=False):
    options = ('PATH', 'LANG', 'LC_ALL', 'HOME')
    environment = {name: os.environ[name] for name in options if name in os.environ}
    try:
        return subprocess.run([str(item) for item in argv], input=input, stdin=stream, stdout=output,
                              stderr=subprocess.PIPE, check=True, env=environment,
                              timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError) as error:
        if forward_error and isinstance(getattr(error, 'stderr', None), bytes):
            codes = re.findall(rb'^server_backup_[a-z0-9_]{1,64}$', error.stderr, re.MULTILINE)
            if codes:
                failure = codes[-1].decode()
        raise BackupError(failure) from None


def _json(value):
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')) + '\n').encode()


def _object(entries):
    result = {}
    for key, value in entries:
        if key in result:
            raise BackupError('server_backup_manifest_invalid')
        result[key] = value
    return result


def _decode(value):
    return json.loads(value, object_pairs_hook=_object)


def _private_dir(path, *, create=False):
    path = Path(path)
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise BackupError('server_backup_directory_untrusted')
    return path


@contextmanager
def _regular(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FILE:
            raise BackupError('server_backup_file_invalid')
        yield stream, info


def _read(path, limit=MAX_METADATA):
    with _regular(path) as (stream, info):
        if info.st_size > limit:
            raise BackupError('server_backup_file_invalid')
        value = stream.read(limit + 1)
        if len(value) != info.st_size:
            raise BackupError('server_backup_file_invalid')
        return value


def _sync_dir(directory):
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.backup-', delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            temporary.replace(path)
            _sync_dir(path.parent)
        finally:
            temporary.unlink(missing_ok=True)


def _fingerprint(public_key):
    return hashlib.sha256(public_key).hexdigest()


def _signer(control):
    key = control / 'signing.pem'
    if not key.exists():
        _write(key, _command('openssl', 'genpkey', '-algorithm', 'ED25519'))
    with _regular(key) as (_, info):
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise BackupError('server_backup_signer_untrusted')
    public_key = _command('openssl', 'pkey', '-in', key, '-pubout', '-outform', 'DER')
    return key, public_key


def _sign(key, value):
    # Ed25519 requiere un fichero de entrada con tamaño conocido para la firma de una sola pasada.
    with tempfile.NamedTemporaryFile() as stream:
        stream.write(SIGNING_DOMAIN + value)
        stream.flush()
        return _command('openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', key, '-in', stream.name)


def _verify_signature(public, signature, raw):
    with tempfile.NamedTemporaryFile() as message:
        message.write(SIGNING_DOMAIN + raw)
        message.flush()
        try:
            _command('openssl', 'pkeyutl', '-verify', '-rawin', '-pubin', '-keyform', 'DER',
                     '-inkey', public, '-sigfile', signature, '-in', message.name)
        except BackupError:
            raise BackupError('server_backup_signature_invalid') from None


def _metadata(info):
    owner = pwd.getpwuid(info.st_uid).pw_name
    group = grp.getgrgid(info.st_gid).gr_name
    mode = stat.S_IMODE(info.st_mode)
    if owner not in ACCOUNTS or group not in ACCOUNTS or mode & ~0o755:
        raise BackupError('server_backup_file_permissions')
    return {'owner': owner, 'group': group, 'mode': mode}


def _digest(stream):
    return hashlib.file_digest(stream, 'sha256').hexdigest()


def _segments(value):
    parts = value.split('/')
    if len(value) > 220 or len(parts) > 12 or any(not PATH_SEGMENT.fullmatch(part) for part in parts):
        raise BackupError('server_backup_path_invalid')
    return parts


def _path(root, relative, *, missing_parents=False):
    parts = _segments(relative)
    current = root
    for part in parts[:-1]:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            if missing_parents:
                continue
            raise
        if not stat.S_ISDIR(info.st_mode):
            raise BackupError('server_backup_path_invalid')
    return current / parts[-1]


@dataclass(frozen=True)
class Selection:
    files: frozenset
    trees: frozenset
    required: frozenset

    def contains(self, relative):
        return relative in self.files or any(relative.startswith(name + '/') for name in self.trees)


def _selection(mode, *, include_recovery_authority=True):
    secret_base, app, authority, _version = MODE_CONFIG[mode]
    required = {PRIV_CONFIG + name for name in ('api-proxy-secret', 'mqtt-endpoint.json',
                'user-management.json', 'pki/root_ca.crt', 'pki/client_ca.pem', 'pki/provisioner-password',
                'mqtt-consumer/client.pem', 'mqtt-consumer/client.key', 'mqtt-consumer/broker-ca.pem')}
    required.update({IDENTITY_CONFIG + 'keycloak.conf', IDENTITY_CONFIG + 'bootstrap.json',
                     IDENTITY_STATE + 'install.json', IDENTITY_STATE + 'realm.json',
                     app + '/identities.sqlite', authority + '/initialized.json',
                     authority + '/intermediate-password', authority + '/secrets/intermediate_ca_key',
                     authority + '/certs/intermediate_ca.crt', authority + '/config/ca.json'})
    files = required | {
        PRIV_CONFIG + 'certificate-inventory.json', PRIV_CONFIG + 'mqtt-mtls.enabled',
        PRIV_CONFIG + 'viewer-certificate-policy.json', PRIV_CONFIG + 'update-distribution.conf',
        PRIV_CONFIG + 'update-distribution/github-app.pem',
        IDENTITY_CONFIG + 'recovery.json', IDENTITY_STATE + 'https.json',
        app + '/node-config.key', app + '/mqtt-policy-status.json', app + '/alarms.sqlite',
        app + '/smtp.sqlite', app + '/users.sqlite',
    }
    if include_recovery_authority is True:
        files.add(app + '/node-replacement.key')
    trees = {PRIV_CONFIG + name for name in ('pki/consumer-issuer', 'mqtt-consumer', 'viewer-certificates')}
    trees.update({IDENTITY_CONFIG + 'gateways', PRIV_CONFIG + 'mcp-applications',
                  PRIV_CONFIG + 'mcp-registrations',
                  PRIV_CONFIG + 'viewer-address',
                  authority + '/certs', authority + '/config', authority + '/db'})
    if mode == 'native':
        required.update({PRIV_CONFIG + 'database.env', PRIV_CONFIG + 'api.env', PRIV_CONFIG + 'consumer.env',
                         PRIV_CONFIG + 'broker.env', IDENTITY_CONFIG + 'runtime.env',
                         'etc/nginx/conf.d/modulinkr-api.conf', 'etc/nginx/conf.d/modulinkr-keycloak.conf',
                         'etc/mosquitto/conf.d/modulinkr.conf', secret_base + '/service-host',
                         secret_base + '/tls-ca.pem', secret_base + '/tls.pem', secret_base + '/tls.key'})
        files.update({PRIV_CONFIG + 'monitor.env', PRIV_CONFIG + 'external-mcp.env',
                      'etc/mosquitto/passwd', 'etc/mosquitto/modulinkr.acl',
                      'var/lib/mosquitto/mosquitto.db', 'var/lib/modulinkr-mqtt-policy/state.json'})
        files.update(secret_base + '/' + name for name in ('database', 'mqtt-bootstrap', 'renewal-host',
                      'webroot-acme.json', 'tls-generation'))
        trees.update({'etc/mosquitto/certs', 'etc/mosquitto/modulinkr-local', 'var/lib/modulinkr-bootstrap/gateways'})
    else:
        required.update({PRIV_CONFIG + 'nginx.conf', PRIV_CONFIG + 'server-tls/server.pem',
                         PRIV_CONFIG + 'server-tls/server.key', PRIV_CONFIG + 'server-tls/service-ca.pem',
                         PRIV_CONFIG + 'server-tls/host', 'var/lib/modulinkr/broker/mosquitto.conf',
                         secret_base + '/postgres-identity', secret_base + '/postgres-consumer'})
        files.add(PRIV_CONFIG + 'mcp-deployment')
        files.update(secret_base + '/' + name for name in ('api-proxy', 'identity-bootstrap',
                      'gateway.csr', 'gateway.pem', 'service-ca.key', 'service-ca.srl', 'service-cert.ext'))
        trees.update({PRIV_CONFIG + 'server-tls', 'var/lib/modulinkr/broker'})
    return Selection(frozenset(files | required), frozenset(trees), frozenset(required))


def _equipment_trust(mode):
    secret_base, app, authority, _version = MODE_CONFIG[mode]
    files = {app + '/identities.sqlite', app + '/node-replacement.key', app + '/mqtt-policy-status.json'}
    files.update(PRIV_CONFIG + name for name in ('api-proxy-secret', 'mqtt-endpoint.json', 'mqtt-mtls.enabled',
                 'certificate-inventory.json', 'viewer-certificate-policy.json'))
    trees = {authority, *(PRIV_CONFIG + name for name in ('pki', 'mqtt-consumer', 'viewer-certificates'))}
    if mode == 'native':
        files.update({'etc/nginx/conf.d/modulinkr-api.conf', 'etc/nginx/conf.d/modulinkr-keycloak.conf',
                      'etc/mosquitto/conf.d/modulinkr.conf', 'etc/mosquitto/passwd', 'etc/mosquitto/modulinkr.acl',
                      'var/lib/mosquitto/mosquitto.db', 'var/lib/modulinkr-mqtt-policy/state.json',
                      PRIV_CONFIG + 'broker.env'})
        files.update(secret_base + '/' + name for name in ('service-host', 'tls-ca.pem', 'tls.pem', 'tls.key',
                     'renewal-host', 'webroot-acme.json', 'tls-generation', 'mqtt-bootstrap'))
        trees.update({'etc/mosquitto/certs', 'etc/mosquitto/modulinkr-local', 'var/lib/modulinkr-bootstrap/gateways'})
    else:
        files.add(PRIV_CONFIG + 'nginx.conf')
        files.update(secret_base + '/' + name for name in ('api-proxy', 'gateway.csr', 'gateway.pem',
                     'service-ca.key', 'service-ca.srl', 'service-cert.ext'))
        trees.update({PRIV_CONFIG + 'server-tls', 'var/lib/modulinkr/broker'})
    return Selection(frozenset(files), frozenset(trees), frozenset())


def _require_equipment_registry(root, mode):
    try:
        path = _path(root, MODE_CONFIG[mode][1] + '/identities.sqlite')
        with _regular(path), closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as registry:
            if (registry.execute('PRAGMA quick_check').fetchall() != [('ok',)]
                    or not registry.execute('SELECT 1 FROM certificates LIMIT 1').fetchone()):
                raise BackupError('server_backup_trust_recovery_required')
            registry.execute('SELECT device_uid, purpose, deployment_id, publisher_id FROM mqtt_bindings LIMIT 1')
    except (OSError, sqlite3.Error, BackupError):
        raise BackupError('server_backup_trust_recovery_required') from None


def _validate_recovery_broker(root, mode):
    broker = ('etc/mosquitto/conf.d/modulinkr.conf' if mode == 'native'
              else 'var/lib/modulinkr/broker/mosquitto.conf')
    try:
        marker = _path(root, PRIV_CONFIG + 'mqtt-mtls.enabled')
        if _read(marker, 64).strip() != b'client_certificate':
            raise ValueError()
        lines = [line.strip() for line in _read(_path(root, broker)).decode('utf-8').splitlines()]
        settings = [line.split() for line in lines if line and not line.startswith('#')]
        listeners = [index for index, value in enumerate(settings) if value[0] == 'listener']
        alternative = {'password_file', 'auth_plugin', 'plugin', 'psk_file', 'plugin_opt_config_file',
                       'include_dir', 'include'}
        if (len(listeners) != 2 or settings[listeners[1]] != ['listener', '8884', '127.0.0.1']
                or [entry for entry in settings if entry[0] == 'per_listener_settings'] != [['per_listener_settings', 'false']]
                or [entry for entry in settings if entry[0] == 'allow_anonymous'] != [['allow_anonymous', 'false']]
                or any(entry[0] in alternative for entry in settings)):
            raise ValueError()
        for start, end in zip(listeners, (*listeners[1:], len(settings))):
            listener = settings[start:end]
            for name in ('require_certificate', 'use_identity_as_username'):
                if [entry for entry in listener if entry[0] == name] != [[name, 'true']]:
                    raise ValueError()
    except (OSError, ValueError):
        raise BackupError('server_backup_trust_recovery_required') from None


def _excluded(relative):
    name = relative.rsplit('/', 1)[-1]
    return (name in {'LOCK', 'lock', 'root_ca_key', 'root_ca_key.pem', 'root-backup-passphrase'}
            or relative.startswith(PRIV_CONFIG + 'viewer-certificates/')
            and name not in {'certbot.ini', 'organization-chain.pem', 'organization-root.pem'}
            or name.endswith(('.sock', '.pid', '.sqlite-wal', '.sqlite-shm', '.sqlite-journal')))


def _copy_sqlite(source, target):
    try:
        with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as existing, closing(sqlite3.connect(target)) as snapshot:
            last_progress = time.monotonic()

            def check_progress(status, remaining, total):
                nonlocal last_progress
                if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    if time.monotonic() - last_progress >= 5:
                        raise BackupError('server_backup_sqlite_invalid')
                else:
                    last_progress = time.monotonic()

            existing.backup(snapshot, progress=check_progress)
            if snapshot.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                raise BackupError('server_backup_sqlite_invalid')
    except sqlite3.Error:
        raise BackupError('server_backup_sqlite_invalid') from None


def _copy_files(root, stage, selection):
    selected = set(selection.files)
    for relative in selection.trees:
        base = _path(root, relative, missing_parents=True)
        if not base.exists() and not base.is_symlink():
            continue
        if base.is_symlink() or not base.is_dir():
            raise BackupError('server_backup_path_invalid')
        for directory, subdirectories, filenames in os.walk(base, followlinks=False):
            for name in subdirectories:
                if (Path(directory) / name).is_symlink():
                    raise BackupError('server_backup_path_invalid')
            selected.update(str((Path(directory) / name).relative_to(root))
                            for name in filenames if not name.startswith('.'))
    result = {}
    for relative in sorted(selected):
        source = _path(root, relative, missing_parents=True)
        if _excluded(relative) or not source.exists() and not source.is_symlink():
            continue
        name = FILE_DIR + relative
        target = stage / name
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with _regular(source) as (stream, info), target.open('xb') as output:
            metadata = _metadata(info)
            os.fchmod(output.fileno(), 0o600)
            if relative.endswith('.sqlite'):
                _copy_sqlite(source, target)
            else:
                shutil.copyfileobj(stream, output)
                if output.tell() != info.st_size:
                    raise BackupError('server_backup_file_changed')
            output.flush()
            os.fsync(output.fileno())
        result[name] = metadata
    if any(FILE_DIR + relative not in result for relative in selection.required):
        raise BackupError('server_backup_material_missing')
    return result


def _sql_json(value):
    return f"convert_from(decode('{_json(value).hex()}', 'hex'), 'UTF8')::jsonb"


def _replacement_lineages(rows):
    return {origin: list(lineage) for origin, lineage in groupby(rows, key=lambda row: row['origin'])}


def _replacement_suffix(live, restored, live_uid, restored_uid):
    if len(restored) > len(live):
        raise BackupError('server_backup_identity_history_conflict')
    receipts = []
    for current, archived in zip(live, restored):
        if any(current[field] != archived[field] for field in ('retired_uid', 'replacement_uid', 'cutoff_at')):
            raise BackupError('server_backup_identity_history_conflict')
        operation = current['operation_id']
        if operation is None:
            continue
        if archived['operation_id'] is None:
            receipts.append({'replacement_id': archived['replacement_id'], 'operation_id': operation,
                             'catalog_digest': current['catalog_digest']})
        elif operation != archived['operation_id'] or current['catalog_digest'] != archived['catalog_digest']:
            raise BackupError('server_backup_identity_history_conflict')
    additions = live[len(restored):]
    owner = restored_uid
    previous_cut = datetime.fromisoformat(restored[-1]['cutoff_at']) if restored else None
    for replacement in additions:
        cutoff = datetime.fromisoformat(replacement['cutoff_at'])
        if replacement['retired_uid'] != owner or (previous_cut is not None and cutoff < previous_cut):
            raise BackupError('server_backup_identity_history_conflict')
        owner, previous_cut = replacement['replacement_uid'], cutoff
    if owner != live_uid:
        raise BackupError('server_backup_identity_history_conflict')
    return additions, receipts


def _replacement_projection(origin, additions, current, previous):
    current_uid = additions[-1]['replacement_uid']
    current_catalogs = {(row['device_uid'], row['tag']): row for row in current['catalogs']}
    previous_catalogs = {(row['device_uid'], row['tag']): row for row in previous['catalogs']}
    current_channels = {row['source_id']: row for row in current['channels']}
    previous_channels = {row['source_id']: row for row in previous['channels']}
    location = current['location']
    active_catalog = current_catalogs.get((current_uid, location['catalog_tag'])) if location else None
    if not active_catalog:
        raise BackupError('server_backup_identity_history_conflict')
    if {key for key, channel in current_channels.items() if channel['active_to'] is None} != set(active_catalog['channel_ids']):
        raise BackupError('server_backup_identity_history_conflict')
    channel_map = {}
    channel_ids = set()
    attributes = ('read_id', 'name', 'unit')
    for key, catalog in current_catalogs.items():
        readings = catalog['catalog_json']['reads']
        source_ids = catalog['channel_ids']
        if len(readings) != len(source_ids) or len(set(source_ids)) != len(source_ids):
            raise BackupError('server_backup_identity_history_conflict')
        channel_ids.update(source_ids)
        for reading, source_id in zip(readings, source_ids):
            channel = current_channels.get(source_id)
            if channel is None or any(channel[field] != reading.get(label) for field, label in
                                      zip(attributes, ('id', 'name', 'unit'))):
                raise BackupError('server_backup_identity_history_conflict')
        if key not in previous_catalogs:
            continue
        archived = previous_catalogs[key]
        if (archived['catalog_json']['reads'] != readings
                or archived['catalog_json'].get('location') != catalog['catalog_json'].get('location')
                or len(archived['channel_ids']) != len(source_ids)):
            raise BackupError('server_backup_identity_history_conflict')
        for source_id, target_id in zip(source_ids, archived['channel_ids']):
            target = previous_channels.get(target_id)
            if (target is None or any(target[field] != current_channels[source_id][field] for field in attributes)
                    or channel_map.setdefault(source_id, target_id) != target_id):
                raise BackupError('server_backup_identity_history_conflict')
    if previous_catalogs.keys() - current_catalogs.keys() or len(set(channel_map.values())) != len(channel_map):
        raise BackupError('server_backup_identity_history_conflict')
    return {
        'origin': origin, 'device_uid': current_uid, 'location': location, 'cuts': additions,
        'catalogs': list(current_catalogs.values()), 'incidents': current['incidents'],
        'channels': [{**current_channels[key], 'target_id': channel_map.get(key)} for key in sorted(channel_ids)],
    }


def _identity_incidents_sql(schema, origin, incidents):
    return f'''DELETE FROM {schema}.identity_incidents WHERE origin={origin}
            AND kind IN ('node_conflict', 'catalog_conflict');
        INSERT INTO {schema}.identity_incidents(kind, origin, detail, created_at)
        SELECT kind, {origin}, detail, created_at FROM jsonb_to_recordset({_sql_json(incidents)})
            AS incident(kind text, detail text, created_at timestamptz);'''


def _replacement_receipts_sql(schema, origin, receipts):
    return f'''UPDATE {schema}.identity_node_replacements AS target
        SET operation_id=receipt.operation_id, catalog_digest=receipt.catalog_digest
        FROM jsonb_to_recordset({_sql_json(receipts)}) AS receipt(
            replacement_id bigint, operation_id text, catalog_digest text)
        WHERE target.origin={origin} AND target.replacement_id=receipt.replacement_id;'''


def history_migration_sql(filename, mode):
    """Registra en la candidata el mismo archivo que se instala en una base nueva."""
    if filename not in HISTORY_MIGRATIONS or mode not in MODES:
        raise BackupError('server_backup_database_incomplete')
    source = _read(INSTALLED_MIGRATIONS / filename)
    transaction = source.decode('utf-8').strip()
    if not transaction.startswith('BEGIN;') or not transaction.endswith('\nCOMMIT;'):
        raise BackupError('server_backup_database_incomplete')
    checksum = hashlib.sha256(source).hexdigest()
    consumer = ROLE_NAMES[mode][0]
    return f"""{transaction.removesuffix('COMMIT;')}
        INSERT INTO public.schema_migrations(filename,checksum) VALUES ('{filename}','{checksum}')
            ON CONFLICT (filename) DO NOTHING;
        DO $migration_check$
        BEGIN
            IF NOT EXISTS (SELECT FROM public.schema_migrations
                           WHERE filename='{filename}' AND checksum='{checksum}') THEN
                RAISE EXCEPTION 'migration_checksum_mismatch';
            END IF;
        END $migration_check$;
        REVOKE ALL ON public.schema_migrations, public.deployment_readers FROM "{consumer}";
        COMMIT;"""


class Postgres:
    def _run(self, utility, *arguments, **options):
        return _command('runuser', '-u', 'postgres', '--', utility, *arguments, **options)

    def sql(self, database, sql):
        return self._run('psql', '-X', '-qAt', '--no-password', '-v', 'ON_ERROR_STOP=1',
                         '-h', SOCKET, '-d', database, input=sql.encode()).decode().strip()

    def major(self):
        return int(self.sql('postgres', 'SHOW server_version_num;')) // 10000

    def sizes(self):
        return {name: int(self.sql(name, 'SELECT pg_database_size(current_database());')) for name in DATABASES}

    def extensions(self, database):
        return _decode(self.sql(database, "SELECT COALESCE(json_object_agg(extname, extversion), '{}') FROM pg_extension WHERE extname <> 'plpgsql';"))

    def dump(self, database, target):
        with target.open('xb') as stream:
            os.fchmod(stream.fileno(), 0o600)
            # Las credenciales y permisos de las herramientas no se reactivan al restaurar la instalación.
            exclusions = ('--exclude-schema=query_' + '[0-9a-f]' * 12, '--exclude-table-data=modulinkr_queries.clients',
                          '--exclude-table-data=modulinkr_queries.health', '--exclude-table-data=modulinkr_mcp.clients',
                          '--exclude-table-data=modulinkr_mcp.commands',
                          '--exclude-table-data=modulinkr_mcp.activity') if database == DATABASES[0] else ()
            self._run('pg_dump', '--format=custom', '--no-password', '-h', SOCKET, '-d', database, *exclusions,
                      output=stream, timeout=3600, failure='server_backup_postgres_dump_failed')
            stream.flush()
            os.fsync(stream.fileno())

    def verifier_snapshot(self, mode):
        names = ', '.join("'" + name + "'" for name in ROLE_NAMES[mode])
        sql = ("SELECT json_object_agg(rolname, rolpassword) FROM pg_authid "
               f"WHERE rolname IN ({names}) AND rolcanlogin AND NOT "
               "(rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls);")
        return _roles(_decode(self.sql('postgres', sql)), mode)

    def validate_target(self, manifest):
        if self.major() != manifest['postgres_major']:
            raise BackupError('server_backup_postgres_incompatible')
        directory = self.sql('postgres', 'SHOW data_directory;')
        needed = sum(manifest['database_sizes'].values())
        if shutil.disk_usage(directory).free < needed + max(needed // 4, 64 * 1024 * 1024):
            raise BackupError('server_backup_insufficient_space')
        for name, expected in manifest['extensions'].items():
            actual = self.extensions(name)
            if expected != actual:
                raise BackupError('server_backup_extensions_incompatible')
            if 'timescaledb' in expected:
                preload = self.sql(name, 'SHOW shared_preload_libraries;')
                if 'timescaledb' not in [item.strip().strip('"') for item in preload.split(',')]:
                    raise BackupError('server_backup_timescale_unavailable')

    def restore_database(self, archive, database, name, extensions, mode):
        owner = ROLE_NAMES[mode][0] if database == DATABASES[0] else DATABASES[1]
        self.sql('postgres', f'''CREATE DATABASE "{name}" OWNER "{owner}" TEMPLATE template0
            ALLOW_CONNECTIONS false CONNECTION LIMIT 0;
            BEGIN;
            REVOKE ALL ON DATABASE "{name}" FROM PUBLIC;
            ALTER DATABASE "{name}" ALLOW_CONNECTIONS true;
            COMMIT;''')
        if 'timescaledb' in extensions:
            version = extensions['timescaledb']
            self.sql(name, f"CREATE EXTENSION timescaledb VERSION '{version}';")
            self.sql(name, 'SELECT public.timescaledb_pre_restore();')
        # La autenticidad de la copia completa se comprueba antes de crear esta sesión.
        # Se preservan los propietarios y permisos de los objetos incluidos en PostgreSQL.
        with _regular(archive) as (stream, _):
            self._run('pg_restore', '--format=custom', '--single-transaction', '--no-password',
                      '--no-subscriptions', '--no-publications', '--no-tablespaces', '-h', SOCKET,
                      '-d', name, stream=stream, timeout=3600, failure='server_backup_postgres_restore_failed')
        if 'timescaledb' in extensions:
            self.sql(name, 'SELECT public.timescaledb_post_restore();')
        if self.extensions(name) != extensions:
            raise BackupError('server_backup_extensions_incompatible')
        expected = (
            ('public.cloud_resources', 'public.deployment_readers', 'public.schema_migrations',
             'modulinkr_configuration.node_config_revisions', 'public.identity_node_replacements')
            if database == DATABASES[0] else ('public.realm', 'public.user_entity')
        )
        if self.sql(name, "SELECT " + " AND ".join(f"to_regclass('{table}') IS NOT NULL" for table in expected) + ";") != 't':
            raise BackupError('server_backup_database_incomplete')
        if database == DATABASES[0]:
            try:
                migrations = [history_migration_sql(filename, mode) for filename in HISTORY_MIGRATIONS]
                # La política procede del Servidor de destino, incluso si la copia aún no contenía las vistas.
                if QUERY_ACCESS_POLICY.is_file():
                    migrations.append(_read(QUERY_ACCESS_POLICY).decode('utf-8'))
            except (OSError, UnicodeError) as error:
                raise BackupError('server_backup_database_incomplete') from error
            for migration in migrations:
                self.sql(name, migration)
            self.sql(name, MCP_RESTORE_POLICY)

    def replacement_inventory(self, database):
        schemas = self.sql(database, "SELECT nspname FROM pg_namespace WHERE nspname ~ '^ml_[0-9a-f]{12}$';")
        result = {}
        for schema in schemas.splitlines():
            if not DEPLOYMENT_SCHEMA.fullmatch(schema):
                raise BackupError('server_backup_database_incomplete')
            rows = _decode(self.sql(database, f'''SELECT COALESCE(json_agg(entry), '[]') FROM (
                SELECT origin, retired_uid, replacement_uid, replacement_id,
                    to_jsonb(cut)->>'operation_id' AS operation_id, to_jsonb(cut)->>'catalog_digest' AS catalog_digest,
                    to_char(cutoff_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"') AS cutoff_at
                FROM {schema}.identity_node_replacements cut ORDER BY origin, replacement_id
            ) entry;'''))
            result[schema] = _replacement_lineages(rows)
        return result

    def replacement_state(self, database, schema, origin, involved, successor=None):
        uids = f'SELECT jsonb_array_elements_text({_sql_json(sorted(involved))})'
        projection = "'catalogs', '[]'::json, 'channels', '[]'::json, 'location', NULL"
        if successor is not None:
            projection = f''' 'catalogs', COALESCE((SELECT json_agg(c) FROM (
                SELECT device_uid, tag, origin, channel_ids, catalog_json FROM {schema}.identity_catalogs
                WHERE origin={origin} AND device_uid IN ({uids}) ORDER BY device_uid, tag) c), '[]'),
                'channels', COALESCE((SELECT json_agg(c) FROM (
                SELECT channel_id AS source_id, read_id, name, unit, position, active_from, active_to
                FROM {schema}.channels WHERE node_id={origin} ORDER BY channel_id) c), '[]'),
                'location', (SELECT row_to_json(l) FROM {schema}.node_location_configs l
                WHERE origin={origin} AND device_uid IN (SELECT jsonb_array_elements_text({_sql_json([successor])})))'''
        return _decode(self.sql(database, f'''SELECT json_build_object(
            'owner', (SELECT device_uid FROM {schema}.nodes WHERE node_id={origin}),
            'overlap', EXISTS (SELECT 1 FROM {schema}.nodes WHERE node_id<>{origin} AND device_uid IN ({uids})),
            'assignments', COALESCE((SELECT json_agg(row_to_json(a) ORDER BY a.operation_id)
                FROM {schema}.identity_assignment_changes a WHERE a.previous_origin={origin}
                    OR a.origin={origin} OR a.device_uid IN ({uids})), '[]'),
            'incidents', COALESCE((SELECT json_agg(i ORDER BY i.kind) FROM {schema}.identity_incidents i
                WHERE origin={origin} AND kind IN ('node_conflict', 'catalog_conflict')), '[]'),
                {projection});'''))

    def apply_replacement_projection(self, database, schema, projection, receipts):
        origin = projection['origin']
        # Los canales de la copia pueden estar referenciados por muestras. Se reservan IDs para los nuevos.
        self.sql(database, f'''BEGIN;
            CREATE TEMP TABLE replacement_payload ON COMMIT DROP AS SELECT {_sql_json(projection)} AS data;
            CREATE TEMP TABLE replacement_channels ON COMMIT DROP AS SELECT c.*, c.target_id IS NULL AS allocate_id
            FROM replacement_payload p, jsonb_to_recordset(p.data->'channels') AS c(
                source_id bigint, target_id bigint, read_id text, name text, unit text, position smallint,
                active_from timestamptz, active_to timestamptz);
            UPDATE replacement_channels SET target_id=nextval(pg_get_serial_sequence('{schema}.channels','channel_id'))
            WHERE allocate_id;
            UPDATE {schema}.channels SET active_to=(p.data->'cuts'->0->>'cutoff_at')::timestamptz
            FROM replacement_payload p WHERE node_id={origin} AND active_to IS NULL;
            UPDATE {schema}.channels c SET position=m.position, active_to=m.active_to
            FROM replacement_channels m WHERE c.channel_id=m.target_id AND NOT m.allocate_id;
            INSERT INTO {schema}.channels(channel_id, node_id, read_id, name, unit, position, active_from, active_to)
            OVERRIDING SYSTEM VALUE SELECT target_id, {origin}, read_id, name, unit, position, active_from, active_to
            FROM replacement_channels WHERE allocate_id;
            INSERT INTO {schema}.identity_catalogs(device_uid, tag, origin, channel_ids, catalog_json)
            SELECT cat.device_uid, cat.tag, {origin}, ARRAY(SELECT m.target_id
                FROM unnest(cat.channel_ids) WITH ORDINALITY AS source(id, position)
                JOIN replacement_channels m ON m.source_id=source.id ORDER BY source.position), cat.catalog_json
            FROM replacement_payload p, jsonb_to_recordset(p.data->'catalogs') AS cat(
                device_uid text, tag text, channel_ids bigint[], catalog_json jsonb)
            ON CONFLICT(device_uid, tag) DO UPDATE SET catalog_json=EXCLUDED.catalog_json;
            {_replacement_receipts_sql(schema, origin, receipts)}
            INSERT INTO {schema}.identity_node_replacements(
                origin, retired_uid, replacement_uid, cutoff_at, operation_id, catalog_digest)
            SELECT {origin}, item->>'retired_uid', item->>'replacement_uid', (item->>'cutoff_at')::timestamptz,
                item->>'operation_id', item->>'catalog_digest'
            FROM replacement_payload p, jsonb_array_elements(p.data->'cuts') WITH ORDINALITY AS c(item, step)
            ORDER BY step;
            UPDATE {schema}.nodes SET device_uid=p.data->>'device_uid'
            FROM replacement_payload p WHERE node_id={origin};
            {_identity_incidents_sql(schema, origin, projection['incidents'])}
            INSERT INTO {schema}.node_location_configs(device_uid, origin, catalog_tag, location)
            SELECT p.data->>'device_uid', {origin}, p.data->'location'->>'catalog_tag', p.data->'location'->'location'
            FROM replacement_payload p ON CONFLICT(device_uid) DO UPDATE
            SET origin=EXCLUDED.origin, catalog_tag=EXCLUDED.catalog_tag, location=EXCLUDED.location;
            COMMIT;''')

    def activation_history(self, database):
        if self.sql(database, "SELECT coalesce(to_regclass('modulinkr_configuration.node_activation_changes')::text,'');") == '':
            return {}
        rows = _decode(self.sql(database, """SELECT coalesce(json_agg(entry), '[]') FROM (
            SELECT deployment_id,operation_id,node_id,device_uid,active,changed_at
            FROM modulinkr_configuration.node_activation_changes ORDER BY deployment_id,change_id
        ) entry;"""))
        return {key: list(group) for key, group in groupby(rows, key=lambda row: row['deployment_id'])}

    def preserve_activations(self, database, candidate):
        live = self.activation_history(database)
        restored = self.activation_history(candidate)
        pending = []
        for deployment in sorted(live.keys() | restored.keys()):
            recorded, archived = live.get(deployment, []), restored.get(deployment, [])
            if recorded[:len(archived)] != archived:
                raise BackupError('server_backup_identity_history_conflict')
            pending.extend(recorded[len(archived):])
        if not pending:
            return

        # Se repiten las operaciones confirmadas con las comprobaciones de la migración 021.
        # El corte de cada canal corresponde al instante original de la baja.
        self.sql(candidate, f"""BEGIN;
            DO $recover$
            DECLARE
                item record;
                scope text;
                open_channels bigint[];
            BEGIN
                FOR item IN SELECT * FROM jsonb_to_recordset({_sql_json(pending)})
                    AS changes(deployment_id text, operation_id text, node_id integer, device_uid text,
                               active boolean, changed_at bigint)
                LOOP
                    scope := 'ml_' || item.deployment_id;
                    IF NOT item.active THEN
                        EXECUTE format('SELECT array_agg(channel_id) FROM %I.channels
                            WHERE node_id=$1 AND active_to IS NULL',scope)
                            INTO open_channels USING item.node_id;
                    END IF;
                    IF modulinkr_configuration.set_node_active(item.deployment_id,item.node_id,
                            item.device_uid,item.operation_id,item.active) IS NULL THEN
                        RAISE EXCEPTION 'server_backup_identity_history_conflict';
                    END IF;
                    UPDATE modulinkr_configuration.node_activation_changes SET changed_at=item.changed_at
                        WHERE deployment_id=item.deployment_id AND operation_id=item.operation_id;
                    IF NOT item.active THEN
                        EXECUTE format('UPDATE %I.channels SET active_to=to_timestamp($1)
                            WHERE channel_id=ANY($2)',scope) USING item.changed_at,open_channels;
                    END IF;
                END LOOP;
            END $recover$;
            COMMIT;""")

    def preserve_replacements(self, database, candidate):
        self.preserve_activations(database, candidate)
        live = self.replacement_inventory(database)
        restored = self.replacement_inventory(candidate)
        for schema in sorted(live.keys() | restored.keys()):
            live_lineages, restored_lineages = live.get(schema, {}), restored.get(schema, {})
            for origin in sorted(live_lineages.keys() | restored_lineages.keys()):
                if schema not in live or schema not in restored:
                    raise BackupError('server_backup_identity_history_conflict')
                journal, archived = live_lineages.get(origin, []), restored_lineages.get(origin, [])
                involved = {row[field] for row in journal + archived for field in ('retired_uid', 'replacement_uid')}
                # El sufijo nuevo se aplica sobre el catálogo de la misma ficha que existe en ambos estados.
                later = journal[len(archived):]
                affected = {row[field] for row in later for field in ('retired_uid', 'replacement_uid')}
                successor = later[-1]['replacement_uid'] if later else None
                current = self.replacement_state(database, schema, origin, involved)
                previous = self.replacement_state(candidate, schema, origin, involved)
                if current['assignments'] != previous['assignments']:
                    raise BackupError('server_backup_identity_history_conflict')
                additions, receipts = _replacement_suffix(journal, archived, current['owner'], previous['owner'])
                if not additions:
                    updates = []
                    if receipts:
                        updates.append(_replacement_receipts_sql(schema, origin, receipts))
                    if current['incidents'] != previous['incidents']:
                        updates.append(_identity_incidents_sql(schema, origin, current['incidents']))
                    if updates:
                        self.sql(candidate, f"BEGIN; {' '.join(updates)} COMMIT;")
                    continue
                current = self.replacement_state(database, schema, origin, affected, successor)
                previous = self.replacement_state(candidate, schema, origin, affected, successor)
                if current['overlap'] or previous['overlap']:
                    raise BackupError('server_backup_identity_history_conflict')
                projection = _replacement_projection(origin, additions, current, previous)
                self.apply_replacement_projection(candidate, schema, projection, receipts)

    def drop(self, names):
        for name in names:
            self.sql('postgres', f'DROP DATABASE IF EXISTS "{name}";')


def _roles(value, mode):
    if (not isinstance(value, dict) or set(value) != set(ROLE_NAMES[mode])
            or any(item is None and role != 'modulinkr-api' for role, item in value.items())
            or any(item is not None and (not isinstance(item, str) or len(item) > 512 or not VERIFIER.fullmatch(item))
                   for item in value.values())):
        raise BackupError('server_backup_postgres_roles_incompatible')
    return value


def _state(root, mode):
    identity = _decode(_read(root / IDENTITY_STATE / 'install.json'))
    host, version = identity['hostname'], identity['version']
    try:
        release_bytes = _read(root / INSTALLED_SERVER_RELEASE, 80)
    except FileNotFoundError:
        if mode != 'compose':
            raise
        release_bytes = _read(root / MODE_CONFIG[mode][3], 80)
    release = release_bytes.decode().strip()
    if (len(host) > 253 or not HOST.fullmatch(host) or not VERSION.fullmatch(version)
            or not VERSION.fullmatch(release)):
        raise BackupError('server_backup_version_invalid')
    return host, version, release


def _capture(stage, mode, root, control, *, include_recovery_authority=False):
    if (root / IDENTITY_STATE / 'server-address.pending').exists():
        raise BackupError('server_backup_transaction_pending')
    stage = _private_dir(stage)
    if any(stage.iterdir()):
        raise BackupError('server_backup_stage_not_empty')
    captured = datetime.now(timezone.utc).isoformat()
    pg = Postgres()
    host, keycloak, release = _state(root, mode)
    stage.joinpath('db').mkdir(mode=0o700)
    files = _copy_files(root, stage, _selection(mode, include_recovery_authority=include_recovery_authority))
    for database, name in zip(DATABASES, DB_PATHS):
        pg.dump(database, stage / name)
        files[name] = {}
    _write(stage / ROLES_PATH, _json(pg.verifier_snapshot(mode)))
    files[ROLES_PATH] = {}
    for name, metadata in files.items():
        with _regular(stage / name) as (stream, info):
            metadata.update(size=info.st_size, sha256=_digest(stream))
    private, public = _signer(control)
    manifest = {'schema': SCHEMA, 'mode': mode, 'host': host, 'created_at': captured, 'keycloak_version': keycloak,
                'server_version': release, 'postgres_major': pg.major(),
                'database_sizes': pg.sizes(),
                'extensions': {name: pg.extensions(name) for name in DATABASES},
                'source_fingerprint': _fingerprint(public), 'files': files}
    raw = _json(manifest)
    _write(stage / MANIFEST, raw)
    _write(stage / PUBLIC_KEY, public)
    _write(stage / SIGNATURE, _sign(private, raw))
    inspect(stage, trusted_fingerprint=manifest['source_fingerprint'], expected_host=host)
    return _summary(manifest, raw)


def _summary(manifest, raw):
    value = {key: token for key, token in manifest.items() if key != 'files'}
    return {**value, 'snapshot_id': hashlib.sha256(raw).hexdigest()}


def _parse_manifest(raw):
    manifest = _decode(raw)
    keys = {'schema', 'mode', 'host', 'created_at', 'keycloak_version', 'server_version', 'postgres_major', 'database_sizes',
            'extensions', 'source_fingerprint', 'files'}
    if (not isinstance(manifest, dict) or set(manifest) != keys or type(manifest['schema']) is not int
            or manifest['schema'] != SCHEMA or manifest['mode'] not in MODES
            or type(manifest['postgres_major']) is not int or not 14 <= manifest['postgres_major'] <= 18
            or not all(isinstance(manifest[key], str) and VERSION.fullmatch(manifest[key])
                       for key in ('keycloak_version', 'server_version'))
            or not isinstance(manifest['host'], str) or len(manifest['host']) > 253 or not HOST.fullmatch(manifest['host'])
            or not isinstance(manifest['source_fingerprint'], str) or not HEX.fullmatch(manifest['source_fingerprint'])
            or not isinstance(manifest['database_sizes'], dict) or set(manifest['database_sizes']) != set(DATABASES)
            or any(type(size) is not int or not 0 < size <= MAX_FILE for size in manifest['database_sizes'].values())
            or not isinstance(manifest['extensions'], dict) or set(manifest['extensions']) != set(DATABASES)
            or not isinstance(manifest['files'], dict) or not 1 <= len(manifest['files']) <= 4000):
        raise BackupError('server_backup_manifest_invalid')
    try:
        stamp = datetime.fromisoformat(manifest['created_at'])
        if stamp.tzinfo is None or stamp.astimezone(timezone.utc).isoformat() != manifest['created_at']:
            raise ValueError
    except (TypeError, ValueError):
        raise BackupError('server_backup_manifest_invalid') from None
    for extensions in manifest['extensions'].values():
        if (not isinstance(extensions, dict) or set(extensions) - {'timescaledb'}
                or any(not isinstance(value, str) or not VERSION.fullmatch(value) for value in extensions.values())):
            raise BackupError('server_backup_extensions_incompatible')
    return manifest


def _validate_file(name, metadata, selection):
    required = {'sha256', 'size'}
    if name.startswith(FILE_DIR):
        relative = name[len(FILE_DIR):]
        _segments(relative)
        if not selection.contains(relative) or _excluded(relative):
            raise BackupError('server_backup_path_invalid')
        required |= {'owner', 'group', 'mode'}
    elif name not in (*DB_PATHS, ROLES_PATH):
        raise BackupError('server_backup_path_invalid')
    if (not isinstance(metadata, dict) or set(metadata) != required
            or type(metadata['size']) is not int or not 0 <= metadata['size'] <= MAX_FILE
            or not isinstance(metadata['sha256'], str) or not HEX.fullmatch(metadata['sha256'])):
        raise BackupError('server_backup_manifest_invalid')
    if name.startswith(FILE_DIR) and (
            metadata['owner'] not in ACCOUNTS or metadata['group'] not in ACCOUNTS
            or type(metadata['mode']) is not int or not 0 <= metadata['mode'] <= 0o755 or metadata['mode'] & ~0o755):
        raise BackupError('server_backup_file_permissions')


def _signed_manifest(stage, trusted_fingerprint, expected_host=None):
    stage = _private_dir(stage)
    if not isinstance(trusted_fingerprint, str) or not HEX.fullmatch(trusted_fingerprint):
        raise BackupError('server_backup_fingerprint_required')
    public, signature = stage / PUBLIC_KEY, stage / SIGNATURE
    public_key = _read(public, 128)
    if not hmac.compare_digest(_fingerprint(public_key), trusted_fingerprint):
        raise BackupError('server_backup_source_untrusted')
    if (len(public_key) != 44 or not public_key.startswith(bytes.fromhex('302a300506032b6570032100'))
            or len(_read(signature, 64)) != 64):
        raise BackupError('server_backup_signature_invalid')
    raw = _read(stage / MANIFEST)
    _verify_signature(public, signature, raw)
    manifest = _parse_manifest(raw)
    if manifest['source_fingerprint'] != trusted_fingerprint:
        raise BackupError('server_backup_source_untrusted')
    if expected_host is not None and manifest['host'] != expected_host:
        raise BackupError('server_backup_host_mismatch')
    return manifest, raw


def _inspect(stage, trusted_fingerprint, expected_host=None):
    stage = Path(stage)
    manifest, raw = _signed_manifest(stage, trusted_fingerprint, expected_host)
    selection = _selection(manifest['mode'])
    files = manifest['files']
    required = {FILE_DIR + relative for relative in selection.required} | set(DB_PATHS) | {ROLES_PATH}
    if not required <= files.keys():
        raise BackupError('server_backup_material_missing')
    found = set()
    for directory, subdirectories, filenames in os.walk(stage, followlinks=False):
        if any((Path(directory) / name).is_symlink() for name in subdirectories):
            raise BackupError('server_backup_path_invalid')
        found.update(str((Path(directory) / name).relative_to(stage)) for name in filenames)
    if found != files.keys() | {MANIFEST, PUBLIC_KEY, SIGNATURE}:
        raise BackupError('server_backup_manifest_invalid')
    for name, metadata in files.items():
        _validate_file(name, metadata, selection)
        with _regular(_path(stage, name)) as (stream, info):
            if info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise BackupError('server_backup_file_permissions')
            if info.st_size != metadata['size'] or not hmac.compare_digest(_digest(stream), metadata['sha256']):
                raise BackupError('server_backup_checksum_mismatch')
            if name in DB_PATHS:
                stream.seek(0)
                if stream.read(5) != b'PGDMP':
                    raise BackupError('server_backup_postgres_dump_invalid')
    return manifest, raw


def _address_target(root, control, mode, original, target, trusted_fingerprint):
    # El historial pertenece al destino. No se importa del contenido de la copia.
    state = root / IDENTITY_STATE
    try:
        if ((state / 'server-address.pending').exists() or (control / 'prepared.json').exists()
                or not (control / 'signing.pem').is_file() or _state(root, mode)[0] != target):
            raise BackupError('server_backup_host_mismatch')
        with _regular(state / 'server-address.json') as (stream, info):
            if info.st_uid != os.geteuid() or info.st_mode & 0o077 or info.st_size > 16384:
                raise BackupError('server_backup_host_mismatch')
            history = _decode(stream.read())
        deployment = history['deployment_id']
        settings = _decode(_read(root / PRIV_CONFIG / 'user-management.json'))
        if (history['host'] != target or not isinstance(history['aliases'], list) or original not in history['aliases']
                or not _matches(EQUIPMENT_UID, deployment) or not _matches(RESTORE_OPERATION, history['request_id'])
                or settings['issuer'] != 'https://' + target + '/realms/modulinkr'
                or {item['deployment_id'] for item in settings['gateway_clients'].values()} != {deployment}):
            raise BackupError('server_backup_host_mismatch')
        if not hmac.compare_digest(_fingerprint(_signer(control)[1]), trusted_fingerprint):
            raise BackupError('server_backup_destination_mismatch')
        return deployment
    except (OSError, KeyError, TypeError, AttributeError):
        raise BackupError('server_backup_host_mismatch') from None


def _source_address(stage, original, deployment):
    settings = _decode(_read(stage / FILE_DIR / PRIV_CONFIG / 'user-management.json'))
    if (settings['issuer'] != 'https://' + original + '/realms/modulinkr'
            or {item['deployment_id'] for item in settings['gateway_clients'].values()} != {deployment}
            or _decode(_read(stage / FILE_DIR / IDENTITY_STATE / 'install.json'))['hostname'] != original):
        raise BackupError('server_backup_host_mismatch')


def inspect(stage, *, trusted_fingerprint, expected_host=None, allow_previous=True):
    stage = Path(stage)
    manifest, raw = _inspect(stage, trusted_fingerprint, None if allow_previous else expected_host)
    result = _summary(manifest, raw)
    if expected_host is not None and expected_host != manifest['host']:
        try:
            if _mode(None) != manifest['mode'] or _equipment_recovery(CONTROL_DIR) is not None:
                raise BackupError('server_backup_host_mismatch')
            options = dict(mode=manifest['mode'], original=manifest['host'], target=expected_host,
                           trusted_fingerprint=trusted_fingerprint)
            if manifest['mode'] == 'compose':
                deployment = _compose_job(_compose(), 'address-target', options=options)['deployment']
            else:
                deployment = _address_target(Path('/'), CONTROL_DIR, **options)
            _source_address(stage, manifest['host'], deployment)
        except (ValueError, KeyError, OSError, TypeError):
            raise BackupError('server_backup_host_mismatch') from None
        result['target_host'] = expected_host
    return result


@contextmanager
def _lock(control, *, mode=None):
    directory = _private_dir(control, create=True)
    descriptor = os.open(directory / 'lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'rb') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BackupError('server_backup_busy') from None
        if mode == 'native':
            markers = (NATIVE_UPDATE_STATE / 'pending-server' / 'journal.json', NATIVE_UPDATE_STATE / 'postgres-review')
        elif mode == 'compose':
            markers = (COMPOSE_UPDATE_STATE / 'transaction.json',)
        else:
            markers = ()
        if any(os.path.lexists(path) for path in markers):
            raise BackupError('server_backup_transaction_pending')
        yield directory


def _active_native():
    return [unit for unit in NATIVE_SERVICES
            if subprocess.run(['systemctl', 'is-active', '--quiet', unit], check=False).returncode == 0]


def _native_services(action, services):
    for service in services:
        _command('systemctl', action, service, timeout=180)


def _compose():
    directory = COMPOSE_HOST
    config = _read(BOOTSTRAP_STATE / 'compose.env').decode()
    marker = COMPOSE_UPDATE_STATE / 'compose-blueprint'
    base = directory
    if os.path.lexists(marker):
        try:
            identifier = _read(marker, 128).decode().strip()
            if not HEX.fullmatch(identifier):
                raise ValueError()
            base = marker.parent / 'blueprints' / identifier
            for path in (marker, base / 'compose.yml', base / 'compose.updates.yml'):
                with _regular(path) as (_, info):
                    if path.resolve(strict=True) != path or info.st_uid != os.geteuid() or info.st_mode & 0o022:
                        raise ValueError()
        except (OSError, ValueError):
            raise BackupError('server_backup_compose_layout_invalid') from None
    arguments = ['docker', '--host', 'unix:///var/run/docker.sock', 'compose',
                 '--project-name', 'modulinkr-server', '--project-directory', directory,
                 '--env-file', BOOTSTRAP_STATE / 'compose.env', '-f', base / 'compose.yml']
    if 'MODULINKR_COHOSTED=1' in config.splitlines():
        arguments += ['-f', directory / 'compose.cohosted.yml']
    if any(line.startswith('MODULINKR_PUBLIC_TLS_PROBE_PORT=') for line in config.splitlines()):
        arguments += ['-f', directory / 'compose.public-tls-probe.yml']
    if base != directory or COMPOSE_UPDATE_UNIT.is_file():
        arguments += ['-f', base / 'compose.updates.yml']
    return arguments


def _compose_job(compose, action, stage=None, *, options=None, capture_permit=None, timeout=7200):
    script = Path(__file__).resolve()
    argv = [*compose, '--profile', 'bootstrap', 'run', '--rm', '--no-deps', '-T', '--entrypoint',
            'python3', '-v', str(script) + ':/run/modulinkr-backup-tool.py:ro']
    if stage is not None:
        canonical = str(_private_dir(stage).resolve())
        if ':' in canonical or '\n' in canonical:
            raise BackupError('server_backup_path_invalid')
        access = 'rw' if action == 'capture' else 'ro'
        argv += ['-v', canonical + ':/run/modulinkr-backup-transfer:' + access]
    if capture_permit is not None:
        directory = str(capture_permit.parent.resolve())
        if ':' in directory or '\n' in directory:
            raise BackupError('server_backup_path_invalid')
        argv += ['--label', f'{COMPOSE_CAPTURE_LABEL}={capture_permit.name}',
                 '-v', f'{directory}:{CONTAINER_CAPTURE_PERMITS}:ro']
        options = {**(options or {}), 'capture_worker': capture_permit.name}
    output = _command(*argv, 'bootstrap', '-I', '/run/modulinkr-backup-tool.py', '_worker', action,
                      input=_json(options or {}), timeout=timeout, forward_error=True)
    return _decode(output)


def _close_compose_capture(control, worker):
    if not _matches(RESTORE_OPERATION, worker):
        raise BackupError('server_backup_transaction_invalid')
    permits = _private_dir(control / COMPOSE_CAPTURE_PERMITS, create=True)
    # Se impide que un contenedor iniciado tarde abra la captura al recuperar los servicios.
    (permits / worker).unlink(missing_ok=True)
    _sync_dir(permits)
    docker = ('docker', '--host', 'unix:///var/run/docker.sock', 'container')
    listing = (*docker, 'ls', '--quiet', '--no-trunc', '--filter', 'label=com.docker.compose.project=modulinkr-server',
               '--filter', f'label={COMPOSE_CAPTURE_LABEL}={worker}')
    containers = _command(*listing).decode('ascii').splitlines()
    if any(not HEX.fullmatch(container) for container in containers):
        raise BackupError('server_backup_transaction_invalid')
    if containers:
        try:
            _command(*docker, 'wait', *containers, timeout=30)
        except BackupError:
            # Compose puede retirar su contenedor mientras Docker prepara la espera.
            if _command(*listing).strip():
                raise


def _service_controller(mode):
    if mode == 'native':
        services = _active_native()
        return services, _native_services, None
    compose = _compose()
    running = set(_command(*compose, 'ps', '--services', '--status', 'running').decode().splitlines())
    if not {'entry', 'database'} <= running:
        raise BackupError('server_backup_service_unavailable')

    def operate(action, services):
        if services:
            _command(*compose, action, *services, timeout=480)

    return [name for name in COMPOSE_SERVICES if name in running], operate, compose


def _services_stop(operate, services):
    try:
        operate('stop', services)
    except BackupError:
        operate('start', list(reversed(services)))
        raise


def _mode(mode):
    if mode is not None:
        if mode not in MODES:
            raise BackupError('server_backup_mode_invalid')
        return mode
    native = (BOOTSTRAP_STATE / 'installation.json').is_file()
    compose = (BOOTSTRAP_STATE / 'compose-installation.json').is_file()
    if native == compose:
        raise BackupError('server_backup_mode_invalid')
    return 'compose' if compose else 'native'


def signer(*, mode=None):
    mode = _mode(mode)
    with _lock(CONTROL_DIR) as control:
        if mode == 'compose':
            return _compose_job(_compose(), 'signer')
        _, public = _signer(control)
        return {'source_fingerprint': _fingerprint(public)}


def capture(stage, *, mode=None, operation_id=None, include_recovery_authority=False):
    stage, mode = Path(stage), _mode(mode)
    stage = _private_dir(stage)
    if any(stage.iterdir()):
        raise BackupError('server_backup_stage_not_empty')
    with _lock(CONTROL_DIR, mode=mode) as control:
        if _equipment_recovery(control) is not None:
            raise BackupError(EQUIPMENT_ERROR)
        resume = control / 'resume.json'
        if resume.exists() or (control / 'transaction').exists():
            raise BackupError('server_backup_transaction_pending')
        services, operate, compose = _service_controller(mode)
        details = {'mode': mode, 'services': services, 'operation': 'capture'}
        if operation_id is not None:
            details['capture_id'] = operation_id
        worker = secrets.token_hex(16) if compose is not None else None
        if worker is not None:
            details['capture_worker'] = worker
        _write(resume, _json(details))
        try:
            if worker is not None:
                permits = _private_dir(control / COMPOSE_CAPTURE_PERMITS, create=True)
                permit = permits / worker
                _write(permit, b'')
            _services_stop(operate, services)
            if compose is not None:
                return _compose_job(compose, 'capture', stage, capture_permit=permit,
                                    options={'include_recovery_authority': include_recovery_authority is True})
            return _capture(stage, mode, Path('/'), control, include_recovery_authority=include_recovery_authority)
        finally:
            if worker is not None:
                _close_compose_capture(control, worker)
            operate('start', list(reversed(services)))
            resume.unlink()
            _sync_dir(control)


def _destination_empty(mode):
    known = (BOOTSTRAP_STATE / 'installation.json', BOOTSTRAP_STATE / 'compose-installation.json',
             BOOTSTRAP_STATE / 'compose.env', COMPOSE_HOST.parent.parent,
             Path('/etc/modulinkr/database.env'), Path('/etc/modulinkr/api.env'),
             Path('/etc/modulinkr-keycloak/keycloak.conf'), Path('/var/lib/modulinkr-pki/initialized.json'),
             Path('/var/backups/modulinkr-pki/root_ca_key.pem'))
    if any(path.exists() or path.is_symlink() for path in known):
        return False
    if Path(SOCKET, '.s.PGSQL.5432').exists():
        names = "', '".join(DATABASES)
        if Postgres().sql('postgres', f"SELECT count(*) FROM pg_database WHERE datname IN ('{names}');") != '0':
            return False
    if mode == 'compose':
        for action in (('volume', 'ls'), ('ps', '-a')):
            objects = _command('docker', '--host', 'unix:///var/run/docker.sock', *action,
                               '--filter', 'label=com.docker.compose.project=modulinkr-server', '-q')
            if objects.strip():
                return False
    return True


def _read_equipment_json(path):
    try:
        with _regular(path) as (stream, info):
            if info.st_uid != os.geteuid() or info.st_mode & 0o077 or not 0 < info.st_size <= 1024:
                raise ValueError()
            raw = stream.read(1025)
        if len(raw) != info.st_size:
            raise ValueError()
        value = _decode(raw)
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise BackupError(EQUIPMENT_ERROR) from None


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _equipment_recovery(control):
    value = _read_equipment_json(control / EQUIPMENT_RECOVERY)
    if value is None:
        return None
    fields = {'state', 'snapshot_id', 'mode'}
    if (not isinstance(value, dict) or set(value) not in (fields, fields | {'data_restored'})
            or value['state'] != 'equipment_pending' or value['mode'] not in MODES
            or not _matches(HEX, value['snapshot_id']) or value.get('data_restored', True) is not True):
        raise BackupError(EQUIPMENT_ERROR)
    return value


def _equipment_confirmation(mode, snapshot_id, deployment_id, device_uid, api_fingerprint, mqtt_fingerprint):
    if (mode not in MODES or not all(_matches(HEX, value) for value in (snapshot_id, api_fingerprint, mqtt_fingerprint))
            or api_fingerprint == mqtt_fingerprint or not all(_matches(EQUIPMENT_UID, value) and value != '0' * 12
                                                              for value in (deployment_id, device_uid))):
        raise BackupError(EQUIPMENT_ERROR)
    return dict(state=EQUIPMENT_REENROLLED, equipment_state=EQUIPMENT_REENROLLED, mode=mode,
                snapshot_id=snapshot_id, deployment_id=deployment_id, device_uid=device_uid,
                api_fingerprint=api_fingerprint, mqtt_fingerprint=mqtt_fingerprint)


def _equipment_receipt(directory, snapshot_id):
    receipt = _read_equipment_json(directory / (snapshot_id + '.json'))
    if receipt is not None:
        if (not isinstance(receipt, dict) or receipt.get('snapshot_id') != snapshot_id
                or receipt != _equipment_confirmation(receipt.get('mode'),
                                                      *(receipt.get(name) for name in EQUIPMENT_FIELDS))):
            raise BackupError(EQUIPMENT_ERROR)
    return receipt


def _latest_equipment_receipt(control):
    try:
        directory = _private_dir(control / 'equipment-receipts')
        current = _read_equipment_json(directory / 'current.json')
    except FileNotFoundError:
        return None
    if current is None:
        return None
    if (not isinstance(current, dict) or set(current) != {'snapshot_id'}
            or not _matches(HEX, current['snapshot_id'])):
        raise BackupError(EQUIPMENT_ERROR)
    receipt = _equipment_receipt(directory, current['snapshot_id'])
    if receipt is None:
        raise BackupError(EQUIPMENT_ERROR)
    return receipt


def _equipment_restore_receipt(control, operation_id, snapshot_id, mode):
    receipt = _restore_receipt(control, operation_id, snapshot_id)
    if (receipt is None or receipt.get('equipment_state') != EQUIPMENT_SUSPENDED
            or any(os.path.lexists(control / name) for name in (
                'prepared.json', 'bootstrap-ready.json', 'resume.json', 'transaction', 'transaction-committed'))
            or _mode(None) != mode):
        raise BackupError(EQUIPMENT_ERROR)
    return receipt


def equipment_status(*, operation_id=None, snapshot_id=None, mode=None):
    receipt_requested = any(value is not None for value in (operation_id, snapshot_id, mode))
    if receipt_requested and (not _matches(RESTORE_OPERATION, operation_id)
                              or not _matches(HEX, snapshot_id) or mode not in MODES):
        raise BackupError('server_backup_operation_invalid')
    with _lock(CONTROL_DIR) as control:
        pending = _equipment_recovery(control)
        if pending is not None:
            status = dict(state=pending['state'], snapshot_id=pending['snapshot_id'], mode=pending['mode'],
                          equipment_state=EQUIPMENT_SUSPENDED)
        else:
            status = _latest_equipment_receipt(control) or {}
        if not receipt_requested:
            return status
        receipt = _equipment_restore_receipt(control, operation_id, snapshot_id, mode)
        if (status.get('snapshot_id') != snapshot_id or status.get('mode') != mode
                or (pending is not None and pending.get('data_restored') is not True)):
            raise BackupError(EQUIPMENT_ERROR)
        if pending is None:
            activated = _recorded_registry_activation(control, operation_id)
            if activated is not None and _registry_activation_matches(activated, status):
                result = activated['activation']
                status = {**status, 'registry_state': 'activated',
                          'registry_radio': {field: result[field] for field in EQUIPMENT_REGISTRY_RADIO_FIELDS}}
        return {**status, 'restored_operation_id': operation_id, 'data_restored': True, 'checks': receipt['checks']}


def _equipment_registry_scope(deployment_id, operation_id, snapshot_id, mode):
    if (not _matches(EQUIPMENT_UID, deployment_id) or deployment_id == '0' * 12
            or not _matches(RESTORE_OPERATION, operation_id) or not _matches(HEX, snapshot_id) or mode not in MODES):
        raise BackupError('server_backup_operation_invalid')
    return dict(deployment_id=deployment_id, operation_id=operation_id, snapshot_id=snapshot_id, mode=mode)


def _equipment_registry_recovery(control, scope, *, require_active=False):
    _equipment_restore_receipt(control, scope['operation_id'], scope['snapshot_id'], scope['mode'])
    pending = _equipment_recovery(control)
    active = _latest_equipment_receipt(control) if pending is None else None
    if active is not None:
        if any(active[field] != scope[field] for field in ('snapshot_id', 'mode', 'deployment_id')):
            raise BackupError(EQUIPMENT_ERROR)
    elif require_active or pending != {'state': 'equipment_pending', 'snapshot_id': scope['snapshot_id'],
                                      'mode': scope['mode'], 'data_restored': True}:
        raise BackupError(EQUIPMENT_ERROR)
    try:
        directory = _private_dir(EQUIPMENT_REGISTRY_PINS)
        with _regular(directory / (scope['deployment_id'] + '.pub')) as (stream, info):
            if info.st_uid != os.geteuid() or info.st_mode & 0o077 or info.st_size != 32:
                raise BackupError(EQUIPMENT_ERROR)
            public = stream.read(33)
        if len(public) != 32:
            raise BackupError(EQUIPMENT_ERROR)
    except (OSError, BackupError):
        raise BackupError(EQUIPMENT_ERROR) from None
    return public, active


def equipment_registry_challenge(*, deployment_id, operation_id, snapshot_id, mode):
    scope = _equipment_registry_scope(deployment_id, operation_id, snapshot_id, mode)
    with _lock(CONTROL_DIR, mode=mode) as control:
        public, _ = _equipment_registry_recovery(control, scope)
        pending = {**scope, 'challenge': secrets.token_hex(32),
                   'expires_at': int(time.time()) + EQUIPMENT_REGISTRY_CHALLENGE_TTL}
        _write(control / EQUIPMENT_REGISTRY_PROOF, _json({**pending, 'pin_sha256': _fingerprint(public)}))
    return pending


def _equipment_verification_request(control, proof, scope, public):
    if (not isinstance(proof, dict) or set(proof) != {'checkpoint', 'attestation', 'signature'}
            or any(not isinstance(value, str) or not value for value in proof.values())
            or len(_json(proof)) > MAX_METADATA - 4096):
        raise BackupError(EQUIPMENT_ERROR)
    pending = _read_equipment_json(control / EQUIPMENT_REGISTRY_PROOF)
    now = int(time.time())
    if (pending is None or set(pending) != (scope.keys() | {'challenge', 'expires_at', 'pin_sha256'})
            or any(pending[name] != value for name, value in scope.items())
            or pending['pin_sha256'] != _fingerprint(public)
            or not _matches(HEX, pending['challenge']) or type(pending['expires_at']) is not int
            or not pending['expires_at'] - EQUIPMENT_REGISTRY_CHALLENGE_TTL <= now < pending['expires_at']):
        raise BackupError(EQUIPMENT_ERROR)
    activated = _recorded_registry_activation(control, scope['operation_id'])
    if activated is not None and activated['challenge'] == pending['challenge']:
        raise BackupError(EQUIPMENT_ERROR)
    return dict(proof=proof, pinned_public_key=public.hex(), challenge=pending['challenge'],
                deployment_id=scope['deployment_id'], operation_id=scope['operation_id'],
                snapshot_id=scope['snapshot_id'], now=now), pending['expires_at'], activated


def verify_equipment_registry(proof, *, deployment_id, operation_id, snapshot_id, mode):
    scope = _equipment_registry_scope(deployment_id, operation_id, snapshot_id, mode)
    with _lock(CONTROL_DIR, mode=mode) as control:
        public, _ = _equipment_registry_recovery(control, scope)
        verification, expires_at, _ = _equipment_verification_request(control, proof, scope, public)
        result = _verify_registry_attestation(mode, **verification)
        if (not isinstance(result, dict) or set(result) != {'epoch', 'generation', 'checkpoint_sha256', 'expires_at'}
                or not _matches(RESTORE_OPERATION, result['epoch']) or result['epoch'] == '0' * 32
                or type(result['generation']) is not int or not 1 <= result['generation'] <= 2**63 - 1
                or not _matches(HEX, result['checkpoint_sha256'])
                or type(result['expires_at']) is not int or not int(time.time()) < min(
                    result['expires_at'], expires_at) <= verification['now'] + EQUIPMENT_REGISTRY_CHALLENGE_TTL):
            raise BackupError(EQUIPMENT_ERROR)
        receipt = {**scope, **result, 'expires_at': min(result['expires_at'], expires_at),
                   'registry_state': 'verified'}
        _write(control / EQUIPMENT_REGISTRY_PROOF, _json(receipt))
        return receipt


_EQUIPMENT_REGISTRY_PROGRAM = """
import sys
sys.path.insert(0, '/opt/modulinkr')
from api.admin import main
raise SystemExit(main([sys.argv[1]]))
"""


def _run_registry_command(mode, action, options):
    python = '/opt/modulinkr/api/.venv/bin/python' if mode == 'native' else '/opt/modulinkr/.venv/bin/python'
    return _command('runuser', '-u', 'modulinkr-api', '--', python, '-I', '-c', _EQUIPMENT_REGISTRY_PROGRAM,
                    action, input=_json(options), timeout=20, failure=EQUIPMENT_ERROR)


def _run_registry_checkpoint_verifier(mode, options):
    return _decode(_run_registry_command(mode, 'verify-equipment-registry-proof', options))


def _verify_registry_attestation(mode, **options):
    if mode == 'compose':
        return _compose_job(_compose(), 'verify-equipment-registry', options=options, timeout=75)
    return _run_registry_checkpoint_verifier(mode, options)


def _export_registry_worker(mode, options):
    raw = _run_registry_command(mode, 'export-equipment-registry', options)
    if not 0 < len(raw) <= 512 * 1024:
        raise BackupError(EQUIPMENT_ERROR)
    return {'checkpoint': base64.b64encode(raw).decode('ascii')}


def export_equipment_registry(*, mode, deployment_id, epoch, generation, gateway_uid=None, radio_profile_sha256=None):
    if (mode not in MODES or not _matches(EQUIPMENT_UID, deployment_id) or deployment_id == '0' * 12
            or not _matches(RESTORE_OPERATION, epoch) or epoch == '0' * 32
            or type(generation) is not int or not 1 <= generation <= 2**63 - 1):
        raise BackupError('server_backup_operation_invalid')
    options = dict(deployment_id=deployment_id, epoch=epoch, generation=generation)
    if (gateway_uid, radio_profile_sha256) != (None, None):
        if (not _matches(EQUIPMENT_UID, gateway_uid) or gateway_uid == '0' * 12
                or not _matches(HEX, radio_profile_sha256) or radio_profile_sha256 == '0' * 64):
            raise BackupError('server_backup_operation_invalid')
        options.update(gateway_uid=gateway_uid, radio_profile_sha256=radio_profile_sha256)
    with _lock(CONTROL_DIR, mode=mode) as control:
        if (_mode(None) != mode or _equipment_recovery(control) is not None
                or any(os.path.lexists(control / name) for name in ('transaction', 'resume.json', 'prepared.json'))):
            raise BackupError(EQUIPMENT_ERROR)
        if mode == 'compose':
            return _compose_job(_compose(), 'export-equipment-registry', options=options, timeout=75)
        return _export_registry_worker(mode, options)


def _archived_equipment_authority(stage, manifest, deployment_id):
    prefix = FILE_DIR + MODE_CONFIG[manifest['mode']][1] + '/'
    names = (prefix + 'node-replacement.key', prefix + 'identities.sqlite')
    files = manifest['files']
    if any(name not in files for name in names):
        raise BackupError(EQUIPMENT_ERROR)
    try:
        selection = _selection(manifest['mode'])
        for name in names:
            _validate_file(name, files[name], selection)
        with _regular(_path(stage, names[0])) as (stream, info):
            if (info.st_uid != os.geteuid() or info.st_mode & 0o077
                    or info.st_size != 32 or files[names[0]]['size'] != 32):
                raise BackupError(EQUIPMENT_ERROR)
            seed = stream.read(33)
            if len(seed) != 32 or _fingerprint(seed) != files[names[0]]['sha256']:
                raise BackupError(EQUIPMENT_ERROR)
        path = _path(stage, names[1])
        with _regular(path) as (stream, info):
            if (info.st_uid != os.geteuid() or info.st_mode & 0o077
                    or info.st_size != files[names[1]]['size'] or _digest(stream) != files[names[1]]['sha256']):
                raise BackupError(EQUIPMENT_ERROR)
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)) as registry:
            registry.execute('PRAGMA trusted_schema = OFF')
            table = registry.execute('''SELECT 1 FROM sqlite_schema
                WHERE type='table' AND name='node_replacement_scoped_keys' ''').fetchone()
            wrapped = (registry.execute('''SELECT wrapped_scalar FROM node_replacement_scoped_keys
                WHERE deployment_id=?''', (deployment_id,)).fetchone() if table else None)
        if wrapped is not None and (type(wrapped[0]) is not bytes or len(wrapped[0]) != 60):
            raise BackupError(EQUIPMENT_ERROR)
    except (OSError, sqlite3.Error):
        raise BackupError(EQUIPMENT_ERROR) from None
    return seed.hex(), wrapped[0].hex() if wrapped else None


def _run_registry_activation(mode, options):
    python = '/opt/modulinkr/api/.venv/bin/python' if mode == 'native' else '/opt/modulinkr/.venv/bin/python'
    program = """
import sys
sys.path.insert(0, '/opt/modulinkr')
from api.admin import activate_equipment_registry_from_backup
raise SystemExit(activate_equipment_registry_from_backup(sys.stdin.buffer, sys.argv[1]))
"""
    return _decode(_command(python, '-I', '-c', program, mode, input=_json(options), timeout=20,
                            failure=EQUIPMENT_ERROR))


def _validate_registry_activation(result):
    fields = {'state', 'deployment_id', 'operation_id', 'snapshot_id', 'gateway_uid', 'epoch', 'generation',
              'checkpoint_sha256', 'node_count'} | set(EQUIPMENT_REGISTRY_RADIO_FIELDS)
    if (not isinstance(result, dict) or result.keys() != fields or result['state'] != 'activated'
            or not all(_matches(EQUIPMENT_UID, result[name]) and result[name] != '0' * 12
                       for name in ('deployment_id', 'gateway_uid', 'previous_gateway_uid'))
            or not all(_matches(RESTORE_OPERATION, result[name])
                       for name in ('operation_id', 'anchor_operation', 'epoch')) or result['epoch'] == '0' * 32
            or not all(_matches(HEX, result[name]) for name in ('snapshot_id', 'checkpoint_sha256'))
            or type(result['generation']) is not int or not 1 <= result['generation'] <= 2**63 - 1
            or type(result['radio_generation']) is not int or not 0 <= result['radio_generation'] <= 0xFFFFFFFF
            or result['radio_generation'] == 0 and result['previous_gateway_uid'] != result['gateway_uid']
            or (result['radio_profile_sha256'] is not None and not _matches(HEX, result['radio_profile_sha256']))
            or type(result['gateway_uid_is_new']) is not bool
            or type(result['node_count']) is not int or not 0 <= result['node_count'] <= 254):
        raise BackupError(EQUIPMENT_ERROR)


def _recorded_registry_activation(control, operation_id):
    try:
        directory = _private_dir(control / EQUIPMENT_REGISTRY_ACTIVATIONS)
        record = _read_equipment_json(directory / (operation_id + '.json'))
    except FileNotFoundError:
        return None
    if record is None:
        return None
    if (record.keys() != {'activation', 'mode', 'gateway_receipt_sha256', 'challenge'} or record['mode'] not in MODES
            or not _matches(HEX, record['gateway_receipt_sha256']) or not _matches(HEX, record['challenge'])):
        raise BackupError(EQUIPMENT_ERROR)
    _validate_registry_activation(record['activation'])
    if record['activation']['operation_id'] != operation_id:
        raise BackupError(EQUIPMENT_ERROR)
    return record


def _registry_activation_matches(record, active):
    result = record['activation']
    return (record['mode'] == active['mode'] and result['snapshot_id'] == active['snapshot_id']
            and result['deployment_id'] == active['deployment_id'] and result['gateway_uid'] == active['device_uid']
            and record['gateway_receipt_sha256'] == _fingerprint(_json(active)))


def _registry_activation_matches_checkpoint(result, checkpoint):
    if result['checkpoint_sha256'] != _fingerprint(checkpoint):
        return False
    try:
        verified = _decode(checkpoint)
        roots = verified['predecessor_roots']
        return (type(roots) is list and bool(roots) and result['previous_gateway_uid'] == roots[-1]
                and result['radio_generation'] == len(roots) - int(result['gateway_uid'] == roots[-1])
                and result['gateway_uid_is_new'] == (result['gateway_uid'] not in roots)
                and result['radio_profile_sha256'] == verified.get('radio_profile_sha256')
                and result['epoch'] == verified['epoch'] and result['generation'] == verified['generation']
                and type(verified['nodes']) is list and result['node_count'] == len(verified['nodes']))
    except (KeyError, TypeError, ValueError, RecursionError):
        return False


def activate_equipment_registry(stage, proof, *, trusted_fingerprint, expected_host, deployment_id,
                                operation_id, snapshot_id, mode):
    scope = _equipment_registry_scope(deployment_id, operation_id, snapshot_id, mode)
    with _lock(CONTROL_DIR, mode=mode) as control:
        public, active = _equipment_registry_recovery(control, scope, require_active=True)
        _, _, existing = _equipment_verification_request(control, proof, scope, public)
        if existing is not None and not _registry_activation_matches(existing, active):
            raise BackupError(EQUIPMENT_ERROR)
        try:
            checkpoint = base64.b64decode(proof['checkpoint'], validate=True)
        except ValueError:
            raise BackupError(EQUIPMENT_ERROR) from None
        manifest, raw = _signed_manifest(stage, trusted_fingerprint, expected_host)
        if manifest['mode'] != mode or _fingerprint(raw) != snapshot_id:
            raise BackupError(EQUIPMENT_ERROR)
        seed, wrapped = _archived_equipment_authority(stage, manifest, deployment_id)
        verification, expires_at, _ = _equipment_verification_request(control, proof, scope, public)
        options = dict(verification=verification, challenge_expires_at=expires_at, gateway_uid=active['device_uid'],
                       archived_seed=seed, archived_scoped_key=wrapped)
        result = (_compose_job(_compose(), 'activate-equipment-registry', options=options, timeout=75)
                  if mode == 'compose' else _run_registry_activation(mode, options))
        _validate_registry_activation(result)
        if (any(result[name] != scope[name] for name in ('deployment_id', 'operation_id', 'snapshot_id'))
                or result['gateway_uid'] != active['device_uid'] or not _registry_activation_matches_checkpoint(result, checkpoint)
                or (existing is not None and existing['activation'] != result)):
            raise BackupError(EQUIPMENT_ERROR)
        if existing is None:
            directory = _private_dir(control / EQUIPMENT_REGISTRY_ACTIVATIONS, create=True)
            record = dict(activation=result, mode=mode, gateway_receipt_sha256=_fingerprint(_json(active)),
                          challenge=verification['challenge'])
            _write(directory / (operation_id + '.json'), _json(record))
            _sync_dir(control)
        _write(control / EQUIPMENT_REGISTRY_PROOF, _json({**result, 'mode': mode, 'registry_state': 'activated'}))
        return result


def confirm_equipment(*, snapshot_id, deployment_id, device_uid, api_fingerprint, mqtt_fingerprint, mode=None,
                      operation_id=None):
    if operation_id is not None and not _matches(RESTORE_OPERATION, operation_id):
        raise BackupError('server_backup_operation_invalid')
    mode = _mode(mode)
    receipt = _equipment_confirmation(mode, snapshot_id, deployment_id, device_uid, api_fingerprint, mqtt_fingerprint)
    with _lock(CONTROL_DIR, mode=mode) as control:
        if operation_id is not None:
            _equipment_restore_receipt(control, operation_id, snapshot_id, mode)
        pending = _equipment_recovery(control)
        latest = _latest_equipment_receipt(control)
        if pending is None and latest == receipt:
            return receipt
        if (pending != {'state': 'equipment_pending', 'snapshot_id': snapshot_id, 'mode': mode, 'data_restored': True}
                or any(os.path.lexists(control / name) for name in ('prepared.json', 'resume.json', 'transaction'))):
            raise BackupError(EQUIPMENT_ERROR)
        directory = _private_dir(control / 'equipment-receipts', create=True)
        recorded = _equipment_receipt(directory, snapshot_id)
        if recorded is None:
            options = {name: receipt[name] for name in EQUIPMENT_FIELDS[1:]}
            if mode == 'compose':
                if _compose_job(_compose(), 'confirm-equipment', options=options) != {'verified': True}:
                    raise BackupError(EQUIPMENT_ERROR)
            else:
                _verify_reenrolled_gateway(mode, options)
            _write(directory / (snapshot_id + '.json'), _json(receipt))
        elif recorded != receipt:
            raise BackupError(EQUIPMENT_ERROR)
        _write(directory / 'current.json', _json({'snapshot_id': snapshot_id}))
        _sync_dir(control)
        (control / EQUIPMENT_RECOVERY).unlink()
        _sync_dir(control)
        return receipt


# La comprobación de la política usa las mismas dependencias y permisos que el API instalado.
_EQUIPMENT_POLICY_PROOF = """
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, '/opt/modulinkr')
from api.configuration import Settings
from api.mqtt_policy import policy_applied

data = json.load(sys.stdin)
settings = Settings.from_environment()
uid, deployment = data['device_uid'], data['deployment_id']
path = Path(settings.registry_path)
if path.is_symlink():
    raise SystemExit(1)
with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=rw', uri=True, timeout=5)) as registry:
    registry.execute('BEGIN IMMEDIATE')
    replacement = registry.execute('''SELECT device_uid, previous_device_uid, activated_at
        FROM gateway_replacements WHERE deployment_id=? AND state='activated' ORDER BY rowid DESC LIMIT 1''',
        (deployment,)).fetchone()
    if replacement is None or replacement[:2] != (uid, deployment) or not replacement[2]:
        raise SystemExit(1)
    provisional = registry.execute('''SELECT 1 FROM certificates WHERE fingerprint=? AND device_uid=?
        AND deployment_id=? AND purpose='gateway_api' AND revoked_at IS NOT NULL''',
        (data['provisional_fingerprint'], deployment, deployment)).fetchone()
    credentials = registry.execute('''SELECT purpose, fingerprint FROM certificates WHERE device_uid=?
        AND deployment_id=? AND revoked_at IS NULL AND expires_at>? AND purpose IN ('gateway_api', 'gateway_mqtt')
        ORDER BY purpose''', (uid, deployment, time.time())).fetchall()
    binding = registry.execute('''SELECT device_uid, publisher_id FROM mqtt_bindings
        WHERE deployment_id=? AND purpose='gateway_mqtt' ''', (deployment,)).fetchall()
    if (provisional is None or credentials != [('gateway_api', data['api_fingerprint']),
            ('gateway_mqtt', data['mqtt_fingerprint'])] or binding != [(uid, 255)]
            or not policy_applied(settings, confirmed_revocations=True, since=replacement[2])):
        raise SystemExit(1)
"""


def _verify_reenrolled_gateway(mode, options):
    deployment = options['deployment_id']
    if not _matches(EQUIPMENT_UID, deployment):
        raise BackupError(EQUIPMENT_ERROR)
    try:
        provisional = (BOOTSTRAP_STATE / 'gateways' / deployment / 'client.pem' if mode == 'native'
                       else Path('/etc/modulinkr/bootstrap/gateway.pem'))
        certificate = _command('openssl', 'x509', '-outform', 'DER', input=_read(provisional, 65536),
                               failure=EQUIPMENT_ERROR)
    except (OSError, BackupError):
        raise BackupError(EQUIPMENT_ERROR) from None
    fingerprint = _fingerprint(certificate)
    if fingerprint in (options['api_fingerprint'], options['mqtt_fingerprint']):
        raise BackupError(EQUIPMENT_ERROR)
    python = '/opt/modulinkr/api/.venv/bin/python' if mode == 'native' else '/opt/modulinkr/.venv/bin/python'
    _command('runuser', '-u', 'modulinkr-api', '--', python, '-I', '-c', _EQUIPMENT_POLICY_PROOF,
             input=_json({**options, 'provisional_fingerprint': fingerprint}), timeout=20, failure=EQUIPMENT_ERROR)


def prepare_target(stage, *, expected_host, trusted_fingerprint, mode, suspend_equipment=False):
    if not suspend_equipment:
        raise BackupError('server_backup_trust_recovery_required')
    mode = _mode(mode)
    verified = inspect(stage, trusted_fingerprint=trusted_fingerprint, expected_host=expected_host, allow_previous=False)
    if verified['mode'] != mode:
        raise BackupError('server_backup_mode_mismatch')
    with _lock(CONTROL_DIR, mode=mode) as control:
        marker = control / 'prepared.json'
        pending = {'state': 'equipment_pending', 'snapshot_id': verified['snapshot_id'], 'mode': mode}
        recorded = _equipment_recovery(control)
        if marker.exists() and _decode(_read(marker)) == verified and recorded == pending:
            return {**verified, 'equipment_state': EQUIPMENT_SUSPENDED}
        if marker.exists() or (recorded is not None and recorded != pending) or not _destination_empty(mode):
            raise BackupError('server_backup_destination_exists')
        if recorded is None:
            _write(control / EQUIPMENT_RECOVERY, _json(pending))
        _write(marker, _json(verified))
    return {**verified, 'equipment_state': EQUIPMENT_SUSPENDED}


def _trusted_target(control, source, compose):
    marker = control / 'prepared.json'
    if marker.exists():
        if _decode(_read(marker)) != source:
            raise BackupError('server_backup_destination_mismatch')
        pending = _equipment_recovery(control)
        if pending != {'state': 'equipment_pending', 'snapshot_id': source['snapshot_id'], 'mode': source['mode']}:
            raise BackupError('server_backup_trust_recovery_required')
        try:
            ready = _decode(_read(control / 'bootstrap-ready.json'))
        except FileNotFoundError:
            raise BackupError('server_backup_trust_recovery_required') from None
        if ready != {'snapshot_id': source['snapshot_id']}:
            raise BackupError('server_backup_destination_mismatch')
        return True
    if _equipment_recovery(control) is not None:
        raise BackupError('server_backup_trust_recovery_required')
    if compose is not None:
        existing = _compose_job(compose, 'existing-signer')
    else:
        if not (control / 'signing.pem').is_file():
            raise BackupError('server_backup_destination_mismatch')
        _, public = _signer(control)
        existing = {'source_fingerprint': _fingerprint(public)}
    if existing.get('source_fingerprint') != source['source_fingerprint']:
        raise BackupError('server_backup_destination_mismatch')
    return False


def _safe_keycloak(root, mode, manifest):
    host, keycloak, release = _state(root, mode)
    if host != manifest['host']:
        raise BackupError('server_backup_host_mismatch')
    if keycloak != manifest['keycloak_version'] or release != manifest['server_version']:
        raise BackupError('server_backup_version_incompatible')
    source_data = _decode(_read(root / IDENTITY_STATE / 'install.json'))
    return source_data['postgresql_port']


def _restore_files(root, stage, files, previous):
    for name in sorted(files.keys() | previous.keys()):
        relative = name[len(FILE_DIR):]
        path = _path(root, relative, missing_parents=True)
        if relative.endswith('.sqlite'):
            for suffix in ('-wal', '-shm', '-journal'):
                path.with_name(path.name + suffix).unlink(missing_ok=True)
        if name not in files:
            if path.exists() or path.is_symlink():
                path.unlink()
                _sync_dir(path.parent)
            continue
        metadata = files[name]
        owner = pwd.getpwnam(metadata['owner']).pw_uid
        group = grp.getgrnam(metadata['group']).gr_gid
        parents = []
        for ancestor in path.parents:
            if ancestor.exists():
                break
            parents.append(ancestor)
        for ancestor in reversed(parents):
            ancestor.mkdir(mode=0o750)
            os.chown(ancestor, owner, group)
            ancestor.chmod(0o750)
            _sync_dir(ancestor.parent)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.backup-', delete=False) as output:
            temporary = Path(output.name)
            try:
                with _regular(_path(stage, name)) as (stream, _):
                    shutil.copyfileobj(stream, output)
                output.flush()
                os.fchown(output.fileno(), owner, group)
                os.fchmod(output.fileno(), metadata['mode'])
                os.fsync(output.fileno())
                temporary.replace(path)
                _sync_dir(path.parent)
            finally:
                temporary.unlink(missing_ok=True)


def _restore_address(root, mode, files, postgres, candidates, deployment, old, target):
    """Adapta solo el destino restaurado, dentro de la transacción que protege los ficheros y ambas bases."""
    if not (_matches(HOST, old) and _matches(HOST, target) and _matches(EQUIPMENT_UID, deployment)):
        raise BackupError('server_backup_host_mismatch')
    source, destination = 'https://' + old, 'https://' + target
    before, after = source + '/realms/modulinkr', destination + '/realms/modulinkr'
    directories = (IDENTITY_CONFIG + 'gateways/', PRIV_CONFIG + 'viewer-address/',
                   PRIV_CONFIG + 'mcp-applications/', PRIV_CONFIG + 'mcp-registrations/')
    keys = {IDENTITY_STATE + 'install.json': ('hostname', old, target),
            IDENTITY_STATE + 'https.json': ('host', old, target),
            PRIV_CONFIG + 'user-management.json': ('issuer', before, after)}
    for name in files:
        relative = name.removeprefix(FILE_DIR)
        path = root / relative
        if relative == IDENTITY_CONFIG + 'keycloak.conf':
            text = _read(path).decode()
            if text.splitlines().count('hostname=' + source) != 1:
                raise BackupError('server_backup_host_mismatch')
            content = re.sub('(?m)^hostname=' + re.escape(source) + '$', 'hostname=' + destination, text).encode()
        elif relative in keys or relative.startswith(directories) and relative.endswith('.json'):
            data = _decode(_read(path))
            key, original, value = keys.get(relative, ('issuer', before, after))
            if data.get(key) != original or data.get('deployment', deployment) != deployment:
                raise BackupError('server_backup_host_mismatch')
            data[key] = value
            if 'resource' in data:
                if data['resource'] != source + '/mcp':
                    raise BackupError('server_backup_host_mismatch')
                data['resource'] = destination + '/mcp'
            content = _json(data)
        elif relative == MODE_CONFIG[mode][1] + '/users.sqlite':
            with sqlite3.connect(path) as connection:
                connection.execute('PRAGMA trusted_schema=OFF')
                for table in ('account_creations', 'account_deletions', 'account_cleanup', 'authority_sync'):
                    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                        connection.execute(f'UPDATE {table} SET issuer=? WHERE issuer=?', (after, before))
            continue
        else:
            continue
        info = path.stat()
        _write(path, content)
        os.chown(path, info.st_uid, info.st_gid)
        os.chmod(path, stat.S_IMODE(info.st_mode))
    changed = postgres.sql(candidates[0], f"""UPDATE modulinkr_mcp.service
        SET issuer='{after}', resource='{destination}/mcp'
        WHERE deployment='{deployment}' AND issuer='{before}' AND resource='{source}/mcp'
        RETURNING deployment;""")
    if changed != deployment:
        raise BackupError('server_backup_host_mismatch')
    # La base candidata de Keycloak sigue aislada. Solo se cambian los clientes propios de este despliegue.
    postgres.sql(candidates[1], f"""BEGIN;
        CREATE TEMP TABLE address_clients ON COMMIT DROP AS
        SELECT c.id FROM public.client c JOIN public.realm r ON r.id=c.realm_id
        JOIN public.client_attributes a ON a.client_id=c.id AND a.name='modulinkr.mcp.deployment'
        WHERE r.name='modulinkr' AND a.value='{deployment}';
        DO $address$ DECLARE updated integer;
        BEGIN
            UPDATE public.client_attributes SET value='{destination}/mcp'
            WHERE client_id IN (SELECT id FROM address_clients)
              AND name='modulinkr.mcp.resource' AND value='{source}/mcp';
            GET DIAGNOSTICS updated = ROW_COUNT;
            IF updated <> (SELECT count(*) FROM address_clients) THEN
                RAISE EXCEPTION 'server_backup_host_mismatch';
            END IF;
            UPDATE public.protocol_mapper_config AS cfg SET value='{destination}/mcp'
            FROM public.protocol_mapper p WHERE cfg.protocol_mapper_id=p.id
              AND cfg.name='included.custom.audience' AND cfg.value='{source}/mcp'
              AND p.name='modulinkr-mcp-audience' AND p.client_id IN (SELECT id FROM address_clients);
            GET DIAGNOSTICS updated = ROW_COUNT;
            IF updated <> (SELECT count(*) FROM address_clients) THEN
                RAISE EXCEPTION 'server_backup_host_mismatch';
            END IF;
        END $address$;
        COMMIT;""")


def _database_names(journal):
    suffix = journal['suffix']
    if not re.fullmatch('[a-f0-9]{16}', suffix):
        raise BackupError('server_backup_transaction_invalid')
    candidates = tuple('ml_candidate_' + suffix + name[-2:] for name in DATABASES)
    previous = tuple('ml_previous_' + suffix + name[-2:] for name in DATABASES)
    return candidates, previous


def _online(pg, names):
    items = "', '".join(names)
    return set(pg.sql('postgres', f"SELECT datname FROM pg_database WHERE datname IN ('{items}');").splitlines())


def _roles_sql(value):
    statements = []
    for role, verifier in value.items():
        password = 'NULL' if verifier is None else "'" + verifier + "'"
        statements.append(f'ALTER ROLE "{role}" PASSWORD {password};')
    return statements


def _database_access_sql(previous, restored):
    # Una concesión posterior puede completar una entrada existente en la lista de acceso.
    # Se reconstruye cada cadena de delegación antes de conceder sus permisos derivados.
    return f'''DO $database_access$
    DECLARE
        access aclitem[];
        restored_access aclitem[];
        owner_id oid;
        owner_name name;
        connection_limit integer;
        permission record;
    BEGIN
        SELECT COALESCE(datacl, acldefault('d', datdba)), datdba, pg_get_userbyid(datdba), datconnlimit
        INTO STRICT access, owner_id, owner_name, connection_limit
        FROM pg_database WHERE datname = '{previous}';

        EXECUTE format('ALTER DATABASE %I OWNER TO %I', '{restored}', owner_name);
        EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC, %I', '{restored}', owner_name);
        LOOP
            SELECT COALESCE(datacl, acldefault('d', datdba)) INTO STRICT restored_access
            FROM pg_database WHERE datname = '{restored}';
            FOR permission IN
                WITH applied AS (SELECT * FROM aclexplode(restored_access)),
                    pending AS (SELECT * FROM aclexplode(access) EXCEPT SELECT * FROM applied)
                SELECT pending.* FROM pending
                WHERE grantor = owner_id OR EXISTS (
                    SELECT FROM applied WHERE applied.grantee = pending.grantor
                      AND applied.privilege_type = pending.privilege_type AND applied.is_grantable
                )
            LOOP
                IF permission.grantor <> owner_id THEN
                    EXECUTE format('SET LOCAL ROLE %I', pg_get_userbyid(permission.grantor));
                END IF;
                EXECUTE format('GRANT %s ON DATABASE %I TO %s%s', permission.privilege_type, '{restored}',
                    CASE WHEN permission.grantee = 0 THEN 'PUBLIC'
                        ELSE quote_ident(pg_get_userbyid(permission.grantee)) END,
                    CASE WHEN permission.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END);
                RESET ROLE;
            END LOOP;
            EXIT WHEN NOT FOUND;
            IF restored_access = (SELECT datacl FROM pg_database WHERE datname = '{restored}') THEN
                RAISE EXCEPTION 'database_access_mismatch';
            END IF;
        END LOOP;

        IF EXISTS (
            (SELECT * FROM aclexplode(access) EXCEPT SELECT * FROM aclexplode(restored_access))
            UNION ALL
            (SELECT * FROM aclexplode(restored_access) EXCEPT SELECT * FROM aclexplode(access))
        ) THEN
            RAISE EXCEPTION 'database_access_mismatch';
        END IF;
        EXECUTE format('ALTER DATABASE %I CONNECTION LIMIT %s', '{restored}', connection_limit);
    END $database_access$;'''


def _swap(pg, old, new, keep, verifiers, *, preserve_access=False):
    statements = [f'ALTER DATABASE "{name}" RENAME TO "{saved}";' for name, saved in zip(old, keep)]
    statements.extend(f'ALTER DATABASE "{name}" RENAME TO "{final}";' for name, final in zip(new, old))
    if preserve_access:
        statements.extend(['SET LOCAL search_path TO pg_catalog, pg_temp;',
                           *(_database_access_sql(saved, name) for name, saved in zip(old, keep))])
    statements.extend(_roles_sql(verifiers))
    pg.sql('postgres', '\n'.join(('BEGIN;', *statements, 'COMMIT;')))


def _restore_empty_root_backup(root, directory, mode):
    secret_base = MODE_CONFIG[mode][0]
    backup = 'var/backups/modulinkr-pki' if mode == 'native' else 'var/lib/modulinkr/root-backup'
    for index, relative in enumerate((backup, secret_base + '/root-backup-passphrase')):
        previous = directory / ('initial-root-' + str(index))
        if previous.exists():
            path = _path(root, relative, missing_parents=True)
            if previous.is_dir() and not path.exists():
                shutil.copytree(previous, path)
            elif previous.is_file() and not path.exists():
                shutil.copy2(previous, path)


def _apply(stage, mode, root, control, *, expected_host, trusted_fingerprint, fresh):
    manifest, raw = _inspect(stage, trusted_fingerprint, expected_host if fresh else None)
    if manifest['mode'] != mode:
        raise BackupError('server_backup_mode_mismatch')
    if (root / IDENTITY_STATE / 'server-address.pending').exists():
        raise BackupError('server_backup_transaction_pending')
    deployment = None
    if manifest['host'] != expected_host:
        deployment = _address_target(root, control, mode, manifest['host'], expected_host, trusted_fingerprint)
        _source_address(stage, manifest['host'], deployment)
    if _safe_keycloak(root, mode, dict(manifest, host=expected_host)) != 5432:
        raise BackupError('server_backup_postgres_incompatible')
    source_identity = _decode(_read(stage / FILE_DIR / IDENTITY_STATE / 'install.json'))
    destination_identity = _decode(_read(root / IDENTITY_STATE / 'install.json'))
    identity_fields = ('archive_sha256', 'http_port', 'management_port', 'postgresql_port')
    if any(source_identity.get(name) != destination_identity.get(name) for name in identity_fields):
        raise BackupError('server_backup_keycloak_incompatible')
    files = {name: values for name, values in manifest['files'].items() if name.startswith(FILE_DIR)}
    trust = _equipment_trust(mode)
    if not fresh:
        _require_equipment_registry(root, mode)
    else:
        _validate_recovery_broker(root, mode)
        if mode == 'native':
            local = {PRIV_CONFIG + name for name in ('api.env', 'consumer.env', 'database.env')}
        else:
            local = {MODE_CONFIG[mode][0] + '/postgres-consumer'}
        trust = Selection(trust.files | local, trust.trees, trust.required)
    files = {name: values for name, values in files.items() if not trust.contains(name[len(FILE_DIR):])}
    try:
        for name in {values['owner'] for values in files.values()}:
            pwd.getpwnam(name)
        for name in {values['group'] for values in files.values()}:
            grp.getgrnam(name)
    except KeyError:
        raise BackupError('server_backup_file_permissions') from None
    postgres = Postgres()
    postgres.validate_target(manifest)
    source_roles = _roles(_decode(_read(stage / ROLES_PATH)), mode)
    journal = {'suffix': secrets.token_hex(8), 'source_files': files}
    directory = control / 'transaction'
    if directory.exists():
        raise BackupError('server_backup_transaction_pending')
    directory.mkdir(mode=0o700)
    try:
        snapshot = directory / 'previous'
        snapshot.mkdir(mode=0o700)
        current = _copy_files(root, snapshot, _selection(mode))
        journal['previous_files'] = {name: values for name, values in current.items()
                                     if not trust.contains(name[len(FILE_DIR):])}
        journal['roles'] = postgres.verifier_snapshot(mode)
        if fresh:
            consumer = ROLE_NAMES[mode][0]
            source_roles[consumer] = journal['roles'][consumer]
        _write(directory / 'rollback.json', _json(journal))
    except BaseException:
        shutil.rmtree(directory)
        raise
    candidates, previous = _database_names(journal)
    try:
        for database, name, archive in zip(DATABASES, candidates, DB_PATHS):
            postgres.restore_database(stage / archive, database, name, manifest['extensions'][database], mode)
        if not fresh:
            postgres.preserve_replacements(DATABASES[0], candidates[0])
        _write(directory / 'files-applying', b'1\n')
        _restore_files(root, stage, files, journal['previous_files'])
        if deployment:
            try:
                _restore_address(root, mode, files, postgres, candidates, deployment, manifest['host'], expected_host)
            except (sqlite3.Error, KeyError, TypeError, AttributeError):
                raise BackupError('server_backup_host_mismatch') from None
        _swap(postgres, DATABASES, candidates, previous, source_roles, preserve_access=True)
    except BaseException:
        try:
            _rollback(mode, root, control)
        except (OSError, BackupError, subprocess.SubprocessError):
            raise BackupError('server_backup_rollback_required') from None
        raise
    return _summary(manifest, raw)


def _rollback(mode, root, control):
    directory = _private_dir(control / 'transaction')
    if (directory / 'committed').exists():
        raise BackupError('server_backup_transaction_committed')
    journal = _decode(_read(directory / 'rollback.json', 2 * MAX_METADATA))
    candidates, previous = _database_names(journal)
    postgres = Postgres()
    found = _online(postgres, previous)
    if found == set(previous):
        _swap(postgres, DATABASES, previous, candidates, _roles(journal['roles'], mode))
    elif found:
        raise BackupError('server_backup_rollback_required')
    if (directory / 'files-applying').exists():
        _restore_files(root, directory / 'previous', journal['previous_files'], journal['source_files'])
        if journal.get('fresh'):
            _restore_empty_root_backup(root, directory, mode)
    postgres.drop(candidates)
    shutil.rmtree(directory)


def _commit(control):
    directory = control / 'transaction'
    cleanup = control / 'transaction-committed'
    if directory.exists():
        directory = _private_dir(directory)
        journal = _decode(_read(directory / 'rollback.json', 2 * MAX_METADATA))
        _write(directory / 'committed', b'1\n')
        _, previous = _database_names(journal)
        Postgres().drop(previous)
        # La limpieza puede interrumpirse después de borrar el diario.
        # El nombre del directorio conserva el resultado de la transacción.
        directory.rename(cleanup)
        _sync_dir(control)
    if cleanup.exists():
        shutil.rmtree(_private_dir(cleanup))
        _sync_dir(control)


def _clear_preparation(control):
    for name in ('prepared.json', 'bootstrap-ready.json'):
        (control / name).unlink(missing_ok=True)
    _sync_dir(control)


def _verified_receipt(snapshot, checks, equipment_state=None):
    if (isinstance(snapshot, str) and HEX.fullmatch(snapshot)
            and isinstance(checks, dict) and set(checks) == set(RUNTIME_CHECKS)
            and all(value is True for value in checks.values()) and equipment_state in (None, EQUIPMENT_SUSPENDED)):
        receipt = {'snapshot_id': snapshot, 'checks': checks}
        if equipment_state is not None:
            receipt['equipment_state'] = equipment_state
        return receipt
    return None


def _latest_restore(directory):
    try:
        operation_id = _read(directory / 'current', 32).decode('ascii')
    except FileNotFoundError:
        return None
    if not RESTORE_OPERATION.fullmatch(operation_id):
        raise BackupError('server_backup_transaction_invalid')
    return operation_id


def _restore_receipt(control, operation_id, snapshot, *, pending=False):
    directory = control / 'restore-receipts'
    if operation_id is None or not directory.exists():
        return None
    directory = _private_dir(directory)
    latest = _latest_restore(directory)
    try:
        receipt = _decode(_read(directory / (operation_id + '.json')))
    except FileNotFoundError:
        if latest == operation_id:
            raise BackupError('server_backup_transaction_invalid') from None
        return None
    if (not isinstance(receipt, dict) or receipt != _verified_receipt(
            receipt.get('snapshot_id'), receipt.get('checks'), receipt.get('equipment_state'))):
        raise BackupError('server_backup_transaction_invalid')
    if receipt['snapshot_id'] != snapshot or (latest != operation_id and not pending):
        raise BackupError('server_backup_operation_conflict')
    return receipt if latest == operation_id else None


def _record_restored_operation(control, operation_id, receipt):
    directory = control / 'restore-receipts'
    if operation_id is None:
        if directory.exists():
            directory = _private_dir(directory)
            (directory / 'current').unlink(missing_ok=True)
            _sync_dir(directory)
        return
    if receipt is None:
        raise BackupError('server_backup_transaction_invalid')
    directory = _private_dir(directory, create=True)
    path = directory / (operation_id + '.json')
    try:
        previous = _decode(_read(path))
    except FileNotFoundError:
        _write(path, _json(receipt))
    else:
        if previous != receipt:
            raise BackupError('server_backup_transaction_invalid')
    _write(directory / 'current', operation_id.encode('ascii'))
    _sync_dir(control)


def _finish_restore(control, resume, operation_id, receipt):
    if receipt is not None and receipt.get('equipment_state') == EQUIPMENT_SUSPENDED:
        pending = _equipment_recovery(control)
        if pending is None or pending['snapshot_id'] != receipt['snapshot_id']:
            raise BackupError(EQUIPMENT_ERROR)
        if pending.get('data_restored') is not True:
            _write(control / EQUIPMENT_RECOVERY, _json({**pending, 'data_restored': True}))
    _record_restored_operation(control, operation_id, receipt)
    resume.unlink()
    _sync_dir(control)


def _recovery_result(receipt, restore_id):
    result = {'state': 'recovered'}
    if receipt is not None:
        result.update(restored_snapshot=receipt['snapshot_id'], checks=receipt['checks'])
        if 'equipment_state' in receipt:
            result['equipment_state'] = receipt['equipment_state']
        if restore_id is not None:
            result['restored_operation_id'] = restore_id
    return result


def _mqtt_probe():
    import socket
    import ssl
    root = Path('/etc/modulinkr/mqtt-consumer')
    context = ssl.create_default_context(cafile=str(root / 'broker-ca.pem'))
    context.load_cert_chain(str(root / 'client.pem'), str(root / 'client.key'))
    client = ('modulinkr-restore-' + secrets.token_hex(6)).encode()
    connect = b'\x00\x04MQTT\x04\x02\x00\x0a' + len(client).to_bytes(2, 'big') + client
    with socket.create_connection(('127.0.0.1', 8884), timeout=3) as tcp:
        with context.wrap_socket(tcp, server_hostname='localhost') as connection:
            connection.sendall(b'\x10' + bytes([len(connect)]) + connect)
            with connection.makefile('rb') as response:
                if response.read(4) != b'\x20\x02\x00\x00':
                    raise BackupError('server_backup_verify_failed')


def _verify_runtime(mode, host):
    pg = Postgres()
    if (pg.sql('modulinkr', 'SELECT 1 FROM public.cloud_resources LIMIT 1;') not in ('', '1')
            or pg.sql('modulinkr_identity', "SELECT 1 FROM public.realm WHERE name = 'modulinkr';") != '1'):
        raise BackupError('server_backup_verify_failed')
    ca = ('/etc/modulinkr-bootstrap/tls-ca.pem' if mode == 'native'
          else '/etc/modulinkr/server-tls/service-ca.pem')
    issuer = 'https://' + host + '/realms/modulinkr'
    deadline = time.monotonic() + 420
    while time.monotonic() < deadline:
        try:
            reply = _command('curl', '--silent', '--show-error', '--fail', '--max-time', '5', '--noproxy', '*',
                             '--cacert', ca, '--connect-to', f'{host}:443:127.0.0.1:443',
                             issuer + '/.well-known/openid-configuration', timeout=8)
            if _decode(reply)['issuer'] != issuer:
                raise BackupError('server_backup_verify_failed')
            api = _command('curl', '--silent', '--max-time', '5', '--noproxy', '*',
                           'http://127.0.0.1:8081/api/v1/system/status', timeout=8)
            if _decode(api)['error']['code'] != 'proxy_identity_required':
                raise BackupError('server_backup_verify_failed')
            _mqtt_probe()
            return dict.fromkeys(RUNTIME_CHECKS, True)
        except (OSError, BackupError, ValueError, KeyError):
            time.sleep(3)
    raise BackupError('server_backup_verify_failed')


def restore(stage, *, expected_host, trusted_fingerprint, mode=None, operation_id=None):
    if operation_id is not None and (not isinstance(operation_id, str)
                                     or not RESTORE_OPERATION.fullmatch(operation_id)):
        raise BackupError('server_backup_operation_invalid')
    stage, mode = Path(stage), _mode(mode)
    source = inspect(stage, trusted_fingerprint=trusted_fingerprint, expected_host=expected_host)
    if source['mode'] != mode:
        raise BackupError('server_backup_mode_mismatch')
    with _lock(CONTROL_DIR, mode=mode) as control:
        resume = control / 'resume.json'
        if resume.exists():
            if operation_id is None:
                raise BackupError('server_backup_transaction_pending')
            details = _decode(_read(resume))
            if (details.get('operation') != 'restore' or details.get('restore_id') != operation_id
                    or details.get('verified') is not True):
                raise BackupError('server_backup_transaction_pending')
            if details.get('snapshot_id') != source['snapshot_id']:
                raise BackupError('server_backup_operation_conflict')
            previous = _restore_receipt(control, operation_id, source['snapshot_id'], pending=True)
            if previous is None:
                raise BackupError('server_backup_transaction_pending')
            if previous != _verified_receipt(details['snapshot_id'], details.get('checks'), details.get('equipment_state')):
                raise BackupError('server_backup_transaction_invalid')
            _finish_restore(control, resume, operation_id, previous)
            return {**source, **previous}
        previous = _restore_receipt(control, operation_id, source['snapshot_id'])
        if previous is not None:
            return {**source, **previous}
        services, operate, compose = _service_controller(mode)
        fresh = _trusted_target(control, source, compose)
        options = {'expected_host': expected_host, 'trusted_fingerprint': trusted_fingerprint, 'fresh': fresh}
        details = {'mode': mode, 'services': services, 'operation': 'restore'}
        equipment_state = EQUIPMENT_SUSPENDED if fresh else None
        if fresh:
            details['equipment_state'] = equipment_state
        if operation_id is not None:
            details['restore_id'] = operation_id

        def execute(action):
            if compose is not None:
                return _compose_job(compose, action, stage if action == 'apply' else None,
                                    options=options if action == 'apply' else {'expected_host': expected_host})
            if action == 'apply':
                return _apply(stage, mode, Path('/'), control, **options)
            if action == 'verify':
                return _verify_runtime(mode, expected_host)
            if action == 'resume':
                return _resume_worker(mode, control)
            return _commit(control)

        _write(resume, _json(details))
        try:
            _services_stop(operate, services)
            execute('apply')
            operate('start', list(reversed(services)))
            checks = execute('verify')
            receipt = _verified_receipt(source['snapshot_id'], checks, equipment_state)
            if receipt is None:
                raise BackupError('server_backup_verify_failed')
        except (KeyboardInterrupt, OSError, ValueError, subprocess.SubprocessError):
            try:
                operate('stop', services)
                execute('resume')
                operate('start', list(reversed(services)))
                resume.unlink()
            except (OSError, ValueError, subprocess.SubprocessError):
                raise BackupError('server_backup_rollback_required') from None
            raise
        _write(resume, _json({**details, 'verified': True, **receipt}))
        execute('commit')
        _clear_preparation(control)
        _finish_restore(control, resume, operation_id, receipt)
    return {**source, **receipt}


def resume_pending(*, capture_only=False, operation_id=None):
    scoped_restore = not capture_only and operation_id is not None
    if scoped_restore and not _matches(RESTORE_OPERATION, operation_id):
        raise BackupError('server_backup_operation_invalid')
    with _lock(CONTROL_DIR) as control:
        resume = control / 'resume.json'
        if not resume.exists():
            if capture_only:
                return {'state': 'idle'}
            raise BackupError('server_backup_no_pending_transaction')
        details = _decode(_read(resume))
        if scoped_restore and (not isinstance(details, dict) or details.get('operation') != 'restore'
                               or details.get('restore_id') != operation_id):
            raise BackupError('server_backup_operation_conflict')
        if capture_only and (details.get('operation') != 'capture'
                             or operation_id is not None and details.get('capture_id') != operation_id):
            return {'state': 'idle'}
        mode = _mode(details['mode'])
        services = details['services']
        allowed = set(NATIVE_SERVICES if mode == 'native' else COMPOSE_SERVICES)
        verified = details.get('verified', False)
        if (not isinstance(services, list) or len(set(services)) != len(services)
                or not set(services) <= allowed or type(verified) is not bool):
            raise BackupError('server_backup_transaction_invalid')
        result = {'state': 'recovered'}
        committed = False
        if details['operation'] == 'restore':
            restore_id = details.get('restore_id')
            if restore_id is not None and (not isinstance(restore_id, str) or not RESTORE_OPERATION.fullmatch(restore_id)):
                raise BackupError('server_backup_transaction_invalid')
            equipment_state = details.get('equipment_state')
            if equipment_state is None and (control / 'prepared.json').exists():
                raise BackupError('server_backup_trust_recovery_required')
            receipt = _verified_receipt(details.get('snapshot_id'), details.get('checks'), equipment_state) if verified else None
            if (restore_id is not None or equipment_state is not None) and verified and receipt is None:
                raise BackupError('server_backup_transaction_invalid')
            if equipment_state is not None:
                pending = _equipment_recovery(control)
                if (equipment_state != EQUIPMENT_SUSPENDED or pending is None or pending['mode'] != mode
                        or verified and pending['snapshot_id'] != details.get('snapshot_id')):
                    raise BackupError('server_backup_trust_recovery_required')
            if restore_id is not None and receipt is not None:
                previous = _restore_receipt(control, restore_id, receipt['snapshot_id'], pending=True)
                if previous is not None:
                    if previous != receipt:
                        raise BackupError('server_backup_transaction_invalid')
                    _finish_restore(control, resume, restore_id, receipt)
                    return _recovery_result(receipt, restore_id)
            _, operate, compose = _service_controller(mode)
            operate('stop', services)
            outcome = (_resume_worker(mode, control, verified=verified) if compose is None
                       else _compose_job(compose, 'resume', options={'verified': verified}))
            committed = outcome.get('state') == 'committed'
            if committed:
                _clear_preparation(control)
        elif details['operation'] != 'capture':
            raise BackupError('server_backup_transaction_invalid')
        else:
            if mode == 'compose' and 'capture_worker' in details:
                _close_compose_capture(control, details['capture_worker'])
            _, operate, _ = _service_controller(mode)
        operate('start', list(reversed(services)))
        if committed:
            result = _recovery_result(receipt, restore_id)
            _finish_restore(control, resume, restore_id, receipt)
        else:
            resume.unlink()
            _sync_dir(control)
    return result


def _resume_worker(mode, control, *, verified=False):
    directory = control / 'transaction'
    if verified or (directory / 'committed').exists() or (control / 'transaction-committed').exists():
        _commit(control)
        return {'state': 'committed'}
    if not directory.exists():
        return {'state': 'idle'}
    if (directory / 'rollback.json').exists():
        _rollback(mode, Path('/'), control)
    else:
        shutil.rmtree(_private_dir(directory))
    return {'state': 'rolled_back'}


def _worker(action):
    options = _decode(sys.stdin.buffer.read(MAX_METADATA + 1))
    stage = Path('/run/modulinkr-backup-transfer')
    root = Path('/')
    with _lock(CONTAINER_CONTROL_DIR) as control:
        if action == 'address-target':
            return {'deployment': _address_target(root, control, **options)}
        if action in ('signer', 'existing-signer'):
            if action == 'existing-signer' and not (control / 'signing.pem').is_file():
                return {}
            _, public = _signer(control)
            return {'source_fingerprint': _fingerprint(public)}
        if action == 'capture':
            worker = options.get('capture_worker')
            if not _matches(RESTORE_OPERATION, worker):
                raise BackupError('server_backup_capture_interrupted')
            try:
                _read(CONTAINER_CAPTURE_PERMITS / worker, 0)
            except FileNotFoundError:
                raise BackupError('server_backup_capture_interrupted') from None
            if (control / 'transaction').exists():
                raise BackupError('server_backup_transaction_pending')
            return _capture(stage, 'compose', root, control,
                            include_recovery_authority=options.get('include_recovery_authority') is True)
        if action == 'apply':
            return _apply(stage, 'compose', root, control, **options)
        if action == 'verify':
            return _verify_runtime('compose', options['expected_host'])
        if action == 'confirm-equipment':
            if (control / 'transaction').exists():
                raise BackupError('server_backup_transaction_pending')
            _verify_reenrolled_gateway('compose', options)
            return {'verified': True}
        if action in ('verify-equipment-registry', 'activate-equipment-registry'):
            if (control / 'transaction').exists():
                raise BackupError('server_backup_transaction_pending')
            if action == 'activate-equipment-registry':
                return _run_registry_activation('compose', options)
            return _run_registry_checkpoint_verifier('compose', options)
        if action == 'export-equipment-registry':
            if (control / 'transaction').exists():
                raise BackupError('server_backup_transaction_pending')
            return _export_registry_worker('compose', options)
        if action == 'commit':
            _commit(control)
        elif action == 'resume':
            return _resume_worker('compose', control, verified=options.get('verified', False))
        return {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_subparsers(dest='action', required=True)
    for name in ('capture', 'inspect', 'prepare-target', 'restore', 'signer', 'resume',
                 'equipment-status', 'confirm-equipment', 'equipment-registry-challenge',
                 'verify-equipment-registry', 'activate-equipment-registry', 'export-equipment-registry', '_worker'):
        operation = operations.add_parser(name)
        if name in ('capture', 'inspect', 'prepare-target', 'restore', 'activate-equipment-registry'):
            operation.add_argument('stage', type=Path)
        if name in ('capture', 'prepare-target', 'restore', 'signer', 'confirm-equipment'):
            operation.add_argument('--mode', choices=MODES, required=name == 'prepare-target')
        if name == 'capture':
            operation.add_argument('--include-recovery-authority', action='store_true')
        if name in ('inspect', 'prepare-target', 'restore', 'activate-equipment-registry'):
            operation.add_argument('--fingerprint', required=True)
            operation.add_argument('--host', required=name != 'inspect')
        if name in ('restore', 'resume'):
            operation.add_argument('--operation-id')
        if name == 'equipment-status':
            operation.add_argument('--operation-id')
            operation.add_argument('--snapshot-id')
            operation.add_argument('--mode')
        if name in ('equipment-registry-challenge', 'verify-equipment-registry', 'activate-equipment-registry'):
            operation.add_argument('--deployment-id', required=True)
            operation.add_argument('--operation-id', required=True)
            operation.add_argument('--snapshot-id', required=True)
            operation.add_argument('--mode', choices=MODES, required=True)
        if name == 'export-equipment-registry':
            operation.add_argument('--mode', choices=MODES, required=True)
            operation.add_argument('--deployment-id', required=True)
            operation.add_argument('--epoch', required=True)
            operation.add_argument('--generation', type=int, required=True)
            operation.add_argument('--gateway-uid')
            operation.add_argument('--radio-profile-sha256')
        if name == 'prepare-target':
            operation.add_argument('--suspend-equipment', action='store_true')
        if name == 'confirm-equipment':
            operation.add_argument('--operation-id')
            for field in EQUIPMENT_FIELDS:
                operation.add_argument('--' + field.replace('_', '-'), required=True)
        if name == '_worker':
            operation.add_argument('operation', choices=('capture', 'signer', 'existing-signer', 'address-target',
                                   'apply', 'verify', 'commit', 'resume', 'confirm-equipment',
                                   'verify-equipment-registry', 'activate-equipment-registry', 'export-equipment-registry'))
    args = parser.parse_args()
    if args.action != 'inspect' and (os.geteuid() or sys.platform != 'linux'):
        raise BackupError('server_backup_root_required')
    os.umask(0o077)
    if args.action == '_worker':
        result = _worker(args.operation)
    elif args.action == 'signer':
        result = signer(mode=args.mode)
    elif args.action == 'capture':
        result = capture(args.stage, mode=args.mode, include_recovery_authority=args.include_recovery_authority)
    elif args.action == 'resume':
        result = resume_pending(operation_id=args.operation_id)
    elif args.action == 'equipment-status':
        result = equipment_status(operation_id=args.operation_id, snapshot_id=args.snapshot_id, mode=args.mode)
    elif args.action == 'confirm-equipment':
        result = confirm_equipment(mode=args.mode, operation_id=args.operation_id,
                                   **{name: getattr(args, name) for name in EQUIPMENT_FIELDS})
    elif args.action == 'export-equipment-registry':
        result = export_equipment_registry(mode=args.mode, deployment_id=args.deployment_id,
                                           epoch=args.epoch, generation=args.generation, gateway_uid=args.gateway_uid,
                                           radio_profile_sha256=args.radio_profile_sha256)
    elif args.action in ('equipment-registry-challenge', 'verify-equipment-registry', 'activate-equipment-registry'):
        scope = dict(deployment_id=args.deployment_id, operation_id=args.operation_id,
                     snapshot_id=args.snapshot_id, mode=args.mode)
        if args.action == 'equipment-registry-challenge':
            result = equipment_registry_challenge(**scope)
        else:
            raw = sys.stdin.buffer.read(MAX_METADATA + 1)
            if len(raw) > MAX_METADATA:
                raise BackupError(EQUIPMENT_ERROR)
            try:
                proof = _decode(raw)
            except (ValueError, RecursionError):
                raise BackupError(EQUIPMENT_ERROR) from None
            if args.action == 'activate-equipment-registry':
                result = activate_equipment_registry(args.stage, proof, trusted_fingerprint=args.fingerprint,
                                                     expected_host=args.host, **scope)
            else:
                result = verify_equipment_registry(proof, **scope)
    else:
        options = {'trusted_fingerprint': args.fingerprint, 'expected_host': args.host}
        if args.action == 'inspect':
            result = inspect(args.stage, **options)
        elif args.action == 'prepare-target':
            result = prepare_target(args.stage, mode=args.mode, suspend_equipment=args.suspend_equipment, **options)
        else:
            result = restore(args.stage, mode=args.mode, operation_id=args.operation_id, **options)
    sys.stdout.buffer.write(_json(result))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        code = str(error) if isinstance(error, BackupError) else 'server_backup_failed'
        raise SystemExit(code) from None
