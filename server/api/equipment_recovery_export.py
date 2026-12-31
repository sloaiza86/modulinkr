"""Proyecta el registro activo de recuperación desde sus dos bases autorizadas."""

import json
import sqlite3
import time

from cryptography.hazmat.primitives import serialization
import psycopg2

from .equipment_recovery_checkpoint import (EquipmentRecoveryCheckpointError, _counter, _nonzero_hex,
                                             validate_equipment_recovery_checkpoint)
from .errors import ApiError
from .gateway_replacement import _radio_recovery_lineage
from .identities import gateway_uid_for_deployment, valid_uid


CONFLICT = 'equipment_recovery_export_conflict'


def _require_stable_registry(conn, deployment, now):
    pending = conn.execute('''SELECT 1 FROM gateway_replacements
        WHERE deployment_id=? AND state='prepared' AND expires_at>?
        UNION ALL SELECT 1 FROM node_replacement_tickets WHERE deployment_id=? AND state='prepared' AND expires_at>?
        UNION ALL SELECT 1 FROM mqtt_address_assignments WHERE deployment_id=? AND state='prepared' AND expires_at>?
        LIMIT 1''', (deployment, now, deployment, now, deployment, now)).fetchone()
    if pending is not None:
        raise ApiError(409, CONFLICT)


def _current_holders(cursor):
    cursor.execute('''SELECT node_id,device_uid,EXISTS(
        SELECT 1 FROM identity_incidents AS incident WHERE incident.origin=nodes.node_id AND incident.kind='node_conflict')
        FROM nodes WHERE device_uid IS NOT NULL ORDER BY node_id''')
    rows = cursor.fetchall()
    holders = {node: uid for node, uid, _ in rows}
    if len(set(holders.values())) != len(holders) or any(conflict or not valid_uid(uid) for _, uid, conflict in rows):
        raise ApiError(409, CONFLICT)
    return holders


def _require_confirmed_holders(conn, deployment, holders):
    replacement = conn.execute('''SELECT node_id,device_uid FROM node_replacement_bindings WHERE deployment_id=?''',
                               (deployment,)).fetchall()
    assigned = conn.execute('''SELECT binding.publisher_id,binding.device_uid FROM mqtt_bindings AS binding
        WHERE binding.deployment_id=? AND binding.purpose='supernode_mqtt' AND EXISTS (
            SELECT 1 FROM mqtt_address_assignments AS assignment
            WHERE assignment.deployment_id=binding.deployment_id AND assignment.device_uid=binding.device_uid
                AND assignment.node_id=binding.publisher_id AND assignment.state='confirmed')''',
                            (deployment,)).fetchall()
    if any(holders.get(node) != uid for node, uid in (*replacement, *assigned)):
        raise ApiError(409, CONFLICT)


def _confirmed_retirements(conn, cursor, deployment, stale, holders):
    if not stale:
        return set()
    live_uids = set(holders.values())
    if any(uid in live_uids or holders.get(node) is None for node, uid in stale):
        raise ApiError(409, CONFLICT)
    cursor.execute('''SELECT origin,retired_uid,replacement_uid,operation_id FROM identity_node_replacements
        WHERE retired_uid=ANY(%s) AND operation_id IS NOT NULL AND catalog_digest IS NOT NULL''',
                   (sorted({uid for _, uid in stale}),))
    applied = {tuple(row) for row in conn.execute('''SELECT node_id,previous_uid,candidate_uid,operation_id
        FROM node_replacement_tickets WHERE deployment_id=? AND state='applied' ''', (deployment,))}
    return {(node, retired) for node, retired, replacement, operation in cursor.fetchall()
            if (node, retired, replacement, operation) in applied}


