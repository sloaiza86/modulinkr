"""Agenda persistente y enlace con la transferencia LoRa directa existente."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import time
from zoneinfo import ZoneInfo

import identity
import node_commands
import operational_events
import firmware_incidents
from firmware_campaigns import (CampaignError, FragmentLayout, broadcast_downgrade,
                                campaign_downgrade, deployment_uid, fast_mode_allowed)

UTC = timezone.utc
TERMINAL = ('completed', 'expired', 'cancelled')


def initialize(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS firmware_campaign_runtime(key TEXT PRIMARY KEY,updated_at REAL NOT NULL)')
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_campaign_jobs(
        campaign_id TEXT NOT NULL, device_uid TEXT NOT NULL, bcast_id INTEGER NOT NULL UNIQUE,
        PRIMARY KEY(campaign_id,device_uid))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_campaign_attempts(
        campaign_id TEXT NOT NULL, device_uid TEXT NOT NULL, window_number INTEGER NOT NULL,
        PRIMARY KEY(campaign_id,device_uid))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_campaign_notices(
        notice_id TEXT PRIMARY KEY, campaign_id TEXT NOT NULL, code TEXT NOT NULL,
        created_at REAL NOT NULL, confirmed INTEGER NOT NULL, total INTEGER NOT NULL)''')


def instant(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(UTC)


def local_boundary(day, clock, zone, ending=False):
    local = datetime.combine(day, datetime.strptime(clock, '%H:%M').time())
    # Una hora inexistente se desplaza al primer minuto válido; en la repetida
    # se toma la primera apertura y el último cierre, sin duplicar la noche.
    for _ in range(181):
        candidates = [local.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1)]
        valid = [value for value in candidates if value.astimezone(zone).replace(tzinfo=None) == local]
        if valid:
            return max(valid) if ending else min(valid)
        local += timedelta(minutes=1)
    raise CampaignError('campaign_window_invalid')


def window(settings, day):
    zone = ZoneInfo(settings['timezone'])
    end_day = day + timedelta(days=settings['end_time'] < settings['start_time'])
    return (local_boundary(day, settings['start_time'], zone),
            local_boundary(end_day, settings['end_time'], zone, True))


def agenda(settings, now=None):
    current = datetime.fromtimestamp(time.time() if now is None else now, UTC)
    starts = instant(settings['starts_at'])
    zone = ZoneInfo(settings['timezone'])
    first_day = starts.astimezone(zone).date()
    previous = first_day - timedelta(days=1)
    if window(settings, previous)[1] > starts:
        first_day = previous
    elif window(settings, first_day)[1] <= starts:
        first_day += timedelta(days=1)
    deadline = instant(settings['deadline_at']) if settings.get('deadline_at') else None
    maximum = settings.get('max_windows')
    if maximum:
        try:
            last_end = window(settings, first_day + timedelta(days=maximum - 1))[1]
            deadline = min(deadline, last_end) if deadline else last_end
        except (OverflowError, ValueError):
            pass
    expired = bool(deadline and current >= deadline)
    candidate = max(first_day, current.astimezone(zone).date() - timedelta(days=1))
    upcoming = []
    active = None
    for offset in range(5):
        day = candidate + timedelta(days=offset)
        begin, end = window(settings, day)
        begin = max(begin, starts)
        end = min(end, deadline) if deadline else end
        if end <= current or end <= begin:
            continue
        item = dict(start=begin.isoformat(), end=end.isoformat(), number=(day - first_day).days + 1)
        if begin <= current < end:
            active = item
        if len(upcoming) < 3:
            upcoming.append(item)
    return dict(active_window=active, next_windows=upcoming, expired=expired,
                ends_at=deadline.isoformat() if deadline else None)


def available(conn, now=None):
    heartbeat = conn.execute("SELECT updated_at FROM firmware_campaign_runtime WHERE key='scheduler'").fetchone()
    return bool(heartbeat and 0 <= (time.time() if now is None else now) - heartbeat[0] < 60)


def decorate(conn, campaign, now=None):
    import firmware_network
    campaign['schedule'] = agenda(campaign['settings'], now)
    settings = campaign['settings']
    campaign['execution_blockers'] = [] if available(conn, now) else ['campaign_executor_unavailable']
    if settings['radio_mode'] == 'firmware_only' and (
            settings.get('measurement_policy') != 'pause_sampling' or not firmware_network.enabled(conn, now)):
        campaign['execution_blockers'].append('radio_maintenance_unavailable')
    campaign['execution_available'] = not campaign['execution_blockers']
    for target in campaign['targets']:
        row = conn.execute('''SELECT b.id,b.state,b.xfer,b.created_ts FROM firmware_campaign_jobs j JOIN fw_bcast b ON b.id=j.bcast_id
            WHERE j.campaign_id=? AND j.device_uid=?''', (campaign['campaign_id'], target['device_uid'])).fetchone()
        target['job_id'] = row[0] if row else None
        target['transfer_state'] = row[1] if row else None
        report = conn.execute('SELECT phase,cause FROM fw_report WHERE origin=? AND xfer=? AND sha256=? AND ts>=?',
                              (target['initial_origin'], row[2], campaign['image']['image_id'], row[3])).fetchone() if row else None
        target['last_phase'] = report[0] if report else None
        target['last_cause'] = report[1] if report else None
        target['failure_requires_review'] = bool(report and report[1] not in (0,5,15) and report[0] in (2,3,4))
    return firmware_incidents.decorate(conn, campaign)


def notice(conn, campaign_id, code, now):
    firmware_incidents.close(conn, campaign_id, now, code)
    confirmed, total = conn.execute('''SELECT COALESCE(SUM(state='confirmed'),0),COUNT(*)
        FROM firmware_campaign_targets WHERE campaign_id=?''', (campaign_id,)).fetchone()
    key = hashlib.sha256((campaign_id + ':' + code).encode()).hexdigest()[:32]
    conn.execute('INSERT OR IGNORE INTO firmware_campaign_notices VALUES(?,?,?,?,?,?)',
                 (key, campaign_id, code, now, confirmed, total))
    operational_events.append(conn, 'firmware.campaign.' + code, source='firmware.campaign',
                              event_id=key, occurred_at=now,
                              data={'operation_id': campaign_id, 'state': code})


def _activation_failure(store, campaign, now):
    conn = store.conn
    cid = campaign['campaign_id']
    blockers = campaign['execution_blockers']
    checks = (
        ('campaign_executor_unavailable', 'campaign_executor_unavailable' in blockers),
        ('radio_maintenance_unavailable', 'radio_maintenance_unavailable' in blockers),
        ('deadline_reached', agenda(campaign['settings'], now)['expired']),
        ('campaign_network_busy', conn.execute(
            """SELECT 1 FROM firmware_campaigns WHERE deployment_uid=? AND state IN ('scheduled','paused')
               AND campaign_id!=? LIMIT 1""", (deployment_uid(conn), cid)).fetchone()),
    )
    for incident_code, blocked in checks:
        if blocked:
            firmware_incidents.record(conn, cid, '', incident_code, 'scheduling', now)
            error_code = 'campaign_deadline_reached' if incident_code == 'deadline_reached' else incident_code
            return CampaignError(error_code, 409)
        firmware_incidents.resolve(conn, cid, '', now, phase='scheduling', codes={incident_code})

    image = campaign['image']
    try:
        store.images.verify(store.images.path(image['image_id']), image)
    except CampaignError as error:
        code = {
            'campaign_image_unavailable': 'image_unavailable',
            'campaign_image_storage_invalid': 'image_unavailable',
            'campaign_image_integrity_failed': 'image_integrity_failed',
            'campaign_image_version_changed': 'campaign_image_version_changed',
        }.get(error.code)
        if code is None:
            raise
        failure = error
    except OSError as error:
        code, failure = 'image_unavailable', error
    else:
        code, failure = None, None

    # La imagen se comprueba en este orden. Un archivo ilegible no acredita su integridad.
    for incident_code in ('image_unavailable', 'image_integrity_failed', 'campaign_image_version_changed'):
        if incident_code == code:
            firmware_incidents.record(conn, cid, '', code, 'preparation', now)
            return failure
        firmware_incidents.resolve(conn, cid, '', now, phase='preparation', codes={incident_code})
    # Solo se compara una versión que coincide con la del archivo verificado.
    if campaign_downgrade(conn, cid):
        firmware_incidents.record(conn, cid, '', 'downgrade_blocked', 'scheduling', now)
        return CampaignError('downgrade_blocked', 409)
    firmware_incidents.resolve(conn, cid, '', now, phase='scheduling', codes={'downgrade_blocked'})
    return None


def change(store, campaign_id, action, now=None):
    now = time.time() if now is None else now
    conn = store.conn
    conn.execute('BEGIN IMMEDIATE')
    with conn:
        campaign = store.get(campaign_id)
        state = campaign['state']
        destinations = {'start': 'scheduled', 'resume': 'scheduled', 'pause': 'paused', 'cancel': 'cancelled'}
        if action not in destinations:
            raise CampaignError('campaign_action_invalid')
        destination = destinations[action]
        if state == destination:
            return campaign
        if state in TERMINAL or action == 'start' and state != 'draft' or action == 'resume' and state != 'paused' or action == 'pause' and state != 'scheduled':
            raise CampaignError('campaign_state_conflict', 409)
        if action in ('start', 'resume'):
            if campaign['settings'].get('allow_duty_override') and not fast_mode_allowed(campaign['settings']):
                raise CampaignError('campaign_fast_mode_unavailable', 409)
            failure = _activation_failure(store, campaign, now)
            if failure is not None:
                # Se conserva el diagnóstico antes de devolver el rechazo, con la campaña aún en su estado anterior.
                conn.commit()
                raise failure
        conn.execute('UPDATE firmware_campaigns SET state=?,updated_at=? WHERE campaign_id=?', (destination, now, campaign_id))
        if action == 'cancel':
            firmware_incidents.close(conn, campaign_id, now, 'cancelled')
            stop_jobs(conn, campaign_id, now)
            conn.execute("UPDATE firmware_campaign_targets SET state='cancelled',updated_at=? WHERE campaign_id=? AND state NOT IN ('confirmed','installing')", (now, campaign_id))
        operational_events.append(conn, 'firmware.campaign.' + destination, source='firmware.campaign',
                                  occurred_at=now, data={'operation_id': campaign_id, 'state': destination})
    return store.get(campaign_id)


def stop_jobs(conn, campaign_id, now):
    # Una orden de instalación ya enviada no se puede retirar a distancia.
    conn.execute("""UPDATE fw_bcast SET state='cancelled',auto_install=0,updated_ts=?
        WHERE id IN (SELECT bcast_id FROM firmware_campaign_jobs WHERE campaign_id=?)
        AND state NOT IN ('done','failed','installing')""", (now, campaign_id))


def pause_if_superseded(conn, cid, now):
    if not campaign_downgrade(conn, cid):
        return False
    conn.execute("UPDATE firmware_campaigns SET state='paused',updated_at=? WHERE campaign_id=? AND state='scheduled'",
                 (now, cid))
    firmware_incidents.record(conn, cid, '', 'downgrade_blocked', 'scheduling', now)
    operational_events.append(conn, 'firmware.campaign.paused', source='firmware.campaign',
                              occurred_at=now, data={'operation_id': cid, 'state': 'paused'})
    return True


def _broadcast_allowed(conn, bcast_id):
    row = conn.execute('SELECT version,target FROM fw_bcast WHERE id=?', (bcast_id,)).fetchone()
    return bool(row and not broadcast_downgrade(conn, row[0], row[1]))


def allowed(conn, bcast_id, installing=False, now=None):
    import firmware_network
    if firmware_network.owns(conn,bcast_id):
        return firmware_network.allowed(conn,bcast_id,installing,now)
    now = time.time() if now is None else now
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='firmware_campaign_jobs'").fetchone():
        return _broadcast_allowed(conn, bcast_id)
    row = conn.execute('''SELECT c.state,c.settings_json,c.deployment_uid,j.device_uid,b.target,c.campaign_id
        FROM firmware_campaign_jobs j JOIN firmware_campaigns c ON c.campaign_id=j.campaign_id
        JOIN fw_bcast b ON b.id=j.bcast_id WHERE j.bcast_id=?''', (bcast_id,)).fetchone()
    if not row:
        return _broadcast_allowed(conn, bcast_id)
    if row[0] != 'scheduled' or row[2] != deployment_uid(conn) or campaign_downgrade(conn, row[5]):
        return False
    binding = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=?', (row[4],)).fetchone()
    if not binding or binding[0] != row[3] or binding[1] or identity.operations_blocked(conn, row[4]):
        return False
    route = node_commands.route(conn, row[4], 'lora', now)
    if not route or route[0] != [255, row[4]]:
        return False
    active = agenda(json.loads(row[1]), now)['active_window']
    return bool(active and (not installing or instant(active['end']).timestamp() - now >= 300))


def _retire_older_broadcasts(conn, now):
    # Las difusiones sin campaña no tienen una pausa que permita liberar la cola.
    jobs = conn.execute("""SELECT b.id,b.version,b.target FROM fw_bcast b
        WHERE b.state NOT IN ('installing','done','failed','cancelled')
        AND (b.state!='ready' OR b.auto_install=1)
        AND NOT EXISTS (SELECT 1 FROM firmware_campaign_jobs j WHERE j.bcast_id=b.id)""").fetchall()
    for bid, version, target in jobs:
        if broadcast_downgrade(conn, version, target):
            conn.execute("""UPDATE fw_bcast SET state='failed',auto_install=0,detail='downgrade_blocked',
                updated_ts=? WHERE id=?""", (now, bid))
            conn.execute("""UPDATE fw_check SET state='failed',result='downgrade_blocked',updated_ts=?
                WHERE bcast_id=? AND state IN ('pending','checking')""", (now, bid))


def tick(conn, image_directory, now=None):
    now = time.time() if now is None else now
    try:
        root = deployment_uid(conn)
    except CampaignError:
        return
    with conn:
        conn.execute("INSERT OR REPLACE INTO firmware_campaign_runtime VALUES('scheduler',?)", (now,))
        _retire_older_broadcasts(conn, now)
        import firmware_network
        if firmware_network.enabled(conn,now):
            firmware_network.reconcile(conn,image_directory,now)
            return
        # Una confirmación tardía actualiza la evidencia del nodo, pero nunca
        # reabre una operación cancelada o vencida ni modifica su aviso de cierre.
        late = conn.execute("""SELECT c.campaign_id,t.device_uid,i.image_size,r.ts,b.target
            FROM firmware_campaigns c JOIN firmware_campaign_targets t ON t.campaign_id=c.campaign_id
            JOIN firmware_campaign_images i ON i.image_id=c.image_id
            JOIN firmware_campaign_jobs j ON j.campaign_id=c.campaign_id AND j.device_uid=t.device_uid
            JOIN fw_bcast b ON b.id=j.bcast_id
            JOIN fw_report r ON r.origin=b.target AND r.xfer=b.xfer AND r.sha256=c.image_id AND r.ts>=b.created_ts
            JOIN identity_bindings binding ON binding.origin=b.target AND binding.uid=t.device_uid AND binding.conflict=0
            WHERE c.deployment_uid=? AND c.state IN ('expired','cancelled') AND t.state!='confirmed'
              AND r.phase=4 AND r.cause=0""", (root,)).fetchall()
        for campaign_id, uid, size, confirmed_at, origin in late:
            if identity.operations_blocked(conn, origin):
                continue
            count = FragmentLayout(size).count
            bitmap = ((1 << count) - 1).to_bytes((count + 7) // 8, 'little')
            conn.execute("UPDATE firmware_campaign_targets SET state='confirmed',received_map=?,updated_at=? WHERE campaign_id=? AND device_uid=?", (bitmap, confirmed_at, campaign_id, uid))
        rows = conn.execute("SELECT campaign_id,image_id,settings_json,state FROM firmware_campaigns WHERE deployment_uid=? AND state IN ('scheduled','paused')", (root,)).fetchall()
        for campaign_id, image_id, raw, campaign_state in rows:
            if campaign_state == 'scheduled' and pause_if_superseded(conn, campaign_id, now):
                continue
            settings = json.loads(raw)
            # Sin ejecutor de red no se puede acordar una reserva con todos los nodos.
            if settings['radio_mode'] == 'firmware_only':
                continue
            timing = agenda(settings, now)
            targets = conn.execute('SELECT device_uid,initial_origin,state FROM firmware_campaign_targets WHERE campaign_id=?', (campaign_id,)).fetchall()
            for uid, origin, old_state in targets:
                if old_state == 'confirmed':
                    continue
                binding = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
                state = 'identity_blocked'
                if binding and binding[0] == uid and not binding[1] and not identity.operations_blocked(conn, origin):
                    job = conn.execute('''SELECT b.id,b.state,b.xfer,b.created_ts FROM firmware_campaign_jobs j
                        JOIN fw_bcast b ON b.id=j.bcast_id WHERE j.campaign_id=? AND j.device_uid=?''', (campaign_id, uid)).fetchone()
                    state = 'waiting_connection'
                    route = node_commands.route(conn, origin, 'lora', now)
                    if route and route[0] != [255, origin] or not route and node_commands.route(conn, origin, 'nbiot', now):
                        state = 'transport_pending'
                    elif route:
                        state = 'waiting_window'
                        if campaign_state == 'scheduled' and timing['active_window'] and not job:
                            image = conn.execute('SELECT version,image_size FROM firmware_campaign_images WHERE image_id=?', (image_id,)).fetchone()
                            path = image_directory / (image_id + '.bin')
                            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != image_id:
                                state = 'image_unavailable'
                            else:
                                xfer = int.from_bytes(bytes.fromhex(image_id)[:4], 'little')
                                cursor = conn.execute('''INSERT INTO fw_bcast(xfer,path,version,total_len,sha256,block_k,block_r,state,created_ts,updated_ts,target,auto_install,allow_duty_override)
                                    VALUES(?,?,?,?,?,128,10,'offering',?,?,?,?,?)''', (xfer, str(path), image[0], image[1], image_id, now, now, origin, int(settings.get('auto_install', True)), int(settings.get('allow_duty_override', False))))
                                conn.execute('INSERT INTO firmware_campaign_jobs VALUES(?,?,?)', (campaign_id, uid, cursor.lastrowid))
                                job = (cursor.lastrowid, 'offering', xfer, now)
                                conn.execute('INSERT OR REPLACE INTO firmware_campaign_attempts VALUES(?,?,?)', (campaign_id, uid, timing['active_window']['number']))
                        if job and campaign_state == 'scheduled' and timing['active_window']:
                            attempt = conn.execute('SELECT window_number FROM firmware_campaign_attempts WHERE campaign_id=? AND device_uid=?', (campaign_id, uid)).fetchone()
                            fatal = conn.execute('SELECT 1 FROM fw_report WHERE origin=? AND xfer=? AND sha256=? AND ts>=? AND (phase IN (3,4) OR (phase=2 AND cause!=15))', (origin, job[2], image_id, job[3])).fetchone()
                            if job[1] == 'failed' and not fatal and attempt and attempt[0] < timing['active_window']['number']:
                                conn.execute("UPDATE fw_bcast SET state='offering',pass_no=0,auto_install=?,updated_ts=? WHERE id=?", (int(settings.get('auto_install', True)), now, job[0]))
                                conn.execute('UPDATE firmware_campaign_attempts SET window_number=? WHERE campaign_id=? AND device_uid=?', (timing['active_window']['number'], campaign_id, uid))
                                job = (job[0], 'offering', job[2], job[3])
                            state = 'receiving' if job[1] in ('sending', 'repairing', 'polling') else 'pending'
                    if job:
                        bitmap = conn.execute('SELECT bits FROM fw_bcast_map WHERE bcast_id=? AND node_id=? AND ts>=?', (job[0], origin, job[3])).fetchone()
                        if bitmap:
                            size = conn.execute('SELECT image_size FROM firmware_campaign_images WHERE image_id=?', (image_id,)).fetchone()[0]
                            try:
                                FragmentLayout(size).validate_bitmap(bitmap[0])
                                conn.execute('UPDATE firmware_campaign_targets SET received_map=? WHERE campaign_id=? AND device_uid=?', (bitmap[0], campaign_id, uid))
                            except CampaignError:
                                pass
                        report = conn.execute('SELECT phase,cause,ts FROM fw_report WHERE origin=? AND xfer=? AND sha256=? AND ts>=?', (origin, job[2], image_id, job[3])).fetchone()
                        if report:
                            firmware_incidents.report(conn,campaign_id,uid,*report)
                        if job[1] in ('ready','install_req'):
                            state = 'verifying'
                        if report and report[:2] == (2, 15):
                            state = 'verified'
                        if job[1] == 'installing':
                            state = 'installing'
                        if job[1] == 'failed':
                            state = 'failed'
                        if report and report[:2] == (4, 0):
                            state = 'confirmed'
                            size = conn.execute('SELECT image_size FROM firmware_campaign_images WHERE image_id=?', (image_id,)).fetchone()[0]
                            count = FragmentLayout(size).count
                            received = ((1 << count) - 1).to_bytes((count + 7) // 8, 'little')
                            conn.execute('UPDATE firmware_campaign_targets SET received_map=? WHERE campaign_id=? AND device_uid=?', (received, campaign_id, uid))
                conn.execute('UPDATE firmware_campaign_targets SET state=?,updated_at=? WHERE campaign_id=? AND device_uid=? AND state!=?', (state, report[2] if state == 'confirmed' else now, campaign_id, uid, state))
            remaining = conn.execute("SELECT COUNT(*) FROM firmware_campaign_targets WHERE campaign_id=? AND state!='confirmed'", (campaign_id,)).fetchone()[0]
            last_confirmation = conn.execute('SELECT MAX(updated_at) FROM firmware_campaign_targets WHERE campaign_id=?', (campaign_id,)).fetchone()[0]
            on_time = not timing['ends_at'] or last_confirmation < instant(timing['ends_at']).timestamp()
            outcome = 'completed' if not remaining and on_time else 'expired' if timing['expired'] else None
            if outcome:
                conn.execute('UPDATE firmware_campaigns SET state=?,updated_at=? WHERE campaign_id=?', (outcome, now, campaign_id))
                if outcome == 'expired':
                    stop_jobs(conn, campaign_id, now)
                notice(conn, campaign_id, outcome, now)
