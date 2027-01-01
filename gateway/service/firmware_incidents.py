"""Incidencias persistentes de campañas, con evidencia y episodios sin duplicados."""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import os
from pathlib import Path
from sqlite_contention import gateway_connect
import time
import uuid

import identity

WAIT_SECONDS = 90
PHASES = frozenset(('preparation', 'reception', 'verification', 'installation', 'boot', 'scheduling', 'unknown'))
CAUSE_CODES = {
    1: 'image_missing', 2: 'hash_mismatch', 3: 'boot_selection_failed', 4: 'rolled_back',
    6: 'receive_idle', 7: 'flash_write_failed', 8: 'flash_erase_failed', 9: 'memory_exhausted',
    10: 'node_storage_failed', 11: 'offer_rejected', 12: 'boot_confirmation_failed',
    13: 'flash_read_failed', 14: 'hash_engine_failed', 16: 'previous_image',
    17: 'trial_timeout', 18: 'radio_preparation_failed', 19: 'release_signature_invalid',
}
RETRYABLE = frozenset(('node_no_response', 'receive_idle', 'transfer_stalled', 'route_unavailable',
    'node_busy', 'authorization_expired', 'airtime_limited', 'radio_unavailable', 'broker_unavailable',
    'coordinator_unavailable', 'clock_unsynchronized', 'gateway_busy', 'reservation_lost'))
CODES = RETRYABLE | frozenset(CAUSE_CODES.values()) | frozenset((
    'identity_blocked', 'image_unavailable', 'image_integrity_failed', 'node_rejected',
    'node_capacity_exhausted', 'deadline_reached', 'execution_failed', 'unknown_failure',
    'campaign_executor_unavailable', 'campaign_network_busy', 'radio_maintenance_unavailable',
    'campaign_image_version_changed', 'downgrade_blocked'))
COMMAND_PHASES = {0: 'preparation', 1: 'preparation', 2: 'reception', 3: 'reception',
                  4: 'installation', 6: 'reception', 7: 'preparation', 8: 'preparation'}
_images = OrderedDict()


