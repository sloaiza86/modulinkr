"""Respuestas locales para recorrer la GUI sin servicios ni equipos externos."""
from collections import Counter
from copy import deepcopy
from datetime import date
from itertools import count
from threading import Lock
import time
from uuid import uuid4
from zoneinfo import ZoneInfo

from firmware_campaigns import FragmentLayout
from firmware_schedule import agenda, instant, local_boundary, window
from modbus_raw import catalog_revision, crc16, parse_hex, validate_request
from gui_v2_review_data import review_devices
from server.api.alarm_message import preview_alarm_message
from server.api.external_mqtt import assign_paths, available_id, client_routes


CAMPAIGN_PATH = '/api/firmware/campaigns'
NODE_IMAGE = dict(available=True, version='0.0.145+fixture', image_id='c'*64, image_size=65536,
                  release_notes=['Paquete simulado para la revisión local.'])
RECEPTION_SECONDS = 12
VERIFICATION_SECONDS = 7
INSTALLATION_SECONDS = 8
REVIEW_RECIPIENTS = (
    ('ana.marin', 'Ana Belén Marín'),
    ('bruno.rivas', 'Bruno Rivas'),
    ('carmen.soler', 'Carmen Soler'),
    ('diego.munoz', 'Diego Muñoz'),
    ('elena.campos', 'Elena Campos'),
    ('fabio.navarro', 'Fabio Navarro'),
    ('gloria.paredes', 'Gloria Paredes'),
    ('hugo.molina', 'Hugo Molina'),
    ('irene.acosta', 'Irene Acosta'),
    ('javier.ortiz', 'Javier Ortiz'),
    ('laura.benitez', 'Laura Benítez'),
    ('marcos.vidal', 'Marcos Vidal'),
    ('natalia.leon', 'Natalia León'),
    ('oscar.torres', 'Óscar Torres'),
    ('paula.salas', 'Paula Salas'),
    ('raul.ponce', 'Raúl Ponce'),
    ('sara.cabrera', 'Sara Cabrera'),
    ('tomas.vega', 'Tomás Vega'),
    ('valeria.cano', 'Valeria Cano'),
)
REVIEW_THRESHOLDS = (
    ('Humedad alta en laboratorio', 7, 'humidity', 'measurement_high', 65, 3),
    ('Viento fuerte en la estación', 8, 'wind', 'measurement_high', 10, 1),
    ('Presión atmosférica baja', 8, 'pressure', 'measurement_low', 1005, 2),
    ('Nivel bajo en el depósito', 9, 'water', 'measurement_low', 40, 5),
    ('Caudal bajo en el depósito', 9, 'flow', 'measurement_low', 6, 1),
    ('Potencia alta en el contador', 10, 'power', 'measurement_high', 10, 1),
    ('Tensión baja en el contador', 10, 'voltage', 'measurement_low', 224, 2),
    ('Suelo seco en el invernadero', 11, 'soil', 'measurement_low', 30, 3),
    ('Conductividad alta en el riego', 11, 'conductivity', 'measurement_high', 850, 30),
    ('Presión baja en la bomba', 12, 'pressure', 'measurement_low', 3.2, 0.3),
    ('Velocidad alta en el motor', 12, 'speed', 'measurement_high', 1520, 20),
    ('Aceleración alta en el supernodo', 23, 'accel_y', 'measurement_high', 0.9, 0.05),
)
REVIEW_ALARM_RECOVERY = {
    'measurement_high': 'measurement_in_range',
    'measurement_low': 'measurement_in_range',
    'measurement_missing': 'measurement_received',
    'node_offline': 'node_online',
    'modbus_failure': 'modbus_recovered',
    'gateway_offline': 'gateway_observed',
    'infrastructure_failure': 'infrastructure_healthy',
    'firmware_failure': 'firmware_incident_closed',
}
REVIEW_DELIVERY_REASONS = {
    'failed': 'smtp_delivery_rejected',
    'unconfirmed': 'smtp_delivery_unconfirmed',
    'unconfigured': 'smtp_not_configured',
    'skipped': 'alarm_open_not_accepted',
}


