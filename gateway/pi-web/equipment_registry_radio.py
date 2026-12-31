"""Conserva una reserva de custodia hasta confirmar el perfil LoRa efectivo."""

from contextlib import closing
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import time

from backup_radio_profile import migration_active, radio_profile_commitment, read_radio_profile
from cloud_client import CloudError
import cloud_runtime
from gateway_recovery_link import RadioRecovery
import netstatus
from sqlite_contention import gateway_connect


PATH = 'devices/equipment-registry-radio'
TABLE = 'equipment_registry_radio_pending'
DIGEST = re.compile(r'[0-9a-f]{64}\Z')


@dataclass(frozen=True)
class PendingChange:
    deployment_id: str
    gateway_uid: str
    origin: str
    operation_id: str
    generation: int
    previous_sha256: str | None
    radio_profile_sha256: str | None
    migration: bool
    migration_id: int | None = None
    confirmed_after: float | None = None
    outcome: str = 'applied'
    initial: bool = False


def profile_hash(profile):
    return radio_profile_commitment(profile) if profile.values['security_enabled'] else None


def _wire(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')


def pending(database):
    if not Path(database).is_file():
        return None
    with closing(sqlite3.connect(database, timeout=5)) as connection:
        if not connection.execute('SELECT 1 FROM sqlite_schema WHERE name=? AND type=\'table\'', (TABLE,)).fetchone():
            return None
        row = connection.execute(f'SELECT data FROM {TABLE} WHERE id=1').fetchone()
    return PendingChange(**json.loads(row[0])) if row is not None else None


def _write(connection, change):
    connection.execute(f'''CREATE TABLE IF NOT EXISTS {TABLE} (
        id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)''')
    connection.execute(f'INSERT OR REPLACE INTO {TABLE}(id,data) VALUES(1,?)', (_wire(asdict(change)).decode('ascii'),))


def _save(database, change):
    with closing(gateway_connect(database, timeout=5)) as connection, connection:
        _write(connection, change)


def _context(configuration):
    gateway = cloud_runtime.gateway_uid()
    return configuration.deployment_id or gateway, gateway, configuration.base_url()


def _check_context(configuration, scope):
    if cloud_runtime.settings() != configuration or _context(configuration) != scope:
        raise CloudError('equipment_registry_radio_identity_changed', 409)


def _request(configuration, scope, body):
    _check_context(configuration, scope)
    result = cloud_runtime.request('POST', PATH, body=body, configuration=configuration, timeout=6)
    _check_context(configuration, scope)
    return result


def _receipt(result, change, states, *, expected):
    if (not isinstance(result, dict) or result.keys() != {'state', 'deployment_id', 'gateway_uid',
                                                           'operation_id', 'radio_profile_sha256'}
            or result['state'] not in states or result['deployment_id'] != change.deployment_id
            or result['gateway_uid'] != change.gateway_uid or result['operation_id'] != change.operation_id
            or result['radio_profile_sha256'] != expected):
        raise CloudError('equipment_registry_radio_response_invalid')


def reserve(database, desired_profile, *, migration=False, initial=False):
    current = pending(database)
    configuration = cloud_runtime.settings()
    if not configuration.url and current is None:
        return None
    scope = _context(configuration)
    if current is None:
        status = _request(configuration, scope, {'action': 'status'})
        if status == {'enabled': False}:
            return None
        if (not isinstance(status, dict) or status.keys() != {'enabled', 'deployment_id', 'gateway_uid', 'generation',
                                                             'radio_profile_sha256'}
                or status['enabled'] is not True or (status['deployment_id'], status['gateway_uid']) != scope[:2]
                or type(status['generation']) is not int or not 0 <= status['generation'] < 2**63 - 1
                or status['radio_profile_sha256'] is not None and (not isinstance(status['radio_profile_sha256'], str)
                    or not DIGEST.fullmatch(status['radio_profile_sha256']))):
            raise CloudError('equipment_registry_radio_response_invalid')
        if initial and status['radio_profile_sha256'] is not None:
            return None
        target = profile_hash(desired_profile())
        if initial and target is None:
            return None
        operation = sha256(b'ModuLinkr equipment registry radio change v1\0' + _wire(
            [*scope, status['generation'], status['radio_profile_sha256'], target, migration, initial])).hexdigest()[:32]
        current = PendingChange(*scope, operation, status['generation'], status['radio_profile_sha256'], target,
                                migration, initial=initial)
        # La reserva remota puede quedar registrada aunque se pierda su respuesta.
        _save(database, current)
    elif ((current.deployment_id, current.gateway_uid, current.origin) != scope
          or (current.migration, current.initial) != (migration, initial)
          or current.migration_id is not None or current.confirmed_after is not None
          or current.radio_profile_sha256 != profile_hash(desired_profile())):
        raise CloudError('equipment_registry_radio_pending', 409)
    reply = _request(configuration, scope, {'action': 'reserve', 'operation_id': current.operation_id,
        'expected_generation': current.generation, 'radio_profile_sha256': current.radio_profile_sha256})
    _receipt(reply, current, ('reserved',), expected=current.radio_profile_sha256)
    return current


def scheduled(connection, change, migration_id):
    if change is not None:
        change = replace(change, migration_id=migration_id)
        _write(connection, change)
    return change


def aborted(connection, change):
    if change is not None:
        _write(connection, replace(change, confirmed_after=time.time(), outcome='unchanged'))


def applied(database, change):
    if change is not None:
        _save(database, replace(change, confirmed_after=time.time()))


def check_target(change, desired_profile):
    configuration = cloud_runtime.settings()
    if (_context(configuration) != (change.deployment_id, change.gateway_uid, change.origin)
            or profile_hash(desired_profile()) != change.radio_profile_sha256):
        raise CloudError('equipment_registry_radio_identity_changed', 409)


def _fresh_radio(database, *, after=0):
    if not Path(database).is_file():
        return False
    with closing(sqlite3.connect(database, timeout=5)) as connection:
        if migration_active(connection):
            return False
        row = connection.execute('SELECT t_updated,lora_link FROM gateway_status WHERE id=1').fetchone()
    return bool(row and row[1] == 1 and row[0] > after and 0 <= time.time() - row[0] <= netstatus.HEARTBEAT_S)


def _initial_profile(database, deployment, gateway):
    profile = read_radio_profile(database)
    if not profile.values['security_enabled']:
        return None
    manager = RadioRecovery(database)
    if manager.restore_intent() is None and manager.status(gateway)['state'] == 'not_started':
        return profile
    if manager.confirmed_operational_profile(deployment, gateway, bytes.fromhex(profile.key),
                                              profile_values=profile.values):
        return profile
    return None


def publish_initial_profile(database):
    current = pending(database)
    if (current is not None and (not current.initial or current.confirmed_after is not None)
            or not _fresh_radio(database)):
        return False
    configuration = cloud_runtime.settings()
    if not configuration.url:
        return False
    scope = _context(configuration)
    profile = _initial_profile(database, *scope[:2])
    if profile is None:
        return False

    def scoped_profile():
        _check_context(configuration, scope)
        return profile

    change = reserve(database, scoped_profile, initial=True)
    if change is None:
        return False
    applied(database, change)
    return True


_confirmed = None


def settle(database):
    global _confirmed
    change = pending(database)
    if change is None or change.confirmed_after is None or not _fresh_radio(database, after=change.confirmed_after):
        return False
    profile = (_initial_profile(database, change.deployment_id, change.gateway_uid) if change.initial
               else read_radio_profile(database))
    expected = change.previous_sha256 if change.outcome == 'unchanged' else change.radio_profile_sha256
    if profile is None or profile_hash(profile) != expected:
        return False
    configuration = cloud_runtime.settings()
    scope = change.deployment_id, change.gateway_uid, change.origin
    # El acceso exclusivo del visor serializa la conciliación. Si falla el
    # borrado, se conserva solo el acuse verificado de esta operación.
    info = Path(database).stat()
    receipt = info.st_dev, info.st_ino, change
    if receipt != _confirmed:
        result = _request(configuration, scope, {'action': 'commit', 'operation_id': change.operation_id,
            'radio_profile_sha256': expected, 'outcome': change.outcome})
        _receipt(result, change, ('committed',), expected=expected)
        _confirmed = receipt
    else:
        _check_context(configuration, scope)
    with closing(gateway_connect(database, timeout=5)) as connection, connection:
        removed = connection.execute(f'DELETE FROM {TABLE} WHERE id=1 AND data=?',
                                     (_wire(asdict(change)).decode('ascii'),)).rowcount
    _confirmed = None
    return bool(removed)
