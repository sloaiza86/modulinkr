"""Trabajo de puesta en marcha, persistente y sin contraseñas en su estado."""

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field, replace
import fcntl
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

import cloud_identity
import backup_radio_profile as radio
from cloud_client import CloudClient, CloudError, CloudSettings, IDENTITY_DIRECTORY
from identity_session import IdentitySettings
from keycloak_auth import AuthenticationError, GatewayAdapter, IdentityNotYetValid
import mqtt_identity
import netstatus
from setup_bundle import load_bundle, remote_program
from setup_ssh import host_address
from setup_state import SESSION_LIFETIME, SetupError, management_origins, viewer_origin
from cohosted_identity import PrivateTransport
import setup_tls
import viewer_identity as viewer


LOG = logging.getLogger('modulinkr.setup')
RADIO_FIELDS = {'region', 'frequency_hz', 'sf', 'bw_khz', 'network_id', 'max_ttl',
                'tx_power_dbm', 'band', 'confirmed'}


def confirmed_radio(payload):
    if payload.get('confirmed') is not True:
        raise SetupError('setup_radio_confirmation_required')
    if payload.get('band') not in ('HF', 'LF'):
        raise SetupError('setup_radio_band_mismatch')
    settings = {k: v for k, v in payload.items() if k != 'confirmed'}
    try:
        band = radio.radio_band(settings['region'], settings['frequency_hz'], settings['bw_khz'])
        if settings['band'] != band:
            raise SetupError('setup_radio_band_mismatch')
        radio.validate_profile({**settings, 'security_enabled': False})
    except (KeyError, radio.RadioBackupError):
        raise SetupError('setup_radio_profile_invalid') from None
    return settings


FIELDS = {'mode', 'address', 'sshUser', 'sshFingerprint', 'administrator', 'administratorPassword',
          'gatewayCertificate', 'serverCertificate'}
MODES = {'existing', 'native', 'container', 'cohosted'}
PUBLIC_KEY = Path('/etc/modulinkr/update-catalog.pub')
INSTALL_STAGES = {'connection', 'data_services', 'acme_client', 'service_certificate', 'api',
                  'keycloak', 'mqtt', 'tls_renewal', 'management', 'container_image',
                  'container_services', 'server_installation', 'gateway_certificate', 'gateway_checks'}


@dataclass
class InstallationAttempt:
    session: str | None
    inputs: dict
    origin: str
    uid: str = ''
    csr: str = ''
    profile: dict | None = None
    confirmed: set = field(default_factory=set)
    backup_peer: dict | None = field(default=None, repr=False)


def destination_mode(mode, platform, origin, host):
    """El mismo equipo solo necesita una entrada HTTPS si los dos servicios usan Docker."""
    local = {urlsplit(item).hostname for item in management_origins(origin)}
    configured = os.environ.get('MODULINKR_COHOSTED_SERVER_HOST')
    if configured:
        local.add(host_address(configured))
    if host in local:
        if platform == 'container' and mode in ('container', 'cohosted'):
            return 'cohosted'
        raise SetupError('setup_request_invalid')
    if mode not in ('container', 'native'):
        raise SetupError('setup_request_invalid')
    return mode


def _enrollment_target(address):
    if '://' not in address:
        return {'host': host_address(address), 'api_port': None}
    try:
        url = urlsplit(CloudSettings(address, '', '').base_url())
    except CloudError:
        raise SetupError('setup_request_invalid') from None
    return {'host': url.hostname, 'api_port': url.port or 443}


