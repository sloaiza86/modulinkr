"""Coordinación persistente de firmware compartido, distribuidores y reserva."""
import hashlib
import json
import logging
from pathlib import Path
import sqlite3
import struct
import time

import identity
import node_commands
import protocol
import firmware_network_wire as wire
import firmware_incidents
from firmware_campaigns import FragmentLayout, campaign_downgrade, deployment_uid, fast_mode_allowed

LOG = logging.getLogger('modulinkr.firmware_network')
PROGRESS_TIMEOUT_S = 90
INSTALL_LEASE_S = 300
INSTALL_DELIVERY_MARGIN_S = 30
RECEIVER_IDLE_S = 30
RESERVATION_DRAIN_S = 10


def initialize(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_network_jobs(
        campaign_id TEXT NOT NULL,device_uid TEXT NOT NULL,origin INTEGER NOT NULL,
        selected INTEGER NOT NULL,source_uid TEXT NOT NULL,source_origin INTEGER NOT NULL,
        xfer INTEGER NOT NULL,state TEXT NOT NULL,bitmap BLOB NOT NULL,
        auth_until REAL NOT NULL DEFAULT 0,via TEXT NOT NULL,path_json TEXT NOT NULL,
        verified INTEGER NOT NULL DEFAULT 0,running INTEGER NOT NULL DEFAULT 0,
        map_page INTEGER NOT NULL DEFAULT 0,checked_at REAL NOT NULL DEFAULT 0,
        progress_at REAL NOT NULL DEFAULT 0, last_data_batch_at REAL NOT NULL DEFAULT 0,
        map_pages_pending INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(campaign_id,device_uid))''')
    job_columns = {column[1] for column in conn.execute('PRAGMA table_info(firmware_network_jobs)')}
    if 'progress_at' not in job_columns:
        conn.execute('ALTER TABLE firmware_network_jobs ADD COLUMN progress_at REAL NOT NULL DEFAULT 0')
    if 'last_data_batch_at' not in job_columns:
        conn.execute('ALTER TABLE firmware_network_jobs ADD COLUMN last_data_batch_at REAL NOT NULL DEFAULT 0')
    if 'map_pages_pending' not in job_columns:
        conn.execute('ALTER TABLE firmware_network_jobs ADD COLUMN map_pages_pending INTEGER NOT NULL DEFAULT 0')
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_network_requests(
        id INTEGER PRIMARY KEY AUTOINCREMENT,campaign_id TEXT NOT NULL,device_uid TEXT NOT NULL,
        op INTEGER NOT NULL,body BLOB NOT NULL,via TEXT NOT NULL,path_json TEXT NOT NULL,
        expires REAL NOT NULL,wire BLOB NOT NULL DEFAULT X'',sent_at REAL NOT NULL DEFAULT 0,
        attempts INTEGER NOT NULL DEFAULT 0,state TEXT NOT NULL DEFAULT 'pending')''')
    conn.execute('''CREATE INDEX IF NOT EXISTS firmware_network_requests_pending
        ON firmware_network_requests(state,device_uid)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_network_members(
        campaign_id TEXT NOT NULL,window_number INTEGER NOT NULL,device_uid TEXT NOT NULL,
        origin INTEGER NOT NULL,token INTEGER NOT NULL,prepared_until REAL NOT NULL DEFAULT 0,
        active_until REAL NOT NULL DEFAULT 0,broken INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(campaign_id,window_number,device_uid))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_network_routes(
        device_uid TEXT PRIMARY KEY,via TEXT NOT NULL,path_json TEXT NOT NULL,observed_at REAL NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS firmware_network_reports(
        campaign_id TEXT NOT NULL,device_uid TEXT NOT NULL,report_id INTEGER NOT NULL,
        payload BLOB NOT NULL,received_at REAL NOT NULL,PRIMARY KEY(campaign_id,device_uid))''')


def enabled(conn, now=None):
    try:
        row = conn.execute("SELECT updated_at FROM firmware_campaign_runtime WHERE key='network_executor'").fetchone()
        return bool(row and 0 <= (time.time() if now is None else now)-row[0] < 60)
    except sqlite3.OperationalError as error:
        if str(error) != 'no such table: firmware_campaign_runtime':
            raise
        return False


def owns(conn, bid):
    return bool(conn.execute('''SELECT 1 FROM firmware_campaign_jobs c JOIN firmware_network_jobs n
        ON n.campaign_id=c.campaign_id AND n.device_uid=c.device_uid WHERE c.bcast_id=?''', (bid,)).fetchone()) if conn.execute("SELECT 1 FROM sqlite_master WHERE name='firmware_network_jobs'").fetchone() else False


def binding(conn, origin):
    row = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
    return row[0] if row and not row[1] and not identity.operations_blocked(conn, origin) else None


def current_origin(conn, uid):
    rows = conn.execute('SELECT origin FROM identity_bindings WHERE uid=? AND origin BETWEEN 1 AND 254', (uid,)).fetchall()
    return rows[0][0] if len(rows) == 1 and binding(conn, rows[0][0]) == uid else None


def _route_options(service, origin, now):
    if not binding(service.buf.conn, origin):
        return []
    options = []
    radio = node_commands.route(service.buf.conn, origin, 'lora', now) if service.ser is not None else None
    if radio:
        options.append(('lora',radio[0]))
    cellular = node_commands.route(service.buf.conn, origin, 'nbiot', now)
    if cellular and service.mqtt and service.mqtt.connected:
        options.append(('nbiot',cellular[0]))
    uid = binding(service.buf.conn, origin)
    cached = service.buf.conn.execute('SELECT via,path_json,observed_at FROM firmware_network_routes WHERE device_uid=?', (uid,)).fetchone()
    # Un recorrido conservado permite intentar control; no acredita conexión.
    # Los datos siguen exigiendo una autorización respondida y vigente.
    if cached and now>=cached[2]:
        path = json.loads(cached[1])
        if (cached[0] == 'lora' and service.ser is not None or cached[0] == 'nbiot' and service.mqtt and service.mqtt.connected) and all(binding(service.buf.conn, n) for n in path):
            options.append((cached[0],path))
    valid = []
    for via,path in options:
        if wire.valid_path(path) and path[-1]==origin and all(binding(service.buf.conn,n) for n in path) and (via,path) not in valid:
            valid.append((via,path))
    return valid


def route(service, origin, now):
    options = _route_options(service,origin,now)
    if not options:
        return None
    uid = binding(service.buf.conn,origin)
    failures = service.buf.conn.execute("SELECT via,path_json,MAX(CASE WHEN state='blocked' THEN expires ELSE sent_at END),MAX(state IN ('stalled','blocked')) FROM firmware_network_requests WHERE device_uid=? AND state IN ('unanswered','stalled','blocked') AND expires>? GROUP BY via,path_json",(uid,now-60)).fetchall()
    failed = {(via,tuple(json.loads(path))):(at,stalled) for via,path,at,stalled in failures}
    cached = service.buf.conn.execute('SELECT via,path_json,observed_at FROM firmware_network_routes WHERE device_uid=?',(uid,)).fetchone()
    if cached:
        key=(cached[0],tuple(json.loads(cached[1])))
        failure=failed.get(key)
        if failure and not failure[1] and cached[2]>failure[0]:
            failed.pop(key)
    for option in options:
        if (option[0],tuple(option[1])) not in failed:
            return option
    return min(options,key=lambda option:failed[(option[0],tuple(option[1]))][0])