def review_alarm_rules(initial_rule, node_uids, channels, recipients):
    channel_ids = {(channel['device_uid'], channel['read_id']): channel['channel_id'] for channel in channels}
    specifications = [
        (name, dict(kind=kind, device_uid=node_uids[origin], channel_id=channel_ids[node_uids[origin], read_id],
                    threshold=threshold, hysteresis=margin))
        for name, origin, read_id, kind, threshold, margin in REVIEW_THRESHOLDS
    ]
    specifications.extend((
        ('Temperatura sin datos en laboratorio', dict(kind='measurement_missing', device_uid=node_uids[7],
             channel_id=channel_ids[node_uids[7], 'temp'], after_seconds=600)),
        ('Estación meteorológica sin conexión', dict(kind='node_offline', device_uid=node_uids[8], after_seconds=300)),
        ('Depósito de agua sin conexión', dict(kind='node_offline', device_uid=node_uids[9], after_seconds=180)),
        ('Fallo Modbus en la bomba', dict(kind='modbus_failure', device_uid=node_uids[12])),
        ('Gateway sin comunicación', dict(kind='gateway_offline', after_seconds=900)),
        ('Fallo de MQTT en el Gateway', dict(kind='infrastructure_failure', component='gateway_mqtt')),
        ('Fallo de actualización del supernodo', dict(kind='firmware_failure', device_uid=node_uids[23])),
    ))
    rules = [initial_rule]
    for index, (name, condition) in enumerate(specifications, start=1):
        first_recipient = index % len(recipients)
        recipient_indices = (first_recipient, (first_recipient + 1) % len(recipients)) if index % 3 == 0 else (first_recipient,)
        rules.append(dict(id=f'{index + 256:032x}', revision=1, name=name, enabled=index % 5 != 0,
                          condition=condition, pending_seconds=(0, 30, 60, 120)[index % 4],
                          recipient_ids=[recipients[item]['id'] for item in recipient_indices],
                          notify_recovery=index % 4 != 0))
    return {rule['id']: rule for rule in rules}


def review_alarm_history(rules, now):
    history = []
    for index in range(50):
        rule = rules[index % len(rules)]
        condition = rule['condition']
        kind = condition['kind']
        closed_at = now - 900 - index * 13 * 3600
        opened_at = closed_at - (index % 11 + 2) * 60
        close_reason = 'rule_changed' if index % 11 == 10 else 'recovered'
        transitions = [('opened', opened_at)]
        if close_reason == 'recovered' and rule['notify_recovery']:
            transitions.append(('recovered', closed_at))
        deliveries = []
        opening_states = {}
        for transition, occurred_at in transitions:
            for recipient_index, recipient_id in enumerate(rule['recipient_ids']):
                status_index = (index + recipient_index) % 12
                state = {2: 'failed', 6: 'unconfirmed', 9: 'unconfigured'}.get(status_index, 'accepted')
                if transition == 'opened':
                    opening_states[recipient_id] = state
                elif opening_states[recipient_id] != 'accepted':
                    state = 'skipped'
                deliveries.append(dict(recipient_id=recipient_id, transition=transition, state=state,
                                       reason=REVIEW_DELIVERY_REASONS.get(state), attempts=int(state != 'skipped'),
                                       updated_at=occurred_at + 5))
        value = None
        if 'threshold' in condition:
            margin = condition['hysteresis']
            direction = -1 if kind == 'measurement_high' else 1
            value = round(condition['threshold'] + direction * margin * (1 if close_reason == 'recovered' else -1), 3)
        delivery_counts = dict(Counter(item['state'] for item in deliveries))
        history.append(dict(id=f'{index + 512:032x}', rule_id=rule['id'], name=rule['name'], kind=kind,
                            condition=condition, opened_at=opened_at, closed_at=closed_at,
                            close_reason=close_reason, opening_reason='condition_met',
                            reason=REVIEW_ALARM_RECOVERY[kind] if close_reason == 'recovered' else 'condition_met',
                            observed_at=closed_at if close_reason == 'recovered' else opened_at,
                            value=value, delivery_statuses=sorted(delivery_counts), delivery_counts=delivery_counts,
                            deliveries=deliveries))
    return history


