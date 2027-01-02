"""Orquesta la restauración inicial con el Servidor como primer destino."""

from contextlib import closing, nullcontext, suppress
from functools import lru_cache
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
from secrets import token_hex
import sqlite3
import stat
import tempfile
import time
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes

from backup_server_installation import bundle_material, temporary_server_installer
from backup_radio_profile import (RadioBackupError, check_radio_restore, load_radio_profile,
                                  radio_profile_commitment, read_radio_profile, restore_radio_profile)
from backup_snapshot import GatewaySnapshotError, NODE_CONFIG_KEY_MEMBER, copy_database, merge_gateway_database, restore_preferences
from backup_store import BackupStoreError, gateway_dns_origin
from buffer import arm_inplace_catalog_recovery, stage_catalog_recovery, stage_inplace_catalog_recovery
from cloud_client import IDENTITY_DIRECTORY
import cloud_identity
import identity as node_identity
from gateway_recovery_link import RadioRecovery, RestoreIntent, load_radio_recovery_backup
from gateway_replacement_access import verify_restored_radio_recovery
from gateway_radio_session_runtime import reserve_for_restore
from gateway_radio_sessions import RadioSessionLedger
from identity_session import IdentitySettings
import mqtt_identity
import netstatus
from node_config_outbox import OutboxError, check_backup_key, read_backup_key
from server_backup_transport import FINGERPRINT as BACKUP_DIGEST, SERVER_MEMBER, activate_recovered_backup_access
from server_backup_transport import confirm_equipment, require_equipment_recovery, restore_server
import server_endpoint
import settingsapi
from setup_deployment import recovery_gateway_tls
from setup_ssh import FINGERPRINT as SSH_FINGERPRINT, host_address
from setup_state import DEFAULT_IDENTITY, SetupError, SetupState
from sqlite_contention import gateway_connect


UID = re.compile(r'[a-f0-9]{12}\Z')
OPERATION = re.compile(r'[a-f0-9]{32}\Z')
API_FILES = ('client.key', 'request.csr', 'client.pem', 'issuer-root.pem', 'server-ca.pem', 'endpoint.json')
MQTT_FILES = ('client.key', 'request.csr', 'client.pem', 'issuer-root.pem', 'broker-ca.pem', 'metadata.json')


def _observe_gateway() -> str:
    try:
        uid = cloud_identity.local_uid(netstatus.DB_PATH)
    except (OSError, ValueError, sqlite3.Error):
        raise SetupError('setup_radio_required') from None
    if not netstatus.radio_present():
        raise SetupError('setup_radio_required')
    return uid


def _check_merge(source: Path, database: Path, directory: Path, operation: str, deployment: str) -> None:
    info = database.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise SetupError('backup_gateway_database_invalid')
    pending_key = source / NODE_CONFIG_KEY_MEMBER
    if os.path.lexists(pending_key):
        try:
            check_backup_key(database, read_backup_key(pending_key))
        except OutboxError as error:
            raise GatewaySnapshotError(str(error)) from None
    with tempfile.TemporaryDirectory(dir=directory, prefix='.validate-') as temporary:
        target = Path(temporary) / 'database.sqlite3'
        copy_database(database, target)
        merge_gateway_database(source, database=target, operation=operation, deployment_id=deployment)


def _read_private(path: Path, *, limit=128 * 1024, public=False) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1
                or info.st_mode & (0o022 if public else 0o077) or not 0 < info.st_size <= limit):
            raise SetupError('backup_gateway_credentials_invalid')
        content = stream.read(limit + 1)
        if len(content) != info.st_size:
            raise SetupError('backup_gateway_credentials_invalid')
        return content


def _destination_paths():
    api = {name: IDENTITY_DIRECTORY / name for name in API_FILES}
    mqtt = {name: mqtt_identity.MQTT_DIRECTORY / 'gateway' / name for name in MQTT_FILES}
    return api, mqtt, mqtt_identity.MQTT_DIRECTORY / 'connection.json'


