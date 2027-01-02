"""Reacredita un Gateway en funcionamiento tras recuperar el Servidor."""

from contextlib import closing
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import cloud_identity
from cloud_client import CloudError, CloudSettings, certificate_identity
from cloud_renewal import renewal_lock
import cloud_runtime
from gateway_replacement_access import _lock, _service_root
import identity
from identity_session import IdentitySettings
import netstatus
import server_endpoint
from server_backup_transport import FINGERPRINT, activate_recovered_backup_access, confirm_equipment, require_equipment_recovery
import setup_backup_restore as recovery
from setup_ssh import FINGERPRINT as SSH_FINGERPRINT, host_address
from setup_state import DEFAULT_IDENTITY, SetupError, https_origin


def _physical_uid():
    try:
        database = Path(netstatus.DB_PATH).resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(database, uri=True, timeout=2)) as conn:
            uid = identity.host_uid(conn)
            if not identity.valid_uid(uid) or conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=255').fetchone() != (uid, 0):
                raise ValueError()
        return uid
    except (OSError, sqlite3.Error, ValueError):
        raise SetupError('backup_gateway_identity_invalid') from None


def _settings(data, *, deployment, origin, host, current=False):
    try:
        settings = IdentitySettings(**json.loads(data))
        if current:
            state = server_endpoint.read(recovery.IDENTITY_DIRECTORY)
            if state.get('operation'):
                raise SetupError('gateway_replacement_busy')
            active = state.get('active')
            if active:
                if active['deployment_id'] != deployment:
                    raise ValueError()
                settings = replace(settings, issuer=server_endpoint.at_host(settings.issuer, active['host']))
        if (settings.client_id != 'gateway-' + deployment or settings.public_origin != origin or
                settings.issuer != _service_root(host) + '/realms/modulinkr'):
            raise ValueError()
        return settings
    except (OSError, TypeError, ValueError):
        raise SetupError('backup_gateway_identity_invalid') from None


def _fingerprint(paths, purpose, uid, *, require_current=True):
    configuration = CloudSettings('https://localhost', str(paths['client.pem']), str(paths['client.key']))
    try:
        public = certificate_identity(configuration, require_current=require_current, purpose=purpose)
        if public['device_uid'] != uid:
            raise ValueError()
        return public['fingerprint']
    except (CloudError, ValueError):
        raise SetupError('backup_gateway_identity_invalid') from None


def _journal(path, value):
    cloud_identity.write_atomic(path, json.dumps(value, sort_keys=True).encode(), mode=0o600)
    recovery._sync(path.parent)


def _read_journal(path):
    try:
        value = json.loads(recovery._read_private(path, limit=16384))
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except ValueError:
        raise SetupError('backup_gateway_destination_conflict') from None


def _previous_material(intent_path, scope, paths, identity_digest, api, mqtt, uid):
    if not os.path.lexists(intent_path):
        _fingerprint(api, 'gateway_api', uid, require_current=False)
        if os.path.lexists(mqtt['client.pem']):
            _fingerprint(mqtt, 'gateway_mqtt', uid, require_current=False)
        placeholders = {str(path): sha256(recovery._read_private(path, public=path.name == 'request.csr')).hexdigest()
                        for path in paths if os.path.lexists(path)}
        _journal(intent_path, {'scope': scope, 'identity': identity_digest, 'placeholders': placeholders})
        return identity_digest, placeholders
    intent = _read_journal(intent_path)
    placeholders, previous = intent.get('placeholders'), intent.get('identity')
    if (intent.get('scope') != scope or not isinstance(previous, str) or not FINGERPRINT.fullmatch(previous) or
            not isinstance(placeholders, dict) or set(placeholders) - {str(path) for path in paths} or
            any(not isinstance(digest, str) or not FINGERPRINT.fullmatch(digest) for digest in placeholders.values()) or
            any(not os.path.lexists(path) for path in placeholders)):
        raise SetupError('backup_gateway_destination_conflict')
    return previous, placeholders


def _verified_completion(promotion, identity_promotion, identity_digest, paths, receipt, scope, api, mqtt):
    try:
        promoted = _read_journal(promotion)['digests']
        current = {str(path): sha256(recovery._read_private(path, public=path.name == 'request.csr')).hexdigest()
                   for path in paths}
        if promoted != current or _read_journal(identity_promotion) != {'digest': identity_digest}:
            raise ValueError()
    except (OSError, KeyError, ValueError):
        raise SetupError('backup_gateway_destination_conflict') from None

    uid = scope['device_uid']
    expected = dict(deployment_id=scope['deployment_id'], device_uid=uid,
                    api_fingerprint=_fingerprint(api, 'gateway_api', uid),
                    mqtt_fingerprint=_fingerprint(mqtt, 'gateway_mqtt', uid))
    if any(receipt.get(name) != value for name, value in expected.items()):
        raise SetupError('server_backup_trust_recovery_required')