def alarm_summary(episode):
    return {key: value for key, value in episode.items() if key != 'deliveries'}


def raw_node(node):
    functions = {'read_coils': 1, 'read_discrete_inputs': 2, 'read_holding_registers': 3, 'read_input_registers': 4}
    devices = deepcopy(review_devices(node['origin']))
    for index, device in enumerate(devices):
        for entry in device['reads']:
            entry['function'] = functions[entry['function']]
        for entry in device['reads'] + device['writes']:
            entry['device'] = index
            entry.setdefault('count', 1)
    raw = dict(signature=1234, devices=devices)
    revision = catalog_revision(dict(device_uid=node['device_uid'], raw_modbus=raw))
    return dict(node_id=node['origin'], device_uid=node['device_uid'], name=node['name'],
                catalog_revision=revision, unavailable=None, **raw)


def review_integrations(nodes):
    points = [dict(key=f"{node['device_uid']}:{direction}:{index}:{entry['id']}", direction=direction,
                   origin=node['origin'], node_name=node['name'], device_name=device['name'], device=index,
                   entry_id=entry['id'], name=entry['name'], unit=entry.get('unit', ''))
              for node in nodes for index, device in enumerate(review_devices(node['origin']))
              for direction in ('read', 'write') for entry in device[direction+'s']]
    mqtt_points = [dict(p, key=f'{i:032x}') for i, p in enumerate(points, 1)]
    for point in mqtt_points:
        if point['direction'] == 'write':
            point['example_value'] = True if point['entry_id'] == 'fan_cmd' else 0
    return {
        'mcp': dict(installed=True, available=True, configured=True, enabled=False, resource='https://server.example.test/mcp',
                    issuer='https://identity.example.test/realms/modulinkr', clients=[],
                    points=[dict(p, key=f'{index:032x}') for index, p in enumerate(points, 1)]),
        'mqtt': dict(installed=True, available=True, enabled=False, connected=False, host='mqtt.example.test',
                     port=8885, clients=[], points=mqtt_points),
        'database': dict(available=True, enabled=True, host='api.example.test', port=2222, clients=[],
                         username='modulinkr-query', database='modulinkr', schema='ml_ffffffffffff',
                         host_key='SHA256:' + 'A'*43, views=['measurements', 'catalog', 'events', 'alarms']),
    }