def validated(details, platform, origin, remote):
    if details.keys() != FIELDS or any(not isinstance(details[field], str) for field in FIELDS - {'gatewayCertificate', 'serverCertificate'}):
        raise SetupError('setup_request_invalid')
    mode, name, password = (details[key] for key in ('mode', 'administrator', 'administratorPassword'))
    if (mode not in MODES or mode == 'cohosted' and platform != 'container'
            or not re.fullmatch(r'[a-z][a-z0-9._-]{0,63}', name)
            or not (1 if mode == 'existing' else 12) <= len(password) <= 256
            or any(ord(character) < 32 for character in password)):
        raise SetupError('setup_request_invalid')
    try:
        primary = os.environ.get('MODULINKR_SETUP_ORIGIN') or origin
        gateway_certificate = setup_tls.choice(details['gatewayCertificate'], urlsplit(primary).hostname)
        selected = viewer_origin(setup_tls.origin_for_host(origin, gateway_certificate['host']))
        if re.fullmatch(r'[0-9.]+', gateway_certificate['host']) and selected not in management_origins(primary):
            raise ValueError('setup_origin_invalid')
    except ValueError as error:
        code = str(error)
        if code in ('setup_origin_invalid', 'setup_certificate_host_invalid'):
            code = 'setup_gateway_host_invalid'
        raise SetupError(code) from None
    credentials = {'mode': mode, 'admin': name, 'password': password, 'gateway_certificate': gateway_certificate}
    if mode == 'existing':
        if details['serverCertificate'] is not None:
            raise SetupError('setup_request_invalid')
        return {**credentials, **_enrollment_target(details['address'])}
    host = host_address(details['address'])
    credentials['mode'] = destination_mode(mode, platform, origin, host)
    if remote is None:
        raise SetupError('setup_ssh_check_required')
    try:
        server_certificate = setup_tls.choice(details['serverCertificate'], host)
        if server_certificate['mode'] == 'organization':
            setup_tls.check_material(server_certificate['host'], server_certificate['certificate'],
                                     server_certificate['key'], server_certificate['authority'])
    except ValueError as error:
        raise SetupError(str(error)) from None
    return {**credentials, 'host': server_certificate['host'], 'remote': remote, 'server_certificate': server_certificate}


def _json(path, maximum=160_000, *, confidential=False):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        metadata = os.fstat(stream.fileno())
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_mode & (0o077 if confidential else 0o022)
                or metadata.st_uid not in (0, os.geteuid()) or metadata.st_size > maximum):
            raise SetupError('setup_storage_unavailable')
        raw = stream.read(maximum + 1)
        if not 0 < len(raw) <= maximum:
            raise SetupError('setup_storage_unavailable')
        result = json.loads(raw)
    if not isinstance(result, dict):
        raise SetupError('setup_storage_unavailable')
    return result


def _write(path, content):
    cloud_identity.write_atomic(path, json.dumps(content, separators=(',', ':')).encode(), mode=0o600)


def _existing(inputs):
    handoff = Path(os.environ.get('MODULINKR_SETUP_HANDOFF', '/etc/modulinkr/gateway-enrollment.json'))
    try:
        value = _json(handoff, confidential=True)
    except FileNotFoundError:
        raise SetupError('setup_enrollment_required') from None
    # El perfil de vinculación fija el puerto cuando solo se indica el nombre del Servidor.
    try:
        api = urlsplit(CloudSettings(value.get('api', ''), '', '').base_url())
    except (CloudError, TypeError):
        raise SetupError('setup_enrollment_required') from None
    if api.hostname != inputs['host'] or inputs['api_port'] not in (None, api.port or 443):
        raise SetupError('setup_enrollment_required')
    return value


def check_enrollment(address):
    _existing(_enrollment_target(address))


def _identity_digest(settings):
    return sha256(json.dumps(vars(settings), sort_keys=True).encode()).hexdigest()