def _preinstalled_request(api, uid):
    pending = ('client.key', 'request.csr')
    if {name for name, path in api.items() if os.path.lexists(path)} != set(pending):
        return {}
    result = {str(api[name]): sha256(_read_private(api[name], public=name == 'request.csr')).hexdigest()
              for name in pending}
    try:
        # El instalador nativo deja un CSR del Gateway actual antes del alta.
        cloud_identity.create_request(IDENTITY_DIRECTORY, uid)
    except (OSError, ValueError):
        raise SetupError('backup_gateway_destination_conflict') from None
    return result


def _verify_destinations(paths, marker, placeholders=None):
    expected = json.loads(_read_private(marker)) if os.path.lexists(marker) else {}
    if not isinstance(expected, dict):
        raise SetupError('backup_gateway_destination_conflict')
    replaced = expected.get('digests', {})
    original = expected.get('placeholders', placeholders or {})
    for path in paths:
        if os.path.lexists(path):
            digest = sha256(_read_private(path, public=path.name == 'request.csr')).hexdigest()
            if digest not in (replaced.get(str(path)), original.get(str(path))):
                raise SetupError('backup_gateway_destination_conflict')


def _equipment_fingerprints(api_certificate, mqtt_certificate):
    try:
        return tuple(x509.load_pem_x509_certificate(_read_private(path)).fingerprint(hashes.SHA256()).hex()
                     for path in (api_certificate, mqtt_certificate))
    except (OSError, ValueError):
        raise SetupError('backup_gateway_credentials_invalid') from None


def _verify_reenrollment(marker, receipt, deployment, uid, api, mqtt, connection):
    if (receipt.get('equipment_state') != 'gateway_reenrolled' or receipt.get('deployment_id') != deployment
            or receipt.get('device_uid') != uid):
        raise SetupError('server_backup_trust_recovery_required')
    paths = (*api.values(), *mqtt.values(), connection)
    try:
        promoted = json.loads(_read_private(marker))['digests']
        current = {str(path): sha256(_read_private(path, public=path.name == 'request.csr')).hexdigest() for path in paths}
        if promoted != current:
            raise ValueError()
    except (OSError, KeyError, TypeError, ValueError):
        raise SetupError('backup_gateway_destination_conflict') from None
    if _equipment_fingerprints(api['client.pem'], mqtt['client.pem']) != (
            receipt.get('api_fingerprint'), receipt.get('mqtt_fingerprint')):
        raise SetupError('server_backup_trust_recovery_required')


def _install(profile, marker, placeholders=None, *, catalog_recovery=None):
    api, mqtt, connection = _destination_paths()
    inputs = {path: Path(profile['api_directory']) / name for name, path in api.items()}
    inputs.update({path: Path(profile['mqtt_directory']) / name for name, path in mqtt.items()})
    inputs[connection] = Path(profile['connection_path'])
    material = {path: _read_private(value, public=path.name == 'request.csr') for path, value in inputs.items()}
    digests = {str(path): sha256(content).hexdigest() for path, content in material.items()}
    info = json.loads(_read_private(marker)) if os.path.lexists(marker) else {}
    if info and info.get('digests') != digests:
        raise SetupError('backup_gateway_destination_conflict')
    _verify_destinations(material, marker, placeholders)
    if catalog_recovery is not None:
        database, operation_id, deployment_id = catalog_recovery
        try:
            fingerprint = x509.load_pem_x509_certificate(material[mqtt['client.pem']]).fingerprint(hashes.SHA256()).hex()
            endpoint = json.loads(material[connection])
            stage_catalog_recovery(database, operation_id, deployment_id, fingerprint, endpoint['host'], endpoint['port'])
        except (KeyError, TypeError, ValueError):
            raise SetupError('backup_gateway_destination_conflict') from None
        except (OSError, sqlite3.Error):
            raise SetupError('backup_gateway_database_invalid') from None
    if not os.path.lexists(marker):
        info = {'digests': digests, 'placeholders': placeholders or {}}
        cloud_identity.write_atomic(marker, json.dumps(info, sort_keys=True).encode(), mode=0o600)
    _sync(marker.parent)
    for path in (IDENTITY_DIRECTORY, mqtt_identity.MQTT_DIRECTORY, mqtt_identity.MQTT_DIRECTORY / 'gateway'):
        directory = cloud_identity.private_directory(path)
        if directory.lstat().st_uid != os.geteuid():
            raise SetupError('backup_gateway_destination_conflict')
    # El fichero de conexión se publica al final para que el cliente MQTT solo
    # vea una configuración completa.
    for path, content in material.items():
        if not os.path.lexists(path) or _read_private(path, public=path.name == 'request.csr') != content:
            cloud_identity.write_atomic(path, content, mode=0o600)
        _sync(path.parent)


