"""Incidencias persistentes con recuperación y lectura independientes."""
import copy
from functools import cache
import hashlib
import json
import logging
import os
from pathlib import Path
import threading
import time
import uuid
import sqlite3
import firmware_attempts
from update_catalog import version_number
from assistant_identity import digest, original_prefix


UPDATE_NOTICE_PREFIX = 'software.update.'
LOG = logging.getLogger('modulinkr.web.supervision')


@cache
def supervision_copy():
    path = Path(__file__).parent / 'static/locales/supervision.es.json'
    return json.loads(path.read_text(encoding='utf-8'))


def notice(code, **values):
    return {'code': code, 'values': values}


def set_text(item, field, value):
    # Se conserva el texto del evento y se permite que el visor lo presente en otro idioma.
    if isinstance(value, dict) and 'code' in value and 'values' in value:
        item[field + '_message'] = value
        values = {k: str(v).replace('.', ',') if isinstance(v, float) else v for k, v in value['values'].items()}
        item[field] = supervision_copy()[value['code']].format(**values)
    else:
        item.pop(field + '_message', None)
        item[field] = value


def notification_visible(item, firmware_attempts, software_updates, viewer=None):
    if item['key'].startswith('configuration.'):
        if not viewer:
            return False
        permissions = viewer[2] if len(viewer) > 2 else ()
        return viewer[1] or ('nodes.configure' in permissions and (
            '.read.' not in item['key'] or 'readings.view' in permissions))
    if 'recipient' in item:
        scope, separator, _ = item['recipient'].partition(':')
        if not viewer or not separator or viewer[0].partition(':')[0] != scope:
            return False
        if not viewer[1] and item['recipient'] != viewer[0]:
            return False
        return item.get('receipts', {}).get(viewer[0]) != 'dismissed'
    return ((firmware_attempts or not item['key'].startswith('firmware.attempt.'))
            and (software_updates or not item['key'].startswith(UPDATE_NOTICE_PREFIX)))


