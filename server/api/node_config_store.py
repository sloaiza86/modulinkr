"""Revisiones confirmadas de configuración y material de restauración protegido."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .errors import ApiError

MAX_CONFIG_BYTES = 16_384
LORA_KEY_PATTERN = re.compile(r'[0-9a-fA-F]{32}')
PROTECTED_FIELDS = {
    ('lora', 'security'): ('key',),
    ('nbiot',): ('apn_user', 'apn_pass'),
}
REVISION_FIELDS = (
    'node_id', 'revision', 'device_uid', 'operation_id', 'schema_version',
    'configuration_hash', 'credentials_complete', 'created_at',
)
REVISION_COLUMNS = ', '.join(REVISION_FIELDS)


@dataclass(frozen=True)
class NodeConfigSnapshot:
    operation_id: str
    device_uid: str
    expected_revision: int
    credentials_complete: bool
    configuration: dict = field(repr=False)
    previous_device_uid: str | None = None
    expected_backup: dict[str, int | str] | None = None

    def mac(self, key, node_id):
        request = {
            'node_id': node_id,
            'operation_id': self.operation_id,
            'device_uid': self.device_uid,
            'previous_device_uid': self.previous_device_uid,
            'expected_revision': self.expected_revision,
            'credentials_complete': self.credentials_complete,
            'configuration': self.configuration,
        }
        if self.expected_backup is not None:
            request['expected_backup'] = self.expected_backup
        return hmac.digest(key, b'node-config-request-v1\0' + canonical_json(request), 'sha256')



def canonical_json(value):
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                          separators=(',', ':')).encode('utf-8')
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ApiError(422, 'node_configuration_invalid') from None


def config_bytes(value):
    encoded = canonical_json(value)
    if len(encoded) > MAX_CONFIG_BYTES:
        raise ApiError(413, 'node_configuration_too_large')
    return encoded


def protected_block(config, path):
    current = config['transport']
    for key in path:
        current = current.get(key)
        if not isinstance(current, dict):
            return None
    return current


def validate_configuration(value, node_id, deployment_id, device_uid):
    node, transport = value.get('node'), value.get('transport')
    if (value.get('schema_version') != '3.8' or not isinstance(node, dict)
            or not isinstance(transport, dict) or not isinstance(value.get('modbus'), dict)
            or type(node.get('id')) is not int or node['id'] != node_id
            or node.get('deployment_id') != deployment_id
            or node.get('device_uid', device_uid) != device_uid
            or node.get('type') not in ('node', 'super_node')
            or any(not isinstance(transport.get(key), dict) for key in ('lora', 'mesh'))):
        raise ApiError(422, 'node_configuration_invalid')
    if node['type'] == 'super_node':
        if any(not isinstance(transport.get(key), dict) for key in ('nbiot', 'mqtt')):
            raise ApiError(422, 'node_configuration_invalid')
        if {'user', 'password'} & transport['mqtt'].keys():
            raise ApiError(422, 'node_configuration_invalid')
    elif 'nbiot' in transport or 'mqtt' in transport:
        raise ApiError(422, 'node_configuration_invalid')

    security = transport['lora'].get('security', {})
    if not isinstance(security, dict) or type(security.get('enabled', False)) is not bool:
        raise ApiError(422, 'node_configuration_invalid')
    if 'key' in security and (not isinstance(security['key'], str)
                              or (security['key'] and LORA_KEY_PATTERN.fullmatch(security['key']) is None)):
        raise ApiError(422, 'node_configuration_invalid')
    config_bytes(value)
    for key in PROTECTED_FIELDS[('nbiot',)]:
        if key in transport.get('nbiot', {}):
            credential = transport['nbiot'][key]
            if not isinstance(credential, str) or len(credential.encode('utf-8')) > 16:
                raise ApiError(422, 'node_configuration_invalid')


def all_required_credentials_present(config):
    security = protected_block(config, ('lora', 'security'))
    return not security or not security.get('enabled') or bool(security.get('key'))


def copy_omitted_credentials(config, prior_config):
    for path, fields in PROTECTED_FIELDS.items():
        before = protected_block(prior_config, path)
        after = protected_block(config, path)
        if before is None or after is None:
            continue
        if path == ('lora', 'security') and (not before.get('enabled') or not after.get('enabled')):
            continue
        for name in fields:
            if before.get(name) and not after.get(name):
                after[name] = before[name]


def redact_configuration(config):
    result = deepcopy(config)
    for path, fields in PROTECTED_FIELDS.items():
        block = protected_block(result, path)
        if block is not None:
            for name in fields:
                block.pop(name, None)
    for path, fields in ((('nbiot',), ('mqtt_user', 'mqtt_pass')), (('mqtt',), ('user', 'password'))):
        block = protected_block(result, path)
        if block is not None:
            for name in fields:
                block.pop(name, None)
    lora = result.get('lora')
    if isinstance(lora, dict) and isinstance(lora.get('security'), dict):
        lora['security'].pop('key', None)
    return result


def metadata(row):
    value = dict(zip(REVISION_FIELDS, row, strict=True))
    value['created_at'] = value['created_at'].isoformat()
    return value


def authentication_data(deployment_id, node_id, revision, device_uid):
    return f'node-config-v1:{deployment_id}:{node_id}:{revision}:{device_uid}'.encode('ascii')


class NodeConfigKey:
    def __init__(self, path):
        self.path = Path(path)

    def read(self, *, create=False):
        try:
            try:
                return self._read_file()
            except FileNotFoundError:
                if not create:
                    raise
            self._create_file()
            return self._read_file()
        except OSError:
            raise ApiError(503, 'node_configuration_key_unavailable') from None

    def _read_file(self):
        descriptor = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600):
                raise OSError('node_configuration_key_permissions_invalid')
            key = stream.read(33)
            if len(key) != 32:
                raise OSError('node_configuration_key_invalid')
            return key

    def _create_file(self):
        with NamedTemporaryFile(prefix='.node-config-key-', dir=self.path.parent) as stream:
            stream.write(os.urandom(32))
            stream.flush()
            os.fsync(stream.fileno())
            try:
                os.link(stream.name, self.path)
            except FileExistsError:
                return
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)


class NodeConfigStore:
    def __init__(self, key_path):
        self.key = NodeConfigKey(key_path)

    def record(self, cursor, deployment_id, node_id, snapshot):
        validate_configuration(snapshot.configuration, node_id, deployment_id, snapshot.device_uid)
        if snapshot.credentials_complete and not all_required_credentials_present(snapshot.configuration):
            raise ApiError(422, 'node_configuration_credentials_incomplete')

        # Se serializan los cambios del despliegue para que una operación no ocupe dos nodos.
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext('node-config-revisions'), hashtext(%s))",
                       (deployment_id,))
        cursor.execute('SELECT EXISTS (SELECT 1 FROM modulinkr_configuration.node_config_revisions)')
        key = self.key.read(create=not cursor.fetchone()[0])
        request_mac = snapshot.mac(key, node_id)
        cursor.execute(f'''
            SELECT {REVISION_COLUMNS}, request_mac FROM modulinkr_configuration.node_config_revisions
            WHERE deployment_id = %s AND operation_id = %s
        ''', (deployment_id, snapshot.operation_id))
        existing = cursor.fetchone()
        if existing is not None:
            if not hmac.compare_digest(request_mac, bytes(existing[-1])):
                raise ApiError(409, 'node_configuration_operation_conflict')
            return metadata(existing[:-1])

        cursor.execute('''
            SELECT revision, device_uid, configuration_encrypted, credentials_complete, operation_id, configuration_hash
            FROM modulinkr_configuration.node_config_revisions WHERE deployment_id = %s AND node_id = %s
            ORDER BY revision DESC LIMIT 1
        ''', (deployment_id, node_id))
        latest = cursor.fetchone()
        latest_revision = latest[0] if latest else 0
        if snapshot.expected_revision != latest_revision:
            raise ApiError(409, 'node_configuration_revision_conflict')
        if snapshot.expected_backup is not None and (not latest or snapshot.expected_backup != dict(
                revision=latest[0], device_uid=latest[1], operation_id=latest[4], configuration_hash=latest[5])):
            raise ApiError(409, 'node_configuration_revision_conflict')
        if latest and latest[1] != snapshot.device_uid:
            if snapshot.previous_device_uid != latest[1] or not snapshot.credentials_complete:
                raise ApiError(409, 'node_configuration_device_mismatch')
        elif snapshot.previous_device_uid is not None:
            raise ApiError(409, 'node_configuration_device_mismatch')

        config = deepcopy(snapshot.configuration)
        complete = snapshot.credentials_complete
        if not complete and latest and latest[1] == snapshot.device_uid:
            binding = authentication_data(deployment_id, node_id, latest[0], latest[1])
            before = self._decrypt(key, latest[2], binding)
            copy_omitted_credentials(config, before)
            complete = (latest[3] and all_required_credentials_present(config)
                        and ('nbiot' not in config['transport'] or 'nbiot' in before['transport']))

        revision = latest_revision + 1
        binding = authentication_data(deployment_id, node_id, revision, snapshot.device_uid)
        nonce = os.urandom(12)
        ciphertext = nonce + AESGCM(key).encrypt(nonce, config_bytes(config), binding)
        redacted = redact_configuration(config)
        encoded_redacted = canonical_json(redacted)
        configuration_hash = hashlib.sha256(encoded_redacted).hexdigest()
        cursor.execute(f'''
            INSERT INTO modulinkr_configuration.node_config_revisions (
                deployment_id, node_id, revision, device_uid, operation_id, schema_version,
                configuration_hash, configuration_redacted, configuration_encrypted,
                request_mac, credentials_complete
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)
            RETURNING {REVISION_COLUMNS}
        ''', (deployment_id, node_id, revision, snapshot.device_uid, snapshot.operation_id,
              config['schema_version'], configuration_hash, encoded_redacted.decode(), ciphertext,
              request_mac, complete))
        return metadata(cursor.fetchone())

    def list(self, cursor, deployment_id, node_id, limit, before=None):
        paging = 'AND revision < %s' if before is not None else ''
        values = (deployment_id, node_id)
        if before is not None:
            values += (before,)
        cursor.execute(f'''
            SELECT {REVISION_COLUMNS} FROM modulinkr_configuration.node_config_revisions
            WHERE deployment_id = %s AND node_id = %s {paging}
            ORDER BY revision DESC LIMIT %s
        ''', (*values, limit))
        return [metadata(row) for row in cursor.fetchall()]

    def read(self, cursor, deployment_id, node_id, revision, *, restore=False):
        column = 'configuration_encrypted' if restore else 'configuration_redacted'
        cursor.execute(f'''
            SELECT {REVISION_COLUMNS}, {column} FROM modulinkr_configuration.node_config_revisions
            WHERE deployment_id = %s AND node_id = %s AND revision = %s
        ''', (deployment_id, node_id, revision))
        row = cursor.fetchone()
        if row is None:
            raise ApiError(404, 'node_configuration_revision_unknown')
        result = metadata(row[:-1])
        if restore:
            if not result['credentials_complete']:
                raise ApiError(409, 'node_configuration_credentials_incomplete')
            binding = authentication_data(deployment_id, node_id, revision, result['device_uid'])
            result['configuration'] = self._decrypt(self.key.read(), row[-1], binding)
        else:
            result['configuration'] = row[-1]
        return result

    @staticmethod
    def _decrypt(key, ciphertext, binding):
        value = bytes(ciphertext)
        try:
            return json.loads(AESGCM(key).decrypt(value[:12], value[12:], binding))
        except (ValueError, InvalidTag):
            raise ApiError(503, 'node_configuration_decryption_failed') from None