def _refresh_routes(service, cid, now, work_allowed, *, fast=False):
    conn=service.buf.conn
    stalled = _rows(conn, """SELECT * FROM firmware_network_jobs WHERE campaign_id=? AND path_json!='[]'
        AND verified=0 AND progress_at>0 AND progress_at<=? AND auth_until>?""",
        (cid, now - PROGRESS_TIMEOUT_S, now)) if work_allowed else []
    for job in stalled:
        old=(job['via'],json.loads(job['path_json']))
        if not any(option!=old for option in _route_options(service,job['origin'],now)):
            continue
        if job['via'] == 'lora' and job['source_origin'] == 255:
            if not job['checked_at'] >= job['last_data_batch_at'] > job['progress_at']:
                continue
        previous=conn.execute("SELECT id FROM firmware_network_requests WHERE campaign_id=? AND device_uid=? AND via=? AND path_json=? AND op=? AND state='accepted' ORDER BY id DESC LIMIT 1",(cid,job['device_uid'],job['via'],job['path_json'],wire.MAP)).fetchone()
        if not previous:
            continue
        firmware_incidents.record(conn,cid,job['device_uid'],'transfer_stalled','reception',now)
        conn.execute("UPDATE firmware_network_requests SET state='stalled' WHERE id=?",(previous[0],))
        conn.execute("UPDATE firmware_network_requests SET state='cancelled' WHERE campaign_id=? AND device_uid=? AND state='pending' AND op NOT IN (5,9,10)",(cid,job['device_uid']))
        conn.execute('UPDATE firmware_network_jobs SET auth_until=0,checked_at=0,progress_at=0 WHERE campaign_id=? AND device_uid=?',(cid,job['device_uid']))
        LOG.info('event=firmware_network.route_stalled campaign_id=%s device_uid=%s transport=%s',cid,job['device_uid'],job['via'])
    for request in _rows(conn,"SELECT * FROM firmware_network_requests WHERE campaign_id=? AND state='pending'",(cid,)):
        if not work_allowed and request['op'] not in (wire.REPORT_ACK,wire.RELEASE,wire.CANCEL):
            continue
        old=(request['via'],json.loads(request['path_json']))
        origin=old[1][-1]
        if binding(conn,origin)!=request['device_uid']:
            continue
        options=_route_options(service,origin,now)
        alternative=next((option for option in options if option!=old),None)
        if not alternative:
            continue
        destination=route(service,origin,now)
        blocked=not fast and old[0]=='lora' and service.ser is not None and not service.duty.fits(time.monotonic(),protocol.toa_ms(protocol.IDENTITY_OVERHEAD+len(request['wire']),service.sf,service.bw_khz))
        unanswered=(request['op']!=wire.SERVE and request['attempts']>=node_commands.LORA_ATTEMPTS and
                    now-request['sent_at']>=node_commands.RETRY_S) or request['expires']<=now
        if old in options and destination==old and not unanswered and not blocked:
            continue
        if request['op']==wire.SERVE and request['attempts'] and old in options and request['expires']>now:
            continue
        # Una ruta sin respuesta no se declara desconectada. Se retira la orden
        # pendiente y se negocia otra vía con un identificador nuevo.
        conn.execute('UPDATE firmware_network_requests SET state=? WHERE id=?',('blocked' if blocked else 'unanswered',request['id']))
        destination=route(service,origin,now)
        if request['op'] in (wire.REPORT_ACK,wire.RELEASE,wire.CANCEL):
            _request(service,cid,request['device_uid'],origin,request['op'],bytes(request['body']),now,destination=destination)
        else:
            conn.execute('UPDATE firmware_network_jobs SET auth_until=0,checked_at=0 WHERE campaign_id=? AND device_uid=?',(cid,request['device_uid']))
        LOG.info('event=firmware_network.route_changed campaign_id=%s device_uid=%s previous_transport=%s transport=%s reason=%s',cid,request['device_uid'],old[0],destination[0],'airtime_budget' if blocked else 'no_response' if unanswered else 'route_changed')