def initialize(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_campaign_incidents(
        incident_id TEXT PRIMARY KEY, campaign_id TEXT NOT NULL,
        device_uid TEXT NOT NULL, origin INTEGER NOT NULL, node_name TEXT NOT NULL,
        code TEXT NOT NULL, phase TEXT NOT NULL, retryable INTEGER NOT NULL,
        severity TEXT NOT NULL, first_seen REAL NOT NULL, last_seen REAL NOT NULL,
        resolved_at REAL, resolution TEXT)''')
    conn.execute('''CREATE UNIQUE INDEX IF NOT EXISTS firmware_campaign_incidents_active
        ON firmware_campaign_incidents(campaign_id,device_uid,code,phase) WHERE resolved_at IS NULL''')
    conn.execute('''CREATE INDEX IF NOT EXISTS firmware_campaign_incidents_history
        ON firmware_campaign_incidents(campaign_id,first_seen,incident_id)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_incident_cursor(
        key TEXT PRIMARY KEY,event_id INTEGER NOT NULL)''')


def record(conn, campaign_id, device_uid, code, phase, now, *, evidence_at=None):
    if code not in CODES or phase not in PHASES:
        raise ValueError('firmware_incident_invalid')
    uid = device_uid or ''
    campaign = conn.execute('SELECT state FROM firmware_campaigns WHERE campaign_id=?', (campaign_id,)).fetchone()
    if not campaign:
        return None
    at = now if evidence_at is None else min(now, evidence_at)
    row = conn.execute('''SELECT incident_id,last_seen FROM firmware_campaign_incidents
        WHERE campaign_id=? AND device_uid=? AND code=? AND phase=? AND resolved_at IS NULL''',
        (campaign_id, uid, code, phase)).fetchone()
    if row:
        if at > row[1]:
            conn.execute('UPDATE firmware_campaign_incidents SET last_seen=? WHERE incident_id=? AND resolved_at IS NULL', (at, row[0]))
        return row[0]
    previous = conn.execute('''SELECT MAX(resolved_at) FROM firmware_campaign_incidents
        WHERE campaign_id=? AND device_uid=? AND code=? AND phase=?''', (campaign_id, uid, code, phase)).fetchone()[0]
    if previous is not None and at <= previous:
        return None
    target = conn.execute('SELECT initial_origin FROM firmware_campaign_targets WHERE campaign_id=? AND device_uid=?',
                          (campaign_id, uid)).fetchone()
    if uid and not target:
        target = conn.execute('SELECT origin FROM firmware_network_jobs WHERE campaign_id=? AND device_uid=?',
                              (campaign_id, uid)).fetchone()
    if uid and not target:
        target = conn.execute('SELECT origin FROM firmware_network_members WHERE campaign_id=? AND device_uid=? ORDER BY window_number DESC LIMIT 1',
                              (campaign_id, uid)).fetchone()
    if uid and not target:
        return None
    origin = target[0] if target else 255
    name = conn.execute('SELECT node_name FROM node_catalog WHERE origin_id=?', (origin,)).fetchone()
    identifier = uuid.uuid4().hex
    retryable = code in RETRYABLE
    inserted = conn.execute('''INSERT OR IGNORE INTO firmware_campaign_incidents
        SELECT ?,?,?,?,?,?,?,?,?,?,?,?,? WHERE NOT EXISTS(
            SELECT 1 FROM firmware_campaign_incidents WHERE campaign_id=? AND device_uid=?
            AND code=? AND phase=? AND resolved_at>=?)''',
        (identifier, campaign_id, uid, origin, name[0] if name and name[0] else '', code, phase,
         int(retryable), 'warning' if retryable else 'error', at, at, None, None,
         campaign_id,uid,code,phase,at))
    if not inserted.rowcount:
        current = conn.execute('''SELECT incident_id FROM firmware_campaign_incidents
            WHERE campaign_id=? AND device_uid=? AND code=? AND phase=? AND resolved_at IS NULL''',
            (campaign_id,uid,code,phase)).fetchone()
        return current[0] if current else None
    import operational_events
    operational_events.append(conn, 'firmware.campaign.incident', origin=origin, source='firmware.campaign',
        device_uid=uid or None, level='warning' if retryable else 'error', occurred_at=at, event_id=identifier,
        data={'operation_id': campaign_id, 'reason': code, 'current': {'phase': phase}})
    return identifier


def resolve(conn, campaign_id, device_uid, now, *, phase=None, codes=None, resolution='recovered'):
    clauses, params = ['campaign_id=?', 'device_uid=?', 'resolved_at IS NULL', 'first_seen<=?'], [campaign_id, device_uid or '', now]
    if phase is not None:
        clauses.append('phase=?'); params.append(phase)
    if codes:
        clauses.append('code IN (' + ','.join('?' for _ in codes) + ')'); params.extend(codes)
    conn.execute('UPDATE firmware_campaign_incidents SET resolved_at=?,resolution=? WHERE ' + ' AND '.join(clauses),
                 [now, resolution, *params])


def history(conn, campaign_id):
    rows = conn.execute('''SELECT incident_id,device_uid,origin,node_name,code,phase,retryable,severity,
        first_seen,last_seen,resolved_at,resolution FROM firmware_campaign_incidents
        WHERE campaign_id=? ORDER BY first_seen DESC,incident_id DESC''', (campaign_id,))
    names = [column[0] for column in rows.description]
    return [dict(zip(names, row), retryable=bool(row[6])) for row in rows]


def decorate(conn, campaign):
    incidents = history(conn, campaign['campaign_id'])
    campaign['incidents'] = incidents
    campaign['active_incident_count'] = sum(item['resolved_at'] is None for item in incidents)
    campaign['latest_incident'] = next((item for item in incidents if item['resolved_at'] is None),
                                      incidents[0] if incidents else None)
    for target in campaign['targets']:
        own = [item for item in incidents if item['device_uid'] == target['device_uid']]
        target['latest_incident'] = next((item for item in own if item['resolved_at'] is None), own[0] if own else None)
    return campaign


def command_result(conn, campaign_id, uid, op, status, now):
    phase = command_phase(conn,campaign_id,uid,op)
    if phase is None:
        return
    resolve(conn, campaign_id, uid, now, codes={'node_no_response'})
    if status == 0:
        resolve(conn, campaign_id, uid, now, phase=phase, codes=(RETRYABLE - {'transfer_stalled'}) | {
            'node_rejected', 'node_capacity_exhausted', 'node_storage_failed', 'image_missing'})
    else:
        code = {1: 'node_rejected', 2: 'node_busy', 3: 'node_storage_failed',
                4: 'image_missing', 5: 'node_capacity_exhausted', 6: 'authorization_expired'}.get(status, 'unknown_failure')
        record(conn, campaign_id, uid, code, phase, now)


def command_phase(conn, campaign_id, uid, op):
    if op == 0:
        state = conn.execute('SELECT state FROM firmware_network_jobs WHERE campaign_id=? AND device_uid=?',
                             (campaign_id,uid)).fetchone()
        if state and state[0] == 'installing':
            return 'boot'
    return COMMAND_PHASES.get(op)


def report(conn, campaign_id, uid, phase, cause, now):
    stage = {1: 'reception', 2: 'verification', 3: 'installation', 4: 'boot'}.get(phase)
    if stage is None:
        return
    if phase == 1 and cause == 6:
        from firmware_network import campaign_window
        airtime_wait = conn.execute('''SELECT 1 FROM firmware_campaign_incidents
            WHERE campaign_id=? AND device_uid=? AND code='airtime_limited'
            AND first_seen<=? AND (resolved_at IS NULL OR resolved_at>=?)''', (campaign_id, uid, now, now)).fetchone()
        if airtime_wait or not campaign_window(conn, campaign_id, now):
            resolve(conn, campaign_id, uid, now, codes={'receive_idle'})
            return
    if cause in (0, 5, 15):
        if phase == 4 and cause == 0:
            resolve(conn, campaign_id, uid, now)
        elif phase == 2 and cause == 15:
            for completed in ('preparation', 'reception', 'verification'):
                resolve(conn, campaign_id, uid, now, phase=completed)
        else:
            resolve(conn, campaign_id, uid, now, phase=stage, codes=RETRYABLE)
    else:
        record(conn, campaign_id, uid, CAUSE_CODES.get(cause, 'unknown_failure'), stage, now)


def image_error(directory, image_id, image_size):
    path = Path(directory) / (image_id + '.bin')
    try:
        stat = path.stat()
        if path.is_symlink() or not path.is_file():
            return 'image_unavailable'
        if stat.st_size != image_size:
            return 'image_integrity_failed'
        signature = (str(path), stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        if signature not in _images:
            _images[signature] = hashlib.sha256(path.read_bytes()).hexdigest() == image_id
            while len(_images) > 8:
                _images.popitem(last=False)
        return None if _images[signature] else 'image_integrity_failed'
    except OSError:
        return 'image_unavailable'


def ingest_reports(conn):
    cursor = conn.execute("SELECT event_id FROM firmware_incident_cursor WHERE key='reports'").fetchone()
    rows = conn.execute('''SELECT e.id,e.ts,e.phase,e.cause,j.campaign_id,j.device_uid,c.deployment_uid
        FROM (SELECT * FROM fw_event WHERE id>? ORDER BY id LIMIT 200) e
        LEFT JOIN firmware_campaign_jobs j ON j.bcast_id=e.bcast_id
        LEFT JOIN firmware_campaigns c ON c.campaign_id=j.campaign_id ORDER BY e.id''',
        (cursor[0] if cursor else 0,)).fetchall()
    root = conn.execute('SELECT uid FROM identity_bindings WHERE origin=255 AND conflict=0').fetchone()
    for _, at, phase, cause, cid, uid, deployment in rows:
        if cid and phase is not None and cause is not None and root and deployment == root[0]:
            report(conn, cid, uid, phase, cause, at)
    if rows:
        conn.execute("INSERT OR REPLACE INTO firmware_incident_cursor VALUES('reports',?)", (rows[-1][0],))


def close(conn, campaign_id, now, outcome):
    if outcome == 'expired':
        record(conn, campaign_id, '', 'deadline_reached', 'scheduling', now)
    conn.execute('''UPDATE firmware_campaign_incidents SET resolved_at=?,resolution=?
        WHERE campaign_id=? AND resolved_at IS NULL''',
        (now, 'campaign_closed', campaign_id))


def execution_error(conn, now):
    for (cid,) in conn.execute("SELECT campaign_id FROM firmware_campaigns WHERE state='scheduled'"):
        record(conn, cid, '', 'execution_failed', 'scheduling', now)


def record_scheduling_contention(conn, campaign_id, first, last):
    # Si la campaña ya cerró el episodio, se completa su evidencia sin reabrirlo.
    updated = conn.execute('''UPDATE firmware_campaign_incidents SET last_seen=MAX(last_seen,?)
        WHERE incident_id=(SELECT incident_id FROM firmware_campaign_incidents
            WHERE campaign_id=? AND device_uid='' AND code='execution_failed' AND phase='scheduling'
            AND first_seen<=? AND resolved_at>=?
            ORDER BY resolved_at LIMIT 1)''', (last, campaign_id, first, last))
    if updated.rowcount:
        return
    record(conn, campaign_id, '', 'execution_failed', 'scheduling', first)
    if last > first:
        record(conn, campaign_id, '', 'execution_failed', 'scheduling', last)


def poll(conn, directory=None, now=None, service=None):
    from firmware_schedule import agenda
    live_clock = now is None
    now = time.time() if live_clock else now
    ingest_reports(conn)
    rows = conn.execute('''SELECT c.campaign_id,c.state,c.created_at,c.settings_json,i.image_id,i.image_size
        FROM firmware_campaigns c JOIN firmware_campaign_images i ON i.image_id=c.image_id
        JOIN identity_bindings b ON b.origin=255 AND b.uid=c.deployment_uid AND b.conflict=0
        WHERE c.state IN ('scheduled','paused')''').fetchall()
    for cid, state, created, raw, image_id, size in rows:
        settings = json.loads(raw)
        timing = agenda(settings, now)
        if state != 'scheduled' or not timing['active_window']:
            continue
        since = max(created, datetime_epoch(timing['active_window']['start']))
        if now - since < WAIT_SECONDS:
            continue
        for key in ('scheduler', 'network_executor'):
            heartbeat = conn.execute('SELECT updated_at FROM firmware_campaign_runtime WHERE key=?', (key,)).fetchone()
            if key == 'network_executor' and not conn.execute('SELECT 1 FROM firmware_network_jobs WHERE campaign_id=?', (cid,)).fetchone():
                continue
            heartbeat_checked_at = time.time() if live_clock else now
            if not heartbeat or not 0 <= heartbeat_checked_at - heartbeat[0] < 60:
                record(conn, cid, '', 'coordinator_unavailable', 'scheduling', now)
                break
        else:
            resolve(conn, cid, '', now, codes={'coordinator_unavailable'})
        if service is not None and hasattr(service, '_clock_ok'):
            if not service._clock_ok():
                record(conn, cid, '', 'clock_unsynchronized', 'scheduling', now)
                continue
            resolve(conn, cid, '', now, codes={'clock_unsynchronized'})
        if directory is not None:
            code = image_error(directory, image_id, size)
            if code:
                record(conn, cid, '', code, 'preparation', now)
            else:
                resolve(conn, cid, '', now, codes={'image_unavailable', 'image_integrity_failed'})
        if service is not None:
            busy = any(getattr(service, key, None) for key in ('cfg_tx','cfg_rx','_cellular_config','mig','quiet'))
            broadcast = getattr(service,'bcast',None)
            if broadcast:
                import firmware_network
                busy = busy or not firmware_network.owns(conn,broadcast['op']['id'])
            if busy:
                record(conn, cid, '', 'gateway_busy', 'preparation', now)
            else:
                resolve(conn, cid, '', now, codes={'gateway_busy'})
        members = conn.execute('SELECT active_until,broken FROM firmware_network_members WHERE campaign_id=? AND window_number=?',
                               (cid, timing['active_window']['number'])).fetchall()
        if members and all(until > now and not broken for until, broken in members):
            resolve(conn, cid, '', now, codes={'reservation_lost'})
        for uid, origin, target_state in conn.execute('SELECT device_uid,initial_origin,state FROM firmware_campaign_targets WHERE campaign_id=?', (cid,)).fetchall():
            if target_state == 'confirmed':
                resolve(conn, cid, uid, now)
                continue
            binding = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
            if not binding or binding[0] != uid or binding[1] or identity.operations_blocked(conn, origin):
                record(conn, cid, uid, 'identity_blocked', 'preparation', now)
                continue
            resolve(conn, cid, uid, now, codes={'identity_blocked'})
            last_report = conn.execute('''SELECT r.phase,r.cause,r.ts FROM firmware_campaign_jobs j
                JOIN fw_bcast b ON b.id=j.bcast_id
                JOIN fw_report r ON r.origin=b.target AND r.xfer=b.xfer AND r.sha256=b.sha256 AND r.ts>=b.created_ts
                WHERE j.campaign_id=? AND j.device_uid=?''',(cid,uid)).fetchone()
            if last_report:
                report(conn,cid,uid,*last_report)
            if target_state in ('waiting_connection', 'transport_pending'):
                record(conn, cid, uid, 'route_unavailable', 'preparation', now)
            else:
                resolve(conn, cid, uid, now, codes={'route_unavailable'})
            requests = conn.execute('''SELECT op,state,attempts,sent_at,via,length(wire) FROM firmware_network_requests
                WHERE campaign_id=? AND device_uid=? AND op NOT IN (5,9,10)''', (cid, uid)).fetchall()
            acknowledged = max((sent for _, status, _, sent, _, _ in requests if status == 'accepted'), default=0)
            unanswered = [(op, sent) for op, status, attempts, sent, _, _ in requests
                if sent >= since and sent > acknowledged and (status in ('unanswered','expired') or
                    status == 'pending' and attempts >= 3 and now - sent >= 10)]
            if unanswered:
                op, sent = max(unanswered, key=lambda item: item[1])
                record(conn, cid, uid, 'node_no_response', command_phase(conn,cid,uid,op) or 'reception', now, evidence_at=sent)
            elif acknowledged:
                resolve(conn, cid, uid, now, codes={'node_no_response'})
            blocked = [(op, sent) for op, status, _, sent, _, _ in requests if status == 'blocked' and sent >= since and sent > acknowledged]
            if blocked:
                op, sent = max(blocked, key=lambda item: item[1])
                record(conn, cid, uid, 'airtime_limited', command_phase(conn,cid,uid,op) or 'reception', now, evidence_at=sent)
            elif acknowledged:
                resolve(conn, cid, uid, acknowledged, codes={'airtime_limited'})
            for op, status, attempts, sent, via, wire_size in requests:
                if status != 'pending' or service is None:
                    continue
                code = 'radio_unavailable' if via == 'lora' and service.ser is None else (
                    'broker_unavailable' if via == 'nbiot' and not (service.mqtt and service.mqtt.connected) else None)
                if code:
                    record(conn, cid, uid, code, command_phase(conn,cid,uid,op) or 'reception', now)
                else:
                    resolve(conn, cid, uid, now, codes={'radio_unavailable' if via == 'lora' else 'broker_unavailable'})
                    if via == 'lora' and getattr(service,'duty',None) and wire_size:
                        from firmware_network import control_airtime_available
                        budget = control_airtime_available(service, settings, op, wire_size, cid)
                        if not budget:
                            record(conn,cid,uid,'airtime_limited',command_phase(conn,cid,uid,op) or 'reception',now)
                        elif not blocked:
                            resolve(conn,cid,uid,now,codes={'airtime_limited'})
            job = conn.execute('''SELECT state,progress_at,checked_at,via,source_origin,last_data_batch_at FROM firmware_network_jobs
                WHERE campaign_id=? AND device_uid=?''', (cid, uid)).fetchone()
            if job:
                job_state, progress_at, checked_at, via, source_origin, last_data_batch_at = job
                gateway_lora = via == 'lora' and source_origin == 255
                checked_after_send = (checked_at >= last_data_batch_at > progress_at) if gateway_lora else checked_at > progress_at
                if job_state == 'receiving' and progress_at >= since and now-progress_at >= 300 and checked_after_send:
                    record(conn, cid, uid, 'transfer_stalled', 'reception', now)
                elif job_state in ('verified','installing','confirmed') or (gateway_lora and not last_data_batch_at):
                    resolve(conn, cid, uid, now, codes={'transfer_stalled'})
            if target_state == 'failed' and not conn.execute('SELECT 1 FROM firmware_campaign_incidents WHERE campaign_id=? AND device_uid=? AND resolved_at IS NULL', (cid, uid)).fetchone():
                record(conn, cid, uid, 'unknown_failure', 'unknown', now)


def datetime_epoch(value):
    from datetime import datetime
    return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()


def observe_database(database, now=None):
    path = Path(database).resolve()
    conn = gateway_connect(path.as_uri() + '?mode=rw', uri=True, timeout=2)
    try:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='firmware_campaign_incidents'").fetchone():
            directory = Path(os.environ.get('MODULINKR_FIRMWARE_IMAGES', str(path.parent / 'firmware-images')))
            with conn:
                poll(conn, directory, now)
    finally:
        conn.close()
