"""Activa las inscripciones de radio autorizadas por un registro vigente."""

import json
import sqlite3
import time

import psycopg2

from .equipment_recovery_checkpoint import VerifiedEquipmentRecoveryCheckpoint
from .errors import ApiError
from .gateway_replacement import install_radio_recovery_lineage
from .identities import latest_gateway_replacement, valid_uid


CONFLICT = 'equipment_recovery_activation_conflict'


def _lock_current_node_holders(database, nodes):
    expected = {node.node_id: node.device_uid for node in nodes}
    with database.cursor() as cursor:
        cursor.execute('''SELECT node_id,device_uid FROM nodes WHERE node_id=ANY(%s)
            ORDER BY node_id FOR SHARE''', (sorted(expected),))
        if dict(cursor.fetchall()) != expected:
            raise ApiError(409, CONFLICT)


def _require_live_proof(verified, clock):
    if not verified.issued_at <= int(clock()) < verified.expires_at:
        raise ApiError(409, CONFLICT)


def activate_equipment_registry(registry, database, authority, verified, *, deployment_id, operation_id, snapshot_id,
                                gateway_uid, anchor_operation, archived_seed, archived_scoped_key=None,
                                clock=time.time):
    """Instala el linaje y los nodos vigentes sin importar credenciales de transporte."""
    if (type(verified) is not VerifiedEquipmentRecoveryCheckpoint
            or (deployment_id, operation_id, snapshot_id) != (
                verified.deployment_id, verified.operation_id, verified.snapshot_id)
            or not valid_uid(gateway_uid)
            or not verified.predecessor_roots
            or any(node.device_uid in (deployment_id, gateway_uid) for node in verified.nodes)):
        raise ApiError(409, CONFLICT)
    _require_live_proof(verified, clock)
    previous_gateway = verified.predecessor_roots[-1]
    receipt = dict(state='activated', deployment_id=deployment_id, operation_id=operation_id, snapshot_id=snapshot_id,
                   gateway_uid=gateway_uid, anchor_operation=anchor_operation, epoch=verified.epoch,
                   generation=verified.generation, checkpoint_sha256=verified.checkpoint_sha256,
                   node_count=len(verified.nodes), previous_gateway_uid=previous_gateway,
                   radio_generation=len(verified.predecessor_roots) - int(previous_gateway == gateway_uid),
                   radio_profile_sha256=verified.radio_profile_sha256,
                   gateway_uid_is_new=gateway_uid not in verified.predecessor_roots)
    canonical = json.dumps(receipt, sort_keys=True, separators=(',', ':'))
    try:
        with registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            current = latest_gateway_replacement(conn, deployment_id)
            if current is None or tuple(current) != (anchor_operation, gateway_uid):
                raise ApiError(409, CONFLICT)
            conn.execute('''CREATE TABLE IF NOT EXISTS equipment_recovery_activations(
                deployment_id TEXT PRIMARY KEY NOT NULL, operation_id TEXT UNIQUE NOT NULL, receipt TEXT NOT NULL)''')
            saved = conn.execute('''SELECT receipt FROM equipment_recovery_activations
                WHERE deployment_id=? OR operation_id=?''', (deployment_id, operation_id)).fetchall()
            if saved:
                _require_live_proof(verified, clock)
                if len(saved) != 1 or saved[0][0] != canonical:
                    raise ApiError(409, CONFLICT)
                return receipt

            holders = dict(conn.execute('''SELECT node_id,device_uid FROM node_replacement_bindings
                WHERE deployment_id=?''', (deployment_id,)).fetchall())
            if (any(holders.get(node.node_id, node.device_uid) != node.device_uid for node in verified.nodes)
                    or conn.execute('''SELECT 1 FROM gateway_recovery_enrollments WHERE deployment_id=? LIMIT 1''',
                                    (deployment_id,)).fetchone() is not None):
                raise ApiError(409, CONFLICT)

            with database.connection(deployment_id) as postgres:
                postgres.set_session(readonly=False, isolation_level='REPEATABLE READ')
                _lock_current_node_holders(postgres, verified.nodes)
                _require_live_proof(verified, clock)
                authority.restore_deployment_authority(conn, deployment_id, verified.authority_public_key,
                                                       archived_seed, archived_scoped_key)
                install_radio_recovery_lineage(conn, deployment_id, anchor_operation, verified.predecessor_roots)
                conn.executemany('''INSERT INTO gateway_recovery_enrollments
                    (device_uid,deployment_id,node_id,public_key,boot_id,first_generation) VALUES(?,?,?,?,?,?)''',
                    ((node.device_uid, deployment_id, node.node_id, node.public_key, node.boot_id, node.first_generation)
                     for node in verified.nodes))
                conn.execute('INSERT INTO equipment_recovery_activations VALUES(?,?,?)',
                             (deployment_id, operation_id, canonical))
                _require_live_proof(verified, clock)
                # Se conservan los bloqueos de los titulares hasta confirmar la escritura en SQLite.
                conn.commit()
    except sqlite3.IntegrityError:
        raise ApiError(409, CONFLICT) from None
    except psycopg2.Error:
        raise ApiError(503, 'equipment_recovery_holders_unavailable') from None
    return receipt