def _sync(directory):
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _server_restore_operation(directory, *, create=True):
    path = directory / 'server-restore-operation'
    try:
        value = _read_private(path, limit=33).decode('ascii').removesuffix('\n')
    except FileNotFoundError:
        if not create:
            raise SetupError('backup_request_invalid') from None
        value = token_hex(16)
        cloud_identity.write_atomic(path, (value + '\n').encode('ascii'), mode=0o600)
    except UnicodeError:
        raise SetupError('backup_request_invalid') from None
    if not OPERATION.fullmatch(value):
        raise SetupError('backup_request_invalid')
    _sync(directory)
    return value


def _registry_restore_intent(path, scope, *, create=False):
    try:
        existing = json.loads(_read_private(path, limit=1024))
    except FileNotFoundError:
        if not create:
            return False
        cloud_identity.write_atomic(path, json.dumps(scope, sort_keys=True).encode('ascii'), mode=0o600)
    except (OSError, ValueError, RecursionError):
        raise SetupError('server_backup_trust_recovery_required') from None
    else:
        if existing != scope:
            raise SetupError('server_backup_trust_recovery_required')
    if create:
        _sync(path.parent)
    return True


def _restore_protected_registry_radio(registry, *, gateway_stage, archive_uid, recovery_key, database, remote, mode,
                                      deployment, uid, restore_job_id, validate):
    fields = {'anchor_operation', 'previous_gateway_uid', 'radio_generation', 'radio_profile_sha256', 'gateway_uid_is_new'}
    if not isinstance(registry, dict) or registry.keys() != fields:
        raise SetupError('gateway_recovery_profile_invalid')
    previous, anchor, generation, commitment, new_gateway = (
        registry['previous_gateway_uid'], registry['anchor_operation'], registry['radio_generation'],
        registry['radio_profile_sha256'], registry['gateway_uid_is_new'])
    same_gateway = previous == uid
    minimum_generation = 0 if same_gateway else 1
    if (previous != archive_uid or not isinstance(anchor, str) or not OPERATION.fullmatch(anchor) or anchor == '0' * 32
            or type(generation) is not int or not minimum_generation <= generation <= 0xFFFFFFFF
            or not isinstance(commitment, str) or not BACKUP_DIGEST.fullmatch(commitment) or commitment == '0' * 64
            or type(new_gateway) is not bool or new_gateway and same_gateway):
        raise SetupError('gateway_recovery_profile_invalid')
    if not new_gateway and not same_gateway:
        raise SetupError('gateway_backup_radio_nonce_continuity_required')
    try:
        profile = load_radio_profile(gateway_stage, recovery_key=recovery_key)
        if not hmac.compare_digest(radio_profile_commitment(profile), commitment):
            raise RadioBackupError('gateway_recovery_profile_invalid')
    except (OSError, ValueError):
        raise SetupError('gateway_recovery_profile_invalid') from None

    try:
        manager = RadioRecovery(database)
        existing = manager.restore_intent()
        if same_gateway:
            if existing is not None:
                raise ValueError('gateway_recovery_identity_changed')
            reserve_for_restore(remote, mode, database, deployment=deployment, gateway=uid, operation=anchor,
                                validate=validate)
            validate()
            restore_radio_profile(profile, database=database, previous_uid=uid, device_uid=uid,
                                  radio_sessions_reserved=True)
            return
        intent = RestoreIntent(restore_job_id, anchor, deployment, uid, previous,
                               expected_generation=generation, profile_sha256=commitment)
        if existing is not None and (existing.operation_id, existing.deployment, existing.gateway,
                                     existing.previous_gateway) != (anchor, deployment, uid, previous):
            raise ValueError('gateway_recovery_identity_changed')
        validate()
        if existing is not None and existing.started:
            manager.remember_restore(intent)
            return
        # La cola bloquea la radio antes de recuperar el perfil que usa la clave anterior.
        manager.remember_restore(intent)
        restore_radio_profile(profile, database=database, previous_uid=previous, device_uid=uid)
    except ValueError as error:
        raise SetupError(str(error)) from None