def recover_operating_gateway(*, remote, mode, server_host, origin, deployment, snapshot_id, operation_id,
                              validate_session, completed_only=False) -> IdentitySettings:
    if (mode not in ('native', 'compose') or not identity.valid_uid(deployment) or
            not isinstance(snapshot_id, str) or not FINGERPRINT.fullmatch(snapshot_id) or
            not isinstance(operation_id, str) or not recovery.OPERATION.fullmatch(operation_id) or
            not isinstance(remote.fingerprint, str) or not SSH_FINGERPRINT.fullmatch(remote.fingerprint)):
        raise SetupError('backup_request_invalid')
    server_host = host_address(server_host)
    origin = https_origin(origin).removesuffix(':443')
    validate_session()
    uid = _physical_uid()
    try:
        local_deployment = cloud_runtime.deployment_id()
    except CloudError:
        raise SetupError('backup_gateway_identity_invalid') from None
    if local_deployment != deployment:
        raise SetupError('backup_gateway_identity_invalid')
    scope = {'snapshot_id': snapshot_id, 'operation_id': operation_id, 'mode': mode, 'server_host': server_host,
             'origin': origin, 'deployment_id': deployment, 'device_uid': uid, 'ssh_fingerprint': remote.fingerprint}
    identity_file = Path(os.environ.get('MODULINKR_IDENTITY_CONFIG') or DEFAULT_IDENTITY)
    directory = cloud_identity.private_directory(identity_file.parent / ('operating-recovery-' + operation_id))
    if directory.lstat().st_uid != os.geteuid():
        raise SetupError('backup_storage_unavailable')
    recovery._sync(directory.parent)
    api, mqtt, connection = recovery._destination_paths()
    paths = (*api.values(), *mqtt.values(), connection)
    api_directory = cloud_identity.private_directory(api['client.key'].parent)
    mqtt_directory = cloud_identity.private_directory(mqtt['client.key'].parent)
    promotion = directory / 'credentials-promoting.json'
    identity_promotion = directory / 'identity-promoting.json'

    with _lock(directory), renewal_lock(api_directory) as api_locked, renewal_lock(mqtt_directory) as mqtt_locked:
        if not api_locked or not mqtt_locked:
            raise SetupError('gateway_replacement_busy')
        validate_session()
        live_identity = recovery._read_private(identity_file, limit=16384)
        settings = _settings(live_identity, deployment=deployment, origin=origin, host=server_host, current=True)
        identity_digest = sha256(live_identity).hexdigest()
        receipt = require_equipment_recovery(remote, mode, snapshot_id, operation_id=operation_id)
        intent = directory / 'intent.json'
        if receipt['equipment_state'] == 'gateway_reenrolled':
            if not os.path.lexists(intent) or _read_journal(intent).get('scope') != scope:
                raise SetupError('backup_gateway_destination_conflict')
            _verified_completion(promotion, identity_promotion, identity_digest, paths, receipt, scope, api, mqtt)
            validate_session()
            if _physical_uid() != uid:
                raise SetupError('backup_gateway_identity_invalid')
            activate_recovered_backup_access(remote, server_host)
            return settings
        if completed_only:
            raise SetupError('server_backup_trust_recovery_required')
        previous, placeholders = _previous_material(intent, scope, paths, identity_digest, api, mqtt, uid)
        pending_identity = _read_journal(identity_promotion) if os.path.lexists(identity_promotion) else {}
        if identity_digest not in (previous, pending_identity.get('digest')):
            raise SetupError('backup_gateway_destination_conflict')
        recovery._verify_destinations(paths, promotion, placeholders)

        state = SimpleNamespace(session=lambda _token: validate_session())
        profile = recovery._recover_gateway(directory, operation_id, remote=remote, mode=mode, origin=origin,
                                            state=state, token=None, server_host=server_host, previous=deployment,
                                            deployment=deployment, uid=uid, observe_gateway=_physical_uid)
        candidate = _settings(recovery._read_private(Path(profile['identity_path']), limit=16384),
                              deployment=deployment, origin=origin, host=server_host)
        candidate = replace(candidate, ca_certificate=str(api['server-ca.pem']))
        content = json.dumps(candidate.__dict__, sort_keys=True).encode()
        pending = {'digest': sha256(content).hexdigest()}
        if pending_identity and pending_identity != pending:
            raise SetupError('backup_gateway_destination_conflict')
        validate_session()
        if _physical_uid() != uid:
            raise SetupError('backup_gateway_identity_invalid')
        if not pending_identity:
            _journal(identity_promotion, pending)
        recovery.reconcile_node_activations(Path(netstatus.DB_PATH), deployment, profile['node_activations'])
        recovery._install(profile, promotion, placeholders,
                          catalog_recovery=(Path(netstatus.DB_PATH), operation_id, deployment))
        current = sha256(recovery._read_private(identity_file, limit=16384)).hexdigest()
        if current not in (previous, pending['digest']):
            raise SetupError('backup_gateway_destination_conflict')
        if current != pending['digest']:
            cloud_identity.write_atomic(identity_file, content, mode=0o600)
        recovery._sync(identity_file.parent)
        api_fingerprint = _fingerprint(api, 'gateway_api', uid)
        mqtt_fingerprint = _fingerprint(mqtt, 'gateway_mqtt', uid)
        validate_session()
        if _physical_uid() != uid:
            raise SetupError('backup_gateway_identity_invalid')
        confirm_equipment(remote, mode, snapshot_id, deployment, uid, api_fingerprint, mqtt_fingerprint,
                          operation_id=operation_id)
        activate_recovered_backup_access(remote, server_host)
        return candidate