class SetupActivation:
    """Conserva el diálogo de identidad exclusivamente en el proceso del Gateway."""

    def __init__(self):
        self.lock = threading.Lock()
        self.client = None
        self.token = None
        self.expires = 0
        self.identity_digest = None
        self.recovery_confirmation = None

    def _close(self):
        client, self.client = self.client, None
        self.token = None
        self.recovery_confirmation = None
        self.identity_digest = None
        if client is not None:
            client.close()

    def state(self, token):
        with self.lock:
            if self.token != token or time.monotonic() >= self.expires:
                self._close()
            return self.client.public_state() if self.client is not None else {'step': 'credentials'}

    def advance(self, token, state, deployment, fields, *, start):
        if not isinstance(fields, dict) or len(fields) > 4:
            raise SetupError('setup_request_invalid')
        with self.lock:
            if self.token != token or time.monotonic() >= self.expires:
                self._close()
            if not start and self.recovery_confirmation:
                if fields != {'gatewayRecovery': self.recovery_confirmation, 'saved': True} or fields.get('saved') is not True:
                    raise SetupError('setup_request_invalid')
                deployment.prepare_welcome(token, state, self.identity_digest)
                self._close()
                return {'step': 'authenticated'}
            try:
                if start:
                    if set(fields) != {'username', 'password'} or any(not isinstance(value, str) for value in fields.values()):
                        raise SetupError('setup_request_invalid')
                    if fields['username'] != deployment.activation_administrator():
                        raise SetupError('setup_credentials_invalid')
                    settings = IdentitySettings.load(deployment.pending_identity)
                    self._close()
                    self.client = GatewayAdapter(settings.issuer, settings.client_id, settings.client_secret,
                                                 settings.public_origin + '/auth/callback', **settings.transport_options())
                    self.token = token
                    self.identity_digest = _identity_digest(settings)
                    self.expires = time.monotonic() + 15 * 60
                    self.client.start()
                if self.client is None:
                    return {'step': 'credentials'}
                result = self.client.submit(fields)
                if result['step'] == 'authenticated':
                    try:
                        access = self.client.claims.get('realm_access')
                        roles = access.get('roles', ()) if isinstance(access, dict) else ()
                        logged_out = self.client.logout()
                        if 'modulinkr-admin' not in roles:
                            raise SetupError('setup_credentials_invalid')
                        if not logged_out:
                            raise SetupError('setup_request_failed')
                        from backup_api import recovery_state
                        from server_recovery_state import RecoveryError
                        try:
                            code = recovery_state().issue(rotate=True)
                        except RecoveryError as error:
                            raise SetupError('setup_storage_unavailable') from error
                        self.recovery_confirmation = uuid4().hex
                        return {'step': 'gateway_recovery', 'code': code, 'confirmation': self.recovery_confirmation}
                    finally:
                        if self.recovery_confirmation:
                            client, self.client = self.client, None
                            client.close()
                        else:
                            self._close()
                return result
            except (AuthenticationError, httpx.HTTPError) as error:
                self._close()
                if isinstance(error, IdentityNotYetValid):
                    raise SetupError('setup_identity_not_yet_valid') from error
                if isinstance(error, AuthenticationError):
                    raise SetupError('setup_request_failed') from error
                raise SetupError('setup_server_unreachable') from error


def _remote(inputs, origin, uid, csr, phase, *, probe=False):
    bundle_directory = Path(os.environ.get('MODULINKR_SETUP_BUNDLE_DIRECTORY', '/opt/modulinkr/install-material'))
    key = PUBLIC_KEY if PUBLIC_KEY.is_file() else Path('/opt/modulinkr/update-catalog.pub')
    data = load_bundle(bundle_directory, key)
    configuration = {name: inputs[name] for name in ('mode', 'host', 'admin')}
    configuration.update(uid=uid, csr=csr)
    if not probe:
        configuration.update(gateway_origin=origin, password=inputs['password'],
                             server_certificate=inputs['server_certificate'],
                             gateway_certificate_mode=inputs['gateway_certificate']['mode'])
    remote = inputs.get('remote')
    if remote is None:
        raise SetupError('setup_docker_required')
    if not probe:
        # La identidad persistente se limita a las copias del Servidor.
        from scheduled_server_backup import prepare, verify_installation
        configuration['backup_public_key'], peer = prepare(remote, inputs['host'], inputs['mode'])
    with remote.connect() as command:
        command('check', timeout=20)
        if not probe and inputs['mode'] in {'container', 'cohosted'}:
            command('docker', timeout=30)
        if not probe:
            phase('installing')
        value = json.loads(command('run', remote_program(data, configuration, probe=probe), timeout=25 if probe else 2450))
    if not isinstance(value, dict):
        raise SetupError('setup_request_failed')
    if probe:
        return value.get('state')
    api_host = urlsplit(CloudSettings(value.get('api', ''), '', '').base_url()).hostname
    if api_host != inputs['host']:
        raise SetupError('setup_server_unreachable')
    try:
        verify_installation(peer, value.pop('backup_access', None))
    except SetupError:
        raise SetupError('bootstrap_stage:management:mqtt') from None
    return value, peer


def _verify_login(settings, inputs):
    client = GatewayAdapter(settings.issuer, settings.client_id, settings.client_secret,
                            settings.public_origin + '/auth/callback', **settings.transport_options())
    try:
        if client.start().get('step') != 'credentials':
            raise SetupError('setup_credentials_invalid')
        reply = client.submit({'username': inputs['admin'], 'password': inputs['password']})
        if reply.get('step') in {'credentials', 'error', 'expired'}:
            raise SetupError('setup_credentials_invalid')
    except (httpx.HTTPError, AuthenticationError, CloudError):
        raise SetupError('setup_server_unreachable') from None
    finally:
        client.close()