class ReviewSimulation:
    def __init__(self, nodes, catalog):
        self.nodes = nodes
        self.inactive = {}
        self.clock = dict(available=True, synchronized=True, server='')
        self.trace_until = dict.fromkeys(('gateway', 'web', 'bacnet', 'wifi', 'api', 'consumer', 'monitor', 'alarms'))
        self.integrations = review_integrations(nodes)
        self.mqtt_users = set()
        self.proxy = dict(revision=0, mode='direct', host='', port=None, username='', password_configured=False, bypass=[])
        self.smtp = dict(revision=0, state='configured', settings=dict(
            host='smtp.example.invalid', port=587, security='starttls', sender_address='laboratorio@example.invalid',
            sender_name='ModuLinkr de laboratorio', username='', password_configured=False))
        self.provider = dict(provider='openai', model='modelo-de-prueba', base_url='https://api.openai.com/v1',
                             available=False, credential_configured=False, connection_tested=False)
        node_uids = {node['origin']: node['device_uid'] for node in nodes}
        alarm_channels = [
            {**channel, 'device_uid': node_uids[entry['node_id']]}
            for entry in catalog if entry['node_id'] in node_uids
            for channel in entry['channels']
        ]
        recipients = [dict(id='review-operator', username='revision', name='Revisión de laboratorio')]
        recipients.extend(dict(id=f'review-recipient-{index:02d}', username=username, name=name)
                          for index, (username, name) in enumerate(REVIEW_RECIPIENTS, start=1))
        self.alarm_options = dict(nodes=nodes, channels=alarm_channels,
            components=['gateway_radio', 'gateway_mqtt'], certificates=['viewer_https', 'gateway_api'],
            resources=[f'{equipment}_{metric}' for equipment in ('gateway', 'server')
                       for metric in ('cpu', 'memory', 'storage')],
            recipients=recipients)
        alarm = dict(id='1'*32, revision=1, name='Temperatura alta en laboratorio', enabled=True,
                     condition=dict(kind='measurement_high', device_uid=nodes[0]['device_uid'],
                                    channel_id=81, threshold=26, hysteresis=1),
                     pending_seconds=30, recipient_ids=['review-operator'], notify_recovery=True)
        self.rules = review_alarm_rules(alarm, node_uids, alarm_channels, recipients)
        now = int(time.time())
        self.alarm_episode = dict(id='2'*32, rule_id=alarm['id'], name=alarm['name'],
                                  kind=alarm['condition']['kind'], condition=alarm['condition'],
                                  opened_at=now-360, closed_at=None, close_reason=None,
                                  opening_reason=None, reason=None, observed_at=now-15,
                                  value=28.4, delivery_statuses=[], delivery_counts={}, deliveries=[])
        self.alarm_history = review_alarm_history(list(self.rules.values()), now)
        self.alarm_episodes = {episode['id']: episode for episode in [self.alarm_episode, *self.alarm_history]}
        self.campaigns = {}
        self.campaign_clocks = {}
        self.campaign_lock = Lock()
        self.campaign_job_ids = count(1)
        self.raw_operations = {}
        self.bacnet_revision = 1
        self.bacnet_selection = ['read']

    def _campaign_settings(self, body):
        settings = {key: body[key] for key in ('timezone', 'start_time', 'end_time', 'radio_mode')}
        if settings['start_time'] == settings['end_time']:
            raise ValueError('campaign_window_invalid')
        settings['auto_install'] = body.get('auto_install', True)
        settings['max_windows'] = body.get('max_windows')
        settings['measurement_policy'] = body.get('measurement_policy')
        zone = ZoneInfo(settings['timezone'])
        settings['starts_at'] = (body['starts_at'] if 'starts_at' in body else local_boundary(
            date.fromisoformat(body['start_date']), settings['start_time'], zone).isoformat())
        if 'deadline_date' in body:
            settings['deadline_at'] = window(settings, date.fromisoformat(body['deadline_date']))[1].isoformat()
        elif 'deadline_at' in body:
            settings['deadline_at'] = body['deadline_at']
        return settings

    def _advance_campaign(self, campaign, now):
        if campaign['state'] not in ('draft', 'paused', 'scheduled'):
            return
        schedule = agenda(campaign['settings'], now)
        campaign['schedule'] = schedule
        if campaign['state'] == 'draft':
            return
        runtime = self.campaign_clocks[campaign['campaign_id']]
        active = schedule['active_window']
        running = campaign['state'] == 'scheduled' and active is not None
        if running:
            opening = instant(active['start']).timestamp()
            runtime['elapsed'] += max(0, now - max(runtime['checked_at'], opening))
        runtime['checked_at'] = now
        if schedule['expired']:
            campaign['state'] = 'expired'
            return

        elapsed = runtime['elapsed']
        count_fragments = campaign['image']['fragment_count']
        verify_at = RECEPTION_SECONDS + VERIFICATION_SECONDS
        nodes_by_uid = {node['device_uid']: node for node in self.nodes}
        for target in campaign['targets']:
            if target['state'] == 'confirmed':
                continue
            node = nodes_by_uid[target['device_uid']]
            if not node['online']:
                state, transfer_state = 'waiting_connection', None
            elif node['parent_id'] != 255 or node['hop_count'] != 1 or node['transport'] != 'lora':
                state, transfer_state = 'transport_pending', None
            elif not running:
                if target['job_id'] is not None:
                    continue
                state, transfer_state = 'waiting_window', None
            else:
                if target['job_id'] is None:
                    target['job_id'] = next(self.campaign_job_ids)
                target['received_fragments'] = min(count_fragments, int(elapsed * count_fragments / RECEPTION_SECONDS))
                if elapsed < RECEPTION_SECONDS:
                    state, transfer_state = 'receiving', 'sending'
                elif elapsed < verify_at:
                    state, transfer_state = 'verifying', 'ready'
                else:
                    started = runtime['install_starts'].get(target['initial_origin'])
                    if started is None and campaign['settings']['auto_install'] and self._installation_window_open(campaign, now):
                        started = elapsed if target['state'] == 'verified' else verify_at
                        runtime['install_starts'][target['initial_origin']] = started
                    if started is None:
                        state, transfer_state = 'verified', 'ready'
                    elif elapsed < started + INSTALLATION_SECONDS:
                        state, transfer_state = 'installing', 'installing'
                    else:
                        state, transfer_state = 'confirmed', 'done'
                        node.update(fw_version=campaign['image']['version'], version_observed_at=now, version_current=True)
            if target['state'] != state or target['transfer_state'] != transfer_state:
                target.update(state=state, transfer_state=transfer_state, updated_at=now)

        if campaign['targets'] and all(target['state'] == 'confirmed' for target in campaign['targets']):
            campaign['state'] = 'completed'

    def campaign_firmware_node(self, origin):
        with self.campaign_lock:
            now = time.time()
            for campaign in self.campaigns.values():
                self._advance_campaign(campaign, now)
                if campaign['state'] not in ('scheduled', 'paused'):
                    continue
                for target in campaign['targets']:
                    if target['initial_origin'] == origin and target['job_id'] is not None:
                        return dict(job_id=target['job_id'], campaign_id=campaign['campaign_id'], broadcast=False,
                                    can_install=self._can_install_campaign_target(campaign, target, now),
                                    operation=dict(version=campaign['image']['version']))
        return {}

    def _installation_window_open(self, campaign, now):
        active = campaign['schedule']['active_window']
        return active is not None and instant(active['end']).timestamp() - now >= 300

    def _can_install_campaign_target(self, campaign, target, now):
        return (campaign['state'] == 'scheduled' and self._installation_window_open(campaign, now)
                and not campaign['settings']['auto_install'] and target['state'] == 'verified'
                and not any(other['state'] == 'installing' for other in campaign['targets']))

    def _save_campaign(self, path, body, now):
        try:
            settings = self._campaign_settings(body)
            schedule = agenda(settings, now)
        except (ValueError, KeyError, TypeError, OverflowError):
            return None
        if path == CAMPAIGN_PATH + '/preview':
            return dict(request=body, schedule=schedule)
        campaign_id = uuid4().hex
        image = {key: NODE_IMAGE[key] for key in ('image_id', 'image_size', 'version')}
        image['fragment_count'] = FragmentLayout(image['image_size']).count
        blockers = ['radio_maintenance_unavailable'] if (settings['radio_mode'] == 'firmware_only'
                                                        and settings.get('measurement_policy') != 'pause_sampling') else []
        campaign = dict(campaign_id=campaign_id, state='draft', schedule=schedule, created_at=now,
                        image=image, settings=settings, execution_available=not blockers, execution_blockers=blockers,
                        targets=[dict(device_uid=node['device_uid'], initial_origin=node['origin'],
                                      initial_version=node['fw_version'], version_observed_at=node.get('version_observed_at', now),
                                      state='queued', received_fragments=0, updated_at=now, job_id=None, transfer_state=None)
                                 for node in self.nodes if node['device_uid'] in body.get('device_uids', [])],
                        incidents=[])
        self.campaigns[campaign_id] = campaign
        self.campaign_clocks[campaign_id] = dict(elapsed=0, checked_at=now, install_starts={})
        return deepcopy(campaign)

    def _post_campaign(self, path, body):
        with self.campaign_lock:
            now = time.time()
            for campaign in self.campaigns.values():
                self._advance_campaign(campaign, now)
            if path == '/api/config/lora/firmware/instalar':
                for campaign in self.campaigns.values():
                    for target in campaign['targets']:
                        if (target['job_id'] is not None and target['job_id'] == body.get('id')
                                and target['initial_origin'] == body.get('origin')
                                and self._can_install_campaign_target(campaign, target, now)):
                            runtime = self.campaign_clocks[campaign['campaign_id']]
                            runtime['install_starts'][target['initial_origin']] = runtime['elapsed']
                            self._advance_campaign(campaign, now)
                            return dict(ok=True)
                return None
            if path == CAMPAIGN_PATH + '/availability':
                return dict(available=True)
            if path in (CAMPAIGN_PATH, CAMPAIGN_PATH + '/preview'):
                return self._save_campaign(path, body, now)
            campaign_id, _, action = path.removeprefix(CAMPAIGN_PATH + '/').partition('/')
            campaign = self.campaigns.get(campaign_id)
            if not campaign:
                return None
            state = campaign['state']
            if action in ('start', 'resume'):
                expected_state = 'draft' if action == 'start' else 'paused'
                in_use = any(item['campaign_id'] != campaign_id and item['state'] in ('scheduled', 'paused')
                             for item in self.campaigns.values())
                if state != expected_state or in_use or not campaign['execution_available'] or campaign['schedule']['expired'] or not campaign['targets']:
                    return None
                campaign['state'] = 'scheduled'
                self.campaign_clocks[campaign_id]['checked_at'] = now
                self._advance_campaign(campaign, now)
            elif action == 'pause' and state == 'scheduled':
                campaign['state'] = 'paused'
            elif action == 'cancel' and state in ('draft', 'scheduled', 'paused'):
                campaign['state'] = 'cancelled'
            elif action in ('archive', 'restore'):
                campaign['archived_at'] = now if action == 'archive' else None
            elif action == 'delete':
                del self.campaigns[campaign_id]
                del self.campaign_clocks[campaign_id]
                return dict(deleted=True)
            else:
                return None
            return deepcopy(campaign)

    def activation(self, origin, change=None):
        node = next((row for row in self.nodes if row['origin'] == origin), None)
        if node is None:
            return None
        uid = node['device_uid']
        if change is None:
            active = origin not in self.inactive
            return dict(node_id=origin, device_uid=uid if active else None, inactive=[] if active else [uid])
        if (change.get('device_uid') != uid or type(change.get('active')) is not bool
                or not change.get('operation_id')):
            return None
        if change['active']:
            self.inactive.pop(origin, None)
        else:
            self.inactive[origin] = dict(node_id=origin, name=node['name'], device_uid=uid, can_reactivate=True)
        return dict(node_id=origin, device_uid=uid, active=change['active'],
                    operation_id=change['operation_id'], changed_at=time.time())

    def get(self, path, query):
        if path == '/api/node-backups/inactive':
            return dict(inactive=list(self.inactive.values()), pending=[])
        if path == '/api/conexiones/red/ntp':
            return self.clock
        if path == '/api/logs/diagnostico/services':
            now = time.time()
            return dict(server_available=True, services=[
                dict(service=service, enabled=bool(end and end > now), expires_at=end if end and end > now else None)
                for service, end in self.trace_until.items()])
        if path == '/api/conexiones/proxy':
            return self.proxy
        if path == '/api/smtp':
            return self.smtp
        if path == '/api/ai/provider/me':
            return dict(self.provider, can_configure=True)
        if path in ('/api/ai/provider', '/api/ai/status'):
            return self.provider
        if path == '/api/alarms':
            return dict(rules=list(self.rules.values()), active=[alarm_summary(self.alarm_episode)],
                        history=[alarm_summary(episode) for episode in self.alarm_history], smtp_state='configured')
        if path == '/api/alarms/options':
            return self.alarm_options
        if path.startswith('/api/alarms/episodes/'):
            return self.alarm_episodes.get(path.removeprefix('/api/alarms/episodes/'))
        if path == '/api/identity/history':
            return dict(items=[], access_state='available', limited=False, limit=100)
        if path == '/api/modbus/raw/nodes':
            return dict(nodes=[raw_node(node) for node in self.nodes])
        if path == '/api/integrations/mcp/directory':
            return dict(applications=[
                dict(oauth_client_id='lab', name='Asistente de laboratorio', subject=None, allow_writes=True),
                dict(oauth_client_id='reader', name='Consulta del invernadero', subject=None, allow_writes=False),
                dict(oauth_client_id='agent', name='Automatización del taller', subject='review-agent', allow_writes=True)],
                accounts=[dict(subject=user['id'], name=user['name'], username=user['username'])
                          for user in self.alarm_options['recipients']])
        if path in ('/api/integrations/mqtt', '/api/integrations/database', '/api/integrations/mcp'):
            return deepcopy(self.integrations[path.rsplit('/', 1)[1]])
        if path.startswith('/api/modbus/raw/requests/'):
            return self.raw_operations.get(path.rsplit('/', 1)[1])
        if path == CAMPAIGN_PATH or path.startswith(CAMPAIGN_PATH + '/'):
            with self.campaign_lock:
                now = time.time()
                for campaign in self.campaigns.values():
                    self._advance_campaign(campaign, now)
                if path == CAMPAIGN_PATH + '/options':
                    return dict(scheduler_available=True, radio_maintenance=True,
                                transports=dict(lora_direct=True, lora_relay=True, nbiot=True), timezone='Europe/Madrid', nodes=deepcopy(self.nodes),
                                image=deepcopy(NODE_IMAGE))
                if path == CAMPAIGN_PATH:
                    archived = query.get('archived') == ['true']
                    return dict(campaigns=deepcopy([item for item in self.campaigns.values()
                                                    if bool(item.get('archived_at')) == archived]))
                return deepcopy(self.campaigns.get(path.rsplit('/', 1)[1]))
        return None

    def post(self, path, body):
        if path == '/api/conexiones/red/ntp' and isinstance(body.get('server'), str):
            self.clock.update(server=body['server'], synchronized=None)
            return self.clock
        if path == '/api/logs/diagnostico/services' and body.get('service') in self.trace_until:
            self.trace_until[body['service']] = time.time() + 900 if body.get('enabled') is True else None
            return self.get(path, {})
        if path.startswith('/api/integrations/'):
            service, _, operation = path.removeprefix('/api/integrations/').partition('/')
            status = self.integrations.get(service)
            if not status:
                return None
            if service == 'mqtt' and operation in ('preview', 'clients'):
                mqtt_id = available_id(body['name'], self.mqtt_users.__contains__)
                if operation == 'preview':
                    return dict(client_id=mqtt_id)
            if operation == 'settings' and service in ('mqtt', 'mcp'):
                status['enabled'] = body.get('enabled') is True
                if service == 'mqtt':
                    status['connected'] = status['enabled']
            elif operation == 'clients':
                client = dict(name=str(body.get('name', ''))[:128], client_id=uuid4().hex)
                if service in ('mqtt', 'mcp'):
                    for key in ('read_points', 'write_points'):
                        client[key] = [p['key'] for p in status['points'] if p['key'] in body.get(key, [])]
                if service == 'mqtt':
                    reads, writes = client['read_points'], client['write_points']
                    paths = assign_paths({p['key']: p for p in status['points']}, reads, writes)
                    client.update(client_id=mqtt_id, **client_routes(mqtt_id, reads, writes, paths))
                    self.mqtt_users.add(mqtt_id)
                if service == 'mcp':
                    client.update(client_id='mcp_' + uuid4().hex[:24], created_at=int(time.time()),
                                  oauth_client_id=body['oauth_client_id'], subject=body['subject'],
                                  allow_history=body['allow_history'])
                    if any((row['subject'], row['oauth_client_id']) == (client['subject'], client['oauth_client_id'])
                           for row in status['clients']):
                        return dict(detail='external_mcp_duplicate')
                    status['clients'].append(client)
                    return dict(client_id=client['client_id'], status=deepcopy(status))
                status['clients'].append(client)
                return dict(client_id=client['client_id'], password=uuid4().hex, status=deepcopy(status))
            elif operation.startswith('clients/') and operation.endswith('/revoke'):
                status['clients'] = [item for item in status['clients'] if item['client_id'] != operation.split('/')[1]]
            else:
                return None
            return deepcopy(status)
        if path == '/api/conexiones/proxy/test':
            route = 'direct' if body.get('mode') == 'direct' else 'proxy'
            return dict(results=[dict(service=service, route=route, available=True)
                                 for service in ('server', 'identity', 'assistant')])
        if path == '/api/conexiones/proxy':
            fields = ('mode', 'host', 'port', 'username', 'bypass')
            self.proxy.update({key: body[key] for key in fields if key in body},
                              revision=self.proxy['revision']+1, password_configured=bool(body.get('password')))
            return self.proxy
        if path == '/api/smtp/test':
            return dict(state='accepted')
        if path == '/api/smtp':
            settings = self.smtp['settings']
            settings.update({key: body[key] for key in settings if key in body and key != 'password_configured'})
            settings['password_configured'] = bool(body.get('password')) or settings['password_configured']
            self.smtp['revision'] += 1
            return self.smtp
        if path == '/api/ai/provider':
            fields = ('provider', 'model', 'base_url')
            self.provider.update({key: body[key] for key in fields if key in body},
                                 credential_configured=bool(body.get('api_key')), connection_tested=True, available=True)
            return self.provider
        if path == '/api/alarms/preview':
            condition = body['condition']
            certificate = condition.get('certificate_id', '')
            uid = condition.get('device_uid') or certificate.partition(':')[2]
            node = next((node for node in self.nodes if node['device_uid'] == uid), None)
            channel = next((channel for channel in self.alarm_options['channels']
                            if (channel['device_uid'], channel['channel_id']) == (uid, condition.get('channel_id'))), None)
            target = dict(origin=node['origin'], node=node['name']) if node else {}
            if channel:
                target.update(reading=channel['name'] or channel['read_id'], unit=channel['unit'])
            return preview_alarm_message(body['name'], condition, body['notify_recovery'], target, int(time.time()))
        if path == '/api/alarms/rules/remove':
            rule_id = body['id']
            if rule_id not in self.rules or self.rules[rule_id]['revision'] != body['revision']:
                raise ValueError('alarm_revision')
            del self.rules[rule_id]
            return dict(id=rule_id, removed=True)
        if path == '/api/alarms/rules':
            rule_id = body.get('id') or uuid4().hex
            rule = {**body, 'id': rule_id, 'revision': self.rules.get(rule_id, {}).get('revision', 0)+1}
            self.rules[rule_id] = rule
            return rule
        if path.startswith('/api/mantenimiento/reiniciar/') or path in (
                '/api/mantenimiento/nodos/7/restart', '/api/mantenimiento/nodos/7/reset-counters',
                '/api/mantenimiento/nodos/23/restart', '/api/mantenimiento/nodos/23/reset-counters'):
            return dict(ok=True, state='confirmed')
        if path.startswith('/api/modbus/raw/nodes/') and path.endswith('/requests'):
            origin = path.split('/')[-2]
            node = next((item for item in self.nodes if str(item['origin']) == origin), None)
            if node is None:
                return None
            try:
                frame = parse_hex(body.get('request_hex'))
                validate_request(frame, body.get('slave_id'))
            except ValueError:
                return None
            function = frame[1]
            count = int.from_bytes(frame[4:6], 'big')
            if function in (1, 2):
                payload = bytes((count+7)//8)
                reply = bytes((frame[0], function, len(payload))) + payload
            elif function in (3, 4):
                payload = (240 + node['origin']).to_bytes(2, 'big') * count
                reply = bytes((frame[0], function, len(payload))) + payload
            elif function in (5, 6, 15, 16):
                reply = frame[:6]
            else:
                reply = bytes((frame[0], function | 128, 1))
            reply += crc16(reply).to_bytes(2, 'little')
            request_id = len(self.raw_operations)+1
            now = time.time()
            operation = dict(id=request_id, node_id=node['origin'], node_name=node['name'], slave_id=frame[0],
                             request_hex=frame.hex(' ').upper(), response_hex=reply.hex(' ').upper(), state='completed',
                             modbus_status=0, duration_ms=42, created=now, sent_at=now, updated=now,
                             transport='lora', error=None)
            self.raw_operations[str(request_id)] = operation
            return operation
        if path == CAMPAIGN_PATH or path.startswith(CAMPAIGN_PATH + '/') or path == '/api/config/lora/firmware/instalar':
            return self._post_campaign(path, body)
        return None
