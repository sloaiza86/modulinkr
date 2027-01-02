"""Sirve V2 con contratos controlados, sin conexiones a equipos o servidores."""
from datetime import datetime
import argparse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from itertools import count
import json
import math
from pathlib import Path
import re
from threading import Lock
import time
import sys
import copy
import hashlib
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "service"))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from network_profile import validate_profile, NetworkInputError
from urllib.parse import parse_qs, urlparse
from gui_v2_review_data import LAB_DEVICES, ReviewData, diagnostic_line, review_action_device, review_devices, review_history, write_catalog, write_history
from gui_v2_review_simulation import ReviewSimulation


def create_handler(dist, state_file, usb=False, review=False, *, review_network='wifi', review_backups=None):
    review_data = ReviewData() if review else None
    simulation = ReviewSimulation(review_data.nodes, review_data.catalog) if review_data else None
    state = dict(read=False, firmware_auto=True, firmware_checked=False, api_url='https://api.example.test/api/v1', mqtt=dict(host='mqtt.example.test', port=8883, tls=True, authentication='client_certificate'), timezone='Europe/Madrid')
    address = dict(host='server.example.test', can_change=True, pending=None)
    address_requests = count(1)
    if review:
        state['mqtt']['host'] = address['host']
        state['api_url'] = 'https://' + address['host'] + '/api/v1'
    cloud_requests = []
    firmware_requests = []
    firmware_stages = {}
    firmware_failures = {}
    def cloud_state(scenario):
        missing, expired = scenario == 'cloud-missing', scenario == 'cloud-expired'
        url = '' if scenario == 'cloud-unconfigured' else state['api_url']
        identity = dict(state='missing' if missing else 'invalid' if expired else 'valid',device_uid='010203040506',expires_at=None if missing else '2026-10-30T00:00:00+00:00' if expired else '2026-11-29T12:00:00+00:00')
        if missing or expired: identity['code'] = 'api_client_identity_missing' if missing else 'api_client_certificate_expired'
        return dict(config={'url':url},identity=identity,configured=bool(url) and not (missing or expired),connection_id=hashlib.sha256(url.encode()).hexdigest())
    network_profiles = {name:dict(interface=name, kind=kind, ssid='Laboratorio' if kind=='wifi' else '', method='auto', address='', prefix='', gateway='', dns_auto=True, dns=[]) for name,kind in [('wlan0','wifi'),('eth0','ethernet')]}
    network_mode = review_network if review else 'wifi'

    def network_adapters(scenario):
        adapters = []
        for name, address, gateway in [('wlan0', '192.0.2.7', '192.0.2.1'), ('eth0', '198.51.100.7', '198.51.100.1')]:
            profile = network_profiles[name]
            kind = profile['kind']
            if kind == 'ethernet' and not review and scenario not in ('ethernet', 'network-timeout'):
                continue
            connected = network_mode in (kind, 'both')
            prefix = 24
            if review and connected and profile['method'] == 'manual':
                address, prefix, gateway = profile['address'], profile['prefix'], profile['gateway']
            dns = [gateway] if gateway and (not review or profile['dns_auto']) else profile['dns']
            adapter = dict(name=name, kind=kind, managed=True, connected=connected,
                           addresses=[dict(address=address, prefix=prefix)] if connected else [],
                           gateway=gateway if connected else '', dns=dns if connected else [], profile=profile)
            if kind == 'wifi':
                adapter['ssid'] = (profile['ssid'] if review else 'Laboratorio') if connected else ''
            adapters.append(adapter)
        return adapters

    def network_job():
        job = state.get('network_job')
        if job and job['state'] in ('prepared','applying'):
            job['remaining_s'] = max(0, state['network_deadline'] - time.time())
            if job['remaining_s'] == 0:
                job.update(state='rolled_back', connected=False, can_confirm=False)
        return job
    history_requests = []
    update_versions = {'gateway': '0.46.0', 'server': '0.45.0', 'nodes': '0.0.145+fixture', 'radio': '0.5.6+fixture'}
    update_installed = {'gateway': '0.45.0', 'server': '0.44.0', 'nodes': '0.0.144+fixture', 'radio': '0.5.5+fixture'}
    local_radio_version = update_installed['radio']
    update_notes = {
        'gateway': 'Versión de prueba del visor y las comunicaciones.',
        'server': 'Versión de prueba de la API de datos.',
        'nodes': 'Versión de prueba para nodos y supernodos.',
        'radio': 'Versión de prueba de la radio LoRa.',
    }
    update_catalog = {
        component: dict(component=component, installed=[update_installed[component]],
                        available=version, newer=True, sha256=hashlib.sha256(component.encode()).hexdigest(),
                        notes=[update_notes[component]], blocked_by=[])
        for component, version in update_versions.items()
    }
    update_state = dict(automatic=True, checked_at=None, started=None, operation=None, downloaded={})
    update_lock = Lock()
    download_seconds = 4
    verification_seconds = 2
    installation_seconds = 4
    confirmation_seconds = 4

    def package_downloaded(component):
        return update_state['downloaded'].get(component) == update_catalog[component]['sha256']

    def update_progress():
        operation = update_state['operation']
        if operation is None:
            return None
        component = operation['component']
        version = update_versions[component]
        elapsed = time.monotonic() - operation['started']
        if operation['action'] == 'prepare':
            if elapsed < download_seconds:
                return dict(component=component, version=version, phase='downloading', size=100,
                            received=min(100, round(100 * elapsed / download_seconds)))
            if elapsed < download_seconds + verification_seconds:
                return dict(component=component, version=version, phase='preparing')
            update_state['downloaded'][component] = operation['sha256']
            update_state['operation'] = None
            return None
        if elapsed < installation_seconds:
            phase = 'installing'
        elif elapsed < installation_seconds + confirmation_seconds:
            phase = 'checking_boot'
        else:
            phase = 'completed'
            update_installed[component] = version
        return dict(component=component, version=version, phase=phase)

    def review_updates():
        with update_lock:
            progress = update_progress()
            campaign_options = simulation.get('/api/firmware/campaigns/options', {})
            node_versions = sorted({node['fw_version'] for node in campaign_options['nodes'] if node['online']})
            components = []
            for component, row in update_catalog.items():
                installed = node_versions if component == 'nodes' else [update_installed[component]]
                components.append(dict(row, installed=installed, downloaded=package_downloaded(component),
                                       newer=any(version != row['available'] for version in installed)))
            schedule = update_state.get('schedule')
            if schedule and schedule['state'] == 'scheduled' and time.time() >= schedule['scheduled_at']:
                if time.time() >= schedule['scheduled_at'] + 60:
                    schedule['state'] = 'missed'
                else:
                    schedule['state'] = 'installed'
                    update_installed[schedule['component']] = schedule['version']
            return dict(schedule=schedule, checked_at=update_state['checked_at'] or time.time(), error=None, checking=False,
                        automatic=update_state['automatic'], components=components, progress=progress)

    def review_schedule(body):
        component = body.get('component')
        with update_lock:
            schedule = update_state.get('schedule')
            reserved = schedule and schedule['state'] == 'scheduled'
            if (component not in ('gateway', 'server') or not package_downloaded(component)
                    or body.get('sha256') != update_catalog[component]['sha256']):
                return None
            if body.get('action') == 'cancel' and reserved and schedule['operation_id'] == body.get('operation_id'):
                schedule['state'] = 'cancelled'
            elif (body.get('action') == 'reserve' and not reserved and body.get('scheduled_at', 0) > time.time()
                  and body.get('operation_id')):
                update_state['schedule'] = dict(body, version=update_versions[component], state='scheduled')
            else:
                return None
            return dict(schedule=update_state['schedule'])

    def review_package_ready(component):
        with update_lock:
            update_progress()
            return package_downloaded(component)

    def start_review_update(action, component, digest):
        if component not in update_catalog or (action == 'install' and component not in ('gateway', 'server')):
            return dict(detail='update_package_unavailable'), 404
        if update_catalog[component]['sha256'] != digest:
            return dict(detail='update_package_changed'), 409
        finish = None
        with update_lock:
            progress = update_progress()
            if progress and progress['phase'] != 'completed':
                error = 'update_preparation_running' if update_state['operation']['action'] == 'prepare' else 'update_gateway_busy'
                return dict(detail=error), 409
            if action == 'install':
                if not package_downloaded(component):
                    return dict(detail='update_package_not_downloaded'), 409
                if update_installed[component] == update_versions[component]:
                    return dict(detail='update_package_older'), 409
            if action == 'install' or not package_downloaded(component):
                started_at = time.monotonic()
                update_state['operation'] = dict(action=action, component=component, sha256=digest, started=started_at)
                if action == 'prepare':
                    finish = started_at + download_seconds + verification_seconds
        if finish is not None:
            time.sleep(max(0, finish - time.monotonic()))
        return review_updates(), 202 if action == 'install' else 200

    def review_radio_firmware():
        downloaded = package_downloaded('radio')
        version = update_versions['radio'] if downloaded else local_radio_version
        image_id = update_catalog['radio']['sha256'] if downloaded else hashlib.sha256(version.encode()).hexdigest()
        installed = update_installed['radio']
        return dict(installed_version=installed, available_version=version,
                    available_image_id=image_id, update_available=True,
                    comparison='current' if installed == version else 'different',
                    updating=state.get('radio_job', {}).get('state') == 'running',
                    release_notes=[update_notes['radio']] if version == update_versions['radio'] else [])

    review_profiles = [
        dict(id='admin', label='Administrador', administrator=True, twoFactorRequired=True, permissions=[]),
        dict(id='operator', label='Operación', administrator=False, twoFactorRequired=False,
             permissions=['readings.view', 'controls.write', 'firmware.install']),
        dict(id='observer', label='Consulta', administrator=False, twoFactorRequired=False, permissions=['readings.view']),
    ]
    review_accounts = [dict(id='review-operator', username='revision', name='Revisión de laboratorio',
        email='revision@example.invalid', emailVerified=False, mobile='', profileId='admin', overrides={}, enabled=True,
        factorRequirement='inherit', factorConfigured=True, passwordChangeRequired=False, sessions=1)]
    if simulation:
        review_accounts[0]['emailVerified'] = True
        review_accounts.extend(
            dict(recipient, email=f"{recipient['username']}@example.invalid", emailVerified=True,
                 mobile='', profileId='operator', overrides={}, enabled=True, factorRequirement='inherit',
                 factorConfigured=False, passwordChangeRequired=False, sessions=0)
            for recipient in simulation.alarm_options['recipients'][1:]
        )
    review_bacnet = dict(enabled=True, name='Gate de laboratorio', instance=80, udp_port=47808,
                        restrict_write_peers=True, write_peers=['192.0.2.20'], interfaces=None)
    review_bacnet_instances = {'read': 1}

    def review_bacnet_runtime(scenario):
        if not review_bacnet['enabled']:
            return dict(state='disabled', addresses=[], reason=None)
        selected = review_bacnet['interfaces']
        addresses = [dict(interface=adapter['name'], address=adapter['addresses'][0]['address'])
                     for adapter in network_adapters(scenario)
                     if adapter['addresses'] and (selected is None or adapter['name'] in selected)]
        if addresses:
            return dict(state='active', addresses=addresses, reason=None)
        reason = 'bacnet_no_lan' if selected is None else 'bacnet_selected_interfaces_unavailable'
        return dict(state='unavailable', addresses=[], reason=reason)

    started = time.time()
    certificate_lock = Lock()
    api_certificate_id = 'gateway_api'
    api_fingerprint = hashlib.sha256(b'review-gateway-api-certificate').hexdigest()
    renewed_fingerprint = hashlib.sha256(b'review-renewed-gateway-api-certificate').hexdigest()
    day = 86400
    renewal_duration = 4

    def api_certificate_snapshot(now):
        request = state.get('certificate_operation')
        renew_completed_at = request['requested_at'] + renewal_duration if request else None
        renewed = renew_completed_at is not None and now >= renew_completed_at
        expiry = (renew_completed_at + 365 * day) if renewed else (started + 30 * day)
        warning = expiry - 30 * day
        critical = expiry - 7 * day
        status = ('expired' if now >= expiry else 'critical' if now >= critical else
                  'expiring' if now >= warning else 'active')
        renewal_at = expiry - 90 * day
        renewal_reason = ('certificate_api_identity_required' if status == 'expired' else
                          'certificate_renewal_not_due' if now < renewal_at else None)
        certificate = dict(
            id=api_certificate_id, purpose=api_certificate_id, service='api', state=status,
            location='gateway', mode=None, issuer='ModuLinkr de laboratorio',
            evidence='installed', fingerprint=renewed_fingerprint if renewed else api_fingerprint,
            device_uid=None, not_before=expiry - 365 * day, not_after=expiry,
            renewal_at=renewal_at, warning_at=warning, critical_at=critical,
            automatic_renewal=True, recovery='gateway_api_admin', trust_download=None,
            actions=[dict(id='renew', available=renewal_reason is None, reason=renewal_reason),
                     dict(id='revoke', available=False, reason='certificate_active_revocation_protected')],
        )
        operation = None
        if request:
            operation = dict(request_id=request['request_id'], certificate_id=api_certificate_id,
                             action='renew', state='completed' if renewed else 'requested',
                             requested_at=request['requested_at'],
                             updated_at=renew_completed_at if renewed else request['requested_at'],
                             candidate_fingerprint=renewed_fingerprint if renewed else None, reason=None)
        return certificate, operation

    history = review_history(started)
    node_config = dict(schema_version='3.8', node=dict(id=7, type='node', name='Sensor del laboratorio'), transport=dict(lora=dict(region='EU868', frequency_hz=869525000, sf=7, bw_khz=125, tx_power_dbm=14, network_id=1, max_ttl=4, send_interval_ms=5000, ack_enabled=True, ack_timeout_ms=2000, max_retries=3), mesh=dict(relay_enabled=False)), modbus=dict(baudrate=9600, parity='N', stopbits=1, devices=[]))
    if review:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from gui_v2_review_backups import ReviewBackups
        backups = review_backups or ReviewBackups()
        laboratory_config = copy.deepcopy(node_config)
        laboratory_config['transport']['mesh'].update(
            beacon_timeout_ms=90000, parent_min_rssi=-100, parent_hysteresis_db=6,
            parent_missed_frames=3, sn_offer_wait_ms=1000, gateway_wait_ms=90000)
        laboratory_config['modbus']['devices'] = LAB_DEVICES
        review_configs = {7: laboratory_config}
        for node in review_data.nodes[1:]:
            origin = node['origin']
            review_configs[origin] = dict(node_config, node=dict(id=origin, name=node['name'],
                type='super_node' if node['role'] == 'supernode' else 'node'),
                modbus=dict(node_config['modbus'], devices=review_devices(origin)))
        review_revisions = {node['origin']: dict(revision=1, device_uid=node['device_uid'],
            operation_id=f"{node['origin']:032x}", credentials_complete=True,
            configuration_hash=hashlib.sha256(json.dumps(review_configs[node['origin']], sort_keys=True).encode()).hexdigest())
            for node in review_data.nodes}

    def current_scenario():
        if review:
            return 'gui-final-updates'
        return Path(state_file).read_text().strip() if Path(state_file).exists() else 'normal'

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def end_headers(self):
            if review:
                self.send_header('Content-Security-Policy',
                                 "connect-src 'self' https://tiles.openfreemap.org; form-action 'self'; object-src 'none'")
            super().end_headers()

        def reply(self, value, status=200, content_type='application/json'):
            raw = json.dumps(value).encode() if content_type == 'application/json' else value.encode()
            self.send_response(status)
            stream_type = 'application/vnd.modulinkr.csv-stream'
            if status == 200 and content_type == 'text/csv' and self.headers.get_all('Accept') == [stream_type]:
                content_type = stream_type
                raw += f'\x00MLCSV1:{len(raw):016x}\x00'.encode('ascii')
                self.send_header('Vary', 'Accept')
            self.send_header('Content-Type', content_type)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def stream_diagnostics(self, source, query):
            selected = query.get('origin', [None])[0] if source == 'modbus' else None
            origins = [node['origin'] for node in review_data.nodes
                       if selected is None or str(node['origin']) == selected]
            history_size = 60 * max(1, len(origins)) if source == 'modbus' else 60
            first_stamp = int(time.time()) - history_size + 1
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('X-Accel-Buffering', 'no')
            self.send_header('Connection', 'close')
            self.end_headers()
            try:
                for index in count():
                    if index >= history_size or not origins:
                        time.sleep(1)
                    if origins:
                        origin = origins[index % len(origins)]
                        line = diagnostic_line(source, index, first_stamp + index, origin)
                        event = f'data: {line}\n\n'
                    else:
                        event = ': keepalive\n\n'
                    self.wfile.write(event.encode())
                    self.wfile.flush()
            except ConnectionError:
                pass

        def translate_path(self, path):
            path = urlparse(path).path
            relative = path.lstrip('/')
            root = Path(dist).resolve()
            candidate = (root / (relative or 'index.html')).resolve()
            return str(candidate if candidate.is_relative_to(root) else root / 'absent')

        def do_GET(self):
            parsed = urlparse(self.path)
            path, query = parsed.path, parse_qs(parsed.query)
            scenario = current_scenario()
            if path == '/api/server-address':
                return self.reply(address) if review else self.reply({}, 404)
            if path == '/auth/session':
                authenticated = scenario != 'gui-final-login' or state.get('signed_in')
                return self.reply(dict(step='authenticated' if authenticated else 'credentials', csrf_token='workspace-fixture'))
            if path == '/api/ai/chat' and query.get('preference') == ['true']:
                return self.reply(dict(key='workspace-fixture'))
            if path == '/api/test/history-requests':
                return self.reply(history_requests)
            if path == '/api/test/cloud-requests':
                return self.reply(cloud_requests)
            if path == '/api/test/firmware-attempt-requests':
                return self.reply(firmware_requests)
            if path == '/api/datos/series':
                history_requests.append(dict(query=query, at=time.time()))
            if not simulation and path == '/api/datos/writes/catalog':
                return self.reply([])
            if simulation:
                if path == '/api/backups' or path.startswith('/api/backups/'):
                    result = backups.get(path.removeprefix('/api/backups'))
                    if isinstance(result, bytes):
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/octet-stream')
                        self.send_header('Content-Disposition', f'attachment; filename="modulinkr-review-{path.split("/")[-2]}.mlbackup"')
                        self.send_header('Cache-Control', 'no-store')
                        self.send_header('Content-Length', str(len(result)))
                        self.end_headers()
                        return self.wfile.write(result)
                    return self.reply(result) if result is not None else self.reply(dict(detail='backup_unknown'), 404)
                activation = re.fullmatch(r'/api/node-backups/([0-9]+)/activation', path)
                if activation:
                    result = simulation.activation(int(activation[1]))
                    return self.reply(result) if result else self.reply(dict(detail='node_unknown'), 404)
                match = re.fullmatch(r'/api/node-backups/([0-9]+)', path)
                if match and int(match[1]) in review_revisions:
                    return self.reply(dict(server_available=True, pending=None, revisions=[review_revisions[int(match[1])]]))
                if path == '/api/datos/writes/catalog':
                    return self.reply(write_catalog(history, review_data.nodes))
                if path == '/api/datos/writes':
                    return self.reply(write_history(history, review_data.nodes, query))
                result = simulation.get(path, query)
                if result is not None:
                    if path == '/api/firmware/campaigns/options' and not review_package_ready('nodes'):
                        result['image'] = dict(available=False, version=None, image_id=None, image_size=None,
                                               release_notes=[], blocker='campaign_image_unavailable')
                    return self.reply(result)
            if scenario == 'gui-final-updates' and path in ('/api/identity/me', '/api/identity/users'):
                return self.reply(dict(revision=0, actorId='review-operator', accounts=review_accounts, profiles=review_profiles,
                                       policy=dict(twoFactorRequired=False, idleMinutes=30, maximumHours=8, emailDelivery='unavailable'),
                                       canManage=True, permissions=['readings.view', 'controls.write', 'gateway.configure',
                                           'nodes.configure', 'nodes.restart', 'firmware.install', 'users.manage',
                                           'gateway.restart', 'data.manage', 'notifications.confirm', 'lora.configure']))
            if scenario == 'gui-final-updates' and path == '/api/certificates':
                certificates = [
                    dict(id=purpose, purpose=purpose, service=service, state=status, location=location, device_uid=None,
                         mode='modulinkr_private' if service == 'viewer' else None, issuer='ModuLinkr de laboratorio',
                         not_after=time.time() + days * 86400, renewal_at=None, automatic_renewal=False, recovery='provider',
                         trust_download=None, actions=[])
                    for service, purpose, location, status, days in [('viewer', 'viewer_https', 'gateway', 'valid', 365),
                        ('api', 'gateway_api', 'gateway', 'expiring', 30), ('mqtt', 'gateway_mqtt', 'gateway', 'valid', 240)]
                ]
                if review:
                    with certificate_lock:
                        api_certificate, operation = api_certificate_snapshot(time.time())
                    certificates[1] = api_certificate
                    return self.reply(dict(vm=dict(state='available'), certificates=certificates,
                                           operations=[operation] if operation else [], operations_available=True))
                return self.reply(dict(vm=dict(state='ready'), certificates=certificates, operations=[]))
            if scenario == 'gui-final-updates' and path == '/api/bacnet':
                selection = simulation.bacnet_selection if simulation else ['read']
                points = [dict(key=direction, direction=direction, device_uid='000000000007', origin=7,
                               node_name='Sensor del laboratorio', device_name='Ambiente', name=name, unit=unit,
                               object_type='analog-input' if direction == 'read' else 'analog-value',
                               object_instance=review_bacnet_instances.get(direction), selected=direction in selection, state='available')
                          for direction, name, unit in [('read', 'Temperatura', '°C'), ('write', 'Consigna', '°C')]]
                return self.reply(dict(revision=simulation.bacnet_revision if simulation else 1, settings=review_bacnet, points=points,
                                       runtime=review_bacnet_runtime(scenario)))
            if scenario == 'gui-final-updates' and path == '/api/ai/provider':
                return self.reply(dict(provider='openai', model='fixture-model', base_url='https://api.openai.com/v1',
                                       available=True, credential_configured=False, connection_tested=False))
            if path == '/api/updates' and scenario == 'gui-final-updates':
                if review:
                    return self.reply(review_updates())
                now = time.time()
                components = copy.deepcopy(list(update_catalog.values()))
                progress = None
                if update_state['started'] is not None:
                    elapsed = now - update_state['started']
                    phase = ('downloading' if elapsed < 3 else 'preparing' if elapsed < 5 else
                             'installing' if elapsed < 8 else 'checking_boot' if elapsed < 11 else 'completed')
                    progress = dict(component='gateway', phase=phase, version=update_versions['gateway'],
                                    size=100, received=min(100, round(elapsed / 3 * 100)))
                    if phase == 'completed':
                        components[0].update(installed=[update_versions['gateway']], newer=False)
                return self.reply(dict(checked_at=update_state['checked_at'] or now, error=None,
                                       checking=False, automatic=update_state['automatic'], components=components, progress=progress))
            unavailable_image = scenario == 'firmware-usb-image-unavailable'
            if usb and path == '/api/test/usb-runtime.js':
                script = Path(__file__).with_name('gui_v2_workspace_usb.js').read_text()
                usb_scenario = 'firmware-usb' if unavailable_image else scenario
                preamble = f'globalThis.__modulinkrTestUsbScenario = {json.dumps(usb_scenario)};\n'
                if review:
                    preamble += 'globalThis.__modulinkrTestUsbReview = true;\n'
                    identities = {node['origin']: node['device_uid'] for node in review_data.nodes}
                    preamble += f'globalThis.__modulinkrTestNodeIds = {json.dumps(identities)};\n'
                    preamble += f'globalThis.__modulinkrTestNodeConfigs = {json.dumps(review_configs)};\n'
                return self.reply(preamble + script, content_type='text/javascript')
            if usb and path == '/static/vendor/esptool-bundle.js':
                if unavailable_image:
                    firmware_requests.append(dict(method='GET', path=path, status=404))
                    return self.reply(dict(detail='El fixture de imagen ausente impide acceder al cargador.'), 404)
                return self.reply(Path(__file__).with_name('gui_v2_usb_flasher.js').read_text(), content_type='text/javascript')
            if usb and path == '/api/config/nodo-bin':
                if review and not review_package_ready('nodes'):
                    return self.reply(dict(detail='campaign_image_unavailable'), 404)
                if unavailable_image:
                    firmware_requests.append(dict(method='GET', path=path, status=404))
                    return self.reply(dict(detail='Imagen ausente en el fixture.'), 404)
                raw = (Path(__file__).resolve().parents[2]/'service/nodo.bin').read_bytes()
                self.send_response(200)
                self.send_header('Content-Type','application/octet-stream')
                self.send_header('Content-Length',str(len(raw)))
                self.send_header('X-Modulinkr-Firmware-Version', update_versions['nodes'] if review else '0.0.91+fixture')
                self.end_headers(); self.wfile.write(raw); return
            if path == '/login':
                return self.reply((Path(dist)/'index.html').read_text(), content_type='text/html')
            if path == '/logout':
                self.send_response(303); self.send_header('Location','/login'); self.end_headers(); return
            if usb and path == '/':
                guard = ('<script>Object.defineProperty(navigator,"serial",{configurable:true,value:new class extends EventTarget{'
                         'async getPorts(){throw new Error("usb_fixture_unavailable")};'
                         'async requestPort(){throw new Error("usb_fixture_unavailable")}}})</script>')
                html = (Path(dist) / 'index.html').read_text().replace(
                    '<head>', '<head>' + guard + '<script src="/api/test/usb-runtime.js"></script>', 1)
                return self.reply(html, content_type='text/html')
            if not path.startswith('/api/'):
                return super().do_GET()
            if scenario == 'loading' and path == '/api/topologia':
                time.sleep(15)
            if scenario == 'error':
                return self.reply(dict(detail='Consulta no disponible en la prueba'), 503)
            if scenario == 'expired':
                return self.reply(dict(detail='Sesión requerida'), 401)
            node_config["transport"]["lora"]["frequency_hz"] = 868000000 if scenario == "mismatch" else 869525000
            now = time.time()
            nodes = review_data.nodes if review_data else [dict(origin=7, node_id=7, name='Sensor del laboratorio', role='node'), dict(origin=23, node_id=23, name='Supernodo acelerómetro', role='supernode')]
            resources = dict(cpu_pct=12.4, cpu_cores=4, load_avg_1m=0.71, memory_total=1024**3, memory_used=300*1024**2, measured_at=now)
            system = dict(now=now, local=dict(current=True, measured_at=now, resources=resources, disk=dict(percent=22, total=16*1024**3, used=round(16*1024**3*0.22)), services=dict(web=True, communications=True), buffer=dict(total=20, pending=3, published=17, capacity=1000, dropped=0, size=2400000, oldest_pending=now-80)), cloud=dict(current=True, measured_at=now, connected=True, configured=True, size=34000000, resources=resources, disk=dict(percent=42, total=20*1024**3), consumer=dict(checked_at=now, mqtt_connected=True, last_saved=now-5)))
            connection = cloud_state(scenario)
            system['cloud'].update(checked_at=now,target=connection['connection_id'],configured=connection['configured'],connected=True if connection['configured'] else None)
            if scenario == 'gui-final-updates':
                resources.update(cpu_pct=64, load_avg_1m=5.1, memory_total=32*10**9, memory_used=25*10**9)
                system['local']['disk'].update(percent=93, total=500*10**9, used=465*10**9)
                system['cloud']['node_availability'] = dict(percentage=99.58)
            event = dict(id='test-event', key='test.connection', title='Sensor del laboratorio sin comunicación reciente', detail='No se ha recibido una muestra reciente.', severity='warning', href='#/red', at=now-120, read=state['read'], kind='opened', episode='episode-test', observable=True)
            if path == '/api/firmware/attempts':
                channel = query.get('channel', [''])[0]
                attempt = query.get('attempt', [''])[0]
                rows = [row for row in reversed(tuple(firmware_failures.values())) if row['channel'] == channel]
                rows.sort(key=lambda row: row['attempt_id'] != attempt)
                return self.reply(dict(attempts=rows))
            firmware_nodes = [dict(node_id=n['origin'], name=n['name'], installed_version='0.0.90+fixture', available_version='0.0.91+fixture', online=True, direct=True, comparison='different', can_send=True, can_install=False, can_check=False, can_disable_auto=False, summary='Sin operación de actualización') for n in nodes]
            if scenario == 'gui-final-updates':
                node_package_ready = not review or review_package_ready('nodes')
                for item in firmware_nodes:
                    item.update(installed_version=update_installed['nodes'],
                                available_version=update_versions['nodes'] if node_package_ready else None)
                if simulation and path in ('/api/config/lora/firmware', '/api/config/lora/firmware/difusion'):
                    for item, node in zip(firmware_nodes, nodes, strict=True):
                        item.update(simulation.campaign_firmware_node(node['origin']))
                        direct = node['transport'] == 'lora'
                        current = node['fw_version'] == update_versions['nodes']
                        item.update(installed_version=node['fw_version'], direct=direct,
                                    can_send=node_package_ready and direct and not current,
                                    comparison='current' if current else 'different' if node_package_ready else 'unknown')
            if scenario == 'firmware':
                firmware_nodes[0].update(can_send=False, can_check=not state['firmware_checked'], can_disable_auto=state['firmware_auto'], job_id=1,
                    summary='Listo para instalar' if state['firmware_checked'] else 'Recepción sin confirmar',
                    operation=dict(version='0.0.91+fixture', state='ready', received=state['firmware_checked'], missing=0 if state['firmware_checked'] else None, verified=state['firmware_checked'], auto_install=state['firmware_auto'], installation='No solicitada'),
                    history=[dict(id=1, ts=now-10, kind='report', phase=2, cause=15, version='0.0.91+fixture')])
            if path == '/api/radio/firmware/status':
                with update_lock:
                    job = state.get('radio_job')
                    if query.get('recent') == ['true']:
                        return self.reply(dict(jobs=[job] if job else []))
                    if not job or query.get('id', [''])[0] != job['id']:
                        return self.reply(dict(error='radio_update_not_found'), 404)
                    phases = ['preparing', 'writing', 'verifying', 'restoring', 'completed']
                    job['phase'] = phases[min(state['radio_polls'], len(phases)-1)]
                    state['radio_polls'] += 1
                    job['state'] = 'done' if job['phase'] == 'completed' else 'running'
                    if scenario == 'radio-update-failed' and state['radio_polls'] > 1:
                        job.update(state='failed', code='radio_write_failed')
                    if review and job['state'] == 'done':
                        update_installed['radio'] = job['version']
                    return self.reply(job.copy())
            if path == '/api/config/lora/ultima':
                return self.reply(dict(origin=int(query.get('origin', ['0'])[0]), envio=None, lectura=None))
            if path == '/api/config/lora/estado' and 'write_poll' in state:
                state['write_poll'] += 1
                return self.reply(dict(state='done' if state['write_poll']>=3 else 'sending',detail='Configuración aplicada.' if state['write_poll']>=3 else 'Esperando confirmación del nodo…'))
            if path == '/api/conexiones/red/estado': return self.reply(network_job())
            if path == '/api/conexiones/red':
                return self.reply(dict(interfaces=network_adapters(scenario),pending=network_job()))
            if path == '/api/logs/diagnostico':
                lines=[dict(occurred=now-index,source=source,boot='fixture-boot',priority=priority,message=message) for index,(source,priority,message) in enumerate([('modulinkr-gateway.service',6,'Conexión MQTT recuperada'),('NetworkManager.service',4,'Enlace Wi-Fi perdido'),('modulinkr-web.service',3,'Consulta no disponible'),('kernel',7,'Inicialización del dispositivo')])]
                search=query.get('search',[''])[0].lower()
                return self.reply(dict(lines=[line for line in lines if search in (line['message']+line['source']).lower()]))
            wifi = network_adapters(scenario)[0]
            wifi_ip = wifi['addresses'][0]['address'] if wifi['addresses'] else ''
            routes = {
                '/api/topologia': dict(nodes=[dict(id=255, label='Gateway', role='gateway', online=True), dict(id='cellular', label='Red NB-IoT', role='cellular', online=True), *[dict(id=n['origin'], label=n['name'], role=n['role'], online=True) for n in nodes]], edges=[dict(**{'from':7,'to':255}, transport='lora', online=True, relation='observed'), dict(**{'from':23,'to':'cellular'}, transport='nbiot', online=True, relation='observed')]),
                '/api/datos/nodos': [dict(node_id=7, name='Sensor del laboratorio', channels=[dict(channel_id=81, read_id='temp', name='Temperatura', unit='C'), dict(channel_id=82, read_id='humidity', name='Humedad', unit='%RH')])],
                '/api/locations': dict(checked_at=now,nodes=[dict(node_id=7,device_uid='000000000007',name='Sensor del laboratorio',status='fixed',latitude=37.3826,longitude=-5.9963,captured_at=now),dict(node_id=23,device_uid='000000000023',name='Supernodo del laboratorio',status='fixed',latitude=37.3895,longitude=-5.9845,captured_at=now)]),
                '/api/ajustes': dict(timezone=state['timezone']),
                '/api/identidad/estado': dict(deployment_id='ffffffffffff', bindings=[], sightings=[]),
                '/api/mqtt/estado': dict(config=state['mqtt'], identity=dict(device_uid='ffffffffffff', fingerprint='a'*64, state='expired' if scenario=='mqtt-expired' else 'missing' if scenario=='mqtt-missing' else 'connected', expires_at=None if scenario=='mqtt-missing' else now-60 if scenario=='mqtt-expired' else now+365*86400), enabled=True, connected=scenario not in ('mqtt-expired','mqtt-missing'), service_online=True),
                '/api/cloud/connection': connection,
                '/api/wifi/estado': dict(ssid=wifi['ssid'], ip=wifi_ip),
                '/api/wifi/escanear': dict(redes=[dict(ssid='Laboratorio', security='WPA2', signal=82, in_use=wifi['ssid'] == 'Laboratorio'), dict(ssid='Red abierta', security='', signal=50, in_use=wifi['ssid'] == 'Red abierta')]),
                '/api/radio/estado': dict(port='/dev/serial/by-id/test-radio', ports=[dict(port='/dev/serial/by-id/test-radio', gateway=True)], connected=True, installed_version='0.0.91+fixture' if scenario == 'radio-current' else '0.0.90+fixture', available_version='0.0.91+fixture', available_image_id='a'*64, comparison='current' if scenario == 'radio-current' else 'different', update_available=True, updating=False, release_notes=['Corrección de recepción.']),
                '/api/config/red': dict(region='EU868', frequency_hz=869525000, network_id=1, sf=7, bw_khz=125, max_ttl=4, security=dict(enabled=False), source='gateway'),
                '/api/red/resumen': dict(state=dict(nodes=nodes, generated_at=now, service_online=True)),
                '/api/sistema/estado': system,
                '/api/sistema/notificaciones': dict(events=[event], active=[event], unread=0 if state['read'] else 1, storage_error=False, event_count=1),
                '/api/net/migracion': dict(activa=False),
                '/api/config/rak': dict(model='RAK3172-E', approved_versions=['4.3.0'], target_version='4.3.0', upgrade_floor='4.0.6'),
                '/api/config/firmware': dict(version='0.0.91+fixture', flash_ready=True, release_notes=['Corrección de recepción.']),
                '/api/config/lora/firmware': dict(disponible=True, version='0.0.91+fixture', nodes=firmware_nodes, release_notes=['Corrección de recepción.']),
                '/api/config/lora/firmware/difusion': dict(activa=False, radio_available=True, can_start=True, nodos=firmware_nodes),
                '/api/config/lora/leer/estado': dict(state='done', config=json.dumps(node_config)),
                '/api/config/lora/estado': dict(state='done', detail='Configuración aplicada.'),
                '/api/debug/nodos': dict(nodos=nodes),
                '/api/mantenimiento/estado': dict(operation=None),
                '/api/mantenimiento/nodos': dict(nodes=[dict(**n, unavailable='') for n in nodes], operations=[]),
                '/api/datos/cuarentena': dict(total=1, filtered_count=1, limit=50, offset=0, can_delete=False, nodes=[dict(origin=7, name='Sensor del laboratorio')], items=[dict(id='1', origin=7, name='Sensor del laboratorio', ts='2026-10-27T12:00:00Z', values=[24.6,48], reason='unknown_node')]),
            }
            if scenario == 'gui-final-updates':
                for key in ('/api/config/firmware', '/api/config/lora/firmware'):
                    routes[key].update(version=update_versions['nodes'] if node_package_ready else None,
                                       release_notes=[update_notes['nodes']] if node_package_ready else [])
                routes['/api/radio/estado'].update(installed_version=update_installed['radio'], available_version=update_versions['radio'],
                                                  release_notes=[update_notes['radio']])
                if review:
                    routes['/api/config/firmware']['flash_ready'] = node_package_ready
                    routes['/api/config/lora/firmware']['disponible'] = node_package_ready
                    routes['/api/config/lora/firmware/difusion']['can_start'] = node_package_ready
                    with update_lock:
                        routes['/api/radio/estado'].update(review_radio_firmware())
            if scenario == 'dense-history':
                routes['/api/datos/nodos'] = [dict(node_id=7, name='Sensor del laboratorio', channels=[dict(channel_id=81+index, read_id=f'measure_{index}', name=f'Medida de comprobación {index+1:02}', unit='C') for index in range(40)])]
            if scenario == 'node-alert':
                event.update(key='node.7.data', title='Sensor del laboratorio tiene datos antiguos', detail='La última captura supera el plazo de actualización del nodo.', href='#/red')
            if unavailable_image and path == '/api/sistema/notificaciones' and query.get('firmware_attempts') == ['true']:
                locale = json.loads((Path(__file__).resolve().parents[1] / 'firmware-attempts.es.json').read_text())
                firmware_notices = []
                for identifier, row in reversed(tuple(firmware_failures.items())):
                    reason = locale['reasons'].get(row['reason'], locale['reasons']['unknown_failure'])
                    phase = locale['phases'].get(row['phase'], locale['phases']['unknown'])
                    target = locale['nodeNumber'].format(origin=row['origin']) if row['origin'] < 255 else locale['usbNode']
                    firmware_notices.append(dict(id=identifier, key=f'firmware.attempt.{identifier}',
                        title=locale['notificationTitle'].format(reason=reason['title']),
                        detail=locale['notificationDetail'].format(target=target, phase=phase, detail=reason['detail']),
                        severity='warning' if row['phase'] == 'preparation' else 'critical',
                        href=f'#/configuracion/nodo/firmware?channel=usb&attempt={identifier}', at=row['at'], read=state['read'],
                        kind='opened', episode=identifier, observable=True))
                routes[path].update(events=[*firmware_notices, event], unread=0 if state['read'] else len(firmware_notices)+1,
                    event_count=len(firmware_notices)+1)
            if scenario == 'notification-pages' and path == '/api/sistema/notificaciones':
                events = [dict(event, id=f'test-{index}', episode=f'episode-{index}', at=now-index*60,
                               kind='opened' if index % 2 == 0 else 'recovered') for index in range(60)]
                routes[path].update(events=events, active=[item for item in events if item['kind']=='opened'])
            if path == '/api/sistema/notificaciones':
                inbox = routes[path]
                for item in inbox['events']:
                    if item['id'] in state.get('read_ids', set()):
                        item['read'] = True
                events = [item for item in inbox['events'] if item['id'] not in state.get('cleared_ids', set())]
                state['inbox_ids'] = {item['id'] for item in events}
                offset = int(query.get('offset', ['0'])[0])
                limit = int(query.get('limit', ['50'])[0])
                inbox.update(events=events[offset:offset+limit], event_count=len(events),
                             unread=sum(not item['read'] for item in events),
                             inbox_revision=str(len(state.get('cleared_ids', set()))))
            if scenario == 'read-progress':
                state['read_poll'] = state.get('read_poll', 0) + (1 if path == '/api/config/lora/leer/estado' else 0)
                received = min(4, state.get('read_poll', 0))
                routes['/api/config/lora/leer/estado'] = dict(state='reading' if received < 4 else 'done', received_fragments=received, total_fragments=4, config=None if received < 4 else json.dumps(node_config))
                if path == '/api/config/lora/leer/estado':
                    time.sleep(2)
            if review and path == '/api/config/lora/leer/estado':
                origin = query.get('id', [''])[0]
                node = next((node for node in nodes if str(node['origin']) == origin), None)
                if node is None:
                    return self.reply(dict(detail='Nodo no encontrado'), 404)
                started = state.get('review_mesh_reads', {}).get(origin)
                if started is not None:
                    elapsed = time.monotonic() - started
                    if elapsed < 1:
                        return self.reply(dict(state='reading'))
                    received = min(4, int(elapsed))
                    if received < 4:
                        return self.reply(dict(state='reading', received_fragments=received, total_fragments=4))
                return self.reply(dict(state='done', config=json.dumps(review_configs[node['origin']])))
            if scenario in ('overview', 'control-options', 'number-input', 'unit-layout', 'node-alert', 'gui-final-updates'):
                readings=[dict(id='temp',name='Temperatura',unit='C'),dict(id='humidity',name='Humedad',unit='%RH'),dict(id='setpoint',name='Consigna',unit='C')]
                actions=[dict(id='set',device=0,name='Consigna',unit='C',function='write_single_register',type='uint16',count=1,read_channels=[2],ui=dict(kind='number',description='Consigna de temperatura del laboratorio.'),observed=dict(value=25)),dict(id='reset',device=0,name='Reiniciar contador',function='write_single_register',type='uint16',count=1,read_channels=[],ui=dict(kind='action',value=1,description='Reinicia el contador del equipo.'),observed=dict(value=None))]
                if review_data:
                    for action in actions:
                        action['device'] = review_action_device(7, action['id'])
                if scenario in ('unit-layout', 'gui-final-updates'):
                    actions[0].update(name='Corrección temperatura',unit='°C',type='int16',observed=dict(value=-3))
                    actions[0]['ui'].update(min=-10,max=10,step=0.1)
                    actions[1:1]=[
                        dict(id='hum-corr',device=0,name='Corrección humedad',unit='% HR',function='write_single_register',type='int16',count=1,read_channels=[2],ui=dict(kind='number',min=-20,max=20,step=0.1),observed=dict(value=0)),
                        dict(id='temp-corr',device=0,name='Corrección temperatura',unit='°C',function='write_multiple_registers',type='int16',count=1,read_channels=[2],ui=dict(kind='number',min=-10,max=10,step=0.1),observed=dict(value=-3)),
                        dict(id='raw-corr',device=0,name='Correcciones T/H (par bruto)',unit='',function='write_single_register',type='int16',count=1,read_channels=[2],ui=dict(kind='number'),observed=dict(value=None)),
                    ]
                if scenario == 'number-input':
                    actions[0]['ui'].update(min=-3, max=30, step=0.5)
                if scenario == 'control-options':
                    for identifier, label, labels in [('orientation', 'Orientación', ['Horizontal', 'Vertical']), ('mode', 'Modo', ['Bajo', 'Medio', 'Alto'])]:
                        actions.append(dict(id=identifier,device=0,name=label,unit='',function='write_single_register',type='uint16',count=1,read_channels=[],ui=dict(kind='select',options=[dict(value=index,label=option) for index,option in enumerate(labels)]),observed=dict(value=0)))
                node=dict(nodes[0],delivery_online=True,last_activity_at=now-3)
                routes['/api/red/resumen']=dict(state=dict(nodes=[node],generated_at=now,service_online=True,lora_link=True),catalogs=[dict(origin=7,name=node['name'],reads=readings,writes=actions)],latest=dict(nodes=[dict(origin=7,captured_ts=now-5,channels=[dict(read_id='temp',value=24),dict(read_id='humidity',value=48),dict(read_id='setpoint',value=25)])]))
                if scenario == 'gui-final-updates':
                    routes['/api/red/resumen']['state'].update(gateway_duty_1h=0.0303, nodes=[node, dict(nodes[1], delivery_online=True)])
                routes['/api/datos/nodos'][0]['channels'].append(dict(channel_id=83,read_id='setpoint',name='Consigna',unit='C'))
                routes['/api/comandos/nodos/7']=dict(origin=7,actions=actions,operations=[dict(id=1,action='reset',device=0,value=1,state='confirmed',verification='unavailable',created=now-120,updated=now-119,transport='lora',action_info=next(action for action in actions if action['id']=='reset'))],generated_at=now)
            if review_data:
                if path in ('/api/datos/series', '/api/datos/csv', '/api/datos/gateway/recursos', '/api/datos/gateway/disponibilidad'):
                    return self.reply(review_data.readings_response(path, query, now),
                                      content_type='text/csv' if path == '/api/datos/csv' else 'application/json')
                if path == '/api/red/resumen':
                    summary = review_data.snapshot(now)
                    summary['state']['deployment_id'] = 'ffffffffffff'
                    summary['state']['gateway_name'] = state.get('gateway_name')
                    summary['state']['nodes'] = [row for row in summary['state']['nodes']
                                                 if row['origin'] not in simulation.inactive]
                    summary['catalogs'][0]['writes'] = actions
                    return self.reply(summary)
                if path == '/api/topologia':
                    return self.reply(review_data.topology())
                if path == '/api/locations':
                    return self.reply(review_data.locations(now))
                if path == '/api/datos/nodos':
                    return self.reply(review_data.catalog)
                if path == '/api/sistema/estado':
                    for host in ('local', 'cloud'):
                        system[host]['resources'], system[host]['disk'] = review_data.resources(now, server=host == 'cloud')
                        system[host]['checked_at'] = now
                        system[host]['disk'].update(checked_at=now, current=True)
                    services = dict.fromkeys((
                        'api', 'database', 'mqtt', 'consumer', 'monitor', 'proxy', 'identity', 'authority', 'alarms',
                        'mqtt_policy', 'consumer_identity', 'certificate_inventory', 'certificates', 'updates', 'operations',
                    ), 'up')
                    bacnet = review_bacnet_runtime(scenario)['state']
                    system['local']['services']['bacnet'] = {'active': 'up', 'unavailable': 'down', 'disabled': 'disabled'}.get(bacnet, 'unknown')
                    for key in ('mqtt', 'mcp', 'database'):
                        status = simulation.integrations[key]
                        services['external_' + key] = ('disabled' if not status['enabled'] else
                                                       'up' if status.get('connected', True) else 'down')
                    system['cloud'].update(
                        consumer_current=True, services=services, size=45200000,
                        node_availability=review_data.availability(now-86400, now),
                        server_availability=dict(percentage=99.99, coverage=91.5, unknown_seconds=7344,
                                                 available_seconds=79048, unavailable_seconds=8,
                                                 window_seconds=86400, measured_at=now),
                    )
                if path == '/api/comandos/nodos/7':
                    routes[path]['operations'].extend(dict(op) for op in state.get('review_operations', []))
                    definitions = {(action['device'], action['id']): action for action in actions}
                    for operation in routes[path]['operations']:
                        definition = definitions.get((operation['device'], operation['action']))
                        if definition:
                            operation['action_info'] = {key: value for key, value in definition.items() if key != 'observed'}
                    for action in actions:
                        if action['id'] in state.get('review_control_values', {}):
                            action['observed'] = dict(value=state['review_control_values'][action['id']])
                elif path.startswith('/api/comandos/nodos/'):
                    origin = next((node['origin'] for node in nodes if path == f"/api/comandos/nodos/{node['origin']}"), None)
                    if origin is not None:
                        return self.reply(dict(origin=origin, actions=[], operations=[], generated_at=now))
            if path == '/api/red/resumen' and 'gateway_name' in state:
                routes[path]['state']['gateway_name'] = state['gateway_name']
            if path == '/api/logs':
                selected = history.copy()
                for key, field in (('origin','origin'),('uid','device_uid'),('action','action_key'),('device','device')):
                    if key in query:
                        selected = [event for event in selected if str(event['data'].get(field) if key in ('action','device') else event[field]) == query[key][0]]
                if 'before' in query:
                    at, identifier = query['before'][0].split(',')
                    selected = [event for event in selected if (event['occurred_at'],event['event_id']) < (float(at),identifier)]
                limit = int(query.get('limit',['50'])[0]); more = len(selected)>limit; selected=selected[:limit]
                cursor = f"{selected[-1]['occurred_at']!r},{selected[-1]['event_id']}" if more else None
                return self.reply(dict(events=selected,has_more=more,next_cursor=cursor,cloud_available=scenario!='logs-offline'))
            if path == '/api/datos/gateway/disponibilidad':
                return self.reply(dict(percentage=None,bars=[dict(startMs=(now-900)*1000,endMs=now*1000,percentage=100,state='available',availableNodeSeconds=900,expectedNodeSeconds=900,coveredSeconds=900)]))
            if path == '/api/datos/gateway/recursos':
                return self.reply(dict(points=[dict(timestamp=(now-60)*1000,value=12),dict(timestamp=now*1000,value=13)]))
            if path == '/api/datos/series':
                start = datetime.fromisoformat(query.get('desde', [datetime.fromtimestamp(now-86400).isoformat()])[0].replace('Z', '+00:00')).timestamp()
                end = datetime.fromisoformat(query.get('hasta', [datetime.fromtimestamp(now).isoformat()])[0].replace('Z', '+00:00')).timestamp()
                rows = []
                for channel in query.get('channels', [''])[0].split(','):
                    if not channel:
                        continue
                    lora, cellular = [], []
                    count = 12 if end-start <= 3601 else 420 if end-start >= 7*86400 else 80
                    for index in range(count):
                        point = [start + index * (end-start) / (count-1), None if index in (30,31) else (24 if channel == '81' else 25 if channel == '83' else 48) + math.sin(index/7)]
                        (lora if index < 50 else cellular).append(point)
                    rows.append(dict(channel_id=int(channel), points=lora+cellular, bucket_s=max(1,int((end-start)/2000)), source_points=dict(lora=lora, nbiot=cellular)))
                return self.reply(dict(series=rows))
            if path == '/api/datos/csv':
                return self.reply('fecha,valor\n2026-10-27T12:00:00Z,24.6\n', content_type='text/csv')
            if path in ('/api/debug/gateway', '/api/debug/modbus'):
                if review:
                    return self.stream_diagnostics(path.rsplit('/', 1)[1], query)
                return self.reply('data: INFO gateway Seguimiento local controlado\n\n', content_type='text/event-stream')
            return self.reply(routes[path]) if path in routes else self.reply(dict(detail='Ruta no configurada en la prueba'), 404)

        def do_PUT(self):
            target = re.fullmatch(r'/api/node-backups/([0-9]+)/activation', urlparse(self.path).path)
            if not simulation or not target:
                return self.reply(dict(detail='unsupported'), 404)
            if self.headers.get('X-Modulinkr-CSRF') != 'workspace-fixture':
                return self.reply(dict(detail='identity_csrf_invalid'), 403)
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
            result = simulation.activation(int(target[1]), body)
            return self.reply(result) if result else self.reply(dict(detail='node_activation_conflict'), 409)

        def do_POST(self):
            parsed = urlparse(self.path)
            raw = self.rfile.read(int(self.headers.get('Content-Length', 0)))
            if parsed.path == '/auth/activity':
                return self.reply(dict(step='authenticated', csrf_token='workspace-fixture'))
            if parsed.path == '/login':
                time.sleep(1); self.send_response(303); self.send_header('Location','/'); self.end_headers(); return
            if simulation and parsed.path.startswith('/api/backups/'):
                if self.headers.get('X-Modulinkr-CSRF') != 'workspace-fixture':
                    return self.reply(dict(detail='identity_csrf_invalid'), 403)
                try:
                    return self.reply(backups.post(parsed.path.removeprefix('/api/backups'), raw))
                except (KeyError, TypeError, ValueError) as error:
                    code = str(error) if re.fullmatch('backup_[a-z_]+', str(error)) else 'backup_request_invalid'
                    return self.reply(dict(detail=code), 400)
            body = json.loads(raw or b'{}')
            scenario = current_scenario()
            if simulation:
                if parsed.path.startswith('/api/server-address/'):
                    if self.headers.get('X-Modulinkr-CSRF') != 'workspace-fixture':
                        return self.reply(dict(code='server_address_forbidden'), 403)
                    action = parsed.path.removeprefix('/api/server-address/')
                    pending = address['pending']
                    if action == 'prepare':
                        if pending:
                            return self.reply(dict(code='server_address_pending'), 409)
                        host = body.get('host', '')
                        if not re.fullmatch(r'[a-z0-9.-]+', host):
                            return self.reply(dict(code='server_address_invalid'), 400)
                        if host == address['host']:
                            return self.reply(dict(code='server_address_unchanged'), 409)
                        address['pending'] = dict(request_id=str(next(address_requests)), host=host, nodes=[7],
                                                  clients=['MQTT'], incomplete=True)
                    elif action in ('confirm', 'cancel'):
                        if not pending or pending['request_id'] != body.get('request_id'):
                            return self.reply(dict(code='server_address_expired'), 409)
                        if action == 'confirm':
                            host = pending['host']
                            state['api_url'] = state['api_url'].replace(address['host'], host, 1)
                            state['mqtt']['host'] = address['host'] = host
                        address['pending'] = None
                    else:
                        return self.reply({}, 404)
                    return self.reply(address)
                if parsed.path == '/api/certificates/operations':
                    if self.headers.get('X-Modulinkr-CSRF') != 'workspace-fixture':
                        return self.reply(dict(detail='identity_csrf_invalid'), 403)
                    if body.get('certificate_id') != api_certificate_id or body.get('action') != 'renew':
                        return self.reply(dict(detail='certificate_operation_not_applicable'), 409)
                    request_id = body.get('request_id')
                    if not isinstance(request_id, str) or not re.fullmatch('[a-f0-9]{32}', request_id):
                        return self.reply(dict(detail='invalid_request_id'), 422)
                    with certificate_lock:
                        now = time.time()
                        certificate, operation = api_certificate_snapshot(now)
                        previous = state.get('certificate_operation')
                        if previous and request_id == previous['request_id']:
                            if body.get('expected_fingerprint') != previous['expected_fingerprint']:
                                return self.reply(dict(detail='certificate_operation_conflict'), 409)
                            return self.reply(dict(operation=operation), 202)
                        if certificate['fingerprint'] != body.get('expected_fingerprint'):
                            return self.reply(dict(detail='certificate_fingerprint_changed'), 409)
                        renewal = certificate['actions'][0]
                        if not renewal['available']:
                            return self.reply(dict(detail=renewal['reason']), 409)
                        if operation and operation['state'] == 'requested':
                            return self.reply(dict(detail='certificate_operation_busy'), 409)
                        state['certificate_operation'] = dict(request_id=request_id, requested_at=now,
                                                              expected_fingerprint=certificate['fingerprint'])
                        _, operation = api_certificate_snapshot(now)
                    return self.reply(dict(operation=operation), 202)
                if parsed.path == '/api/bacnet':
                    selected = body.get('selected')
                    settings = body.get('settings')
                    if not isinstance(selected, list) or not all(key in ('read', 'write') for key in selected) or not isinstance(settings, dict):
                        return self.reply(dict(detail='Configuración de prueba no válida'), 400)
                    interfaces = settings.get('interfaces', review_bacnet['interfaces'])
                    if interfaces is not None:
                        if (not isinstance(interfaces, list) or not 1 <= len(interfaces) <= 16
                                or not all(isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,15}', name)
                                           and name not in ('.', '..', 'lo') for name in interfaces)
                                or len(interfaces) != len(set(interfaces))):
                            return self.reply(dict(detail='bacnet_request_invalid'), 422)
                        interfaces = sorted(interfaces)
                    settings = {**settings, 'interfaces': interfaces}
                    if simulation.bacnet_revision != body.get('revision'):
                        return self.reply(dict(detail='bacnet_revision_conflict'), 409)
                    if settings.get('enabled') and settings.get('restrict_write_peers') and 'write' in selected and not settings.get('write_peers'):
                        return self.reply(dict(detail='bacnet_write_peers_required'), 422)
                    for key in sorted(selected):
                        if key not in review_bacnet_instances:
                            review_bacnet_instances[key] = max(review_bacnet_instances.values()) + 1
                    if simulation.bacnet_selection != selected or review_bacnet != settings:
                        review_bacnet.update(settings)
                        simulation.bacnet_revision += 1
                        simulation.bacnet_selection = selected
                    return self.do_GET()
                if parsed.path == '/api/comandos/nodos/7' and body.get('action') in ('set', 'reset', 'hum-corr', 'temp-corr', 'raw-corr'):
                    operations = state.setdefault('review_operations', [])
                    now = time.time()
                    operation = dict(id=len(operations)+2, action=body['action'], device=review_action_device(7, body['action']), value=body.get('value'),
                                     state='confirmed', verification='unavailable', created=now, updated=now, transport='lora')
                    operations.append(operation)
                    history.insert(0, dict(event_id=hashlib.sha256(str(now).encode()).hexdigest()[:32],
                        occurred_at=now, observed_at=now, origin=7, device_uid=review_data.nodes[0]['device_uid'],
                        code='write.state', level='info', source='operation', data=dict(operation_id=operation['id'],
                            action_key=body['action'], device=operation['device'], state='confirmed', value=body.get('value'),
                            name={'set': 'Consigna', 'reset': 'Reiniciar contador', 'temp-corr': 'Corrección de temperatura',
                                  'hum-corr': 'Corrección de humedad', 'raw-corr': 'Correcciones T/H'}.get(body['action']),
                            unit='°C' if body['action'] in ('set', 'temp-corr') else '% HR' if body['action'] == 'hum-corr' else None,
                            kind='action' if body['action'] == 'reset' else 'number')))
                    state.setdefault('review_control_values', {})[body['action']] = body.get('value')
                    return self.reply(operation)
                if parsed.path in ('/api/firmware/campaigns', '/api/firmware/campaigns/availability',
                                   '/api/firmware/campaigns/preview', '/api/config/lora/firmware/instalar',
                                   '/api/config/lora/firmware/seleccion') and not review_package_ready('nodes'):
                    return self.reply(dict(code='campaign_image_unavailable'), 409)
                match = re.fullmatch(r'/api/node-backups/([0-9]+)/(comparison|revisions/1/restore)', parsed.path)
                if match and int(match[1]) in review_configs:
                    origin = int(match[1])
                    config = review_configs[origin]
                    revision = review_revisions[origin]
                    if match[2] == 'comparison':
                        try:
                            same = json.loads(body.get('configuration', '')) == config
                        except (TypeError, ValueError):
                            same = False
                        current = 'match' if same else 'different'
                        if body.get('device_uid') != revision['device_uid']:
                            current = 'device_mismatch'
                        return self.reply(dict(state=current, revision=revision))
                    if body.get('device_uid') == revision['device_uid']:
                        return self.reply(dict(device_uid=revision['device_uid'], configuration=config))
                    return self.reply(dict(detail='node_configuration_revision_conflict'), 409)
                result = simulation.post(parsed.path, body)
                if parsed.path == '/api/integrations/mcp/clients' and result == dict(detail='external_mcp_duplicate'):
                    return self.reply(result, 409)
                if result is not None:
                    return self.reply(result)
            if scenario == 'gui-final-login' and parsed.path in ('/auth/start', '/auth/step'):
                if body.get('fields', {}).get('username') != 'revision':
                    return self.reply(dict(step='credentials', csrf_token='workspace-fixture',
                                           errors=[dict(field='password', code='invalid_credentials')]))
                state['signed_in'] = True
                return self.reply(dict(detail='fixture_auth_reply_interrupted'), 502)
            if scenario == 'gui-final-updates':
                if review and parsed.path == '/api/updates/schedules':
                    if self.headers.get('X-Modulinkr-CSRF') != 'workspace-fixture':
                        return self.reply(dict(detail='identity_csrf_invalid'), 403)
                    result = review_schedule(body)
                    return self.reply(result) if result else self.reply(dict(detail='update_schedule_conflict'), 409)
                if parsed.path == '/api/updates/check':
                    with update_lock:
                        update_state['checked_at'] = time.time()
                    if review:
                        return self.reply(review_updates())
                    return self.reply(dict(ok=True))
                if parsed.path == '/api/updates/preferences' and type(body.get('automatic')) is bool:
                    with update_lock:
                        update_state['automatic'] = body['automatic']
                    return self.reply(dict(ok=True))
                if review and parsed.path.startswith(('/api/updates/prepare/', '/api/updates/install/')):
                    action, _, component = parsed.path.removeprefix('/api/updates/').partition('/')
                    return self.reply(*start_review_update(action, component, body.get('sha256')))
                if parsed.path.startswith('/api/updates/prepare/'):
                    component = parsed.path.rsplit('/', 1)[-1]
                    if component not in ('gateway', 'nodes', 'radio') or body.get('sha256') != update_catalog[component]['sha256']:
                        return self.reply(dict(detail='update_package_changed'), 409)
                    if component == 'gateway':
                        update_state['started'] = time.time()
                    return self.reply(dict(ok=True))

            if parsed.path == '/api/firmware/attempts/usb':
                source = self.headers.get('X-Modulinkr-Events')
                firmware_requests.append(dict(method='POST', path=parsed.path, body=body, source=source))
                operation, stage = body.get('operation_id'), body.get('state')
                if source != '1':
                    return self.reply(dict(detail='firmware_attempt_source_required'), 403)
                if not isinstance(operation, str) or stage not in ('requested', 'confirmed', 'failed'):
                    return self.reply(dict(detail='firmware_attempt_invalid'), 400)
                request = firmware_stages.get((operation, 'requested'))
                if stage != 'requested' and (request is None or any(request.get(key) != body.get(key) for key in ('origin', 'device_uid'))
                        or request.get('version', body.get('version')) != body.get('version')):
                    return self.reply(dict(detail='firmware_attempt_request_missing'), 409)
                key = (operation, 'requested' if stage == 'requested' else 'result')
                existing = firmware_stages.setdefault(key, body)
                if existing != body:
                    return self.reply(dict(detail='firmware_attempt_conflict'), 409)
                identifier = hashlib.sha256('/'.join(key).encode()).hexdigest()[:32]
                if stage == 'failed':
                    firmware_failures.setdefault(identifier, dict(attempt_id=identifier, at=time.time(), channel='usb',
                        origin=body.get('origin'), device_uid=body.get('device_uid'), version=body.get('version'),
                        phase=body.get('phase'), reason=body.get('reason'), node_name=None))
                if review and stage == 'confirmed' and body.get('version') == update_versions['nodes'] and review_package_ready('nodes'):
                    usb_origin = {'aaaaaaaaaaaa': 7, 'bbbbbbbbbbbb': 23}.get(body.get('device_uid'))
                    if usb_origin is not None and usb_origin == body.get('origin'):
                        with simulation.campaign_lock:
                            for node in review_data.nodes:
                                if node['origin'] == usb_origin:
                                    node.update(fw_version=body['version'], version_current=True, version_observed_at=time.time())
                                    break
                return self.reply(dict(event_id=identifier, state='recorded'))
            if parsed.path == '/api/logs/usb':
                state.setdefault('usb_events', []).append(body)
                return self.reply(dict(state='recorded'))
            if parsed.path == '/api/radio/firmware/update':
                if set(body) != {'expected_version', 'expected_image_id', 'recovery'}:
                    return self.reply(dict(error='radio_update_request_invalid'), 400)
                with update_lock:
                    if review:
                        update_progress()
                        radio = review_radio_firmware()
                        if type(body['recovery']) is not bool:
                            return self.reply(dict(error='radio_update_request_invalid'), 400)
                        if body['expected_version'] != radio['available_version'] or body['expected_image_id'] != radio['available_image_id']:
                            return self.reply(dict(error='radio_image_changed'), 409)
                        if not body['recovery'] and radio['comparison'] == 'current':
                            return self.reply(dict(error='radio_image_already_installed'), 409)
                        if radio['updating']:
                            return self.reply(dict(error='radio_update_busy'), 409)
                    state['radio_job'] = dict(id='fixture-radio', state='running', phase='preparing', code=None)
                    if review:
                        state['radio_job']['version'] = radio['available_version']
                    state['radio_polls'] = 0
                    return self.reply(state['radio_job'].copy(), 202)
            if parsed.path in ('/api/cloud/connection','/api/cloud/connection/test'):
                cloud_requests.append(dict(path=parsed.path,body=body))
                scenario=Path(state_file).read_text().strip() if Path(state_file).exists() else 'normal'
                if set(body)!={'url'} or not body['url'].startswith('https://'):
                    return self.reply(dict(error={'code':'api_url_invalid'}),400)
                if parsed.path.endswith('/test'):
                    time.sleep(0.2)
                    code = 'api_unavailable' if 'unreachable' in body['url'] else cloud_state(scenario)['identity'].get('code')
                    return self.reply(dict(error={'code':code}),503) if code else self.reply(dict(ok=True,code='api_connection_verified'))
                state['api_url']=body['url'].rstrip('/')
                return self.reply(dict(ok=True))
            if parsed.path.startswith('/api/conexiones/red/'):
                action = parsed.path.rsplit('/',1)[-1]
                if action == 'perfil':
                    profile=copy.deepcopy(network_profiles.get(body.get('interface')))
                    if not profile: return self.reply(dict(error={'code': 'network_interface_missing'}, field='interface'),400)
                    if profile['kind']=='wifi': profile['ssid']=body.get('ssid','')
                    return self.reply(profile)
                if action == 'preparar':
                    try: draft=validate_profile(body)
                    except NetworkInputError as error: return self.reply(dict(error={'code': error.code},code='invalid',field=error.field),400)
                    draft.pop('password',None)
                    state['network_draft']=draft
                    scenario=Path(state_file).read_text().strip() if Path(state_file).exists() else 'normal'
                    state['network_deadline']=time.time()+(5 if scenario=='network-timeout' else 120)
                    state['network_job']=dict(id='fixture-network',interface=draft['interface'],state='prepared',remaining_s=120,connected=False,can_confirm=False,offline=draft['kind']=='ethernet')
                    return self.reply(network_job())
                job=network_job()
                if not job or body.get('id')!=job['id']: return self.reply(dict(error={'code': 'network_change_missing'}),409)
                if action=='activar': job.update(state='applying',connected=not job['offline'],can_confirm=True)
                elif action=='conservar' and job['can_confirm'] and job['state']=='applying':
                    network_profiles[job['interface']]=state['network_draft']
                    job.update(state='confirmed',can_confirm=False)
                else: return self.reply(dict(error={'code': 'network_change_missing'}),409)
                return self.reply(job)
            if parsed.path == '/api/logs/usb':
                return self.reply(dict(event_id=body['request_id'],state='recorded'))
            if parsed.path == '/api/sistema/notificaciones/clear-read':
                if self.headers.get('X-Modulinkr-Notifications') != '1' or body.get('confirm') is not True:
                    return self.reply(dict(detail='notification_confirmation_required'), 403)
                state.setdefault('cleared_ids', set()).update(state.get('read_ids', set()))
                self.path = '/api/sistema/notificaciones?' + parsed.query
                return self.do_GET()
            if parsed.path == '/api/sistema/notificaciones/leidas':
                if self.headers.get('X-Modulinkr-Notifications') != '1':
                    return self.reply(dict(detail='Confirmación ausente'), 403)
                state.setdefault('read_ids', set()).update(body.get('ids', state.get('inbox_ids', set())))
                self.path = '/api/sistema/notificaciones?' + parsed.query
                return self.do_GET()
            if usb and parsed.path == '/api/identidad/configurar':
                if body.get('device_uid') not in ('aaaaaaaaaaaa', 'bbbbbbbbbbbb'):
                    return self.reply(dict(detail='Identidad no coincidente'), 409)
                time.sleep(2)
                return self.reply(dict(config=body['config']))
            if parsed.path == '/api/mqtt/probar':
                return self.reply(dict(ok=True,state='verified',fingerprint='a'*64))
            if parsed.path == '/api/mqtt/guardar':
                state['mqtt'] = {key: value for key, value in body.items() if key != 'password'}
                return self.reply(dict(ok=True))
            if parsed.path in ['/api/config/lora/firmware/comprobar', '/api/config/lora/firmware/automatico/desactivar']:
                if body != dict(id=1, origin=7):
                    return self.reply(dict(detail='Operación no coincidente'), 409)
                if parsed.path.endswith('/comprobar'):
                    state['firmware_checked'] = True
                else:
                    state['firmware_auto'] = False
                return self.reply(dict(ok=True))
            if parsed.path == '/api/ajustes':
                if 'gateway_name' in body:
                    state['gateway_name'] = body['gateway_name']
                    return self.reply(dict(ok=True, gateway_name=state['gateway_name']))
                if 'locale' in body:
                    state['locale'] = body['locale']
                    return self.reply(dict(ok=True, locale=state['locale']))
                state['timezone'] = body['timezone']
                return self.reply(dict(ok=True, timezone=state['timezone']))
            if parsed.path in ['/api/config/mesh/leer', '/api/config/mesh/enviar', '/api/config/lora/firmware/seleccion']:
                if parsed.path == '/api/config/mesh/leer':
                    if review:
                        origin = body.get('origin')
                        if not any(node['origin'] == origin for node in review_data.nodes):
                            return self.reply(dict(detail='Nodo no encontrado'), 404)
                        state.setdefault('review_mesh_reads', {})[str(origin)] = time.monotonic()
                        return self.reply(dict(id=origin, ids=[origin]))
                    state['read_poll'] = 0
                if parsed.path == '/api/config/mesh/enviar':
                    state['write_poll'] = 0
                return self.reply(dict(id=1, ids=[1]))
            return self.reply(dict(detail='Mutación fuera del alcance de la prueba'), 409)
    return Handler


class WorkspaceServer(ThreadingHTTPServer):
    # La primera vista solicita varios módulos y fuentes en paralelo.
    request_queue_size = 128


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dist', required=True)
    parser.add_argument('--port', type=int, default=58312)
    parser.add_argument('--state', default='/private/tmp/modulinkr-workspace-scenario-20261027')
    parser.add_argument('--usb', action='store_true')
    parser.add_argument('--review', action='store_true', help='Activa la demostración local con siete nodos y USB simulado.')
    parser.add_argument('--review-network', choices=('wifi', 'ethernet', 'both'), default='wifi',
                        help='Conexiones activas simuladas en la demostración local.')
    args = parser.parse_args()
    handler = create_handler(args.dist, args.state, args.usb or args.review, args.review, review_network=args.review_network)
    server = WorkspaceServer(('127.0.0.1', args.port), handler)
    print(f'HTTP 127.0.0.1:{args.port}; dist={args.dist}', flush=True)
    server.serve_forever()
