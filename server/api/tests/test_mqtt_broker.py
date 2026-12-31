"""TLS y autorización ejercitados contra un Mosquitto temporal real."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import queue
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
import paho.mqtt.client as mqtt

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'server'))
with patch.object(sys, 'path', [str(ROOT / 'gateway/pi-web/tests'), *sys.path]):
    from test_cloud_client import TestAuthority
    from test_cloud_renewal import RenewalIssuer
from test_security import CertificateFactory
from api.identities import IdentityRegistry, Principal
from api.configuration import Settings
from api.consumer_authority import authority, crl, initialize, issue, trust_anchor
from api.mqtt_certificate_operations import MqttCertificateOperations
from api.mqtt_config import broker_configuration
from api.mqtt_policy import policy_snapshot, render_acl
from api.mqtt_local_server import ensure_local_server

DEPLOYMENT = '112233445566'
SUPERNODE = 'aabbccddeeff'
BASE = f'modulinkr/v2/{DEPLOYMENT}'


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_MOSQUITTO'), 'Mosquitto local de pruebas no configurado')
class BrokerSecurityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='modulinkr-mqtt-security-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.authority = TestAuthority(self.root)
        self.issuer = RenewalIssuer(self.authority)
        self.factory = CertificateFactory()
        self.registry = IdentityRegistry(self.root / 'registry.sqlite')
        self.credentials = {}
        for purpose, uid, publisher in (('gateway_mqtt', DEPLOYMENT, 255), ('gateway_probe_mqtt', DEPLOYMENT, 0),
                ('supernode_mqtt', SUPERNODE, 7), ('consumer_mqtt', DEPLOYMENT, 0), ('gateway_api', DEPLOYMENT, None)):
            key, csr = self.factory.request(uid, purpose)
            certificate = self.issuer.sign(csr)
            path, private = self.root / (purpose + '.pem'), self.root / (purpose + '.key')
            path.write_text(certificate)
            private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            private.chmod(0o600)
            fingerprint = self.registry.register(certificate, uid, DEPLOYMENT, purpose)
            if publisher is not None:
                self.registry.bind_mqtt(uid, DEPLOYMENT, purpose, publisher)
            self.credentials[purpose] = (path, private, fingerprint)
        self.acl = self.root / 'broker.acl'
        self.crl = self.root / 'client.crl.pem'
        self.write_policy()
        self.write_crl([])
        server_certificate, server_key = self.authority.issue('localhost', server=True)
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            self.port = probe.getsockname()[1]
        self.configuration = self.root / 'mosquitto.conf'
        self.configuration.write_text(broker_configuration(self.port, server_certificate, server_key,
            self.authority.root, self.acl, self.crl, bind='127.0.0.1'))
        self.process = None
        self.clients = []
        self.addCleanup(self.close_clients)
        self.addCleanup(self.stop)
        self.start()

    def write_policy(self):
        bindings, delegations, _, _ = policy_snapshot(self.registry.filename)
        self.acl.write_text(render_acl(bindings, delegations))

    def write_crl(self, serials):
        now = datetime.now(timezone.utc)
        builder = x509.CertificateRevocationListBuilder().issuer_name(self.authority.name).last_update(now).next_update(now + timedelta(days=1))
        for serial in serials:
            builder = builder.add_revoked_certificate(x509.RevokedCertificateBuilder().serial_number(serial).revocation_date(now).build())
        self.crl.write_bytes(builder.sign(self.authority.key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM))

    def start(self):
        log = (self.root / 'broker.log').open('ab')
        self.addCleanup(log.close)
        self.process = subprocess.Popen([os.environ['MODULINKR_TEST_MOSQUITTO'], '-c', str(self.configuration)], stdout=log, stderr=log)
        for _ in range(100):
            if self.process.poll() is not None:
                self.fail('broker_start_failed: ' + (self.root / 'broker.log').read_text()[-1500:])
            try:
                with socket.create_connection(('127.0.0.1', self.port), timeout=0.1): return
            except OSError: time.sleep(0.02)
        self.fail('broker_start_timeout')

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=5)

    def close_clients(self):
        for client in self.clients:
            client.disconnect()
            client.loop_stop()

    def connect(self, purpose, *, client_id='untrusted-client-id'):
        certificate, key, _ = self.credentials[purpose]
        context = ssl.create_default_context(cafile=str(self.authority.root))
        context.load_cert_chain(str(certificate), str(key))
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, protocol=mqtt.MQTTv311)
        client.tls_set_context(context)
        ready, disconnected = threading.Event(), threading.Event()
        received = queue.Queue()
        client.on_connect = lambda _c, _u, _flags, rc, _properties: ready.set() if rc == 0 else None
        client.on_disconnect = lambda *_: disconnected.set()
        client.on_message = lambda _c, _u, message: received.put((message.topic, bytes(message.payload)))
        client.connect('localhost', self.port, keepalive=10)
        client.loop_start()
        self.clients.append(client)
        self.assertTrue(ready.wait(3), 'mqtt_connection_timeout')
        return client, received, disconnected

    def subscribe(self, client, topic):
        granted = queue.Queue()
        client.on_subscribe = lambda _c, _u, _mid, codes, _p: granted.put(tuple(code.value for code in codes))
        client.subscribe(topic, qos=1)
        return granted.get(timeout=3)

    def publish(self, client, topic, body=b'payload', *, retain=False):
        info = client.publish(topic, body, qos=1, retain=retain)
        info.wait_for_publish(timeout=3)
        self.assertTrue(info.is_published())

    def test_owned_topics_custody_and_command_direction_are_enforced(self):
        gateway, seen, _ = self.connect('gateway_mqtt')
        supernode, commands, _ = self.connect('supernode_mqtt')
        self.subscribe(gateway, BASE + '/#')
        self.subscribe(supernode, BASE + '/7/cmd')
        self.publish(supernode, BASE + '/7/telemetry', b'own')
        self.assertEqual(seen.get(timeout=3), (BASE + '/7/telemetry', b'own'))
        tag = '0011223344556677'
        own = BASE + '/7/register'
        delegated = BASE + '/3/register'
        own_fragment = f'{own}/{tag}/0'
        delegated_fragment = f'{delegated}/{tag}/1'
        self.publish(supernode, own_fragment, b'own fragment')
        self.assertEqual(seen.get(timeout=3), (own_fragment, b'own fragment'))

        denied = (BASE + '/8/telemetry', BASE + '/255/metrics', BASE + '/8/cmd',
                  'modulinkr/v2/010203040506/7/telemetry', own, f'{own}/{tag}',
                  f'{own_fragment}/extra', delegated_fragment)
        for topic in denied:
            with self.subTest(topic=topic):
                self.publish(supernode, topic)
                with self.assertRaises(queue.Empty): seen.get(timeout=0.15)

        self.registry.delegate_catalog(DEPLOYMENT, SUPERNODE, 7, '102030405060', 3)
        self.write_policy()
        self.process.send_signal(signal.SIGHUP)
        time.sleep(0.15)
        self.publish(supernode, delegated_fragment, b'custody fragment')
        self.assertEqual(seen.get(timeout=3), (delegated_fragment, b'custody fragment'))
        for topic in (delegated, f'{delegated}/{tag}', f'{delegated_fragment}/extra', f'{BASE}/8/register/{tag}/0'):
            with self.subTest(topic=topic):
                self.publish(supernode, topic)
                with self.assertRaises(queue.Empty): seen.get(timeout=0.15)

        catalogs = {own: b'active catalog', f'{own}/{tag}': b'historical catalog'}
        for topic, body in catalogs.items():
            self.publish(gateway, topic, body, retain=True)
        consumer, retained, _ = self.connect('consumer_mqtt')
        self.subscribe(consumer, BASE + '/+/register/#')
        self.assertEqual(dict(retained.get(timeout=3) for _ in catalogs), catalogs)
        self.publish(gateway, BASE + '/7/cmd', b'command')
        self.assertEqual(commands.get(timeout=3), (BASE + '/7/cmd', b'command'))

    def test_receipts_are_consumer_writes_and_supernode_reads_within_their_scope(self):
        consumer, _, _ = self.connect('consumer_mqtt')
        supernode, received, _ = self.connect('supernode_mqtt')
        own = BASE + '/7/telemetry/receipt'
        self.subscribe(supernode, 'modulinkr/v2/+/+/telemetry/receipt')
        for purpose in ('gateway_mqtt', 'gateway_probe_mqtt', 'gateway_api'):
            client, _, _ = self.connect(purpose)
            self.publish(client, own, b'wrong writer')
        self.publish(supernode, own, b'wrong direction')
        self.publish(consumer, BASE + '/8/telemetry/receipt', b'other node')
        self.publish(consumer, 'modulinkr/v2/102030405060/7/telemetry/receipt', b'other deployment')
        self.publish(consumer, own, b'stored')
        self.assertEqual(received.get(timeout=3), (own, b'stored'))
        with self.assertRaises(queue.Empty):
            received.get(timeout=0.15)

    def test_replacement_catalog_delivery_is_scoped_to_gateway_and_consumer(self):
        gateway, receipts, _ = self.connect('gateway_mqtt', client_id='replacement-gateway')
        consumer, catalogs, _ = self.connect('consumer_mqtt', client_id='replacement-consumer')
        supernode, unrelated, _ = self.connect('supernode_mqtt', client_id='replacement-supernode')
        operation = 'a' * 32
        catalog = f'{BASE}/255/replacement-catalog/{operation}'
        receipt = f'{BASE}/255/replacement-catalog-receipt/{operation}'
        self.assertEqual(tuple(self.subscribe(consumer, catalog)), (1,))
        self.assertEqual(tuple(self.subscribe(gateway, receipt)), (1,))
        self.subscribe(supernode, BASE + '/#')

        self.publish(gateway, catalog, b'catalog')
        self.assertEqual(catalogs.get(timeout=3), (catalog, b'catalog'))
        self.publish(consumer, receipt, b'confirmed')
        self.assertEqual(receipts.get(timeout=3), (receipt, b'confirmed'))

        for client, topic in ((consumer, catalog), (supernode, catalog), (gateway, receipt), (supernode, receipt)):
            self.publish(client, topic)
        for messages in (catalogs, receipts, unrelated):
            with self.assertRaises(queue.Empty):
                messages.get(timeout=0.15)

    def test_address_assignment_transfers_command_access_after_confirmation(self):
        gateway, _, _ = self.connect('gateway_mqtt')
        consumer, received, _ = self.connect('consumer_mqtt')
        supernode, replies, _ = self.connect('supernode_mqtt')
        self.subscribe(consumer, BASE + '/#')
        assignment = f'{BASE}/255/assignment/{SUPERNODE}'
        previous, new = f'{BASE}/7', f'{BASE}/8'
        for topic in (f'{previous}/cmd', assignment):
            self.subscribe(supernode, topic)
        gateway_identity = Principal('', DEPLOYMENT, DEPLOYMENT, 'gateway_api')
        params = (gateway_identity, '0' * 32, SUPERNODE, 7, 8)

        self.assertEqual(self.registry.assign_mqtt_address(*params, 'prepared')[0], 'prepared')
        self.write_policy()
        self.process.send_signal(signal.SIGHUP)
        time.sleep(0.15)
        for suffix in ('cmd', 'identity/response/#', 'custody/response', 'telemetry/receipt'):
            self.assertEqual(tuple(self.subscribe(supernode, f'{new}/{suffix}')), (1,))
        for topic in (f'{new}/telemetry', f'{new}/register/0011223344556677/0'):
            self.publish(supernode, topic)
            self.assertEqual(received.get(timeout=3), (topic, b'payload'))
        self.publish(consumer, f'{new}/telemetry/receipt', b'stored')
        self.assertEqual(replies.get(timeout=3), (f'{new}/telemetry/receipt', b'stored'))
        self.publish(supernode, assignment, b'forged', retain=True)
        self.publish(gateway, assignment, b'assigned', retain=True)
        self.assertEqual(received.get(timeout=3), (assignment, b'assigned'))
        self.publish(gateway, f'{new}/cmd', b'not yet')
        self.publish(gateway, f'{previous}/cmd', b'old')
        self.assertEqual(replies.get(timeout=3), (f'{previous}/cmd', b'old'))
        with self.assertRaises(queue.Empty):
            replies.get(timeout=0.15)

        self.assertEqual(self.registry.assign_mqtt_address(*params, 'confirmed')[0], 'confirmed')
        self.write_policy()
        self.process.send_signal(signal.SIGHUP)
        time.sleep(0.15)
        self.publish(gateway, f'{previous}/cmd', b'old')
        self.publish(gateway, f'{new}/cmd', b'new')
        self.assertEqual(replies.get(timeout=3), (f'{new}/cmd', b'new'))
        self.publish(supernode, f'{previous}/telemetry', b'old')
        self.publish(supernode, f'{new}/telemetry', b'new')
        self.assertEqual(received.get(timeout=3), (f'{new}/telemetry', b'new'))
        with self.assertRaises(queue.Empty):
            received.get(timeout=0.15)

    def test_api_probe_and_consumer_cannot_publish_telemetry(self):
        consumer, seen, _ = self.connect('consumer_mqtt')
        self.subscribe(consumer, BASE + '/+/telemetry')
        for purpose in ('gateway_api', 'gateway_probe_mqtt', 'consumer_mqtt'):
            client = consumer if purpose == 'consumer_mqtt' else self.connect(purpose)[0]
            self.publish(client, BASE + '/7/telemetry')
            with self.assertRaises(queue.Empty): seen.get(timeout=0.15)
        supernode, _, _ = self.connect('supernode_mqtt')
        self.publish(supernode, BASE + '/7/telemetry', b'allowed')
        self.assertEqual(seen.get(timeout=3), (BASE + '/7/telemetry', b'allowed'))

    def test_a_supernode_cannot_disconnect_gateway_by_copying_its_client_id(self):
        gateway, seen, disconnected = self.connect('gateway_mqtt', client_id='same-client-id')
        self.subscribe(gateway, BASE + '/+/telemetry')
        supernode, _, _ = self.connect('supernode_mqtt', client_id='same-client-id')
        self.assertFalse(disconnected.wait(0.2))
        self.publish(supernode, BASE + '/7/telemetry', b'identity-bound')
        self.assertEqual(seen.get(timeout=3), (BASE + '/7/telemetry', b'identity-bound'))

    def test_missing_client_certificate_wrong_hostname_and_revocation_are_rejected(self):
        context = ssl.create_default_context(cafile=str(self.authority.root))
        with socket.create_connection(('127.0.0.1', self.port), timeout=2) as connection:
            with self.assertRaises((ssl.SSLError, ConnectionError)):
                with context.wrap_socket(connection, server_hostname='localhost') as tls:
                    tls.sendall(b'\x10\x0c\x00\x04MQTT\x04\x02\x00\x0a\x00\x00')
                    tls.recv(4)

        path, key, fingerprint = self.credentials['supernode_mqtt']
        context.load_cert_chain(str(path), str(key))
        with socket.create_connection(('127.0.0.1', self.port), timeout=2) as connection:
            with self.assertRaises(ssl.SSLCertVerificationError): context.wrap_socket(connection, server_hostname='wrong.example.test')
        _, _, disconnected = self.connect('supernode_mqtt')
        serial = x509.load_pem_x509_certificate(path.read_bytes()).serial_number
        self.registry.revoke(fingerprint)
        self.write_policy()
        self.write_crl([serial])
        self.stop()
        self.assertTrue(disconnected.wait(3))
        self.start()
        with socket.create_connection(('127.0.0.1', self.port), timeout=2) as connection:
            with self.assertRaises((ssl.SSLError, ConnectionError)):
                with context.wrap_socket(connection, server_hostname='localhost') as tls:
                    tls.sendall(b'\x10\x0c\x00\x04MQTT\x04\x02\x00\x0a\x00\x00')
                    tls.recv(4)


    def test_consumer_session_and_retained_catalog_survive_identity_transition(self):
        self.stop()
        with socket.socket() as probe:
            probe.bind(('127.0.0.1',0))
            internal_port = probe.getsockname()[1]
        persistence = f'\npersistence true\npersistence_location {self.root}/\npersistence_file broker.db\n'
        self.configuration.write_text(f'listener {self.port} 127.0.0.1\nallow_anonymous true\n' + persistence)
        self.start()
        def client(identifier, *, secure=False, username=None):
            connection = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=identifier, clean_session=False)
            connection.manual_ack_set(True)
            if username: connection.username_pw_set(username)
            if secure:
                context = ssl.create_default_context(cafile=local['certificate'])
                context.load_cert_chain(*map(str,self.credentials['consumer_mqtt'][:2]))
                connection.tls_set_context(context)
            event, messages, flags = threading.Event(), queue.Queue(), {}
            def connected(_client, _userdata, received, rc, _properties):
                flags.update(session_present=received.session_present, rc=rc.value)
                event.set()
            connection.on_connect=connected
            connection.on_message=lambda _c,_u,message: messages.put((message.topic,message.payload,message.mid,message.qos))
            connection.connect('localhost', internal_port if secure else self.port, keepalive=10)
            connection.loop_start(); self.clients.append(connection)
            self.assertTrue(event.wait(3)); self.assertEqual(flags['rc'],0)
            return connection,messages,flags
        original,_,_ = client('existing-persistent-consumer',username='old-consumer')
        subscribed=threading.Event()
        original.on_subscribe=lambda *_:subscribed.set()
        original.subscribe(BASE + '/+/telemetry',qos=1)
        self.assertTrue(subscribed.wait(3))
        original.disconnect();original.loop_stop()
        publisher,_,_=client('old-publisher',username='bank-publisher')
        info=publisher.publish(BASE + '/7/telemetry',b'pending-before-switch',qos=1);info.wait_for_publish(3)
        info=publisher.publish(BASE + '/3/register/tag',b'preserved-catalog',qos=1,retain=True);info.wait_for_publish(3)
        publisher.disconnect();publisher.loop_stop()
        self.stop()
        local=ensure_local_server(self.root/'local-server')
        bindings,delegations,_,_=policy_snapshot(self.registry.filename)
        self.acl.write_text(render_acl(bindings,delegations,retained=[{'username':'bank-publisher','deployment_id':DEPLOYMENT}]))
        public_certificate,public_key=self.authority.issue('localhost',server=True)
        self.configuration.write_text(broker_configuration(self.port,public_certificate,public_key,self.authority.root,self.acl,self.crl,
            bind='127.0.0.1',local_listener=(internal_port,local['certificate'],local['key']))+persistence)
        self.start()
        secure,messages,flags=client('existing-persistent-consumer',secure=True)
        self.assertTrue(flags['session_present'])
        pending=messages.get(timeout=3)
        self.assertEqual(pending[:2],(BASE+'/7/telemetry',b'pending-before-switch'))
        secure.ack(pending[2],pending[3])
        secure.subscribe(BASE+'/+/register/#',qos=1)
        retained=messages.get(timeout=3)
        self.assertEqual(retained[:2],(BASE+'/3/register/tag',b'preserved-catalog'))

    def test_issuer_roles_are_pinned_on_their_respective_mqtt_listeners(self):
        self.stop()
        root, private = self.authority.cert, self.authority.key
        settings = Settings(str(self.registry.filename), 'p' * 32, ca_root=str(self.authority.root))
        consumer = self.root / 'consumer-issuer'
        initialize(consumer, root, private)
        internal_issuer, internal_key = authority(settings, private=True)
        consumer_key, request = self.factory.request(DEPLOYMENT, 'consumer_mqtt')
        internal_certificate = self.root / 'new-consumer.pem'
        internal_certificate.write_text(issue(settings, request, DEPLOYMENT))
        internal_private = self.root / 'new-consumer.key'
        internal_private.write_bytes(consumer_key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        consumer_trust, consumer_crl = self.root / 'internal-ca.pem', self.root / 'internal.crl.pem'
        consumer_trust.write_bytes(trust_anchor(consumer / 'certificate.pem'))
        consumer_crl.write_bytes(crl(internal_issuer, internal_key, []))

        device = self.root / 'device-issuer'
        initialize(device, root, private)
        device_issuer = x509.load_pem_x509_certificate((device / 'certificate.pem').read_bytes())
        device_key = serialization.load_pem_private_key((device / 'key.pem').read_bytes(), None)
        gateway_key, request = self.factory.request(DEPLOYMENT, 'gateway_mqtt')
        device_certificate, device_private = self.root / 'device.pem', self.root / 'device.key'
        signer = RenewalIssuer(SimpleNamespace(name=device_issuer.subject, key=device_key))
        device_certificate.write_bytes(signer.sign(request).encode() + (device / 'certificate.pem').read_bytes())
        device_private.write_bytes(gateway_key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        device_trust = self.root / 'devices-ca.pem'
        device_trust.write_bytes(trust_anchor(device / 'certificate.pem'))
        self.crl.write_bytes(crl(device_issuer, device_key, []))

        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            internal_port = probe.getsockname()[1]
        public_certificate, public_key = self.authority.issue('localhost', server=True)
        local = ensure_local_server(self.root / 'local')
        public_certificate = Path(public_certificate)
        local_certificate = Path(local['certificate'])
        self.configuration.write_text(broker_configuration(self.port, public_certificate, public_key, device_trust,
            self.acl, self.crl, bind='127.0.0.1', local_listener=(internal_port, local_certificate, local['key']),
            local_trust=(consumer_trust, consumer_crl)))
        self.start()
        check = MqttCertificateOperations.verify_mqtt
        check(local_certificate, internal_certificate, internal_private, port=internal_port)
        check(public_certificate, device_certificate, device_private, port=self.port, server_ca=self.authority.root)
        with self.assertRaises((OSError, ValueError)):
            check(local_certificate, device_certificate, device_private, port=internal_port)
        with self.assertRaises((OSError, ValueError)):
            check(public_certificate, internal_certificate, internal_private, port=self.port, server_ca=self.authority.root)
        consumer_cert = x509.load_pem_x509_certificate(internal_certificate.read_bytes())
        consumer_crl.write_bytes(crl(internal_issuer, internal_key, [
            {'serial': consumer_cert.serial_number, 'revoked_at': time.time()}]))
        self.stop()
        self.start()
        with self.assertRaises((OSError, ValueError)):
            check(local_certificate, internal_certificate, internal_private, port=internal_port)
        check(public_certificate, device_certificate, device_private, port=self.port, server_ca=self.authority.root)


if __name__ == '__main__': unittest.main()
