"""Destino del publicador, alta y renovación de supernodos con datos de Planta Norte."""
import base64
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from fastapi import HTTPException

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / 'service'), str(WEB.parents[1] / 'server/api/tests')]
import configapi
import identity
import mqtt_enrollment_api as enrollment
import node_config_outbox
import node_contract
import node_remote_backup
import operational_events
import otaapi
import test_security
from buffer import GatewayBuffer
from cellular_endpoint import affected_nodes
from mqtt_identity_service import process_request, identity_packets
from mqtt_publisher import MqttPublisher
from node_configuration_fixture import example


DEPLOYMENT = '010203040506'
OLD = dict(host='192.0.2.10', port=8883)
NEW = dict(host='server.example.test', port=9883)


def configuration(number, endpoint):
    config = example(number, DEPLOYMENT)
    config['node']['name'] = 'Planta Norte'
    config['transport']['lora']['security'].pop('key')
    if endpoint:
        config['node']['type'] = 'super_node'
        config['transport'].update(nbiot=dict(apn='example', relay_enabled=False, relay_queue_max=1),
                                   mqtt=dict(**endpoint, tls=True, authentication='client_certificate'))
    return config


class NodeDestinationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'gateway.sqlite'
        self.buffer = GatewayBuffer(str(self.path))
        self.addCleanup(self.buffer.close)
        self.db = self.buffer.conn
        identity.observe(self.db, 255, DEPLOYMENT, 1)
        self.db.commit()

    def review(self):
        return affected_nodes(self.path, DEPLOYMENT, **NEW)

    def record(self, number, endpoint, kind='config_read'):
        uid = f'{number:012x}'
        identity.observe(self.db, number, uid, 1)
        config = configuration(number, endpoint)
        node_contract.validate(config, usb=False)
        now = time.time()
        with self.db:
            job = self.db.execute(f"""INSERT INTO {kind}(origin,created_ts,updated_ts,state,config)
                VALUES(?,?,?,'done',?)""", (number, now, now, json.dumps(config))).lastrowid
            otaapi._track(self.db, otaapi._request_key({}, kind, number), job)
        return job

    def test_only_mismatched_supernodes_are_listed_even_if_offline(self):
        self.record(9, OLD)
        self.record(2, dict(NEW, port=8883))
        self.record(5, NEW)
        self.record(8, None)
        self.buffer.mqtt_seen(5)
        self.db.commit()
        self.assertEqual(self.review(), ([2, 9], False))
        self.record(9, NEW)
        self.assertEqual(self.review(), ([2], False))
        self.assertEqual(affected_nodes(self.path, '111111111111', **NEW), ([], True))

    def test_changed_binding_conflict_and_invalid_json_leave_other_results_available(self):
        for number in range(1, 5):
            self.record(number, OLD)
        with self.db:
            self.db.execute('UPDATE identity_bindings SET first_seen=first_seen+1 WHERE origin=1')
            self.db.execute('UPDATE identity_bindings SET conflict=1 WHERE origin=2')
            self.db.execute("UPDATE config_read SET config='{' WHERE origin=3")
        self.assertEqual(self.review(), ([4], True))

    def test_usb_enrollment_and_unsynced_backup_do_not_confirm_a_host(self):
        self.record(1, OLD)
        self.record(2, OLD)
        identity.observe(self.db, 3, '000000000003', 1)
        with self.db:
            enrollment.initialize(self.db)
            node_config_outbox.ensure_schema(self.db)
            for number in (1, 3):
                self.db.execute("INSERT INTO mqtt_device_enrollments VALUES(?,?,?,?,?,'installed',?)",
                                (uuid4().hex, f'{number:012x}', number, 'a'*64, '', time.time()+1))
            self.db.execute("""INSERT INTO node_config_outbox(scope,node_id,device_uid,operation_id,request_mac)
                VALUES(?,2,'000000000002',?,X'00')""", (DEPLOYMENT, uuid4().hex))
        self.assertEqual(self.review(), ([], True))

    def test_push_requires_receipt_for_the_current_device_and_gateway(self):
        job = self.record(7, OLD, 'config_push')
        self.assertEqual(self.review(), ([], True))
        node_remote_backup.ensure_schema(self.db)
        with self.db:
            self.db.execute("""INSERT INTO node_remote_backup_work(deployment_id,gateway_uid,node_id,device_uid,
                gateway_epoch,device_epoch,operation_id,push_id,state,effective_hash)
                SELECT ?,g.uid,n.origin,n.uid,g.first_seen,n.first_seen,?,?,'delivered',zeroblob(32)
                FROM identity_bindings n JOIN identity_bindings g ON g.origin=255 WHERE n.origin=7""",
                (DEPLOYMENT, uuid4().hex, job))
        self.assertEqual(self.review(), ([7], False))
        with self.db:
            self.db.execute('UPDATE node_remote_backup_work SET gateway_epoch=0')
        self.assertEqual(self.review(), ([], True))

    def test_missing_database_is_not_created(self):
        missing = self.root / 'missing.db'
        self.assertEqual(affected_nodes(missing, DEPLOYMENT, **NEW), ([], True))
        self.assertFalse(missing.exists())

    def test_publisher_without_binding_and_new_usb_confirmation_leave_gaps(self):
        self.record(7, OLD)
        with self.db:
            self.buffer.mqtt_seen(4)
        self.assertEqual(self.review(), ([7], True))
        with self.db:
            operational_events.append(self.db, 'node.config.usb.confirmed', origin=7, observed_at=time.time()+1)
        self.assertEqual(self.review(), ([], True))

    def test_full_node_range_and_interrupted_query(self):
        for number in range(1, 255):
            self.record(number, OLD if number in (1, 254) else None)
        self.assertEqual(self.review(), ([1, 254], False))
        with patch('cellular_endpoint.time.monotonic', side_effect=[0, 1]):
            self.assertEqual(self.review(), ([], True))
        self.assertEqual(self.review(), ([1, 254], False))

    def test_only_supernodes_require_the_host_to_fit_in_48_bytes(self):
        node_contract.validate(configuration(1, None), usb=False)
        node_contract.validate(configuration(7, dict(NEW, host='a'*43+'.test')), usb=False)
        with self.assertRaises(ValueError):
            node_contract.validate(configuration(7, dict(NEW, host='a'*44+'.test')), usb=False)


class PublisherDestinationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.endpoint = root / 'connection.json'
        self.enterContext(patch.dict(os.environ, {
            'MODULINKR_API_CERT_FILE': str(root / 'client.pem'),
            'MODULINKR_MQTT_CONNECTION_FILE': str(self.endpoint),
            'MODULINKR_MQTT_CAFILE': str(root / 'broker-ca.pem'),
            'MODULINKR_MQTT_CERTFILE': str(root / 'client.pem'),
            'MODULINKR_MQTT_KEYFILE': str(root / 'client.key'),
            'MODULINKR_DB': str(root / 'buffer.db'),
        }, clear=True))
        self.buffer = GatewayBuffer(':memory:')
        self.addCleanup(self.buffer.close)
        identity.observe(self.buffer.conn, 255, DEPLOYMENT, 1)
        self.buffer.conn.commit()
        self.enterContext(patch('mqtt_identity_service.api_configuration', return_value=SimpleNamespace(deployment_id=DEPLOYMENT)))
        self.enterContext(patch('cloud_client.certificate_identity',
                                return_value=dict(device_uid=DEPLOYMENT, fingerprint='a'*64)))
        self.enterContext(patch('mqtt_publisher.ssl.create_default_context'))
        self.client = self.enterContext(patch('mqtt_publisher.mqtt.Client')).return_value
        self.enterContext(patch.object(configapi, 'GET_NET_SH', Path(__file__)))
        profile = configapi.backup_radio_profile.LoRaProfile(dict(security_enabled=False))
        self.enterContext(patch.object(configapi.backup_radio_profile, 'read_radio_profile', return_value=profile))

    def test_commissioning_follows_the_publishers_destination_after_setup_and_change(self):
        for platform in ('native', 'container'):
            os.environ['MODULINKR_INSTALLATION_PLATFORM'] = platform
            for key in ('MODULINKR_MQTT_HOST', 'MODULINKR_MQTT_PORT'):
                os.environ.pop(key, None)
            for endpoint in (OLD, NEW):
                with self.subTest(platform=platform, endpoint=endpoint):
                    self.endpoint.write_text(json.dumps(endpoint))
                    native = 'MODULINKR_LORA_BAND=HF'
                    if endpoint == NEW:
                        native += '\nMODULINKR_MQTT_HOST=192.0.2.10\nMODULINKR_MQTT_PORT=8883'
                        os.environ.update(MODULINKR_MQTT_HOST=OLD['host'], MODULINKR_MQTT_PORT=str(OLD['port']))
                    with patch.object(configapi, '_sudo', return_value=(True, native)):
                        profile = configapi.red_params()
                    self.assertEqual(profile['mqtt'], dict(endpoint, tls=True, authentication='client_certificate'))
                    self.client.reset_mock()
                    publisher = MqttPublisher(self.buffer)
                    try:
                        publisher.start()
                        self.client.connect_async.assert_called_once_with(endpoint['host'], endpoint['port'], keepalive=60)
                    finally:
                        publisher.stop()

    def test_confirmed_server_overrides_old_profile_for_both_publisher_and_commissioning(self):
        os.environ.update(MODULINKR_INSTALLATION_PLATFORM='container', MODULINKR_MQTT_HOST=OLD['host'])
        self.endpoint.write_text(json.dumps(OLD))
        active = dict(NEW, url='https://192.0.2.10/api', origin='https://192.0.2.10', deployment_id=DEPLOYMENT)
        configapi.server_endpoint.save(dict(active=active))
        publisher = MqttPublisher(self.buffer)
        self.assertEqual(publisher._connection(), (NEW['host'], NEW['port']))
        self.assertEqual(configapi.red_params()['mqtt'], dict(NEW, tls=True, authentication='client_certificate'))
        self.endpoint.with_name(configapi.server_endpoint.FILE).write_text('{')
        self.assertRaises(ValueError, publisher._connection)
        self.assertEqual(configapi.red_params()['mqtt']['host'], '')

    def test_only_absent_file_allows_environment_fallback(self):
        os.environ.update(MODULINKR_INSTALLATION_PLATFORM='container', MODULINKR_MQTT_HOST=OLD['host'])
        self.assertEqual(configapi.red_params()['mqtt']['host'], OLD['host'])
        for value in (dict(NEW, port=True), dict(NEW, extra='unknown'), dict(NEW, host='https://invalid.test')):
            self.endpoint.write_text(json.dumps(value))
            profile = configapi.red_params()
            self.assertEqual(profile['source'], 'gateway')
            self.assertEqual(profile['mqtt'], dict(host='', port=None, tls=True, authentication='client_certificate'))