def _confirmed_revocations(conn, deployment, current, now):
    revoked = conn.execute('''SELECT old.device_uid,old.fingerprint,old.revoked_at FROM certificates AS old
        WHERE old.deployment_id=? AND old.purpose='supernode_mqtt' AND old.revoked_at IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM certificates AS fresh WHERE fresh.deployment_id=old.deployment_id
                AND fresh.device_uid=old.device_uid AND fresh.purpose=old.purpose
                AND fresh.revoked_at IS NULL AND fresh.expires_at>?)''', (deployment, now))
    relevant = [tuple(row) for row in revoked if row[0] in current]
    if not relevant:
        return set()
    exists = conn.execute('''SELECT 1 FROM sqlite_schema
        WHERE type='table' AND name='mqtt_certificate_revocations' ''').fetchone()
    if exists is None:
        raise ApiError(409, CONFLICT)
    explicit = {tuple(row) for row in conn.execute('''SELECT device_uid,fingerprint,revoked_at
        FROM mqtt_certificate_revocations WHERE deployment_id=?''', (deployment,))}
    retired = {row[0] for row in relevant if row in explicit}
    if any(row[0] not in retired for row in relevant):
        raise ApiError(409, CONFLICT)
    return retired


def export_equipment_registry(registry, database, authority, *, deployment_id: str, epoch: str, generation: int,
                              gateway_uid=None, radio_profile_sha256=None) -> bytes:
    """Devuelve la proyección canónica sin confirmar su publicación ni su vigencia posterior."""
    if not valid_uid(deployment_id) or not _nonzero_hex(epoch, 32) or not _counter(generation):
        raise ApiError(422, 'equipment_recovery_export_invalid')
    if ((gateway_uid, radio_profile_sha256) != (None, None)
            and (not valid_uid(gateway_uid) or not _nonzero_hex(radio_profile_sha256, 64))):
        raise ApiError(422, 'equipment_recovery_export_invalid')
    try:
        with registry.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            now = time.time()
            _require_stable_registry(conn, deployment_id, now)
            _, roots = _radio_recovery_lineage(conn, deployment_id)
            if (roots[-1] != gateway_uid_for_deployment(conn, deployment_id)
                    or gateway_uid is not None and gateway_uid != roots[-1]):
                raise ApiError(409, CONFLICT)
            signer = authority.gateway_recovery_signer(conn, deployment_id)
            public = signer.public_key().public_bytes(serialization.Encoding.X962,
                                                      serialization.PublicFormat.UncompressedPoint).hex()
            enrolled = conn.execute('''SELECT node_id,device_uid,public_key,boot_id,first_generation
                FROM gateway_recovery_enrollments WHERE deployment_id=? ORDER BY node_id,device_uid''',
                                    (deployment_id,)).fetchall()
            with database.connection(deployment_id) as postgres:
                postgres.set_session(readonly=True, isolation_level='REPEATABLE READ')
                with postgres.cursor() as cursor:
                    holders = _current_holders(cursor)
                    _require_confirmed_holders(conn, deployment_id, holders)
                    stale = {(row[0], row[1]) for row in enrolled if holders.get(row[0]) != row[1]}
                    if not stale <= _confirmed_retirements(conn, cursor, deployment_id, stale, holders):
                        raise ApiError(409, CONFLICT)
                    current = [row for row in enrolled if (row[0], row[1]) not in stale]
                    revoked = _confirmed_revocations(conn, deployment_id, {row[1] for row in current}, now)
                    current = [row for row in current if row[1] not in revoked]
                    if any(type(row[2]) is not bytes for row in current):
                        raise ApiError(409, CONFLICT)
                    nodes = [dict(node_id=node, device_uid=uid, public_key=key.hex(), boot_id=boot, first_generation=first)
                             for node, uid, key, boot, first in current]
                    checkpoint = dict(version=1, deployment_id=deployment_id, epoch=epoch, generation=generation,
                                      authority_public_key=public, predecessor_roots=roots, nodes=nodes)
                    if radio_profile_sha256 is not None:
                        checkpoint['radio_profile_sha256'] = radio_profile_sha256
                    encoded = json.dumps(checkpoint, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('ascii')
                    validate_equipment_recovery_checkpoint(encoded, deployment_id=deployment_id, epoch=epoch,
                                                           generation=generation)
                    return encoded
    except EquipmentRecoveryCheckpointError:
        raise ApiError(409, CONFLICT) from None
    except (sqlite3.Error, psycopg2.Error):
        raise ApiError(503, 'equipment_recovery_export_unavailable') from None