def _apply(profile, inputs, origin, uid, pending, gateway_tls, confirmed, checking):
    if profile.keys() != {'api', 'client_certificate', 'issuer_root', 'server_ca', 'identity'}:
        raise SetupError('setup_request_invalid')
    if not all(isinstance(profile[name], str) for name in ('api', 'client_certificate', 'issuer_root', 'server_ca')):
        raise SetupError('setup_request_invalid')
    if not isinstance(profile['identity'], dict):
        raise SetupError('setup_request_invalid')
    api_directory = cloud_identity.private_directory(IDENTITY_DIRECTORY)
    certificate, issuer_root, server_ca = (api_directory / name for name in ('setup-client.pem', 'setup-issuer.pem', 'setup-server.pem'))
    for name, path in (('client_certificate', certificate), ('issuer_root', issuer_root), ('server_ca', server_ca)):
        cloud_identity.write_atomic(path, profile[name].encode(), 0o600)
    try:
        configuration = CloudSettings(profile['api'], str(certificate), str(api_directory / 'client.key'), str(server_ca), profile['api'])
        url = configuration.base_url().rstrip('/')
        shared = inputs['mode'] == 'cohosted'
        identity = IdentitySettings(**{**profile['identity'], 'ca_certificate': str(server_ca), 'cohosted': shared})
        if urlsplit(url).hostname != inputs['host'] or urlsplit(identity.issuer).hostname != inputs['host']:
            raise SetupError('setup_origin_invalid')
        if shared and identity.issuer != 'https://' + inputs['host'] + '/realms/modulinkr':
            raise SetupError('setup_origin_invalid')
        if identity.public_origin != origin:
            raise SetupError('setup_origin_invalid')
        checking('keycloak')
        context = setup_tls.trusted_context(profile['server_ca'])
        transport = PrivateTransport(identity.issuer, context) if shared else None
        with httpx.Client(verify=context, transport=transport, trust_env=False, follow_redirects=False, timeout=7) as http:
            deadline = time.monotonic() + 75
            while True:
                try:
                    discovery = http.get(identity.issuer + '/.well-known/openid-configuration')
                    if discovery.is_success and discovery.json().get('issuer') == identity.issuer:
                        break
                except (httpx.ConnectError, httpx.ReadTimeout):
                    pass
                if time.monotonic() >= deadline:
                    raise SetupError('setup_server_unreachable')
                time.sleep(2)
        _verify_login(identity, inputs)
        checking('api')
        client = CloudClient(configuration)
        try:
            if client.identity['device_uid'] != uid:
                raise SetupError('setup_radio_required')
            deadline = time.monotonic() + 45
            while True:
                try:
                    initial = client.request('GET', 'system/status', timeout=8)
                    if isinstance(initial, dict) and initial.get('connected') is True:
                        break
                except CloudError as error:
                    upstream_pending = error.code == 'api_request_rejected' and error.status in {502, 503, 504}
                    if not upstream_pending and error.code != 'api_unavailable':
                        raise
                if time.monotonic() >= deadline:
                    raise SetupError('setup_server_unreachable')
                time.sleep(2)
        finally:
            client.close()
        confirmed('server')
        cloud_identity.activate_certificate(api_directory, uid, certificate, issuer_root, server_ca=server_ca)
        _write(api_directory / 'endpoint.json', {'url': url, 'trusted_origin': url})
        configuration = replace(configuration, certificate=str(api_directory / 'client.pem'), ca_file=str(api_directory / 'server-ca.pem'))
        if inputs['gateway_certificate']['mode'] == 'public_acme':
            checking('gateway_certificate')
            _prepare_gateway_acme(configuration, inputs['gateway_certificate']['host'], gateway_tls)
        checking('mqtt')
        directory = mqtt_identity.MQTT_DIRECTORY / 'gateway'
        verified = None

        def verify_broker(host, port, settings):
            nonlocal verified
            if host_address(host) != inputs['host'] or type(port) is not int or not 1 <= port <= 65535:
                raise SetupError('setup_server_unreachable')
            try:
                result = mqtt_identity.tls_probe(host, port, settings)
            except OSError:
                raise SetupError('setup_server_unreachable') from None
            verified = (host, port)
            return result

        mqtt = mqtt_identity.ensure_identity(configuration, uid, directory, 'gateway_mqtt', probe=verify_broker)
        broker = mqtt['broker']
        if broker.get('mtls_enabled') is not True:
            raise SetupError('setup_server_unreachable')
        # Al reintentar con un certificado vigente, ensure_identity omite la conexión TLS.
        if verified != (broker['host'], broker['port']):
            active = replace(configuration, certificate=str(directory / 'client.pem'),
                             key=str(directory / 'client.key'), ca_file=str(directory / 'broker-ca.pem'))
            verify_broker(broker['host'], broker['port'], active)
        _write(mqtt_identity.MQTT_DIRECTORY / 'connection.json', {'host': broker['host'], 'port': broker['port']})
        # La sesión normal se activa después de comprobar la radio y la sesión MQTT.
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            observer = netstatus.gateway_link_state()
            if observer['lora_link'] is True and observer['mqtt_connected'] is True:
                confirmed('mqtt')
                _write(pending, {**identity.__dict__, 'ca_certificate': str(api_directory / 'server-ca.pem')})
                return
            time.sleep(1)
        raise SetupError('setup_radio_required' if observer['lora_link'] is not True else 'setup_server_unreachable')
    finally:
        for temporary in (certificate, issuer_root, server_ca):
            temporary.unlink(missing_ok=True)