def _rows(conn, query, args=()):
    cursor = conn.execute(query, args)
    names = [item[0] for item in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _pending(conn, cid, uid):
    return conn.execute("SELECT 1 FROM firmware_network_requests WHERE campaign_id=? AND device_uid=? AND state='pending'", (cid, uid)).fetchone()


def _request(service, cid, uid, origin, op, body, now, until=None, destination=None):
    conn = service.buf.conn
    if _pending(conn, cid, uid) and op not in (wire.REPORT_ACK, wire.RELEASE, wire.CANCEL):
        return False
    destination = destination or route(service, origin, now)
    if not destination:
        return False
    via, path = destination
    if not path or path[-1] != origin or binding(conn, origin) != uid or not all(binding(conn, hop) for hop in path[:-1]):
        return False
    if op==wire.REPORT_ACK:
        previous=conn.execute("SELECT id,body,via,path_json FROM firmware_network_requests WHERE campaign_id=? AND device_uid=? AND op=? AND state='pending'",(cid,uid,op)).fetchall()
        if any(bytes(old_body)==body and old_via==via and json.loads(old_path)==path for _,old_body,old_via,old_path in previous):
            return False
        for old_id,*_ in previous:
            conn.execute("UPDATE firmware_network_requests SET state='cancelled' WHERE id=?",(old_id,))
    expires = int(min(now+wire.MAX_LEASE, until if until is not None else now+wire.MAX_LEASE))
    if expires <= now:
        return False
    cursor = conn.execute('''INSERT INTO firmware_network_requests
        (campaign_id,device_uid,op,body,via,path_json,expires) VALUES(?,?,?,?,?,?,?)''',
        (cid, uid, op, body, via, json.dumps(path), expires))
    request_id = cursor.lastrowid
    raw = wire.encode(service.sec_key, deployment_uid(conn), op, request_id, expires, uid, path, body)
    if via == 'lora' and len(raw) > protocol.IDENTITY_MAX_PAYLOAD:
        conn.execute('DELETE FROM firmware_network_requests WHERE id=?', (request_id,))
        return False
    conn.execute('UPDATE firmware_network_requests SET wire=? WHERE id=?', (raw, request_id))
    return True


def _transmit(service, now, cleanup_only=False, *, reserve=False):
    conn = service.buf.conn
    conn.execute("UPDATE firmware_network_requests SET state='expired' WHERE state='pending' AND expires<=?", (now,))
    conn.execute("DELETE FROM firmware_network_requests WHERE state!='pending' AND expires<?",(now-60,))
    # Los primeros intentos conservan su plazo. Después se espacian hasta
    # 120 s; el turno menos reciente evita que los ausentes acaparen la cola.
    # El cursor examina también los transportes disponibles detrás de órdenes
    # bloqueadas, sin cargar toda la cola ni emitir más de una orden por turno.
    cursor = conn.execute('''SELECT * FROM firmware_network_requests WHERE state='pending'
        AND sent_at<=? - MIN(120,? * (1 << MIN(4,MAX(0,attempts-?))))
        ORDER BY CASE WHEN op IN (5,9,10) THEN 0 ELSE 1 END,sent_at,id''',
        (now,node_commands.RETRY_S,node_commands.LORA_ATTEMPTS))
    names = [item[0] for item in cursor.description]
    try:
        for row in cursor:
            request = dict(zip(names, row))
            if cleanup_only and request['op'] not in (wire.REPORT_ACK,wire.RELEASE,wire.CANCEL):
                continue
            path = json.loads(request['path_json'])
            if binding(conn, path[-1]) != request['device_uid'] or not all(binding(conn, hop) for hop in path[:-1]):
                conn.execute("UPDATE firmware_network_requests SET state='rejected' WHERE id=?", (request['id'],))
                continue
            if request['op'] not in (wire.REPORT_ACK, wire.RELEASE, wire.CANCEL) and not campaign_window(conn, request['campaign_id'], now):
                conn.execute("UPDATE firmware_network_requests SET state='cancelled' WHERE id=?", (request['id'],))
                continue
            if (request['campaign_id'] == getattr(service, '_firmware_waiting_reservation', None)
                    and request['op'] not in (wire.PREPARE, wire.ACTIVATE, wire.REPORT_ACK, wire.RELEASE, wire.CANCEL)):
                continue
            if request['op']==wire.INSTALL:
                permission=conn.execute('SELECT auth_until FROM firmware_network_jobs WHERE campaign_id=? AND device_uid=?',(request['campaign_id'],request['device_uid'])).fetchone()
                if not permission or permission[0]<=now+INSTALL_LEASE_S+INSTALL_DELIVERY_MARGIN_S:
                    conn.execute("UPDATE firmware_network_requests SET state='cancelled' WHERE id=?",(request['id'],))
                    conn.execute('UPDATE firmware_network_jobs SET auth_until=0 WHERE campaign_id=? AND device_uid=?',(request['campaign_id'],request['device_uid']))
                    continue
            frame = None
            if request['via'] == 'nbiot':
                payload = json.dumps(dict(schema_version='4.0', kind='firmware', deployment_id=deployment_uid(conn), origin=255, body=request['wire'].hex()), separators=(',', ':'))
                if len(payload.encode()) >= 768 or not service.mqtt or not service.mqtt.connected:
                    continue
            elif service.ser is not None and time.monotonic() >= getattr(service, 'radio_tx_available_at', 0):
                settings = {}
                if request['op'] == wire.MAP:
                    settings = json.loads(conn.execute('SELECT settings_json FROM firmware_campaigns WHERE campaign_id=?',
                                                       (request['campaign_id'],)).fetchone()[0])
                if control_airtime_available(service, settings, request['op'], len(request['wire']), request['campaign_id']):
                    frame = protocol.build_firmware_network(path[-1], path[1], wire.CONTROL, request['wire'],
                                                            service._next_gw_seq(), service.net_id, len(path),
                                                            service.sec_key, service._gw_sec_ts())
                else:
                    continue
            else:
                continue
            conn.execute('UPDATE firmware_network_requests SET sent_at=?,attempts=attempts+1 WHERE id=?', (now, request['id']))
            if reserve:
                # El turno confirma su reserva antes de entregar la orden al transporte.
                conn.commit()
            sent = (service.mqtt.publish_command(path[0], payload) if frame is None
                    else service._tx(frame) is not False)
            if sent is None:
                # El cliente puede haber aceptado la orden. Se conserva el intento.
                return False
            if sent:
                return True
            conn.execute("""UPDATE firmware_network_requests SET sent_at=?,attempts=?
                WHERE id=? AND state='pending' AND attempts=? AND sent_at=?""",
                (request['sent_at'], request['attempts'], request['id'], request['attempts'] + 1, now))
    finally:
        cursor.close()
    return False


def control_airtime_available(service, settings, op, wire_size, cid=None):
    if cid is not None and cid == getattr(service, '_firmware_fast_campaign', None):
        return True
    toa = protocol.toa_ms(protocol.IDENTITY_OVERHEAD + wire_size, service.sf, service.bw_khz)
    preserve_headroom = op == wire.MAP and settings.get('radio_mode') == 'coexist'
    return service.duty.fits(time.monotonic(), toa, service.duty.limit_ms / 10 if preserve_headroom else 0)


def campaign_window(conn, cid, now):
    from firmware_schedule import agenda
    row = conn.execute('SELECT state,settings_json,deployment_uid FROM firmware_campaigns WHERE campaign_id=?', (cid,)).fetchone()
    if not row or row[0] != 'scheduled' or row[2] != deployment_uid(conn):
        return None
    window = agenda(json.loads(row[1]), now)['active_window']
    return window if window and not campaign_downgrade(conn, cid) else None


def _rebind_jobs(conn, cid):
    changed = False
    previous_bindings = conn.execute('''SELECT previous.device_uid,previous.origin FROM (
        SELECT device_uid,origin FROM firmware_network_jobs WHERE campaign_id=?
        UNION SELECT device_uid,origin FROM firmware_network_members WHERE campaign_id=?) previous
        JOIN identity_bindings current ON current.uid=previous.device_uid AND current.origin<>previous.origin''', (cid, cid)).fetchall()
    for uid, previous in previous_bindings:
        origin = current_origin(conn, uid)
        if origin is None or origin == previous:
            continue
        changed = True
        # Se renuevan las rutas y permisos. El progreso y la sesión pertenecen al UID.
        conn.execute('''UPDATE firmware_network_requests SET state='cancelled' WHERE campaign_id=? AND state='pending'
            AND EXISTS(SELECT 1 FROM json_each(path_json) WHERE value=?)''', (cid, previous))
        conn.execute("""UPDATE firmware_network_jobs SET path_json='[]',auth_until=0,checked_at=0,progress_at=0,map_page=0,map_pages_pending=0
            WHERE campaign_id=? AND EXISTS(SELECT 1 FROM json_each(path_json) WHERE value=?)""", (cid, previous))
        conn.execute('UPDATE firmware_network_jobs SET origin=? WHERE campaign_id=? AND device_uid=?', (origin, cid, uid))
        conn.execute('''UPDATE firmware_network_members SET origin=?,prepared_until=0,active_until=0
            WHERE campaign_id=? AND device_uid=?''', (origin, cid, uid))
        transfer = conn.execute('SELECT bcast_id FROM firmware_campaign_jobs WHERE campaign_id=? AND device_uid=?', (cid, uid)).fetchone()
        if transfer:
            bid = transfer[0]
            conn.execute('UPDATE fw_bcast SET target=? WHERE id=?', (origin, bid))
            conn.execute('UPDATE OR REPLACE fw_bcast_map SET node_id=? WHERE bcast_id=? AND node_id=?', (origin, bid, previous))
            conn.execute("UPDATE fw_check SET origin=? WHERE bcast_id=? AND origin=? AND state IN ('pending','checking')",
                         (origin, bid, previous))
    return changed


def _ensure_jobs(service, cid, image, settings, window, now, directory):
    conn = service.buf.conn
    selected = {uid: current_origin(conn, uid) for (uid,) in
                conn.execute('SELECT device_uid FROM firmware_campaign_targets WHERE campaign_id=?', (cid,))}
    xfer = int.from_bytes(bytes.fromhex(cid)[:4], 'little') or 1
    planned = {}

    def resolve(origin, fallback=None, ancestors=()):
        if origin in ancestors or not binding(conn,origin):
            return False
        if origin in planned:
            return True
        preferred=route(service,origin,now)
        choices=[preferred] if preferred else []
        if fallback and fallback not in choices:
            choices.append(fallback)
        for via,path in choices:
            previous=set(planned)
            first=1 if path[0]==255 else 0
            if all(resolve(path[index],(via,path[:index+1]),ancestors+(origin,)) for index in range(first,len(path)-1)):
                planned[origin]=(via,path)
                return True
            for added in set(planned)-previous:
                del planned[added]
        return False

    # Se elige una sola entrada por distribuidor. El recorrido de un hijo
    # aporta una alternativa, pero no sustituye el respaldo propio del relay.
    for origin in selected.values():
        if origin is not None:
            resolve(origin)
    active_distributors = set()
    for member,(via,path) in planned.items():
        parent=path[-2] if len(path)>1 else 255
        member_uid,parent_uid=binding(conn,member),binding(conn,parent)
        if not member_uid or not parent_uid:
            continue
        old = conn.execute('SELECT source_uid,source_origin,via,path_json FROM firmware_network_jobs WHERE campaign_id=? AND device_uid=?', (cid, member_uid)).fetchone()
        if old and old != (parent_uid, parent, via, json.dumps(path)):
            conn.execute('''UPDATE firmware_network_jobs SET source_uid=?,source_origin=?,via=?,path_json=?,auth_until=0,
                checked_at=0,progress_at=0,map_page=0,map_pages_pending=0 WHERE campaign_id=? AND device_uid=?''',
                (parent_uid, parent, via, json.dumps(path), cid, member_uid))
        conn.execute('''INSERT OR IGNORE INTO firmware_network_jobs
            (campaign_id,device_uid,origin,selected,source_uid,source_origin,xfer,state,bitmap,via,path_json)
            VALUES(?,?,?,?,?,?,?,'pending',?,?,?)''', (cid, member_uid, member, int(member_uid in selected), parent_uid, parent, xfer, bytes(FragmentLayout(image['image_size']).bitmap_size), via, json.dumps(path)))
        if member_uid in selected:
            conn.execute('UPDATE firmware_network_jobs SET selected=1 WHERE campaign_id=? AND device_uid=?', (cid, member_uid))
            existing = conn.execute('SELECT bcast_id FROM firmware_campaign_jobs WHERE campaign_id=? AND device_uid=?', (cid, member_uid)).fetchone()
            if not existing:
                cursor = conn.execute('''INSERT INTO fw_bcast(xfer,path,version,total_len,sha256,block_k,block_r,state,created_ts,updated_ts,target,auto_install,allow_duty_override)
                    VALUES(?,?,?,?,?,128,10,'offering',?,?,?,?,?)''', (xfer, str(directory/(image['image_id']+'.bin')), image['version'], image['image_size'], image['image_id'], now, now, member, int(settings.get('auto_install', True)), int(settings.get('allow_duty_override', False))))
                conn.execute('INSERT INTO firmware_campaign_jobs VALUES(?,?,?)', (cid, member_uid, cursor.lastrowid))
            else:
                conn.execute("UPDATE fw_bcast SET xfer=?,updated_ts=? WHERE id=? AND state!='installing'", (xfer, now, existing[0]))
        else:
            active_distributors.add(member_uid)

    unused = [(cid, uid) for (uid,) in conn.execute(
        'SELECT device_uid FROM firmware_network_jobs WHERE campaign_id=? AND selected=0', (cid,))
        if uid not in active_distributors]
    # Se conserva el mapa del distribuidor por si otra ruta vuelve a necesitarlo.
    conn.executemany("""UPDATE firmware_network_jobs SET path_json='[]'
        WHERE campaign_id=? AND device_uid=? AND path_json!='[]'""", unused)
    conn.executemany("""UPDATE firmware_network_requests SET state='cancelled'
        WHERE campaign_id=? AND device_uid=? AND state='pending' AND op IN (?,?,?,?,?,?)""",
        ((*job, wire.PROBE, wire.AUTHORIZE, wire.ORIGINAL, wire.MAP, wire.INSTALL, wire.SERVE) for job in unused))


def _reservation(service, cid, window, now):
    from firmware_schedule import instant
    conn = service.buf.conn
    number = window['number']
    token = int.from_bytes(hashlib.sha256((cid+':'+str(number)).encode()).digest()[:4], 'little') or 1
    end = int(instant(window['end']).timestamp())
    for origin, uid in conn.execute('SELECT origin,uid FROM identity_bindings WHERE origin BETWEEN 1 AND 254').fetchall():
        conn.execute('INSERT OR IGNORE INTO firmware_network_members(campaign_id,window_number,device_uid,origin,token) VALUES(?,?,?,?,?)', (cid, number, uid, origin, token))
    members = _rows(conn, 'SELECT * FROM firmware_network_members WHERE campaign_id=? AND window_number=?', (cid, number))
    if not members or any(member['broken'] for member in members):
        conn.execute("UPDATE firmware_network_requests SET state='cancelled' WHERE campaign_id=? AND state='pending' AND op NOT IN (5,9,10)",(cid,))
        if members:
            _reservation_notice(conn,cid,number,now)
        _release(service, cid, now)
        _cancel(service,cid,now)
        return False
    prepared = all(member['prepared_until'] > now+30 for member in members)
    active = all(member['active_until'] > now+15 for member in members)
    for member in members:
        if binding(conn, member['origin']) != member['device_uid']:
            return False
        if member['prepared_until'] <= now+120:
            _request(service, cid, member['device_uid'], member['origin'], wire.PREPARE, struct.pack('<IIB', token, end, 1), now, end)
        elif prepared and member['active_until'] <= now+120:
            _request(service, cid, member['device_uid'], member['origin'], wire.ACTIVATE, struct.pack('<IIB', token, end, 1), now, end)
    return active


def _reservation_notice(conn,cid,window,now):
    import operational_events
    code='radio_reservation_lost'
    firmware_incidents.record(conn,cid,'','reservation_lost','preparation',now)
    key=hashlib.sha256(f'{cid}:{code}:{window}'.encode()).hexdigest()[:32]
    confirmed,total=conn.execute("SELECT COALESCE(SUM(state='confirmed'),0),COUNT(*) FROM firmware_campaign_targets WHERE campaign_id=?",(cid,)).fetchone()
    conn.execute('INSERT OR IGNORE INTO firmware_campaign_notices VALUES(?,?,?,?,?,?)',(key,cid,code,now,confirmed,total))
    operational_events.append(conn,'firmware.campaign.'+code,source='firmware.campaign',event_id=key,occurred_at=now,data={'operation_id':cid,'state':code})


def _unreleased_grants(conn, now, grant, cleanup, *, cid=None, uid=None, grace=0):
    # Una autorización transmitida puede estar vigente aunque se pierda su acuse.
    return conn.execute('''SELECT DISTINCT r.device_uid FROM firmware_network_requests r
        WHERE r.op=? AND (r.sent_at>0 OR r.state='accepted') AND r.state!='rejected' AND r.expires+?>?
        AND (? IS NULL OR r.campaign_id=?) AND (? IS NULL OR r.device_uid=?)
        AND NOT EXISTS (SELECT 1 FROM firmware_network_requests done
            WHERE done.campaign_id=r.campaign_id AND done.device_uid=r.device_uid
            AND done.id>r.id AND done.op=? AND done.state='accepted' AND done.sent_at+?<=?)''',
        (grant, grace, now, cid, cid, uid, uid, cleanup, grace, now)).fetchall()


def modbus_waits_for_release(conn, uid, now):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='firmware_network_requests'").fetchone():
        return False
    # El receptor Modbus puede seguir ocupado hasta que venza la recepción reciente.
    return bool(_unreleased_grants(conn, now, wire.AUTHORIZE, wire.CANCEL, uid=uid, grace=RECEIVER_IDLE_S)
                or _unreleased_grants(conn, now, wire.ACTIVATE, wire.RELEASE, uid=uid, grace=RESERVATION_DRAIN_S))


def _release(service, cid, now):
    conn = service.buf.conn
    outstanding = {uid for op in (wire.PREPARE, wire.ACTIVATE)
                   for (uid,) in _unreleased_grants(conn, now, op, wire.RELEASE, cid=cid)}
    for member in _rows(conn, 'SELECT * FROM firmware_network_members WHERE campaign_id=? ORDER BY window_number DESC', (cid,)):
        uid = member['device_uid']
        if max(member['active_until'], member['prepared_until']) <= now and uid not in outstanding:
            continue
        outstanding.discard(uid)
        queued = conn.execute("SELECT 1 FROM firmware_network_requests WHERE campaign_id=? AND device_uid=? AND op=? AND state='pending'",
                              (cid, uid, wire.RELEASE)).fetchone()
        if not queued and not _request(service, cid, uid, member['origin'], wire.RELEASE, struct.pack('<I', member['token']), now):
            continue
        conn.execute('UPDATE firmware_network_members SET prepared_until=0,active_until=0 WHERE campaign_id=? AND device_uid=?', (cid, member['device_uid']))


def _cancel(service, cid, now):
    conn=service.buf.conn
    outstanding = {uid for (uid,) in _unreleased_grants(conn, now, wire.AUTHORIZE, wire.CANCEL, cid=cid)}
    for job in _rows(conn, 'SELECT * FROM firmware_network_jobs WHERE campaign_id=?', (cid,)):
        uid = job['device_uid']
        if job['auth_until'] <= now and uid not in outstanding:
            continue
        queued = conn.execute("SELECT 1 FROM firmware_network_requests WHERE campaign_id=? AND device_uid=? AND op=? AND state='pending'",
                              (cid, uid, wire.CANCEL)).fetchone()
        if not queued and not _request(service, cid, uid, job['origin'], wire.CANCEL, struct.pack('<I', job['xfer']), now):
            continue
        conn.execute('''UPDATE firmware_network_jobs SET auth_until=0,checked_at=0,map_page=0,map_pages_pending=0
            WHERE campaign_id=? AND device_uid=?''', (cid,job['device_uid']))


def _job_update(conn, cid, uid, state, now):
    conn.execute('UPDATE firmware_network_jobs SET state=? WHERE campaign_id=? AND device_uid=?', (state, cid, uid))
    broadcast_state = {'receiving': 'sending', 'verified': 'ready', 'confirmed': 'done'}.get(state, state)
    # Renovar la verificación conserva la solicitud de instalación ya aceptada.
    conn.execute('''UPDATE fw_bcast SET state=?,updated_ts=? WHERE id IN
        (SELECT bcast_id FROM firmware_campaign_jobs WHERE campaign_id=? AND device_uid=?)
        AND NOT (state='install_req' AND ?='ready')''', (broadcast_state, now, cid, uid, broadcast_state))


def _work(service, cid, image, settings, window, now):
    from firmware_schedule import instant
    conn = service.buf.conn
    end = instant(window['end']).timestamp()
    jobs = [job for job in _rows(conn, 'SELECT * FROM firmware_network_jobs WHERE campaign_id=? ORDER BY length(path_json),origin', (cid,))
            if job['path_json'] != '[]' and binding(conn, job['origin']) == job['device_uid']
            and binding(conn, job['source_origin']) == job['source_uid']]
    for job in jobs:
        if binding(conn, job['origin']) != job['device_uid'] or _pending(conn, cid, job['device_uid']):
            continue
        destination = (job['via'],json.loads(job['path_json']))
        if job['state'] == 'failed':
            continue
        if job['state']=='installing':
            if now-job['checked_at']>=node_commands.RETRY_S:
                _request(service,cid,job['device_uid'],job['origin'],wire.PROBE,b'',now,end,destination)
            continue
        check=conn.execute('''SELECT f.id FROM fw_check f JOIN firmware_campaign_jobs j ON j.bcast_id=f.bcast_id
            WHERE j.campaign_id=? AND j.device_uid=? AND f.state='pending' ''',(cid,job['device_uid'])).fetchone()
        if check:
            conn.execute("UPDATE fw_check SET state='checking',updated_ts=? WHERE id=?",(now,check[0]))
            conn.execute('UPDATE firmware_network_jobs SET auth_until=0 WHERE campaign_id=? AND device_uid=?',(cid,job['device_uid']))
            job['auth_until']=0
        install = conn.execute('''SELECT b.state,b.auto_install FROM firmware_campaign_jobs j JOIN fw_bcast b ON b.id=j.bcast_id
            WHERE j.campaign_id=? AND j.device_uid=?''', (cid, job['device_uid'])).fetchone()
        install_ready = (job['verified'] and job['selected'] and not job['running'] and install and
                         (install[1] or install[0]=='install_req') and end-now>INSTALL_LEASE_S+INSTALL_DELIVERY_MARGIN_S)
        renewal_margin=INSTALL_LEASE_S+INSTALL_DELIVERY_MARGIN_S if install_ready else 120
        if job['auth_until'] <= now+renewal_margin:
            flags = int(job['selected']) | (2 if settings['radio_mode'] == 'firmware_only' else 0) | (4 if cid == getattr(service, '_firmware_fast_campaign', None) else 0)
            body = struct.pack('<II', job['xfer'], image['image_size']) + bytes.fromhex(image['image_id']) + bytes.fromhex(job['source_uid']) + bytes((job['source_origin'], flags)) + struct.pack('<I', int(service.duty.limit_ms)) + image['version'].encode()
            _request(service, cid, job['device_uid'], job['origin'], wire.AUTHORIZE, body, now, end, destination)
            continue
        if install_ready:
            ancestors=json.loads(job['path_json'])[:-1]
            if any(parent['origin'] in ancestors and parent['selected'] and not parent['running'] and
                   (parent['state']=='installing' or settings.get('auto_install',True)) for parent in jobs):
                continue
            _request(service, cid, job['device_uid'], job['origin'], wire.INSTALL, struct.pack('<I', job['xfer'])+bytes.fromhex(image['image_id']), now, end, destination)
            continue
        gateway_lora = job['source_origin'] == 255 and job['via'] == 'lora'
        # El envío directo pide otro mapa al completar la tanda. La espera de aire conserva el anterior.
        if not job['verified'] and (not job['checked_at'] or (not gateway_lora and now-job['checked_at'] >= 15)):
            _request(service, cid, job['device_uid'], job['origin'], wire.MAP, struct.pack('<IB', job['xfer'], job['map_page']), now, end, destination)
    # Un turno compartido emite la unión de huecos de los vecinos autorizados.
    groups = {}
    for job in jobs:
        if job['verified'] or job['auth_until'] <= now+15 or not job['checked_at']:
            continue
        groups.setdefault((job['source_uid'], job['source_origin'], job['via'] if len(json.loads(job['path_json'])) == 1 else 'lora'), []).append(job)
    for (source_uid, source_origin, via), group in groups.items():
        group=[member for member in group if not _pending(conn,cid,member['device_uid'])]
        if not group:
            continue
        # Se da un margen acotado para que los demás vecinos completen la
        # autorización y el primer mapa, sin bloquear por un ausente.
        joining=False
        for candidate in jobs:
            candidate_via=candidate['via'] if len(json.loads(candidate['path_json']))==1 else 'lora'
            if candidate['verified'] or (candidate['source_uid'],candidate['source_origin'],candidate_via)!=(source_uid,source_origin,via):
                continue
            if candidate['auth_until']>now+15 and candidate['checked_at']:
                continue
            waiting=conn.execute("SELECT attempts FROM firmware_network_requests WHERE campaign_id=? AND device_uid=? AND state='pending' AND op IN (?,?)",(cid,candidate['device_uid'],wire.AUTHORIZE,wire.MAP)).fetchone()
            if waiting and waiting[0]<2:
                joining=True
        if joining:
            continue
        layout = FragmentLayout(image['image_size'])
        if source_origin==255 and via=='nbiot':
            # El enlace celular entrega a un destinatario; la unión de huecos
            # solo corresponde a las emisiones LoRa compartidas.
            for member in group:
                index=next((index for index in range(layout.count) if not member['bitmap'][index//8] & (1 << (index%8))),None)
                if index is None:
                    continue
                data=_image(service,image)[index*160:(index+1)*160]
                if _request(service,cid,member['device_uid'],member['origin'],wire.ORIGINAL,struct.pack('<IH',member['xfer'],index)+data,now,end,
                            destination=(member['via'],json.loads(member['path_json']))):
                    return
            continue
        missing = [index for index in range(layout.count) if any(not (member['bitmap'][index//8] & (1 << (index%8))) for member in group)]
        if not missing:
            continue
        first = missing[0]
        count = 1
        while count < 16 and first+count in missing:
            count += 1
        if source_origin != 255:
            source = next((job for job in jobs if job['device_uid'] == source_uid), None)
            if not source or not source['verified'] or source['auth_until'] <= now+120 or source['state'] == 'installing' or _pending(conn, cid, source_uid):
                continue
            if _request(service, cid, source_uid, source_origin, wire.SERVE, struct.pack('<IHH', source['xfer'], first, count), now, min(end, now+120),
                        destination=(source['via'],json.loads(source['path_json']))):
                for member in group:
                    conn.execute('UPDATE firmware_network_jobs SET checked_at=0 WHERE campaign_id=? AND device_uid=?', (cid, member['device_uid']))
                return
        else:
            if _radio_group(service, cid, image, settings, group, missing, now):
                return


def _image(service, image):
    import firmware_release

    current = getattr(service, '_firmware_network_image', None)
    public_key = firmware_release.public_key_pem()
    if not current or current[:2] != (image['image_id'], public_key):
        with (service._firmware_network_directory/(image['image_id']+'.bin')).open('rb') as source:
            data = source.read(firmware_release.MAX_ARTIFACT_BYTES + 1)
        if len(data) != image['image_size'] or hashlib.sha256(data).hexdigest() != image['image_id']:
            raise ValueError('firmware_network_image_invalid')
        if not firmware_release.verify(data, public_key):
            raise ValueError('firmware_release_signature_invalid')
        service._firmware_network_image = image['image_id'], public_key, data
    return service._firmware_network_image[2]


def _first_map_page(mask):
    return (mask & -mask).bit_length() - 1 if mask else 0


def _radio_group(service, cid, image, settings, group, missing, now):
    fast = cid == getattr(service, '_firmware_fast_campaign', None)
    if service.ser is None:
        return False
    if time.monotonic() < getattr(service, 'radio_tx_available_at', 0):
        service._firmware_fast_pending = fast
        return False
    key = (cid, tuple((member['device_uid'], member['checked_at']) for member in group), fast)
    batch = getattr(service, '_firmware_network_batch', None)
    if not batch or batch[0] != key:
        indices = missing[:128 if fast else 16]
        batch = (key, list(indices), indices)
        service._firmware_network_batch = batch
    if not batch[1]:
        conn = service.buf.conn
        pending_pages = 0
        member = group[0]
        # Al final se coteja el mapa entero si el Atom todavía no verificó la imagen.
        if len(missing)>len(batch[2]) and (fast or (
                len(group)==1 and member['selected'] and member['via']=='lora'
                and json.loads(member['path_json'])==[255,member['origin']]
                and settings['radio_mode']=='coexist'
                and conn.execute('SELECT COUNT(*) FROM firmware_campaign_targets WHERE campaign_id=?',(cid,)).fetchone()[0]==1)):
            pages = {index // (8 * wire.MAP_PAGE) for index in batch[2]}
            pending_pages = sum(1 << page for page in pages)
        conn.executemany('''UPDATE firmware_network_jobs SET checked_at=0,map_page=?,map_pages_pending=?
            WHERE campaign_id=? AND device_uid=?''',
            ((_first_map_page(pending_pages), pending_pages, cid, item['device_uid']) for item in group))
        service._firmware_network_batch = None
        return False
    index = batch[1][0]
    body = struct.pack('<IH', group[0]['xfer'], index)+_image(service, image)[index*160:(index+1)*160]
    toa = protocol.toa_ms(protocol.IDENTITY_OVERHEAD+len(body), service.sf, service.bw_khz)
    if not fast and not service.duty.fits(time.monotonic(), toa, headroom_ms=service.duty.limit_ms/10):
        return False
    if service._tx(protocol.build_firmware_network(0, 0, wire.DATA, body, service._next_gw_seq(), service.net_id, 1, service.sec_key, service._gw_sec_ts())) is False:
        return False
    batch[1].pop(0)
    service._firmware_fast_pending = fast
    if not batch[1]:
        service.buf.conn.executemany('UPDATE firmware_network_jobs SET last_data_batch_at=? WHERE campaign_id=? AND device_uid=?',
                                     ((now, cid, member['device_uid']) for member in group))
    return True


def tick(service, directory, now=None):
    from firmware_schedule import agenda, pause_if_superseded
    now = time.time() if now is None else now
    conn = service.buf.conn
    if conn.in_transaction:
        raise sqlite3.OperationalError('firmware_network_transaction_active')
    initialize(conn)
    service._firmware_network_directory = Path(directory)
    service._firmware_network_busy = False
    service._firmware_fast_campaign = None
    service._firmware_fast_pending = False
    service._firmware_waiting_reservation = None
    if not isinstance(service.sec_key, bytes) or len(service.sec_key) != 16 or not getattr(service, 'identity', None):
        return
    if not getattr(service, '_firmware_network_started', False):
        # Un reinicio interrumpe la tanda en memoria. Se vuelve a autorizar y se relee el mapa.
        reconnecting = conn.execute('''SELECT n.campaign_id,n.device_uid FROM firmware_network_jobs n
            JOIN firmware_campaigns c USING(campaign_id)
            WHERE c.state='scheduled' AND n.selected=1 AND n.verified=0 AND n.source_origin=255
            AND n.via='lora' AND json_array_length(n.path_json)=2
            AND (json_extract(c.settings_json,'$.allow_duty_override')=1 OR (
                json_extract(c.settings_json,'$.radio_mode')='coexist'
                AND (SELECT COUNT(*) FROM firmware_campaign_targets t WHERE t.campaign_id=n.campaign_id)=1))''').fetchall()
        with conn:
            conn.executemany('''UPDATE firmware_network_requests SET state='cancelled'
                WHERE campaign_id=? AND device_uid=? AND state='pending' AND op=?''',
                ((cid, uid, wire.MAP) for cid, uid in reconnecting))
            conn.executemany('''UPDATE firmware_network_jobs SET auth_until=0,checked_at=0,map_page=0,map_pages_pending=0
                WHERE campaign_id=? AND device_uid=?''', reconnecting)
        service._firmware_network_started = True
    with conn:
        conn.execute("INSERT OR REPLACE INTO firmware_campaign_runtime VALUES('network_executor',?)", (now,))
        conn.execute('''UPDATE fw_check SET state='failed',result='no_response',
            detail='El nodo no respondió a la comprobación. Se conserva el progreso.',updated_ts=?
            WHERE state='checking' AND updated_ts<=? AND bcast_id IN
            (SELECT j.bcast_id FROM firmware_campaign_jobs j JOIN firmware_network_jobs n
             ON n.campaign_id=j.campaign_id AND n.device_uid=j.device_uid)''',(now,now-90))
        if hasattr(service, '_clock_ok') and not service._clock_ok():
            return
        campaigns = _rows(conn, '''SELECT c.*,i.version,i.image_size FROM firmware_campaigns c
            JOIN firmware_campaign_images i ON i.image_id=c.image_id WHERE c.deployment_uid=?''', (deployment_uid(conn),))
        for campaign in campaigns:
            if campaign['state'] == 'scheduled' and pause_if_superseded(conn, campaign['campaign_id'], now):
                service._firmware_network_batch = None
                campaign['state'] = 'paused'
            if campaign['state'] in ('scheduled', 'paused') and _rebind_jobs(conn, campaign['campaign_id']):
                service._firmware_network_batch = None
        ordinary=any(getattr(service,key,None) for key in ('cfg_tx','cfg_rx','_cellular_config','mig','quiet'))
        broadcast=getattr(service,'bcast',None)
        if broadcast and not owns(conn,broadcast['op']['id']):
            ordinary=True
        if ordinary:
            for campaign in campaigns:
                _release(service,campaign['campaign_id'],now)
                _cancel(service,campaign['campaign_id'],now)
            _transmit(service, now, cleanup_only=True, reserve=True)
            return
        if broadcast:
            service.bcast=None;service.bcast_img=None
        for campaign in campaigns:
            cid = campaign['campaign_id']
            # La transacción de escritura conserva la selección comprobada durante el turno.
            settings = json.loads(campaign['settings_json'])
            window = agenda(settings, now)['active_window'] if campaign['state'] == 'scheduled' else None
            fast = bool(window and settings.get('allow_duty_override') and fast_mode_allowed(settings))
            if window and settings.get('allow_duty_override') and not fast:
                # Sin permiso local se revocan también los turnos pendientes de los distribuidores.
                conn.execute("UPDATE firmware_campaigns SET state='paused',updated_at=? WHERE campaign_id=?", (now, cid))
                _reservation_notice(conn, cid, window['number'], now)
                service._firmware_network_batch = None
                window = None
            _refresh_routes(service, cid, now, bool(window), fast=fast)
            if not window:
                conn.execute("UPDATE firmware_network_requests SET state='cancelled' WHERE campaign_id=? AND state='pending' AND op NOT IN (5,9,10)", (cid,))
                _release(service, cid, now)
                _cancel(service,cid,now)
                continue
            _ensure_jobs(service, cid, campaign, settings, window, now, Path(directory))
            if settings['radio_mode']=='firmware_only':
                service._firmware_network_busy=True
            if settings['radio_mode'] == 'firmware_only' and (settings.get('measurement_policy') != 'pause_sampling' or not _reservation(service, cid, window, now)):
                service._firmware_waiting_reservation = cid
                service._firmware_network_batch = None
                continue
            if fast:
                service._firmware_fast_campaign = cid
            service._firmware_network_busy = bool(conn.execute('SELECT 1 FROM firmware_network_jobs WHERE campaign_id=?',(cid,)).fetchone())
            _work(service, cid, campaign, settings, window, now)
        _transmit(service, now, reserve=True)


def receive(service, raw, via, publisher=None, origin=None, now=None):
    now = time.time() if now is None else now
    conn = service.buf.conn
    try:
        message = wire.decode(service.sec_key, deployment_uid(conn), raw)
    except (ValueError, TypeError):
        return False
    if not message.op & 128 or not message.body or not 0 <= message.body[0] <= wire.EXPIRED or message.expires <= now or message.expires-now > wire.MAX_LEASE:
        return False
    device = message.path[0]
    if binding(conn, device) != message.uid or origin is not None and device != origin:
        return False
    if via == 'lora' and message.path[-1] != 255 or via == 'nbiot' and message.path[-1] != publisher:
        return False
    op, status = message.op & 127, message.body[0]
    request = conn.execute('SELECT campaign_id,device_uid,op,body,expires,path_json,state FROM firmware_network_requests WHERE id=?', (message.request_id,)).fetchone()
    if op != wire.REPORT and (not request or request[1] != message.uid or request[2] != op or list(reversed(message.path)) != json.loads(request[5]) or request[4] != message.expires):
        return False
    with conn:
        conn.execute('INSERT OR REPLACE INTO firmware_network_routes VALUES(?,?,?,?)', (message.uid, via, json.dumps(list(reversed(message.path))), now))
        if via == 'nbiot':
            conn.execute('INSERT OR IGNORE INTO node_status(origin,last_seen) VALUES(?,0)', (publisher,))
            conn.execute('UPDATE node_status SET mqtt_seen=? WHERE origin=?', (now, publisher))
        if op == wire.REPORT:
            return _report(service, message, device, now)
        cid = request[0]
        if request[6]!='pending' and not (op in (wire.PREPARE,wire.ACTIVATE) and status in (wire.CAPACITY,wire.STORAGE_ERROR,wire.EXPIRED)):
            return True
        if op == wire.MAP and status == wire.ACCEPTED and not _map(conn, cid, message, request[3], now):
            return False
        conn.execute("UPDATE firmware_network_requests SET state=? WHERE id=?", ('accepted' if status == wire.ACCEPTED else 'rejected', message.request_id))
        conn.execute("UPDATE firmware_network_requests SET wire=X'' WHERE id=?",(message.request_id,))
        if status != wire.ACCEPTED:
            firmware_incidents.command_result(conn,cid,message.uid,op,status,now)
        if op in (wire.PREPARE, wire.ACTIVATE):
            token = struct.unpack_from('<I', request[3])[0]
            if status == wire.ACCEPTED:
                field = 'prepared_until' if op == wire.PREPARE else 'active_until'
                conn.execute(f'UPDATE firmware_network_members SET {field}=? WHERE campaign_id=? AND device_uid=? AND token=?', (message.expires, cid, message.uid, token))
            elif status in (wire.CAPACITY, wire.STORAGE_ERROR, wire.EXPIRED):
                conn.execute('UPDATE firmware_network_members SET broken=1 WHERE campaign_id=? AND device_uid=? AND token=?', (cid, message.uid, token))
            if status == wire.ACCEPTED:
                firmware_incidents.command_result(conn,cid,message.uid,op,status,now)
            return True
        if status != wire.ACCEPTED:
            if status==wire.EXPIRED:
                conn.execute('UPDATE firmware_network_jobs SET auth_until=0 WHERE campaign_id=? AND device_uid=?',(cid,message.uid))
            if op == wire.INSTALL and status not in (wire.BUSY, wire.EXPIRED):
                permission=conn.execute('SELECT auth_until FROM firmware_network_jobs WHERE campaign_id=? AND device_uid=?',(cid,message.uid)).fetchone()
                if status==wire.INVALID and permission and permission[0]<=now+INSTALL_LEASE_S:
                    conn.execute('UPDATE firmware_network_jobs SET auth_until=0 WHERE campaign_id=? AND device_uid=?',(cid,message.uid))
                else:
                    _job_update(conn, cid, message.uid, 'failed', now)
            return True
        if op == wire.AUTHORIZE:
            if len(message.body) != 3:
                return False
            complete, running = message.body[1:]
            if complete not in (0, 1) or running not in (0, 1) or running > complete:
                return False
            conn.execute('''UPDATE firmware_network_jobs SET auth_until=?,verified=?,running=?,checked_at=0,map_page=0,
                map_pages_pending=0,progress_at=CASE WHEN progress_at=0 OR auth_until<=? THEN ? ELSE progress_at END
                WHERE campaign_id=? AND device_uid=?''', (message.expires, complete, running, now, now, cid, message.uid))
            if complete:
                size=conn.execute('SELECT i.image_size FROM firmware_campaigns c JOIN firmware_campaign_images i ON i.image_id=c.image_id WHERE c.campaign_id=?',(cid,)).fetchone()[0]
                count=FragmentLayout(size).count
                bitmap=((1<<count)-1).to_bytes((count+7)//8,'little')
                conn.execute('UPDATE firmware_network_jobs SET bitmap=? WHERE campaign_id=? AND device_uid=?',(bitmap,cid,message.uid))
                _save_map(conn,cid,message.uid,bitmap,count,now)
                _check_result(conn,cid,message.uid,True,now)
            current=conn.execute('SELECT state FROM firmware_network_jobs WHERE campaign_id=? AND device_uid=?',(cid,message.uid)).fetchone()[0]
            _job_update(conn, cid, message.uid, 'confirmed' if current=='confirmed' and running else 'verified' if complete else 'receiving', now)
        elif op == wire.PROBE:
            conn.execute('UPDATE firmware_network_jobs SET checked_at=? WHERE campaign_id=? AND device_uid=?',(now,cid,message.uid))
        elif op == wire.ORIGINAL:
            index = struct.unpack_from('<H', request[3], 4)[0]
            row = conn.execute('SELECT bitmap FROM firmware_network_jobs WHERE campaign_id=? AND device_uid=?', (cid, message.uid)).fetchone()
            if row and index < len(row[0])*8:
                bitmap = bytearray(row[0]); bitmap[index//8] |= 1 << (index%8)
                if bytes(bitmap) != row[0]:
                    firmware_incidents.resolve(conn,cid,message.uid,now,codes={'transfer_stalled'})
                conn.execute('UPDATE firmware_network_jobs SET bitmap=?,checked_at=?,progress_at=CASE WHEN bitmap!=? THEN ? ELSE progress_at END WHERE campaign_id=? AND device_uid=?', (bytes(bitmap), now, bytes(bitmap), now, cid, message.uid))
        elif op==wire.INSTALL:
            _job_update(conn,cid,message.uid,'installing',now)
        elif op == wire.SERVE:
            conn.execute('UPDATE firmware_network_jobs SET checked_at=0 WHERE campaign_id=? AND source_uid=?', (cid, message.uid))
        firmware_incidents.command_result(conn,cid,message.uid,op,status,now)
        return True


def _map(conn, cid, message, request_body, now):
    body = message.body[1:]
    if len(body) < 9 or len(request_body) != 5:
        return False
    xfer, total, page, pages = struct.unpack_from('<IHBB', body)
    if (xfer, page) != struct.unpack('<IB', request_body):
        return False
    row = conn.execute('''SELECT n.xfer,n.bitmap,i.image_size,n.map_page,n.map_pages_pending,n.verified
        FROM firmware_network_jobs n JOIN firmware_campaigns c
        ON c.campaign_id=n.campaign_id JOIN firmware_campaign_images i ON i.image_id=c.image_id
        WHERE n.campaign_id=? AND n.device_uid=?''', (cid, message.uid)).fetchone()
    if not row:
        return False
    layout = FragmentLayout(row[2])
    offset = page*wire.MAP_PAGE
    if xfer != row[0] or total != layout.count or pages != (layout.bitmap_size+wire.MAP_PAGE-1)//wire.MAP_PAGE or page >= pages or len(body)-8 != min(wire.MAP_PAGE, layout.bitmap_size-offset):
        return False
    if row[5]:
        return True
    pending_pages = row[4]
    if page != row[3] or pending_pages and not (pending_pages & (1 << page)):
        return False
    page_data = body[8:]
    previous = row[1][offset:offset+len(page_data)]
    if pending_pages and any(old & ~new for old, new in zip(previous, page_data)):
        conn.execute('''UPDATE firmware_network_jobs SET checked_at=0,map_page=0,map_pages_pending=0
            WHERE campaign_id=? AND device_uid=?''', (cid, message.uid))
        return True
    bitmap = row[1][:offset] + page_data + row[1][offset+len(page_data):]
    try:
        layout.validate_bitmap(bitmap)
    except ValueError:
        return False
    if pending_pages:
        pending_pages &= ~(1 << page)
        next_page = _first_map_page(pending_pages)
    else:
        next_page = (page+1) % pages
    complete_scan = not next_page and not pending_pages
    advanced = any(new & ~old for old, new in zip(previous, page_data))
    conn.execute('''UPDATE firmware_network_jobs SET bitmap=?,map_page=?,map_pages_pending=?,checked_at=?,
        progress_at=CASE WHEN ? THEN ? ELSE progress_at END WHERE campaign_id=? AND device_uid=?''',
        (bitmap, next_page, pending_pages, now if complete_scan else 0, advanced, now, cid, message.uid))
    if advanced:
        firmware_incidents.resolve(conn,cid,message.uid,now,codes={'transfer_stalled'})
    if complete_scan:
        _save_map(conn,cid,message.uid,bitmap,layout.count,now)
        if layout.received(bitmap)<layout.count:
            _check_result(conn,cid,message.uid,False,now)
        else:
            # Un mapa completo exige todavía el veredicto de hash del dispositivo.
            conn.execute('UPDATE firmware_network_jobs SET auth_until=0 WHERE campaign_id=? AND device_uid=?', (cid, message.uid))
    return True


def _save_map(conn,cid,uid,bitmap,total,now):
    job=conn.execute('SELECT bcast_id FROM firmware_campaign_jobs WHERE campaign_id=? AND device_uid=?',(cid,uid)).fetchone()
    if job:
        missing=total-sum(bin(byte).count('1') for byte in bitmap)
        conn.execute('INSERT OR REPLACE INTO fw_bcast_map(bcast_id,node_id,bits,missing,ts) SELECT ?,origin,?,?,? FROM firmware_network_jobs WHERE campaign_id=? AND device_uid=?',(job[0],bitmap,missing,now,cid,uid))


def _check_result(conn,cid,uid,complete,now):
    result='complete' if complete else 'incomplete'
    detail='Recepción completa y hash verificado por el nodo.' if complete else 'El nodo confirma que faltan fragmentos. Se conserva el progreso.'
    conn.execute('''UPDATE fw_check SET state=?,result=?,detail=?,updated_ts=? WHERE state='checking'
        AND bcast_id IN (SELECT bcast_id FROM firmware_campaign_jobs WHERE campaign_id=? AND device_uid=?)''',
        ('done' if complete else 'failed',result,detail,now,cid,uid))


def _report(service, message, origin, now):
    conn = service.buf.conn
    if len(message.body) != 47 or message.body[0] != wire.ACCEPTED:
        return False
    report_id, xfer, phase, cause, missing, total = struct.unpack_from('<IIBBHH', message.body, 1)
    digest = message.body[15:47].hex()
    if not report_id or phase not in (1, 2, 3, 4) or cause > 19 or missing > total:
        return False
    job = conn.execute('''SELECT n.campaign_id,n.selected,i.image_size FROM firmware_network_jobs n
        JOIN firmware_campaigns c ON c.campaign_id=n.campaign_id JOIN firmware_campaign_images i ON i.image_id=c.image_id
        WHERE n.device_uid=? AND n.xfer=? AND c.image_id=? ORDER BY c.created_at DESC LIMIT 1''', (message.uid, xfer, digest)).fetchone()
    if not job:
        return False
    cid, selected, size = job
    previous=conn.execute('SELECT report_id,payload FROM firmware_network_reports WHERE campaign_id=? AND device_uid=?',(cid,message.uid)).fetchone()
    if previous:
        difference=(report_id-previous[0])&0xffffffff
        if difference==0 and previous[1]!=message.body:
            return False
    _request(service, cid, message.uid, origin, wire.REPORT_ACK, struct.pack('<II', report_id, xfer), now,
             destination=('nbiot' if message.path[-1] != 255 else 'lora', list(reversed(message.path))))
    if previous and (difference>=0x80000000 or difference==0):
        return True
    conn.execute('INSERT OR REPLACE INTO firmware_network_reports VALUES(?,?,?,?,?)',(cid,message.uid,report_id,message.body,now))
    firmware_incidents.report(conn,cid,message.uid,phase,cause,now)
    if selected:
        bid = conn.execute('SELECT bcast_id FROM firmware_campaign_jobs WHERE campaign_id=? AND device_uid=?', (cid, message.uid)).fetchone()[0]
        previous = conn.execute('SELECT report_id,xfer,sha256 FROM fw_report WHERE origin=?', (origin,)).fetchone()
        if previous and previous[1:] == (xfer, digest) and ((report_id-previous[0]) & 0xffffffff) >= 0x80000000:
            return True
        conn.execute('''INSERT OR REPLACE INTO fw_report(origin,xfer,report_id,phase,cause,missing,total,sha256,ts)
            VALUES(?,?,?,?,?,?,?,?,?)''', (origin, xfer, report_id, phase, cause, missing, total, digest, now))
        conn.execute('''INSERT OR IGNORE INTO fw_event(bcast_id,origin,ts,source,kind,report_id,phase,cause,missing,total)
            SELECT ?,?,?,'node','report',?,?,?,?,? WHERE NOT EXISTS
            (SELECT 1 FROM fw_event WHERE bcast_id=? AND origin=? AND report_id=?)''', (bid, origin, now, report_id, phase, cause, missing, total, bid, origin, report_id))
    if phase == 2 and cause == 15:
        count=FragmentLayout(size).count
        bitmap=((1<<count)-1).to_bytes((count+7)//8,'little')
        conn.execute('UPDATE firmware_network_jobs SET bitmap=? WHERE campaign_id=? AND device_uid=?',(bitmap,cid,message.uid))
        _save_map(conn,cid,message.uid,bitmap,count,now)
        _check_result(conn,cid,message.uid,True,now)
        conn.execute('UPDATE firmware_network_jobs SET verified=1 WHERE campaign_id=? AND device_uid=?', (cid, message.uid))
        _job_update(conn, cid, message.uid, 'verified', now)
    elif phase == 4 and cause == 5:
        _job_update(conn,cid,message.uid,'installing',now)
    elif phase == 4 and cause == 0:
        count = FragmentLayout(size).count
        bitmap = ((1 << count)-1).to_bytes((count+7)//8, 'little')
        _confirm_boot(conn, cid, message.uid, bitmap, now, selected)
    elif phase==2 and cause!=15 or phase in (3, 4) and cause not in (5, 15):
        _job_update(conn, cid, message.uid, 'failed', now)
    return True


def _confirm_boot(conn, campaign_id, uid, bitmap, confirmed_at, selected):
    conn.execute('''UPDATE firmware_network_jobs SET verified=1,running=1,auth_until=0,bitmap=?
        WHERE campaign_id=? AND device_uid=?''', (bitmap, campaign_id, uid))
    _job_update(conn, campaign_id, uid, 'confirmed', confirmed_at)
    if selected:
        conn.execute('''UPDATE firmware_campaign_targets SET state='confirmed',received_map=?,updated_at=?
            WHERE campaign_id=? AND device_uid=? AND state!='confirmed' ''',
            (bitmap, confirmed_at, campaign_id, uid))


def _reconcile_lora_boot_report(conn, campaign, task, now):
    cid, uid, origin = campaign['campaign_id'], task['device_uid'], task['origin']
    evidence = conn.execute('''SELECT b.id,b.created_ts,i.image_size,r.report_id,e.ts,p.report_id,p.payload,p.received_at
        FROM firmware_campaign_jobs j JOIN fw_bcast b ON b.id=j.bcast_id
        JOIN firmware_campaign_images i ON i.image_id=b.sha256
        JOIN fw_report r ON r.origin=b.target AND r.xfer=b.xfer AND r.sha256=b.sha256
        JOIN fw_event e ON e.bcast_id=b.id AND e.origin=r.origin AND e.report_id=r.report_id
                       AND e.source='node' AND e.kind='report' AND e.phase=4 AND e.cause=0
        JOIN identity_bindings a ON a.origin=b.target AND a.uid=j.device_uid AND a.conflict=0
        JOIN node_catalog k ON k.origin_id=a.origin AND k.fw_version=i.version
                           AND json_extract(k.catalog_json,'$.device_uid')=a.uid
                           AND json_extract(k.catalog_json,'$.boot_id')=a.boot
        LEFT JOIN firmware_network_reports p USING(campaign_id,device_uid)
        WHERE j.campaign_id=? AND j.device_uid=? AND b.target=? AND b.xfer=? AND b.sha256=?
          AND b.state='done' AND r.phase=4 AND r.cause=0 AND r.missing=0 AND r.total=0
          AND e.ts>=MAX(b.created_ts,a.first_seen) AND e.ts<=?''',
        (cid, uid, origin, task['xfer'], campaign['image_id'], now)).fetchone()
    if not evidence or binding(conn, origin) != uid:
        return False
    bid, created_at, image_size, report_id, confirmed_at, network_id, network_payload, network_at = evidence
    if network_id is not None and not 0 < ((report_id - network_id) & 0xffffffff) < 0x80000000:
        return False
    count = FragmentLayout(image_size).count
    bitmap = ((1 << count)-1).to_bytes((count+7)//8, 'little')
    if not task['verified'] or task['bitmap'] != bitmap:
        return False
    command = struct.pack('<I', task['xfer']) + bytes.fromhex(campaign['image_id'])
    accepted = conn.execute('''SELECT 1 FROM firmware_network_requests
        WHERE campaign_id=? AND device_uid=? AND op=? AND state='accepted' AND attempts>0
            AND body=? AND sent_at BETWEEN ? AND ? LIMIT 1''',
        (cid, uid, wire.INSTALL, command, created_at, confirmed_at)).fetchone()
    # Si caducó la orden, se conserva su transición previa al aviso de arranque del Atom.
    if not accepted and not (network_payload and network_payload[9:11] == b'\x04\x05'
                             and conn.execute('''SELECT 1 FROM fw_event WHERE bcast_id=?
        AND source='gateway' AND kind='installing' AND ts>=? AND ts<? LIMIT 1''',
        (bid, created_at, network_at)).fetchone() and network_at < confirmed_at):
        return False
    firmware_incidents.report(conn, cid, uid, 4, 0, confirmed_at)
    _confirm_boot(conn, cid, uid, bitmap, confirmed_at, True)
    LOG.info('event=firmware_campaign.lora_boot_report_reconciled campaign_id=%s device_uid=%s report_id=%d',
             cid, uid, report_id)
    return True


def reconcile(conn, directory, now):
    from firmware_schedule import agenda, instant, notice, stop_jobs
    for campaign in _rows(conn, 'SELECT * FROM firmware_campaigns WHERE deployment_uid=?', (deployment_uid(conn),)):
        cid = campaign['campaign_id']
        timing = agenda(json.loads(campaign['settings_json']), now)
        window = timing['active_window'] if campaign['state']=='scheduled' else None
        can_receive = bool(window)
        if window and json.loads(campaign['settings_json'])['radio_mode']=='firmware_only':
            members = conn.execute('SELECT active_until,broken FROM firmware_network_members WHERE campaign_id=? AND window_number=?', (cid,window['number'])).fetchall()
            can_receive = bool(members) and all(until>now and not broken for until,broken in members)
        for task in _rows(conn, 'SELECT * FROM firmware_network_jobs WHERE campaign_id=? AND selected=1', (cid,)):
            state = task['state']
            if (state == 'installing' and campaign['state'] in ('scheduled', 'paused')
                    and _reconcile_lora_boot_report(conn, campaign, task, now)):
                continue
            if state=='receiving' and not can_receive:
                state = 'waiting_window'
            if binding(conn, task['origin']) != task['device_uid']:
                state = 'identity_blocked'
            conn.execute("UPDATE firmware_campaign_targets SET state=?,received_map=?,updated_at=? WHERE campaign_id=? AND device_uid=? AND state NOT IN ('confirmed','cancelled')", (state, task['bitmap'], now, cid, task['device_uid']))
        if campaign['state'] not in ('scheduled', 'paused'):
            continue
        remaining = conn.execute("SELECT COUNT(*) FROM firmware_campaign_targets WHERE campaign_id=? AND state!='confirmed'", (cid,)).fetchone()[0]
        last = conn.execute('SELECT MAX(updated_at) FROM firmware_campaign_targets WHERE campaign_id=?', (cid,)).fetchone()[0]
        outcome = 'completed' if not remaining and (not timing['ends_at'] or last < instant(timing['ends_at']).timestamp()) else 'expired' if timing['expired'] else None
        if outcome:
            conn.execute('UPDATE firmware_campaigns SET state=?,updated_at=? WHERE campaign_id=?', (outcome, now, cid))
            if outcome == 'expired':
                stop_jobs(conn, cid, now)
            notice(conn, cid, outcome, now)


def allowed(conn, bid, installing=False, now=None):
    now = time.time() if now is None else now
    tasks = _rows(conn, '''SELECT n.*,j.campaign_id AS cid,c.settings_json FROM firmware_network_jobs n JOIN firmware_campaign_jobs j
        ON j.campaign_id=n.campaign_id AND j.device_uid=n.device_uid JOIN firmware_campaigns c
        ON c.campaign_id=n.campaign_id WHERE j.bcast_id=?''', (bid,))
    if not tasks:
        return False
    task = tasks[0]
    window = campaign_window(conn, task['cid'], now)
    if not window or binding(conn, task['origin']) != task['device_uid']:
        return False
    if json.loads(task['settings_json'])['radio_mode']=='firmware_only':
        members=conn.execute('SELECT active_until,broken FROM firmware_network_members WHERE campaign_id=? AND window_number=?',(task['cid'],window['number'])).fetchall()
        if not members or any(broken or until<=now for until,broken in members):
            return False
    from firmware_schedule import instant
    return not installing or instant(window['end']).timestamp()-now >= 300