class EnrollmentDestinationTests(unittest.TestCase):
    setUpClass = classmethod(test_security.SecurityTests.setUpClass.__func__)

    def setUp(self):
        test_security.SecurityTests.setUp(self, initial_gateway=True)
        self.path = Path(self.directory.name) / 'gateway.sqlite'
        self.buffer = GatewayBuffer(str(self.path))
        self.addCleanup(self.buffer.close)
        self.node_uid = '000000000007'
        identity.observe(self.buffer.conn, 255, self.uid, 1)
        identity.observe(self.buffer.conn, 7, self.node_uid, 1)
        self.buffer.conn.commit()
        self.enterContext(patch.object(enrollment.netstatus, 'DB_PATH', str(self.path)))
        self.enterContext(patch.object(enrollment.cloud_runtime, 'settings',
                                       return_value=SimpleNamespace(deployment_id=self.deployment)))
        self.enterContext(patch.object(enrollment.cloud_runtime, 'request', side_effect=self.remote))
        self.endpoint = Path(self.directory.name) / 'mqtt-endpoint.json'
        self.app.state.settings = replace(self.settings, mqtt_endpoint_file=str(self.endpoint))
        self.app.state.mqtt_endpoint = None

    def remote(self, method, path, *, body=None, **options):
        response = self.client.request(method, '/api/v1/' + path, headers=self.headers, json=body)
        self.assertEqual(response.status_code, 200, path)
        return response.json()

    def test_renewal_uses_current_server_endpoint_and_stale_usb_configuration_is_rejected(self):
        ca = Path(self.settings.ca_root).read_text()
        self.endpoint.write_text(json.dumps(dict(OLD, server_ca=ca)))
        _, csr = self.factory.request(self.node_uid, 'supernode_mqtt')
        config = configuration(7, OLD)
        config['transport']['lora']['security']['enabled'] = False
        body = dict(request_id=uuid4().hex, device_uid=self.node_uid, config=json.dumps(config), csr=csr)
        original = enrollment.enroll(body, 'a'*64)
        self.assertEqual(original['broker']['host'], OLD['host'])
        self.endpoint.write_text(json.dumps(dict(NEW, server_ca=ca)))
        with self.assertRaises(HTTPException) as error:
            enrollment.enroll(dict(body, request_id=uuid4().hex), 'a'*64)
        self.assertEqual(error.exception.detail, {'code': 'mqtt_configuration_invalid'})
        der = x509.load_pem_x509_csr(csr.encode()).public_bytes(serialization.Encoding.DER)
        request = dict(request_id=uuid4().hex, csr_der=base64.b64encode(der).decode(),
                       previous_fingerprint=original['fingerprint'])
        issued = process_request(self.path, self.deployment, 7, 'identity', request, self.remote, authenticated=True)
        received = json.loads(b''.join(base64.b64decode(json.loads(packet)['chunk'])
                                      for _, packet in identity_packets(issued)))
        self.assertEqual((received['broker']['host'], received['broker']['port']), (NEW['host'], NEW['port']))
        self.assertNotEqual(received['fingerprint'], original['fingerprint'])
        self.assertEqual(affected_nodes(self.path, self.deployment, **NEW), ([], True))