def _prepare_gateway_acme(configuration, host, destination):
    client = CloudClient(configuration)
    try:
        work = viewer.private_directory(destination.parent / 'setup-acme')
        identifier = work / 'request-id'
        state = _json(identifier) if identifier.is_file() else {}
        if state.get('host') != host:
            state = {'host': host, 'id': uuid4().hex}
            _write(identifier, state)
        mode, chain, key, trust = viewer._from_vm(client, work, state['id'], host, None, None, False, 'public_acme')
        setup_tls.check_material(host, chain.decode(), key.decode(), '')
        viewer._install(destination, mode, chain, key, trust, staged=True)
    except (CloudError, ValueError) as error:
        code = error.code if isinstance(error, CloudError) else str(error)
        raise SetupError(code if re.fullmatch(r'(viewer|setup)_[a-z_]+', code) else 'setup_acme_issuance_failed') from None
    finally:
        client.close()


@contextmanager
def _activate_gateway_tls(candidate):
    live = viewer.DIRECTORY / 'live'
    if (os.environ.get('MODULINKR_WEB_CERT') != str(live / viewer.CERTIFICATE)
            or os.environ.get('MODULINKR_WEB_KEY') != str(live / viewer.PRIVATE_KEY)
            or not candidate.is_dir() or candidate.is_symlink() or not live.is_dir() or live.is_symlink()):
        raise SetupError('setup_gateway_certificate_unavailable')
    previous = live.with_name('.setup-previous-' + uuid4().hex)
    live.rename(previous)
    try:
        candidate.rename(live)
        yield
    except BaseException:
        if live.exists():
            live.rename(candidate)
        previous.rename(live)
        raise
    shutil.rmtree(previous, ignore_errors=True)


def recovery_gateway_tls(origin):
    """Se comprueba el certificado antes de modificar el Servidor o el Gateway."""
    host = urlsplit(origin).hostname
    try:
        names = viewer.recovery_names(host)
    except (KeyError, OSError, ValueError):
        raise SetupError('setup_gateway_certificate_unavailable') from None
    return nullcontext() if names is None else _restore_local_tls(host, names)


@contextmanager
def _restore_local_tls(host, names):
    with tempfile.TemporaryDirectory(dir=viewer.DIRECTORY) as directory:
        try:
            if viewer.recovery_names(host) != names:
                raise SetupError('setup_gateway_certificate_unavailable')
            boot = urlsplit(os.environ['MODULINKR_SETUP_ORIGIN']).hostname
            viewer._local_pair(Path(directory), boot, (*names, host))
        except (KeyError, OSError, ValueError):
            raise SetupError('setup_gateway_certificate_unavailable') from None
        with _activate_gateway_tls(Path(directory) / 'live'):
            yield