def _discard_identity(path, inode):
    try:
        present = path.lstat()
    except FileNotFoundError:
        return
    if present.st_ino == inode:
        path.unlink()
        _sync(path.parent)


def _publish_identity(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        private = Path(output.name)
        try:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
            identity_inode = os.fstat(output.fileno()).st_ino
            try:
                os.link(private, path, follow_symlinks=False)
            except FileExistsError:
                raise SetupError('setup_closed') from None
            try:
                private.unlink()
                _sync(path.parent)
            except BaseException:
                with suppress(OSError):
                    _discard_identity(path, identity_inode)
                raise
        finally:
            private.unlink(missing_ok=True)
    return identity_inode


def _recover_gateway(directory, operation, *, remote, mode, origin, state, token, server_host,
                     previous, deployment, uid, observe_gateway=None):
    from gateway_replacement_access import replace_gateway

    journal = directory / 'gateway-reservation.json'
    scope = {'previous_device_uid': previous, 'deployment_id': deployment, 'device_uid': uid}
    reservation = operation
    if os.path.lexists(journal):
        try:
            recorded = json.loads(_read_private(journal, limit=1024))
            reservation = recorded['operation_id']
            if (not isinstance(reservation, str) or not OPERATION.fullmatch(reservation) or reservation == operation
                    or recorded != {'operation_id': reservation, **scope}):
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise SetupError('gateway_replacement_operation_conflict') from None
        _sync(directory)

    def confirm_gateway():
        state.session(token)
        if (observe_gateway or _observe_gateway)() != uid:
            raise SetupError('backup_gateway_identity_invalid')

    renewed = False
    for _ in range(30):
        confirm_gateway()
        stage = directory / ('gateway' if reservation == operation else 'gateway-' + reservation)
        try:
            profile = replace_gateway(remote, mode, previous, deployment, uid, stage=stage,
                                      expected_ssh_fingerprint=remote.fingerprint, gateway_origin=origin,
                                      server_host=server_host, operation_id=reservation)
        except SetupError as error:
            if str(error) != 'gateway_replacement_expired' or renewed:
                raise
            confirm_gateway()
            reservation = token_hex(16)
            cloud_identity.write_atomic(journal, json.dumps({'operation_id': reservation, **scope}).encode(), mode=0o600)
            _sync(directory)
            renewed = True
            continue
        if profile['state'] == 'completed':
            return profile
        time.sleep(2)
    raise SetupError('backup_gateway_broker_pending')


def _existing_gateway_target(directory, operation, *, remote, mode, origin, server_host, backup_uid, deployment, uid):
    from gateway_replacement_access import current_gateway_for_backup

    journal = directory / 'existing-gateway-target.json'
    target = {'restore_operation_id': operation, 'backup_device_uid': backup_uid, 'device_uid': uid,
              'deployment_id': deployment}
    if os.path.lexists(journal):
        try:
            recorded = json.loads(_read_private(journal, limit=1024))
            if not isinstance(recorded, dict):
                raise ValueError()
            previous, replacement_id = recorded.get('previous_device_uid'), recorded.get('operation_id')
            if (not isinstance(previous, str) or not UID.fullmatch(previous) or previous == '000000000000'
                    or not isinstance(replacement_id, str) or not OPERATION.fullmatch(replacement_id)
                    or recorded != {**target, 'previous_device_uid': previous, 'operation_id': replacement_id}):
                raise ValueError()
        except (TypeError, ValueError):
            raise SetupError('gateway_replacement_operation_conflict') from None
    else:
        previous = current_gateway_for_backup(remote, mode, backup_uid, deployment, origin=origin, server_host=server_host)
        replacement_id = token_hex(16)
        record = {**target, 'previous_device_uid': previous, 'operation_id': replacement_id}
        cloud_identity.write_atomic(journal, json.dumps(record).encode(), mode=0o600)
    _sync(directory)
    return replacement_id, previous


def reconcile_node_activations(database, deployment, changes):
    if not isinstance(changes, list) or not node_identity.valid_uid(deployment):
        raise SetupError('gateway_replacement_verification_failed')
    try:
        with closing(gateway_connect(database.absolute().as_uri() + '?mode=rw', uri=True)) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            # Se contrasta también una respuesta vacía. La copia del Servidor puede ser anterior a la baja.
            latest = dict(conn.execute("""SELECT uid,max(changed_at) FROM identity_node_activations
                WHERE deployment_id=? AND changed_at IS NOT NULL GROUP BY uid""", (deployment,)))
            seen = set()
            for change in changes:
                node_identity.reconcile_activation(conn, deployment, change)
                uid = change['device_uid']
                current = conn.execute("""SELECT operation_id FROM identity_node_activations
                    WHERE deployment_id=? AND uid=? ORDER BY id DESC LIMIT 1""", (deployment, uid)).fetchone()
                if (uid in seen or current != (change['operation_id'],)
                        or uid in latest and change['changed_at'] < latest[uid]):
                    raise ValueError('node_activation_conflict')
                seen.add(uid)
            if latest.keys() - seen:
                raise ValueError('node_activation_conflict')
    except (OSError, sqlite3.Error, ValueError):
        raise SetupError('gateway_replacement_verification_failed') from None


def _merge_gateway(gateway_stage, database, operation, deployment, receipt):
    if not receipt.exists():
        try:
            merge_gateway_database(gateway_stage, database=database, operation=operation, deployment_id=deployment)
        except GatewaySnapshotError as error:
            raise SetupError(str(error)) from None
        cloud_identity.write_atomic(receipt, b'1\n', mode=0o600)
        _sync(receipt.parent)


def recover_installation(*, remote, mode, origin, state, token, gateway_stage, gateway_metadata,
                         server_stage, server_host, fingerprint, operation, activate_identity,
                         recovery_key=None, equipment_action=None, restore_job_id=None, verify_registry=None,
                         activate_registry=None):
    locale = state.session(token)
    identity_file = Path(os.environ.get('MODULINKR_IDENTITY_CONFIG') or DEFAULT_IDENTITY)
    if os.path.lexists(identity_file):
        raise SetupError('setup_closed')
    if not isinstance(operation, str) or not OPERATION.fullmatch(operation):
        raise SetupError('backup_request_invalid')
    uid = _observe_gateway()
    previous, deployment = gateway_metadata.get('gateway_uid'), gateway_metadata.get('deployment_id')
    if any(not isinstance(value, str) or value == '000000000000' or not UID.fullmatch(value) for value in (previous, deployment)):
        raise SetupError('backup_gateway_identity_invalid')
    initial_origin = origin
    if 'public_origin' in gateway_metadata:
        try:
            saved_origin = gateway_dns_origin(gateway_metadata['public_origin'])
        except BackupStoreError:
            raise SetupError('backup_gateway_identity_invalid') from None
        if not saved_origin or (urlsplit(saved_origin).port or 443) != (urlsplit(origin).port or 443):
            raise SetupError('backup_gateway_identity_invalid')
        origin = saved_origin
    import backup_radio_profile
    try:
        backup_radio_profile.check_setup_hardware(gateway_stage, state.directory)
    except RadioBackupError as error:
        raise SetupError(str(error)) from None
    gateway_tls = recovery_gateway_tls(origin) if origin != initial_origin else nullcontext()
    directory = state.directory / ('recovery-' + operation)
    directory = cloud_identity.private_directory(directory)
    if directory.lstat().st_uid != os.geteuid():
        raise SetupError('backup_storage_unavailable')
    api, mqtt, connection = _destination_paths()
    # Un equipo por activar no puede heredar una selección ni una operación anterior.
    if os.path.lexists(IDENTITY_DIRECTORY / server_endpoint.FILE):
        raise SetupError('backup_gateway_destination_conflict')
    promotion = directory / 'credentials-promoting.json'
    placeholders = _preinstalled_request(api, uid) if not os.path.lexists(promotion) else None
    _verify_destinations((*api.values(), *mqtt.values(), connection), promotion, placeholders)
    database = Path(netstatus.DB_PATH)
    preferences = restore_preferences(gateway_stage)

    @lru_cache(maxsize=1)
    def recovery_target():
        return _existing_gateway_target(directory, operation, remote=remote, mode=mode, origin=origin,
                                        server_host=server_host, backup_uid=previous, deployment=deployment, uid=uid)

    @lru_cache(maxsize=1)
    def checked_radio():
        reservation, current_uid = recovery_target()
        continuation = None
        try:
            if previous == current_uid:
                profile = load_radio_profile(gateway_stage, recovery_key=recovery_key)
                if uid == current_uid:
                    continuation = load_radio_recovery_backup(gateway_stage)
            elif uid == current_uid:
                profile = read_radio_profile(database)
            else:
                raise RadioBackupError('gateway_backup_radio_profile_invalid')
        except ValueError as error:
            raise SetupError(str(error)) from None
        if continuation is not None:
            if not profile or not profile.key:
                raise SetupError('gateway_recovery_profile_invalid')
            verify_restored_radio_recovery(remote, mode, continuation, deployment=deployment, device_uid=uid,
                                           current_key=bytes.fromhex(profile.key))
        try:
            check_radio_restore(profile, database=database, previous_uid=current_uid, device_uid=uid)
        except RadioBackupError as error:
            if str(error) != 'gateway_backup_radio_nonce_continuity_required' or current_uid != uid:
                raise SetupError(str(error)) from None
        else:
            if continuation is None or RadioSessionLedger(database).has_reservation(uid):
                return profile, False, continuation

        def verify_restore_session():
            state.session(token)
            if _observe_gateway() != uid:
                raise SetupError('backup_gateway_identity_invalid')

        try:
            reserve_for_restore(remote, mode, database, deployment=deployment, gateway=uid, operation=reservation,
                                validate=verify_restore_session)
            check_radio_restore(profile, database=database, previous_uid=current_uid, device_uid=uid,
                                radio_sessions_reserved=True)
        except ValueError as error:
            raise SetupError(str(error)) from None
        return profile, True, continuation

    if server_stage is None:
        checked_radio()
    receipt = directory / 'database-restored'
    if not receipt.exists():
        try:
            _check_merge(gateway_stage, database, directory, operation, deployment)
        except GatewaySnapshotError as error:
            raise SetupError(str(error)) from None
    server_receipt = directory / 'server-restored'
    if server_stage is not None and not server_receipt.exists():
        bundle = lru_cache(maxsize=1)(bundle_material)

        def prepare_install(source):
            return temporary_server_installer(bundle(), mode, server_host, origin, source=source, remote=remote,
                                              recovery_deployment=deployment)

        def preflight_radio(_snapshot, *, suspended):
            if not suspended:
                checked_radio()

        result = restore_server(remote, mode, server_stage / SERVER_MEMBER, fingerprint, server_host,
                                prepare_install=prepare_install, bundle=bundle,
                                operation_id=_server_restore_operation(directory),
                                on_inspected=preflight_radio)
        status = (result['snapshot_id'] + '\n').encode('ascii') if result.get('equipment_state') == 'suspended' else b'1\n'
        cloud_identity.write_atomic(server_receipt, status, mode=0o600)
        _sync(directory)

    status = _read_private(server_receipt, limit=65).decode('ascii').removesuffix('\n') if server_stage is not None else '1'
    if status != '1' and not BACKUP_DIGEST.fullmatch(status):
        raise SetupError('backup_request_invalid')
    suspended = status != '1'
    reenrolled = False
    needs_registry_activation = False
    registry_path = directory / 'equipment-registry-intent.json'
    if suspended and (equipment_action not in (None, 'reenroll', 'verify_registry')
                      or equipment_action == 'verify_registry'
                      and (not callable(verify_registry) or not callable(activate_registry))):
        raise SetupError('server_backup_trust_recovery_required')
    if not suspended and os.path.lexists(registry_path):
        raise SetupError('server_backup_trust_recovery_required')
    state.session(token)
    if suspended:
        server_operation = _server_restore_operation(directory, create=False)
        registry_scope = dict(snapshot_id=status, deployment_id=deployment, operation_id=server_operation, gateway_uid=uid)
        registry_intent = _registry_restore_intent(registry_path, registry_scope)
        equipment = require_equipment_recovery(remote, mode, status, operation_id=server_operation)
        reenrolled = equipment['equipment_state'] == 'gateway_reenrolled'
        if reenrolled:
            _verify_reenrollment(promotion, equipment, deployment, uid, api, mqtt, connection)
        registry_activated = reenrolled and equipment.get('registry_state') == 'activated'
        if equipment_action is None and registry_intent and not registry_activated:
            return 'equipment_pending'
        if equipment_action == 'verify_registry' and not registry_activated:
            verify_registry(status, deployment, server_operation)
            state.session(token)
            if _observe_gateway() != uid:
                raise SetupError('backup_gateway_identity_invalid')
            needs_registry_activation = True
        use_registry = equipment_action != 'reenroll'
        if use_registry and not registry_intent and (registry_activated or needs_registry_activation):
            registry_intent = _registry_restore_intent(registry_path, registry_scope, create=True)
        _merge_gateway(gateway_stage, database, operation, deployment, receipt)
        if not reenrolled and equipment_action is None:
            return 'equipment_pending'
        replacement_id, predecessor = operation, deployment
    else:
        from scheduled_server_backup import prepare_replacement_material, replace_access
        radio, radio_sessions_reserved, continuation = checked_radio()
        replacement_id, predecessor = recovery_target()
        backup_access_material = prepare_replacement_material(
            remote, server_host, mode, deployment_id=deployment, device_uid=uid, operation_id=replacement_id)
        try:
            if continuation is not None:
                RadioRecovery(database).restore_backup(continuation, deployment=deployment, gateway=uid,
                                                      current_key=bytes.fromhex(radio.key))
            radio_options = {'radio_sessions_reserved': True} if radio_sessions_reserved else {}
            restore_radio_profile(radio, database=database, previous_uid=predecessor, device_uid=uid, **radio_options)
        except ValueError as error:
            raise SetupError(str(error)) from None

    profile = _recover_gateway(directory, replacement_id, remote=remote, mode=mode, origin=origin, state=state, token=token,
                               server_host=server_host, previous=predecessor,
                               deployment=deployment, uid=uid)
    identity = IdentitySettings.load(Path(profile['identity_path']))
    if identity.public_origin != origin or _observe_gateway() != uid:
        raise SetupError('backup_gateway_identity_invalid')
    if os.path.lexists(identity_file):
        raise SetupError('setup_closed')
    _merge_gateway(gateway_stage, database, operation, deployment, receipt)
    reconcile_node_activations(database, deployment, profile['node_activations'])
    if server_stage is not None and not suspended:
        server_operation = _server_restore_operation(directory, create=False)
        try:
            stage_inplace_catalog_recovery(database, server_operation, deployment)
            arm_inplace_catalog_recovery(database, server_operation)
        except (OSError, sqlite3.Error, ValueError):
            raise SetupError('backup_gateway_database_invalid') from None
    settingsapi._save_settings({**settingsapi.load_raw(), **preferences, 'locale': locale})
    if not reenrolled:
        if suspended:
            _install(profile, promotion, placeholders, catalog_recovery=(database, server_operation, deployment))
        else:
            _install(profile, promotion, placeholders)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if netstatus.gateway_link_state()['mqtt_connected'] is True:
            break
        time.sleep(1)
    else:
        raise SetupError('backup_gateway_broker_pending')

    if suspended:
        state.session(token)
        if _observe_gateway() != uid:
            raise SetupError('backup_gateway_identity_invalid')
        if reenrolled:
            equipment = require_equipment_recovery(remote, mode, status, operation_id=server_operation)
            _verify_reenrollment(promotion, equipment, deployment, uid, api, mqtt, connection)
        else:
            fingerprints = _equipment_fingerprints(Path(profile['api_directory']) / 'client.pem',
                                                   Path(profile['mqtt_directory']) / 'client.pem')
            confirm_equipment(remote, mode, status, deployment, uid, *fingerprints, operation_id=server_operation)
        if needs_registry_activation:
            state.session(token)
            if _observe_gateway() != uid:
                raise SetupError('backup_gateway_identity_invalid')
            activate_registry(status, deployment, server_operation, uid)
            state.session(token)
            if _observe_gateway() != uid:
                raise SetupError('backup_gateway_identity_invalid')
            equipment = require_equipment_recovery(remote, mode, status, operation_id=server_operation)
            _verify_reenrollment(promotion, equipment, deployment, uid, api, mqtt, connection)
        registry_activated = equipment.get('registry_state') == 'activated'
        if use_registry and registry_intent and not registry_activated:
            raise SetupError('server_backup_trust_recovery_required')
        if use_registry and registry_activated:
            if not registry_intent:
                # La activación pudo confirmarse mientras se comprobaba la conexión MQTT.
                _registry_restore_intent(registry_path, registry_scope, create=True)

            def validate_radio_handoff():
                state.session(token)
                if _observe_gateway() != uid:
                    raise SetupError('backup_gateway_identity_invalid')

            _restore_protected_registry_radio(equipment.get('registry_radio'), gateway_stage=gateway_stage,
                archive_uid=previous, recovery_key=recovery_key, database=database, remote=remote, mode=mode,
                deployment=deployment, uid=uid, restore_job_id=restore_job_id, validate=validate_radio_handoff)
        activate_recovered_backup_access(remote, server_host)
    else:
        state.session(token)
        if _observe_gateway() != uid:
            raise SetupError('backup_gateway_identity_invalid')
        replace_access(remote, server_host, mode, deployment_id=deployment, device_uid=uid,
                       operation_id=profile['operation_id'], material=backup_access_material)
        if (restore_job_id is not None and (continuation is not None or uid != predecessor)
                and radio and radio.key and any(bytes.fromhex(radio.key))):
            try:
                if continuation is not None:
                    invitation = continuation.invitation
                    RadioRecovery(database).remember_restore(RestoreIntent(restore_job_id, invitation.operation,
                        deployment, uid, invitation.previous_gateway, started=True, resume_only=True))
                elif uid != predecessor:
                    RadioRecovery(database).remember_restore(
                        RestoreIntent(restore_job_id, profile['operation_id'], deployment, uid, predecessor))
            except ValueError as error:
                raise SetupError(str(error)) from None

    setup_identity = {**identity.__dict__, 'ca_certificate': str(IDENTITY_DIRECTORY / 'server-ca.pem')}
    content = json.dumps(setup_identity).encode('utf-8')
    with gateway_tls:
        inode = _publish_identity(identity_file, content)
        try:
            if restore_job_id is None:
                state.finish(token)
            else:
                state.finish(token, restore_receipt=(restore_job_id, sha256(content).hexdigest()))
        except BaseException:
            _discard_identity(identity_file, inode)
            raise
    activate_identity(IdentitySettings.load(identity_file))


def completed_setup_restore(job_id):
    root = Path(os.environ.get('MODULINKR_SETUP_DIRECTORY', ''))
    if not root.is_absolute():
        return False
    identity_file = Path(os.environ.get('MODULINKR_IDENTITY_CONFIG') or DEFAULT_IDENTITY)
    try:
        digest = sha256(_read_private(identity_file, limit=16384)).hexdigest()
        return SetupState(root).restore_completed(job_id, digest)
    except (OSError, sqlite3.Error, SetupError):
        return False


def operation_id(gateway_manifest: str | None, server_manifest: str | None, *, hostname: str, mode: str,
                 ssh_fingerprint: str, backup_fingerprint: str | None) -> str:
    if (not isinstance(gateway_manifest, str) or not BACKUP_DIGEST.fullmatch(gateway_manifest)
            or server_manifest is not None and (not isinstance(server_manifest, str)
                                               or not BACKUP_DIGEST.fullmatch(server_manifest)
                                               or not isinstance(backup_fingerprint, str)
                                               or not BACKUP_DIGEST.fullmatch(backup_fingerprint))):
        raise SetupError('backup_archive_invalid')
    if mode not in ('native', 'compose') or not isinstance(ssh_fingerprint, str) or not SSH_FINGERPRINT.fullmatch(ssh_fingerprint):
        raise SetupError('setup_host_unverified')
    source = backup_fingerprint if server_manifest is not None else ''
    description = '\0'.join((gateway_manifest, server_manifest or '', host_address(hostname), mode, ssh_fingerprint, source))
    return sha256(description.encode('utf-8')).hexdigest()[:32]