class Notifications:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.data = dict(active={}, events=[], meta={})
        self.pending = {}
        self.storage_error = False
        self.identity_unavailable = False
        self.saved = None
        self.saved_essential = None
        self.saved_at = 0
        try:
            content = self.path.read_bytes()
            saved = json.loads(content)
            if isinstance(saved.get('active'), dict) and isinstance(saved.get('events'), list):
                self.data.update(saved)
                self._restore_recipients(content)
        except (OSError, ValueError, AttributeError):
            pass

    def _restore_recipients(self, content):
        meta = self.data['meta']
        previous = meta.get('unattributed_notifications')
        if not previous:
            previous = [item for item in self.data['events'] if 'recipient' in item and ':' not in item['recipient']]
            if not previous:
                return
            self.data['events'] = [item for item in self.data['events']
                                   if 'recipient' not in item or ':' in item['recipient']]
            meta['unattributed_notifications'] = previous
            meta['notification_source'] = hashlib.sha256(content).hexdigest()
            meta['notification_records'] = digest(json.dumps(previous, sort_keys=True))
        prefix = original_prefix('notifications', meta.get('notification_source'))
        if not prefix or digest(json.dumps(previous, sort_keys=True)) != meta.get('notification_records'):
            return
        for item in previous:
            item['recipient'] = prefix + item['recipient']
            item['receipts'] = {prefix + k: v for k, v in item.get('receipts', {}).items()}
        self.data['events'].extend(previous)
        self.data['events'].sort(key=lambda item: item['at'])
        for key in ('unattributed_notifications', 'notification_source', 'notification_records'):
            meta.pop(key)

    def save(self, now):
        cutoff = now - 30 * 86400
        active_ids = {entry['id'] for entry in self.data['active'].values()}
        protected = [e for e in self.data['events'] if e['id'] in active_ids]
        recent = [e for e in self.data['events'] if e['at'] >= cutoff and e['id'] not in active_ids]
        remaining = max(0, 5000-len(protected))
        self.data['events'] = sorted(protected + (recent[-remaining:] if remaining else []), key=lambda e:e['at'])
        tmp = self.path.with_suffix('.tmp')
        durable = copy.deepcopy(self.data)
        for entry in durable['active'].values():
            entry.pop('checked_at', None)
        serialized = json.dumps(durable, ensure_ascii=False, sort_keys=True)
        if serialized == self.saved and not self.storage_error:
            return
        essential = [(e['id'], e['read'], e.get('dismissed', False), e.get('kind'), e.get('severity'), e.get('receipts'))
                     for e in durable['events']]
        if essential == self.saved_essential and now - self.saved_at < 30 and not self.storage_error:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tmp.open('w', encoding='utf-8') as stream:
                os.chmod(tmp, 0o600)
                stream.write(serialized)
            os.replace(tmp, self.path)
            self.saved = serialized
            self.saved_essential = essential
            self.saved_at = now
            self.storage_error = False
        except OSError:
            self.storage_error = True

    def event(self, key, title, detail, severity, href, now, kind='event', episode=None):
        item = dict(id=uuid.uuid4().hex, key=key,
                    severity=severity, href=href, at=now, read=False, kind=kind,
                    episode=episode or uuid.uuid4().hex)
        set_text(item, 'title', title)
        set_text(item, 'detail', detail)
        self.data['events'].append(item)
        return item

    def available_updates(self, rows, now=None):
        now = time.time() if now is None else now
        copy = json.loads((Path(__file__).parent / 'static/locales/update-notifications.es.json').read_text(encoding='utf-8'))
        with self.lock:
            changed = False
            for row in rows:
                if not row['newer']:
                    continue
                component, version = row['component'], row['available']
                key = UPDATE_NOTICE_PREFIX + component
                previous = version_number(self.data['meta'].get(key))
                if previous is not None and version_number(version) <= previous:
                    continue
                title = copy['availableTitle'].format(component=copy['components'][component])
                detail = copy['availableDetail'].format(version=version)
                event = self.event(key, title, detail, 'info', '#/configuracion/actualizaciones', now)
                event['title_message'] = notice('availableUpdate', component=component)
                event['detail_message'] = notice('availableVersion', version=version)
                self.data['meta'][key] = version
                changed = True
            if changed:
                self.save(now)

    def observe(self, key, condition, title, detail, severity, href, now,
                recovered=None, delay=0):
        if condition is None:
            self.pending.pop(key, None)
            if key in self.data['active']:
                self.data['active'][key]['observable'] = False
            return
        current = self.data['active'].get(key)
        if condition:
            if current and current['severity'] == severity:
                set_text(current, 'detail', detail)
                current.update(checked_at=now, observable=True)
                return
            since, candidate = self.pending.get(key, (now, severity))
            if candidate != severity:
                since = now
            self.pending[key] = (since, severity)
            if now - since < delay:
                if current:
                    current.update(checked_at=now, observable=True)
                return
            if current is None or current['severity'] != severity:
                item = self.event(key, title, detail, severity, href, now, 'opened',
                                  current['episode'] if current else None)
                item['started_at'] = current.get('started_at', current['at']) if current else now
                self.data['active'][key] = copy.deepcopy(item)
                self.data['active'][key]['observable'] = True
        else:
            self.pending.pop(key, None)
            if current:
                # El detalle de la alarma inicial no describe la recuperación.
                resolved_detail = notice('resolvedDetail') if isinstance(detail, dict) and title else detail
                self.event(key, recovered or notice('resolved'), resolved_detail, 'recovery', href,
                           now, 'resolved', current['episode'])['duration_s'] = max(0, now - current.get('started_at', current['at']))
                del self.data['active'][key]

    def disk(self, key, disk, href, now):
        if not disk or disk.get('current') is False or not 0 <= now - disk.get('checked_at', 0) <= 90:
            return
        value = disk['percent']
        current = self.data['active'].get(key, {})
        critical = value >= (85 if current.get('severity') == 'critical' else 90)
        warning = value >= (75 if current else 80)
        self.observe(key, warning, notice('serverSpace' if key == 'disk.cloud' else 'gatewaySpace'),
                     notice('spaceDetail', used=value, free=round(disk['free']/1024**3, 1)),
                     'critical' if critical else 'warning', href, now,
                     notice('spaceRestored'), delay=30)

    def network(self, snapshot, now):
        state = snapshot['state']
        service = state.get('service_online')
        self.observe('gateway.service', None if service is None else not service,
                     notice('service'), notice('serviceDetail'),
                     'critical', '#/configuracion/sistema', now, notice('serviceRestored'), delay=4)
        if service is not True:
            return
        radio_down = 'gateway.radio' in self.data['active']
        link = state.get('lora_link')
        self.observe('gateway.radio', None if link is None else not link,
                     notice('radio'), notice('radioDetail'),
                     'warning', '#/configuracion/radio', now, notice('radioRestored'), delay=4)
        if radio_down != ('gateway.radio' in self.data['active']):
            if radio_down:
                LOG.info('event=gateway.radio_recovered')
            else:
                LOG.warning('event=gateway.radio_unavailable')
        if state.get('mqtt_enabled'):
            self.observe('gateway.mqtt', not state.get('mqtt_connected'),
                         notice('mqtt'), notice('mqttDetail'),
                         'warning', '#/configuracion/mqtt', now, notice('mqttRestored'), delay=15)
        latest = {n['origin']: n for n in snapshot.get('latest', {}).get('nodes', [])}
        for node in state.get('nodes', []):
            origin = node['origin']
            name = node.get('name') or supervision_copy()['node'].format(origin=origin)
            href = '#/red'
            if node.get('fw_session') or node.get('fw_state') or node.get('maintenance'):
                continue
            routes = [r for r in node.get('observed_routes', [])
                      if r['until'] > now and 0 < r.get('captured_ts', 0) <= now]
            lora = [r for r in routes if r['source'] == 'lora']
            cell = [r for r in routes if r['source'] == 'nbiot']
            route_key = f'node.{origin}.route'
            mode_key = f'node.{origin}.delivery'
            previous_mode = self.data['meta'].get(mode_key)
            mode = 'both' if cell and lora else 'cellular' if cell else 'lora' if lora else None
            capture = max((r['captured_ts'] for r in routes), default=0)
            if mode and previous_mode and capture > previous_mode['capture']:
                if mode in ('cellular', 'both') and previous_mode['mode'] == 'lora' and node.get('lora_route_online'):
                    self.event(mode_key, notice('cell', name=name),
                               notice('bothRoutes'),
                               'info', href, now)
                elif mode == 'lora' and previous_mode['mode'] in ('cellular', 'both') and route_key not in self.data['active']:
                    self.event(mode_key, notice('lora', name=name),
                               notice('loraSample'), 'recovery', href, now)
            if mode:
                self.data['meta'][mode_key] = dict(mode=mode, capture=capture)
            if cell and not node.get('lora_route_online'):
                capture = max(r['captured_ts'] for r in cell)
                self.data['meta'][route_key] = capture
                self.observe(route_key, True, notice('backup', name=name),
                             notice('cellSample'), 'warning', href, now,
                             notice('loraRestored', name=name))
            elif lora and max(r['captured_ts'] for r in lora) > self.data['meta'].get(route_key, 0):
                self.observe(route_key, False, '', notice('loraSampleShort'), 'warning', href,
                             now, notice('loraRestored', name=name))
            observable = state.get('lora_link') is True and (state.get('mqtt_connected') is True or not state.get('mqtt_enabled'))
            available = node.get('lora_route_online') or node.get('delivery_online')
            self.observe(f'node.{origin}.offline', False if available else True if observable else None,
                         notice('offline', name=name), notice('offlineDetail'),
                         'warning', href, now, notice('online', name=name), delay=4)
            data = latest.get(origin)
            if data and available:
                captured = data.get('captured_ts', data.get('t_last', 0))
                fresh = 0 < captured <= now and now - captured <= node.get('datos_s', 300)
                self.observe(f'node.{origin}.data', not fresh if observable else None,
                             notice('stale', name=name), notice('staleDetail'),
                             'warning', href, now, notice('fresh', name=name), delay=15)
                self.observe(f'node.{origin}.modbus', any(c.get('st_code') for c in data.get('channels', [])) if fresh else None,
                             notice('modbus', name=name), notice('modbusDetail'),
                             'warning', href, now, notice('modbusRestored', name=name), delay=30)

    def firmware_attempts(self, conn, now):
        rows = firmware_attempts.failures(conn, since=now - 30 * 86400)
        if not rows:
            return
        copy = firmware_attempts.catalog()
        phases = copy['phases']
        for row in reversed(rows):
            identifier = row['attempt_id']
            marker = 'firmware.attempt.' + identifier
            if self.data['meta'].get(marker):
                continue
            reason = copy['reasons'].get(row['reason'], copy['reasons']['unknown_failure'])
            target = (copy['campaign'] if row['channel'] == 'campaign' else row['node_name']
                      or (copy['nodeNumber'].format(origin=row['origin']) if row['origin'] < 255 else copy['usbNode']))
            title = copy['notificationTitle'].format(reason=reason['title'])
            detail = copy['notificationDetail'].format(
                target=target, phase=phases.get(row['phase'], phases['unknown']), detail=reason['detail'])
            href = f"#/configuracion/nodo/firmware?channel={row['channel']}&attempt={identifier}"
            severity = 'warning' if row['phase'] == 'preparation' else 'critical'
            event = self.event(marker, title, detail, severity, href, row['at'], episode=identifier)
            event['title_message'] = notice('attemptTitle', reason=row['reason'])
            event['detail_message'] = notice('attemptDetail', reason=row['reason'], phase=row['phase'],
                                             channel=row['channel'], origin=row['origin'], name=row['node_name'] or '')
            event['id'] = identifier
            self.data['meta'][marker] = True

    def operations(self, conn, now):
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'node_configuration_requests' in tables:
            from mesh_config import configuration_result
            # Una operación sin respuesta puede recibir su comprobante después de la notificación.
            tracking = self.data['meta'].get('configuration', {})
            position = tracking.get('position', 0)
            markers = tracking.get('watch', {})
            recent = {}
            rows = conn.execute("""SELECT rowid,request_id,kind,job_id FROM node_configuration_requests
                WHERE rowid>? OR request_id IN (SELECT key FROM json_each(?)) ORDER BY rowid""",
                (position, json.dumps(markers)))
            for index, request, table, identifier in rows:
                position = max(position, index)
                result = configuration_result(conn, table, identifier, now)
                if not result or result['outcome'] == 'cancelled':
                    continue
                if result['viva']:
                    recent[request] = markers.get(request)
                    continue
                operation = 'read' if table == 'config_read' else 'write'
                base = f"configuration.{result['origin']}.{operation}.{identifier}"
                outcome = result['outcome']
                if operation == 'write' and outcome in ('unconfirmed', 'rejected') and conn.execute(
                        "SELECT 1 FROM node_remote_backup_work WHERE push_id=? AND state IN ('waiting','unknown','pending','usb_required')",
                        (identifier,)).fetchone():
                    recent[request] = outcome
                if markers.get(request) == outcome:
                    continue
                route = result['transport'] if result['transport'] in ('lora', 'nbiot') else 'network'
                key = f"{base}.{route}.{outcome}.{result['code'] or 'ok'}"
                severity = 'info' if outcome in ('applied', 'received') else 'warning'
                self.event(key, 'ModuLinkr', {'lora': 'LoRa', 'nbiot': 'NB-IoT'}.get(route, ''),
                           severity, '#/configuracion/nodos', result['updated_ts'] or result['created_ts'],
                           episode=base)
            self.data['meta']['configuration'] = dict(position=position, watch=recent)
        if 'firmware_campaign_deletions' in tables and 'identity_bindings' in tables:
            for key, active in tuple(self.data['active'].items()):
                if not key.startswith('firmware.incident.'):
                    continue
                _, separator, campaign_id = active.get('href', '').partition('?campaign=')
                if not separator:
                    continue
                deleted = conn.execute('''SELECT d.deleted_at FROM firmware_campaign_deletions d
                    JOIN identity_bindings b ON b.origin=255 AND b.uid=d.deployment_uid AND b.conflict=0
                    WHERE d.campaign_id=?''', (campaign_id,)).fetchone()
                if deleted:
                    item = next((entry for entry in self.data['events'] if entry['id'] == active['id']), None)
                    if item:
                        item.update(kind='resolved', severity='info', resolved_at=deleted[0])
                    del self.data['active'][key]
        if 'firmware_campaign_incidents' in tables:
            catalog = json.loads((Path(__file__).parent / 'static/locales/firmware-incidents.es.json').read_text())
            for row in conn.execute('''SELECT i.incident_id,i.campaign_id,i.origin,i.node_name,i.code,i.phase,
                    i.severity,i.first_seen,i.resolved_at,i.resolution FROM firmware_campaign_incidents i
                    JOIN firmware_campaigns c ON c.campaign_id=i.campaign_id
                    JOIN identity_bindings b ON b.origin=255 AND b.uid=c.deployment_uid AND b.conflict=0
                    ORDER BY i.first_seen,i.incident_id'''):
                identifier, cid, origin, name, code, phase, severity, at, resolved, resolution = row
                marker = 'firmware.incident.' + identifier
                href = '#/configuracion/nodo/firmware?campaign=' + cid
                reason = catalog['reasons'].get(code) or firmware_attempts.catalog()['reasons'].get(code, catalog['reasons']['unknown_failure'])
                title = catalog['fields']['notificationTitle'].format(reason=reason['title'])
                detail = catalog['fields']['notificationDetail'].format(
                    node=name or (catalog['fields']['gateway'] if origin == 255 else f"{catalog['fields']['node']} {origin}"),
                    phase=catalog['phases'].get(phase, catalog['phases']['preparation']), detail=reason['detail'])
                if not self.data['meta'].get(marker):
                    item = self.event(marker, title, detail, 'warning' if severity == 'warning' else 'critical', href, at,
                                      'opened', identifier)
                    item['title_message'] = notice('incidentTitle', reason=code)
                    item['detail_message'] = notice('incidentDetail', reason=code, phase=phase,
                                                    origin=origin, name=name or '')
                    item['id'] = identifier
                    self.data['active'][marker] = copy.deepcopy(item)
                    self.data['meta'][marker] = True
                if marker in self.data['active']:
                    self.data['active'][marker]['observable'] = True
                    if resolved is not None:
                        item = next((entry for entry in self.data['events'] if entry['id'] == identifier),None)
                        if item:
                            item.update(kind='resolved',severity='recovery' if resolution == 'recovered' else 'info',resolved_at=resolved)
                            if resolution != 'recovered':
                                item['title'] = catalog['fields']['closureTitle'] + ': ' + reason['title']
                                item['title_message'] = notice('incidentClosed', reason=code)
                        del self.data['active'][marker]
        self.firmware_attempts(conn, now)
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='firmware_campaign_notices'").fetchone():
            catalog = json.loads((Path(__file__).parent / 'static/locales/firmware-campaigns.es.json').read_text())
            for notice_id, campaign_id, code, at, confirmed, total in conn.execute('SELECT notice_id,campaign_id,code,created_at,confirmed,total FROM firmware_campaign_notices ORDER BY created_at'):
                if 'firmware_campaign_incidents' in tables and code in ('expired','radio_reservation_lost') and conn.execute(
                        'SELECT 1 FROM firmware_campaign_incidents WHERE campaign_id=? AND code=?',
                        (campaign_id, 'deadline_reached' if code == 'expired' else 'reservation_lost')).fetchone():
                    continue
                marker = 'firmware.campaign.' + notice_id
                if not self.data['meta'].get(marker):
                    item = self.event(marker, catalog[code], catalog['result'].format(confirmed=confirmed, total=total),
                                      'info' if code == 'completed' else 'warning', '#/configuracion/nodo/firmware?campaign=' + campaign_id, at)
                    item['title_message'] = notice('campaignTitle', result=code)
                    item['detail_message'] = notice('campaignResult', confirmed=confirmed, total=total)
                    item['id'] = notice_id
                    self.data['meta'][marker] = True
        for table, failures, label, href in (
                ('fw_bcast', ('failed',), notice('firmware'), '#/configuracion/nodo/firmware'),
                ('modbus_commands', ('unconfirmed', 'expired'), notice('command'), '#/red'),
                ('node_maintenance', ('failed', 'unconfirmed', 'timeout'), notice('maintenance'), '#/configuracion/mantenimiento')):
            if table not in tables:
                continue
            exclude = " WHERE id NOT IN (SELECT bcast_id FROM firmware_campaign_jobs)" if table == 'fw_bcast' and 'firmware_campaign_jobs' in tables else ''
            rows = conn.execute(f'SELECT id,state FROM {table}{exclude} ORDER BY id DESC LIMIT 200').fetchall()
            marker = 'ops.' + table
            old = self.data['meta'].get(marker)
            new = {str(r[0]): r[1] for r in rows}
            if old is not None:
                for request, status in new.items():
                    if status in failures and old.get(request) != status:
                        self.event(f'{table}.{request}', label, notice(status, request=request),
                                   'warning', href, now)
            self.data['meta'][marker] = new

    def update(self, local, cloud, snapshot=None, conn=None, now=None):
        now = time.time() if now is None else now
        with self.lock:
            obsolete=lambda key: key=='identity.legacy_pending.0' or key.startswith('identity.unverified.')
            for key in list(self.data['active']):
                if obsolete(key): self.data['active'].pop(key,None)
            for key in list(self.pending):
                if obsolete(key): self.pending.pop(key,None)
            self.data['events']=[item for item in self.data['events'] if not obsolete(item.get('key',''))]
            for item in self.data['active'].values():
                item['observable'] = False
            if snapshot:
                self.network(snapshot, now)
            else:
                self.observe('gateway.observation', True, notice('local'),
                             notice('localDetail'), 'warning', '#/configuracion/sistema', now, delay=4)
            if snapshot:
                self.observe('gateway.observation', False, '', '', 'warning', '#/red', now,
                             notice('localRestored'))
            self.disk('disk.gateway', local.get('disk'), '#/configuracion/sistema', now)
            buf = local.get('buffer')
            if buf:
                ratio = buf['pending'] / buf['capacity'] if (buf.get('capacity') or 0) > 0 else 0
                self.observe('buffer.pending', ratio >= (0.75 if 'buffer.pending' in self.data['active'] else 0.8),
                             notice('queue'), notice('queueDetail', pending=buf['pending'], capacity=buf['capacity']),
                             'critical' if ratio >= 0.9 else 'warning', '#/configuracion/sistema', now,
                             notice('queueRestored'), delay=30)
                dropped = buf.get('dropped')
                previous = self.data['meta'].get('dropped')
                if dropped is not None and previous is not None and dropped > previous:
                    self.event('buffer.loss', notice('dropped'),
                               notice('droppedDetail', count=dropped-previous),
                               'critical', '#/configuracion/sistema', now)
                if dropped is not None:
                    self.data['meta']['dropped'] = dropped
            if cloud.get('configured'):
                connection = cloud.get('connected')
                self.observe('cloud.database', None if connection is None else not connection, notice('history'),
                             notice('historyDetail'), 'warning', '#/configuracion/bd', now,
                             notice('historyRestored'), delay=15)
                if cloud.get('connected') and cloud.get('current'):
                    self.disk('disk.cloud', cloud.get('disk'), '#/configuracion/bd', now)
                    consumer = cloud.get('consumer') if cloud.get('consumer_current', True) else None
                    self.observe('cloud.monitor', bool(cloud.get('monitor_error')),
                                 notice('monitor'), notice('monitorDetail'),
                                 'warning', '#/configuracion/bd', now, notice('monitorRestored'), delay=30)
                    self.observe('cloud.write', consumer.get('write_error') if consumer else None,
                                 notice('storage'), notice('storageDetail'),
                                 'critical', '#/configuracion/bd', now, notice('storageRestored'))
                    cloud_keys={f"cloud.identity.{c['kind']}.{c['origin']}" for c in cloud.get('identity_incidents',[])}
                    if 'identity_incidents' in cloud:
                        for key in list(self.data['active']):
                            if key.startswith('cloud.identity.') and key not in cloud_keys:
                                self.observe(key,False,'',notice('conflictDetail'),'critical','#/red',now,notice('conflictResolved'))
                    for conflict in cloud.get('identity_incidents',[]):
                        self.observe(f"cloud.identity.{conflict['kind']}.{conflict['origin']}",True,
                                     notice('serverConflict'),conflict['detail'],
                                     'critical','#/red',now)
                    quarantine = cloud.get('quarantine')
                    self.observe('cloud.quarantine', None if quarantine is None else quarantine > 0,
                                 notice('quarantine'), notice('quarantineDetail', count=quarantine),
                                 'warning', '#/configuracion/servidor/cuarentena', now,
                                 notice('quarantineRestored'), delay=30)
            if conn is not None:
                try:
                    conflicts=list(conn.execute('SELECT kind,origin,detail,active FROM identity_incidents'))
                    for kind,origin,detail,active in conflicts:
                        if kind in ('legacy_pending','unverified'): continue
                        title={'gateway_conflict':notice('gatewayConflict'),'node_conflict':notice('nodeConflict'),
                               'clock_rollback':notice('clock'),'catalog_missing':notice('catalogMissing'),
                               'catalog_mismatch':notice('catalogMismatch'),
                               'sample_conflict':notice('sampleConflict')}.get(kind,notice('unverified'))
                        self.observe(f'identity.{kind}.{origin}',bool(active),title,detail,
                                     'warning' if kind in ('unverified','clock_rollback','catalog_missing') else 'critical','#/red',now,
                                     notice('resolvedByUser') if kind in ('node_conflict','gateway_conflict') else notice('verified'))
                except (sqlite3.Error, ValueError, TypeError, KeyError) as error:
                    if not self.identity_unavailable:
                        LOG.warning('event=identity_incidents.read_failed source=gateway_buffer reason=%s retry=next_update',
                                    type(error).__name__)
                    self.identity_unavailable = True
                else:
                    if self.identity_unavailable:
                        LOG.info('event=identity_incidents.recovered source=gateway_buffer')
                    self.identity_unavailable = False
                try:
                    self.operations(conn, now)
                    self.firmware_storage(False,now)
                except sqlite3.Error:
                    self.firmware_storage(True,now)
            self.save(now)

    def firmware_storage(self, failed, now):
        catalog = json.loads((Path(__file__).parent / 'static/locales/firmware-incidents.es.json').read_text())['fields']
        with self.lock:
            self.observe('firmware.storage',failed,catalog['storageUnavailable'],catalog['storageDetail'],
                         'warning','#/configuracion/nodo/firmware',now,catalog['storageRecovered'])
            self.save(now)

    def read(self, ids=None, *, firmware_attempts=False, software_updates=False, viewer=None):
        with self.lock:
            for item in self.data['events']:
                if notification_visible(item, firmware_attempts, software_updates, viewer) and (ids is None or item['id'] in ids):
                    if 'recipient' in item:
                        item['receipts'][viewer[0]] = 'read'
                    else:
                        item['read'] = True
            for item in self.data['active'].values():
                if ids is None or item['id'] in ids:
                    item['read'] = True
            self.save(time.time())

    def clear_read(self, *, firmware_attempts=False, software_updates=False, viewer=None):
        # La bandeja es una vista del registro. La supervisión sigue usando el episodio original.
        with self.lock:
            eligible = [event for event in self.data['events']
                        if not event.get('dismissed')
                        and notification_visible(event, firmware_attempts, software_updates, viewer)
                        and (event['read'] or (viewer and event.get('receipts', {}).get(viewer[0]) == 'read'))]
            if not eligible:
                return
            previous = copy.deepcopy(self.data)
            for event in eligible:
                if 'recipient' in event:
                    event['receipts'][viewer[0]] = 'dismissed'
                else:
                    event['dismissed'] = True
            self.data['meta']['inbox_revision'] = uuid.uuid4().hex
            self.save(time.time())
            if self.storage_error:
                self.data = previous
                raise OSError('notification_clear_failed')

    def snapshot(self, offset=0, limit=50, *, firmware_attempts=False, software_updates=False, viewer=None):
        with self.lock:
            result = copy.deepcopy(self.data)
            result['active'] = list(result['active'].values())
            result['events'] = [item for item in reversed(result['events'])
                                if not item.get('dismissed') and notification_visible(item, firmware_attempts, software_updates, viewer)]
            for item in result['events']:
                if 'recipient' in item:
                    item.pop('recipient')
                    item['read'] = item.pop('receipts').get(viewer[0]) == 'read'
            result['inbox_revision'] = result['meta'].get('inbox_revision', '')
            result['unread'] = sum(not e['read'] for e in result['events'])
            result['critical'] = any(e['severity'] == 'critical' for e in result['active']) or any(
                e['severity'] == 'critical' and not e['read'] for e in result['events'])
            result['storage_error'] = self.storage_error
            result['event_count'] = len(result['events'])
            result['offset'] = offset
            result['events'] = result['events'][offset:offset+limit]
            result.pop('meta', None)
            return result