class Deployment:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.result = self.directory / 'deployment.json'
        self.pending_identity = self.directory / 'pending-identity.json'
        self.gateway_tls = viewer.DIRECTORY / 'setup-candidate'
        self.lock_file = self.directory / 'deployment.lock'
        self.attempt = None
        self.attempt_timer = None
        self.attempt_lock = threading.Lock()

    def _forget(self, attempt):
        with self.attempt_lock:
            if self.attempt is attempt:
                self.attempt = None
                if self.attempt_timer is not None:
                    self.attempt_timer.cancel()
                    self.attempt_timer = None

    def _remember(self, attempt):
        with self.attempt_lock:
            if self.attempt_timer is not None:
                self.attempt_timer.cancel()
            self.attempt = attempt
            self.attempt_timer = threading.Timer(SESSION_LIFETIME, self._forget, args=(attempt,))
            self.attempt_timer.daemon = True
            self.attempt_timer.start()

    def _lock(self):
        descriptor = os.open(self.lock_file, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        lock = os.fdopen(descriptor, 'w')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            return None
        return lock

    def status(self, session=None):
        try:
            state = _json(self.result)
        except FileNotFoundError:
            raise SetupError('setup_deployment_missing') from None
        if state['phase'] in {'checking', 'installing', 'connecting'}:
            lock = self._lock()
            if lock is not None:
                with lock:
                    state = _json(self.result)
                    if state['phase'] in {'checking', 'installing', 'connecting'}:
                        interrupted = state['phase'] == 'installing'
                        state = {'phase': 'uncertain', 'error': 'setup_install_status_unknown'} if interrupted else {
                            'phase': 'failed', 'error': 'setup_request_failed'}
                        _write(self.result, state)
        if state['phase'] == 'ready':
            state['gatewayAuthority'] = (self.gateway_tls / 'issuer-root.pem').is_file()
        result = {key: value for key, value in state.items() if key in {
            'phase', 'error', 'gatewayAuthority', 'failedStage', 'lastCompleted', 'recovery', 'confirmed'}}
        attempt = self.attempt
        if attempt is None or attempt.session != session:
            result.pop('recovery', None)
        return result

    def configure_radio(self, payload, restore, state, token):
        import setup_radio
        lock = self._lock()
        if lock is None:
            raise SetupError('setup_radio_unconfirmed')
        with lock:
            if self.pending_identity.is_file():
                raise SetupError('setup_closed')
            if setup_radio.request(state, token)['phase'] != 'ready':
                raise SetupError('setup_radio_retry')
            marker = self.directory / 'radio-confirmed.json'
            hardware = self.directory / 'radio-hardware.json'
            marker.unlink(missing_ok=True)
            hardware.unlink(missing_ok=True)
            try:
                if restore:
                    if payload['confirmed'] is not True or payload['band'] not in ('HF', 'LF'):
                        raise SetupError('setup_radio_confirmation_required')
                    _write(hardware, {'band': payload['band']})
                    LOG.info('event=setup.radio_hardware_confirmed band=%s restore=true', payload['band'])
                    return
                settings = confirmed_radio(payload)
                if not netstatus.radio_present():
                    raise SetupError('setup_radio_required')
                uid = cloud_identity.local_uid(netstatus.DB_PATH)
                radio.commission_radio(settings, database=netstatus.DB_PATH, device_uid=uid)
                _write(marker, {'uid': uid, 'settings': settings})
            except SetupError as error:
                LOG.warning('event=setup.radio_rejected reason=%s', error)
                raise
            except (ValueError, sqlite3.Error, OSError) as error:
                LOG.warning('event=setup.radio_failed reason=%s',
                            str(error) if isinstance(error, radio.RadioBackupError) else type(error).__name__)
                raise SetupError('setup_radio_unconfirmed') from None
            LOG.info('event=setup.radio_confirmed region=%s band=%s frequency_hz=%d bandwidth_khz=%d '
                     'sf=%d tx_power_dbm=%d network_id=%d max_ttl=%d',
                     settings['region'], settings['band'], settings['frequency_hz'], settings['bw_khz'],
                     settings['sf'], settings['tx_power_dbm'], settings['network_id'], settings['max_ttl'])

    def _require_confirmed_radio(self):
        if not os.environ.get('MODULINKR_SETUP_DIRECTORY'):
            return
        try:
            accepted = _json(self.directory / 'radio-confirmed.json', confidential=True)
            active = radio.read_radio_profile(netstatus.DB_PATH)
            if (accepted['uid'] != cloud_identity.local_uid(netstatus.DB_PATH)
                    or any(active.values.get(k) != accepted['settings'][k] for k in RADIO_FIELDS - {'confirmed'})):
                raise ValueError
        except (KeyError, OSError, TypeError, ValueError, sqlite3.Error):
            LOG.warning('event=setup.radio_rejected reason=confirmation_missing_or_changed')
            raise SetupError('setup_radio_unconfirmed') from None

    def start(self, details, origin, platform, remote=None, *, session=None):
        inputs = validated(details, platform, origin, remote)
        public_origin = viewer_origin(setup_tls.origin_for_host(origin, inputs['gateway_certificate']['host']))
        lock = self._lock()
        if lock is None:
            return self.status(session)
        try:
            if self.pending_identity.is_file():
                lock.close()
                return self.status(session)
            self._require_confirmed_radio()
            attempt = InstallationAttempt(session, inputs, public_origin)
            self._remember(attempt)
            _write(self.result, {'phase': 'checking'})
            threading.Thread(target=self._run, args=(attempt, lock), name='modulinkr-deployment', daemon=True).start()
        except BaseException:
            lock.close()
            raise
        return {'phase': 'checking'}

    def recover(self, session, action):
        lock = self._lock()
        if lock is None:
            return self.status(session)
        with lock:
            attempt = self.attempt
            state = self.status(session)
            if attempt is None or attempt.session != session or state.get('recovery') != action:
                raise SetupError('setup_request_invalid')
            if action != 'check_status':
                self._require_confirmed_radio()
            if action in {'check_status', 'resume'}:
                try:
                    remote_state = _remote(attempt.inputs, attempt.origin, attempt.uid, attempt.csr, None, probe=True)
                except (SetupError, OSError, ValueError):
                    remote_state = 'unknown'
                if remote_state != 'resumable' or action == 'check_status':
                    if remote_state == 'resumable':
                        state.update(phase='failed', error='setup_install_incomplete', recovery='resume')
                    else:
                        state.update(phase='uncertain',
                                     error='setup_install_running' if remote_state == 'running' else 'setup_install_status_unknown',
                                     recovery='check_status')
                    _write(self.result, state)
                    return state
            worker_lock = os.fdopen(os.dup(lock.fileno()), 'w')
            try:
                phase = 'connecting' if action == 'check_services' else 'checking'
                _write(self.result, {'phase': phase, 'confirmed': sorted(attempt.confirmed)})
                threading.Thread(target=self._run, args=(attempt, worker_lock), name='modulinkr-deployment', daemon=True).start()
            except BaseException:
                worker_lock.close()
                raise
            return {'phase': phase, 'confirmed': sorted(attempt.confirmed)}

    def _run(self, attempt, lock):
        inputs, origin = attempt.inputs, attempt.origin
        verification_stage = 'gateway_checks'
        def phase(value):
            result = {'phase': value, 'confirmed': sorted(attempt.confirmed)}
            if value == 'ready':
                result['administrator'] = inputs['admin']
            _write(self.result, result)

        def confirmed(service):
            attempt.confirmed.add(service)
            phase('connecting')

        def checking(service):
            nonlocal verification_stage
            verification_stage = service

        with lock:
            try:
                try:
                    uid = cloud_identity.local_uid(netstatus.DB_PATH)
                except (OSError, ValueError, sqlite3.Error):
                    raise SetupError('setup_radio_required') from None
                if netstatus.gateway_link_state()['lora_link'] is not True:
                    raise SetupError('setup_radio_required')
                attempt.confirmed.add('radio')
                if attempt.uid and attempt.uid != uid:
                    raise SetupError('setup_radio_required')
                if not attempt.csr:
                    certificate = inputs['gateway_certificate']
                    checking('gateway_certificate')
                    if self.gateway_tls.is_dir():
                        shutil.rmtree(self.gateway_tls)
                    if certificate['mode'] != 'public_acme':
                        origins = management_origins(os.environ.get('MODULINKR_SETUP_ORIGIN') or attempt.origin)
                        names = [urlsplit(item).hostname for item in origins]
                        if certificate['mode'] == 'local':
                            names.extend(viewer.local_names())
                        elif not re.fullmatch(r'[0-9.]+', certificate['host']):
                            names = []
                        if inputs['mode'] == 'cohosted':
                            names.append(inputs['host'])
                        chain, key, authority = setup_tls.material(certificate, self.gateway_tls.parent, 'gateway',
                                                                 extra_hosts=names)
                        mode = 'modulinkr_private' if certificate['mode'] == 'local' else certificate['mode']
                        viewer._install(self.gateway_tls, mode, chain, key, authority or None, staged=True)
                    request = cloud_identity.create_request(IDENTITY_DIRECTORY, uid)
                    attempt.uid, attempt.csr = uid, Path(request['csr_file']).read_text()
                    checking('gateway_checks')
                if attempt.profile is None:
                    if inputs['mode'] == 'existing':
                        attempt.profile = _existing(inputs)
                    else:
                        attempt.profile, attempt.backup_peer = _remote(inputs, origin, uid, attempt.csr, phase)
                phase('connecting')
                if attempt.backup_peer is not None:
                    from scheduled_server_backup import activate
                    checking('management')
                    activate(attempt.backup_peer)
                    attempt.backup_peer = None
                    checking('gateway_checks')
                _apply(attempt.profile, inputs, origin, uid, self.pending_identity, self.gateway_tls, confirmed, checking)
                phase('ready')
                self._forget(attempt)
            except (OSError, ValueError, CloudError, httpx.HTTPError, KeyError, TypeError, sqlite3.Error) as error:
                reason = str(error) if isinstance(error, SetupError) or re.fullmatch(r'setup_certificate_[a-z_]+', str(error)) else 'setup_request_failed'
                if reason == 'setup_radio_required':
                    attempt.confirmed.discard('radio')
                result = {'phase': 'failed', 'error': reason, 'confirmed': sorted(attempt.confirmed)}
                if reason == 'setup_install_status_unknown':
                    result.update(phase='uncertain', lastCompleted='connection', recovery='check_status')
                elif attempt.profile is not None:
                    result.update(failedStage='gateway_checks' if reason == 'setup_radio_required' else verification_stage,
                                  lastCompleted='server_installation', recovery='check_services')
                elif reason == 'setup_radio_required' and not attempt.csr:
                    result.update(failedStage='gateway_checks', recovery='check_gateway')
                elif verification_stage == 'gateway_certificate':
                    result['failedStage'] = verification_stage
                elif reason.startswith('bootstrap_stage:'):
                    _, failed, completed = reason.split(':', 2)
                    result['error'] = 'setup_install_step_failed'
                    if failed in INSTALL_STAGES:
                        result['failedStage'] = failed
                    if completed in INSTALL_STAGES:
                        result['lastCompleted'] = completed
                LOG.warning('event=setup.deployment_failed type=%s code=%s', type(error).__name__, result['error'])
                _write(self.result, result)
                if 'recovery' not in result:
                    self._forget(attempt)

    def activation_administrator(self):
        job = _json(self.result, confidential=True)
        if job.get('phase') != 'ready' or not isinstance(job.get('administrator'), str):
            raise SetupError('setup_deployment_missing')
        return job['administrator']

    def prepare_welcome(self, token, state, identity_digest):
        lock = self._lock()
        if lock is None:
            raise SetupError('setup_request_failed')
        with lock:
            self.activation_administrator()
            if _identity_digest(IdentitySettings.load(self.pending_identity)) != identity_digest:
                raise SetupError('setup_activation_required')
            state.prepare_welcome(token, identity_digest)

    def activate(self, state, callback):
        lock = self._lock()
        if lock is None:
            raise SetupError('setup_request_failed')
        with lock:
            welcome = state.welcome()
            if not welcome:
                raise SetupError('setup_activation_required')
            identity = IdentitySettings.load(self.pending_identity)
            digest = _identity_digest(identity)
            if digest != welcome[1]:
                raise SetupError('setup_activation_required')
            identity_file = Path(os.environ.get('MODULINKR_IDENTITY_CONFIG') or '/var/lib/modulinkr-web/identity.json')
            if os.path.lexists(identity_file):
                raise SetupError('setup_closed')
            with _activate_gateway_tls(self.gateway_tls):
                _write(identity_file, identity.__dict__)
                try:
                    state.finish_welcome(digest)
                except BaseException:
                    identity_file.unlink(missing_ok=True)
                    raise
            self.pending_identity.unlink(missing_ok=True)
            callback(identity)
            return identity.public_origin
