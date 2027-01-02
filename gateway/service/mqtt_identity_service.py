"""Tramitación MQTT en segundo plano, sin usar la conexión SQLite del bucle de radio."""
from contextlib import closing
import base64
from contextlib import ExitStack
from dataclasses import replace
import hashlib
import json
import logging
import os
from pathlib import Path
import queue
import re
import sqlite3
from sqlite_contention import gateway_connect
import stat
import sys
import threading
import time
from uuid import UUID

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import NameOID

import setup_state
import supernode_renewal
from mqtt_public_trust import PublicTrustDelivery

WEB = Path(__file__).resolve().parent.parent / 'web'
sys.path.insert(0, str(WEB))
from cloud_client import CloudError, CloudSettings, SharedCloudClient
from cloud_identity import write_atomic
import server_endpoint

LOG = logging.getLogger('modulinkr.mqtt_identity')
MAX_ENDPOINT_BYTES = 4096


def selected_broker():
    # El directorio web se resuelve desde el servicio, también sin PYTHONPATH.
    active = server_endpoint.read().get('active')
    return (active['host'], active['port']) if active else None


def api_configuration():
    settings = CloudSettings.from_environment(select=False)
    directory = Path(settings.certificate).parent
    if not settings.url or not settings.deployment_id:
        try:
            descriptor = os.open(directory / 'endpoint.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(descriptor, 'rb') as source:
                info = os.fstat(source.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022
                        or not 0 < info.st_size <= MAX_ENDPOINT_BYTES):
                    raise ValueError()
                raw = source.read(MAX_ENDPOINT_BYTES + 1)
            if len(raw) > MAX_ENDPOINT_BYTES:
                raise ValueError()
            endpoint = json.loads(raw)
            if not isinstance(endpoint, dict) or not isinstance(endpoint.get('url'), str):
                raise ValueError()
            trusted = settings.trusted_origin or endpoint.get('trusted_origin', '')
            deployment = endpoint.get('deployment_id', '')
            if (not isinstance(trusted, str) or not isinstance(deployment, str)
                    or deployment and not re.fullmatch('[0-9a-f]{12}', deployment)):
                raise ValueError()
        except (OSError, ValueError):
            if not settings.url:
                raise CloudError('api_endpoint_invalid') from None
        else:
            settings = replace(settings, url=settings.url or endpoint['url'], trusted_origin=trusted,
                               deployment_id=settings.deployment_id or deployment)
            settings.require_trusted_origin()
    settings = server_endpoint.selected(settings)
    if not settings.ca_file and (directory / 'server-ca.pem').is_file():
        settings = replace(settings, ca_file=str(directory / 'server-ca.pem'))
    return settings


def identity_packets(result):
    content = json.dumps(result, separators=(',', ':')).encode()
    if not 1 <= len(content) <= 24576:
        raise ValueError('mqtt_identity_response_too_large')
    total = (len(content) + 479) // 480
    digest = hashlib.sha256(content).hexdigest()
    for index in range(total):
        packet = {'request_id': result['request_id'], 'index': index, 'total': total, 'length': len(content),
            'sha256': digest, 'chunk': base64.b64encode(content[index * 480:(index + 1) * 480]).decode()}
        yield str(index), json.dumps(packet, separators=(',', ':'))


def process_request(database, deployment, publisher, kind, payload, request, *, authenticated=False, gateway_uid=None):
    if not isinstance(payload, dict) or kind not in ('identity', 'custody') or type(publisher) is not int or not 1 <= publisher <= 254:
        raise ValueError('mqtt_identity_request_invalid')
    identifier = UUID(payload.get('request_id', '')).hex
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn, conn:
        root = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=255').fetchone()
        binding = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=?', (publisher,)).fetchone()
        if not root or root[0] != (gateway_uid or deployment) or root[1] or not binding or binding[1]:
            raise ValueError('mqtt_identity_binding_invalid')
        uid = binding[0]
        if not re.fullmatch('[0-9a-f]{12}', uid) or uid == '000000000000':
            raise ValueError('mqtt_identity_binding_invalid')
        if kind == 'custody':
            if set(payload) != {'request_id', 'owner_id', 'owner_uid'}:
                raise ValueError('mqtt_custody_request_invalid')
            owner = payload['owner_id']
            if type(owner) is not int or not 1 <= owner <= 254 or owner == publisher:
                raise ValueError('mqtt_custody_request_invalid')
            expected = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=?', (owner,)).fetchone()
            if not expected or expected[0] != payload['owner_uid'] or expected[1]:
                raise ValueError('mqtt_custody_owner_unverified')
        else:
            operation = supernode_renewal.operation(conn, identifier, uid)
    if kind == 'custody':
        result = request('POST', 'mqtt/delegations', body={'device_uid': uid, 'publisher_id': publisher,
            'owner_id': owner, 'owner_uid': payload['owner_uid']})
        return {**result, 'request_id': identifier}
    fields = set(payload)
    if operation:
        if not authenticated:
            raise ValueError('mqtt_identity_session_required')
        expected, candidate = operation
        if fields == {'request_id', 'installed_fingerprint'}:
            installed = payload['installed_fingerprint']
            if not isinstance(installed, str) or not supernode_renewal.FINGERPRINT.fullmatch(installed):
                raise ValueError('mqtt_identity_fingerprint_invalid')
            if installed == candidate:
                confirmation = request('POST', 'devices/identity-renewal-confirmations', timeout=5,
                    body={'request_id': identifier, 'device_uid': uid, 'publisher_id': publisher, 'fingerprint': installed})
                if (confirmation.get('state'), confirmation.get('request_id'), confirmation.get('fingerprint')) != (
                        'observed', identifier, installed):
                    raise ValueError('mqtt_identity_confirmation_invalid')
            supernode_renewal.confirm(database, identifier, uid, expected, candidate, installed)
            return None
        if fields != {'request_id', 'csr_der', 'expected_fingerprint'} or payload['expected_fingerprint'] != expected:
            raise ValueError('mqtt_identity_fingerprint_invalid')
    elif fields not in ({'request_id', 'csr_der'}, {'request_id', 'csr_der', 'previous_fingerprint'}):
        raise ValueError('mqtt_identity_request_invalid')
    if not isinstance(payload['csr_der'], str) or len(payload['csr_der']) > 1300:
        raise ValueError('mqtt_identity_request_invalid')
    csr = x509.load_der_x509_csr(base64.b64decode(payload['csr_der'], validate=True))
    if not csr.is_signature_valid or csr.subject != x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'supernode-mqtt-' + uid)]):
        raise ValueError('mqtt_identity_csr_mismatch')
    body = {'request_id': identifier, 'device_uid': uid, 'publisher_id': publisher,
            'csr': csr.public_bytes(serialization.Encoding.PEM).decode()}
    if operation:
        body['expected_fingerprint'] = expected
    elif 'previous_fingerprint' in payload:
        previous = payload['previous_fingerprint']
        if not authenticated or not isinstance(previous, str) or not supernode_renewal.FINGERPRINT.fullmatch(previous):
            raise ValueError('mqtt_identity_fingerprint_invalid')
        body['previous_fingerprint'] = previous
    result = request('POST', 'devices/identity-renewals', body=body, timeout=45)
    if operation:
        certificate = x509.load_pem_x509_certificate(result['certificate'].encode())
        encoding, form = serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        fingerprint = certificate.fingerprint(hashes.SHA256()).hex()
        if ((result.get('request_id'), result.get('device_uid'), result.get('deployment_id'), result.get('purpose'),
             result.get('state'), result.get('fingerprint')) != (identifier, uid, deployment, 'supernode_mqtt', 'issued', fingerprint)
                or fingerprint == expected or certificate.public_key().public_bytes(encoding, form) !=
                csr.public_key().public_bytes(encoding, form)):
            raise ValueError('mqtt_identity_result_invalid')
        supernode_renewal.issued(database, identifier, uid, expected, fingerprint,
                                 certificate.issuer.rfc4514_string()[:512], certificate.not_valid_after_utc.timestamp())
    return result


