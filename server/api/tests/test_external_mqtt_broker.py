"""Prueba del contrato MQTT con un broker efímero restringido a la interfaz local."""
import json
import os
from pathlib import Path
from queue import Queue
import secrets
import shutil
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
import unittest

import paho.mqtt.client as mqtt

from api.external_mqtt import PREFIX, compact, password_hash
from api.external_mqtt_service import access_files, configuration, stop
from api.external_mqtt_worker import Bridge
from api.external_mqtt_store import ExternalStore
from test_external_mqtt import DEPLOYMENT, points


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_MOSQUITTO') and shutil.which('openssl'),
                     'Mosquitto and OpenSSL required')
class ExternalBrokerTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(dir='/tmp')))
        self.ca, self.key = self.directory / 'server.pem', self.directory / 'server.key'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-addext', 'subjectAltName=IP:127.0.0.1', '-subj', '/CN=localhost',
                        '-keyout', self.key, '-out', self.ca], check=True, capture_output=True)
        with socket.socket() as test:
            test.bind(('127.0.0.1', 0))
            self.port = test.getsockname()[1]
        for name in ('policy', 'broker'):
            (self.directory / name).mkdir()
        self.id = 'ext_' + secrets.token_hex(12)
        self.password = secrets.token_urlsafe(32)
        self.read = secrets.token_hex(16)
        self.write = secrets.token_hex(16)
        self.clients = {self.id: dict(digest=password_hash(self.password), read_points=[self.read],
                                      write_points=[self.write])}

    def start(self):
        secret = secrets.token_urlsafe(32)
        hashes, acl = access_files(self.clients, secret)
        (self.directory / 'policy/passwd').write_text(hashes)
        (self.directory / 'policy/acl').write_text(acl)
        config = self.directory / 'mosquitto.conf'
        config.write_text(configuration(self.ca, self.key, directory=self.directory, port=self.port, bind='127.0.0.1'))
        path = self.directory / 'broker/local.sock'
        path.unlink(missing_ok=True)
        self.instance = subprocess.Popen([os.environ['MODULINKR_TEST_MOSQUITTO'], '-c', config],
                                         stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.instance.stderr.close)
        self.addCleanup(stop, self.instance)
        for _ in range(100):
            if self.instance.poll() is not None:
                self.fail(self.instance.stderr.read())
            if path.exists():
                break
            time.sleep(0.02)
        self.bridge = Bridge(path, secret, self.directory / 'external.sqlite')
        self.addCleanup(self.bridge.close)

    def external(self, password, success=True):
        messages = Queue()
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=secrets.token_hex(8),
                             protocol=mqtt.MQTTv5, reconnect_on_failure=False)
        client.username_pw_set(self.id, password)
        context = ssl.create_default_context(cafile=str(self.ca))
        client.tls_set_context(context)
        connack = Queue()
        subscribed = threading.Event()
        client.on_connect = lambda c, u, f, reason, p: connack.put(reason)
        client.on_subscribe = lambda *_: subscribed.set()
        client.on_message = lambda c, u, message: messages.put(message)
        client.connect('127.0.0.1', self.port)
        client.loop_start()
        self.addCleanup(client.loop_stop)
        self.addCleanup(client.disconnect)
        self.assertEqual(connack.get(timeout=3).is_failure, not success)
        if success:
            client.subscribe(f'{PREFIX}/#', 1)
            self.assertTrue(subscribed.wait(2))
        return client, messages

    def test_command_roundtrip_and_deduplication(self):
        store = ExternalStore(self.directory / 'external.sqlite')
        catalog = points()
        read, write = catalog
        store.configure(DEPLOYMENT, True)
        self.id, self.password = store.add(DEPLOYMENT, 'Client', [read], [write], catalog)
        self.clients = store.policy()[2]
        self.start()
        client, messages = self.external(self.password)
        now = int(time.time())
        payload = compact(dict(request_id='test', expires_at=now + 45, value=-1.2))
        topic = f'{PREFIX}/{self.id}/commands/{write}'
        for _ in range(2):
            client.publish(topic, payload, qos=1).wait_for_publish(2)
        for _ in range(60):
            if len(self.bridge.pending) == 2:
                break
            time.sleep(0.02)
        self.assertEqual(len(self.bridge.pending), 2)
        self.bridge.requests(store, self.clients, {DEPLOYMENT: catalog})
        command = store.claim(DEPLOYMENT, catalog, now)
        self.assertEqual(command['value'], -1.2)
        self.assertIsNone(store.claim(DEPLOYMENT, catalog, now))
        for state in ('queued', 'confirmed', 'verified'):
            store.result(DEPLOYMENT, command['command_id'], state, now)
        self.bridge.results(store, self.clients)
        for state in ('queued', 'confirmed', 'verified'):
            message = messages.get(timeout=2)
            result = json.loads(message.payload)
            self.assertEqual(message.topic, f'{PREFIX}/{self.id}/results/{write}')
            self.assertEqual(result['request_id'], 'test')
            self.assertEqual(result['state'], state)
        self.assertFalse(store.results())
        # Paho 2.1 omite el motivo de un DISCONNECT corto. Se lee la respuesta
        # de Mosquitto sin que el cliente consuma el paquete en segundo plano.
        client.loop_stop()
        connection = client.socket()
        connection.settimeout(2)
        self.assertEqual(client.publish(topic, payload, qos=1, retain=True).rc, mqtt.MQTT_ERR_SUCCESS)
        with connection.makefile('rb') as reply:
            packet = reply.read(3)
        self.assertEqual(len(packet), 3)
        self.assertEqual(packet[0], mqtt.DISCONNECT)
        self.assertIn(packet[1], (1, 2))
        self.assertEqual(packet[2], 0x9a)
        self.assertFalse(self.bridge.pending)

    def test_isolation_tls_and_revocation(self):
        self.start()
        self.external(secrets.token_urlsafe(32), False)
        client, messages = self.external(self.password)
        other = 'ext_' + secrets.token_hex(12)
        self.bridge.publish(other, 'measurements', self.read, {'value': 12}, 30)
        self.bridge.publish(self.id, 'measurements', self.write, {'value': 13}, 30)
        self.bridge.publish(self.id, 'measurements', self.read, {'value': 14}, 30)
        result = messages.get(timeout=2)
        self.assertEqual(result.payload, b'{"value":14}')
        self.assertFalse(result.retain)
        self.assertGreater(result.properties.MessageExpiryInterval, 0)
        self.assertLessEqual(result.properties.MessageExpiryInterval, 30)
        payload = compact(dict(request_id='test', expires_at=int(time.time()) + 30, value=13))
        for target in (f'{other}/commands/{self.write}', f'{self.id}/commands/{self.read}',
                       f'{self.id}/measurements/{self.read}', f'{self.id}/commands/{self.write}'):
            client.publish(f'{PREFIX}/{target}', payload, qos=1).wait_for_publish(2)
        for _ in range(100):
            if self.bridge.pending:
                break
            time.sleep(0.02)
        self.assertEqual(len(self.bridge.pending), 1)
        for session, mid, _, topic, data in self.bridge.pending.drain():
            self.assertEqual(session, self.bridge.session)
            self.assertEqual(topic, f'{PREFIX}/{self.id}/commands/{self.write}')
            self.assertEqual(compact(data), payload)
            self.bridge.client.ack(mid, 1)
        self.bridge.publish(self.id, 'results', self.write, {'state': 'confirmed'}, 30)
        self.assertEqual(messages.get(timeout=2).payload, b'{"state":"confirmed"}')
        self.assertFalse(self.bridge.pending)
        self.bridge.close()
        stop(self.instance)
        self.clients.clear()
        self.start()
        self.external(self.password, False)