class MqttIdentityService:
    def __init__(self, database, deployment, publish, *, authenticated=lambda: False, gateway_uid=None):
        self.database, self.deployment, self.publish = database, deployment, publish
        self.gateway_uid = gateway_uid or deployment
        self.jobs = queue.Queue(maxsize=64)
        self.closed = threading.Event()
        self.ready = threading.Event()
        self.clients = SharedCloudClient()
        self.last_endpoint = 0
        self.authenticated = authenticated
        self.renewal_cursor = ''
        self.assignment_receipt = None
        self.public_trust = PublicTrustDelivery(database, deployment, self.request, publish)
        self.pending = set()
        self.publishers = {}
        self.pending_lock = threading.Lock()
        self.thread = threading.Thread(target=self.run, name='mqtt-identity', daemon=True)

    def start(self): self.thread.start()

    def submit(self, topic, payload, retained=False):
        match = re.fullmatch(r'modulinkr/v2/' + re.escape(self.deployment) + r'/([0-9]{1,3})/(identity|custody)/request', topic)
        if not match:
            return False
        if retained or len(payload) > 1024:
            return True
        try:
            data = json.loads(payload)
            publisher = int(match[1])
            if not isinstance(data, dict) or not isinstance(data.get('request_id'), str) or not re.fullmatch('[0-9a-f]{32}', data['request_id']) or not 1 <= publisher <= 254:
                raise ValueError()
            key = (publisher, match[2], data['request_id'])
            with self.pending_lock:
                if key in self.pending or self.publishers.get(publisher, 0) >= 2:
                    return True
                self.jobs.put_nowait((publisher, match[2], data))
                self.pending.add(key)
                self.publishers[publisher] = self.publishers.get(publisher, 0) + 1
                self.ready.set()
        except (ValueError, TypeError, queue.Full):
            LOG.warning('event=mqtt.identity_request_rejected')
        return True

    def request(self, method, path, **options):
        with self.clients.lease(api_configuration(), expected_uid=self.gateway_uid) as client:
            return client.request(method, path, **options)

    def refresh_endpoint(self):
        endpoint = self.request('GET', 'mqtt/endpoint')
        if endpoint.get('deployment_id') != self.deployment:
            raise ValueError('mqtt_deployment_mismatch')
        for suffix in ('gateway', 'probe'):
            path = Path('/etc/modulinkr/mqtt-client') / suffix / 'metadata.json'
            if path.is_file() and not path.is_symlink():
                metadata = json.loads(path.read_text())
                if metadata.get('broker') != endpoint:
                    metadata['broker'] = endpoint
                    write_atomic(path, (json.dumps(metadata) + '\n').encode(), mode=0o600)

    def _confirm_assignment(self):
        if self.assignment_receipt is None:
            return
        with closing(gateway_connect(self.database, timeout=2)) as conn, conn:
            conn.execute("""UPDATE identity_address_assignments SET mqtt_pending=0
                WHERE operation_id=? AND uid=? AND previous_origin=? AND origin=? AND state=?""",
                self.assignment_receipt)
        self.assignment_receipt = None

    def synchronize_address_assignments(self):
        # Si se recibió el acuse, solo se repite su registro local.
        self._confirm_assignment()
        with closing(gateway_connect(self.database, timeout=2)) as conn, conn:
            assignments = conn.execute('''SELECT operation_id,uid,previous_origin,origin,state
                FROM identity_address_assignments WHERE mqtt_pending=1 ORDER BY rowid LIMIT 8''').fetchall()
        for operation, uid, previous, origin, state in assignments:
            if self.closed.is_set():
                break
            try:
                result = self.request('POST', 'devices/address-assignments',
                                      body=dict(operation_id=operation, device_uid=uid,
                                                previous_origin=previous, node_id=origin, state=state), timeout=4)
            except (CloudError, OSError, ValueError):
                continue
            if result.get('operation_id') == operation and (result.get('state') == state or
                    state == 'cancelled' and result.get('state') == 'expired') and result.get('policy_applied') is True:
                self.assignment_receipt = (operation, uid, previous, origin, state)
                self._confirm_assignment()

    def deliver_renewals(self):
        if not self.authenticated():
            return
        with closing(gateway_connect(self.database, timeout=2)) as connection, connection:
            operations = supernode_renewal.pending(connection, self.deployment, self.renewal_cursor)
        for identifier, publisher, uid, expected in operations:
            if self.closed.is_set() or not self.authenticated():
                break
            self.renewal_cursor = identifier
            command = dict(kind='certificate_renewal', request_id=identifier, device_uid=uid,
                           expected_fingerprint=expected)
            self.publish(f'modulinkr/v2/{self.deployment}/{publisher}/cmd', json.dumps(command, separators=(',', ':')))

    def _periodic(self):
        if time.monotonic() - self.last_endpoint < 10:
            return
        self.last_endpoint = time.monotonic()
        try: self.refresh_endpoint()
        except (CloudError, OSError, ValueError): pass
        try: self.synchronize_address_assignments()
        except (OSError, sqlite3.Error):
            LOG.warning('event=mqtt.address_assignment_sync_failed')
        try: self.deliver_renewals()
        except (CloudError, OSError, sqlite3.Error):
            LOG.warning('event=mqtt.supernode_renewal_delivery_failed')
        if self.authenticated():
            try:
                self.public_trust.refresh()
                self.public_trust.deliver()
            except (CloudError, OSError, ValueError, sqlite3.Error):
                LOG.warning('event=mqtt.public_trust_delivery_failed')

    def _finish_custody(self, publisher, payload, result, access):
        until = time.monotonic() + 35
        while result['state'] == 'pending' and time.monotonic() < until:
            access.close()
            while not self.closed.wait(0.75):
                if access.enter_context(setup_state.runtime_write_access()):
                    break
                access.close()
            else:
                return
            if time.monotonic() >= until:
                break
            result = process_request(self.database, self.deployment, publisher, 'custody', payload, self.request,
                                     gateway_uid=self.gateway_uid)
        if not self.closed.is_set():
            self.publish(f'modulinkr/v2/{self.deployment}/{publisher}/custody/response', json.dumps(result))

    def _handle_job(self, publisher, kind, payload, access):
        try:
            if kind == 'identity' and 'trust_state' in payload:
                result = self.public_trust.handle(publisher, payload, authenticated=self.authenticated())
            else:
                result = process_request(self.database, self.deployment, publisher, kind, payload, self.request,
                                         authenticated=self.authenticated(), gateway_uid=self.gateway_uid)
            if kind == 'custody':
                self._finish_custody(publisher, payload, result, access)
            elif result is not None:
                for index, packet in identity_packets(result):
                    if self.closed.is_set():
                        break
                    self.publish(f'modulinkr/v2/{self.deployment}/{publisher}/identity/response/{index}', packet)
        except (CloudError, OSError, ValueError, TypeError, KeyError, sqlite3.Error):
            LOG.warning('event=mqtt.identity_operation_failed publisher=%d kind=%s', publisher, kind)
        finally:
            with self.pending_lock:
                self.pending.discard((publisher, kind, payload['request_id']))
                self.publishers[publisher] -= 1

    def run(self):
        try:
            while not self.closed.is_set():
                self.ready.clear()
                with ExitStack() as access:
                    if access.enter_context(setup_state.runtime_write_access()):
                        self._periodic()
                        if self.closed.is_set():
                            break
                        try:
                            publisher, kind, payload = self.jobs.get_nowait()
                        except queue.Empty:
                            pass
                        else:
                            self._handle_job(publisher, kind, payload, access)
                            continue
                if not self.closed.is_set():
                    self.ready.wait(timeout=1)
        finally:
            self.clients.close()

    def close(self):
        self.closed.set()
        self.ready.set()
        if self.thread.ident is not None:
            self.thread.join(timeout=1)
        else:
            self.clients.close()
