"""Autoridad humana, asignación USB y ausencia de claves en el alta MQTT."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
from uuid import uuid4

from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography import x509
from cryptography.x509.oid import NameOID

WEB=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(WEB),str(WEB.parent/'pi-service')]
import identity
from buffer import GatewayBuffer
import mqtt_enrollment_api as api


class EnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory(prefix='modulinkr-local-enrollment-');self.addCleanup(self.directory.cleanup)
        self.database=Path(self.directory.name)/'gateway.sqlite';self.buffer=GatewayBuffer(str(self.database));self.addCleanup(self.buffer.close)
        identity.observe(self.buffer.conn,255,'112233445566',1);self.buffer.conn.commit()
        context=patch.object(api.netstatus,'DB_PATH',str(self.database));context.start();self.addCleanup(context.stop)
        uid='aabbccddeeff';subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'supernode-mqtt-'+uid)])
        csr=x509.CertificateSigningRequestBuilder().subject_name(subject).sign(ec.generate_private_key(ec.SECP256R1()),hashes.SHA256())
        from node_configuration_fixture import example
        config = example(7)
        config['node']['type'] = 'super_node'
        config['transport']['mqtt'] = {'host':'broker.example.test','port':8883,'tls':True,'authentication':'client_certificate'}
        config['transport']['nbiot'] = {'apn':'synthetic','relay_enabled':False,'relay_queue_max':128}
        self.body={'request_id':uuid4().hex,'device_uid':uid,'config':json.dumps(config),
            'csr':csr.public_bytes(serialization.Encoding.PEM).decode()}

    def request(self,body,subject='operator'):
        async def stream():yield json.dumps(body).encode()
        return types.SimpleNamespace(stream=stream,state=types.SimpleNamespace(identity_subject=subject))

    def test_operator_subject_is_required_before_issuing(self):
        with patch.object(api.cloud_runtime,'request') as remote:
            with self.assertRaises(api.HTTPException) as error:asyncio.run(api.enroll_device(self.request(self.body,None)))
        self.assertEqual(error.exception.status_code,403);remote.assert_not_called()

    def test_only_public_csr_identity_and_assignment_reach_the_vm(self):
        calls=[]
        def remote(method,path,**options):
            calls.append((method,path,options))
            if method=='GET':return {'host':'broker.example.test','port':8883,'deployment_id':'112233445566'}
            self.assertEqual(set(options['body']),{'request_id','device_uid','publisher_id','csr'})
            self.assertEqual(len(options['actor']),64)
            self.assertNotIn('config',options['body'])
            return {'device_uid':self.body['device_uid'],'request_id':self.body['request_id'],'fingerprint':'a'*64,'expires_at':'2027-11-01T00:00:00Z'}
        with patch.object(api.cloud_runtime,'request',side_effect=remote):
            result=asyncio.run(api.enroll_device(self.request(self.body)))
        self.assertEqual(len(calls),2);self.assertEqual(result['fingerprint'],'a'*64)
        self.assertEqual(self.buffer.conn.execute('SELECT state FROM mqtt_device_enrollments').fetchone()[0],'issued')

    def test_usb_enrollment_attaches_only_a_confirmed_local_replacement(self):
        previous, current = '010203040506', self.body['device_uid']
        identity.observe(self.buffer.conn, 7, previous, 1)
        with self.buffer.conn:
            self.buffer.conn.execute('UPDATE identity_bindings SET uid=? WHERE origin=7', (current,))
            self.buffer.conn.execute('''INSERT INTO identity_resolutions(origin,uid,replaced_uid,reason,created)
                VALUES(7,?,?,'USB fixture',1)''', (current, previous))
        proof_id = self.buffer.conn.execute('SELECT id FROM identity_resolutions WHERE origin=7').fetchone()[0]
        endpoint = {'host': 'broker.example.test', 'port': 8883, 'deployment_id': '112233445566'}
        issued = {'device_uid': current, 'request_id': self.body['request_id'], 'fingerprint': 'a' * 64,
                  'expires_at': '2027-11-01T00:00:00Z'}
        with patch.object(api.cloud_runtime, 'request', side_effect=[endpoint, issued]) as cloud:
            asyncio.run(api.enroll_device(self.request(self.body)))
        self.assertEqual(cloud.call_args.kwargs['body']['replacement'],
                         {'previous_device_uid': previous, 'resolution_id': proof_id})
        with patch.object(api.cloud_runtime, 'request') as cloud:
            with self.assertRaises(api.HTTPException) as error:
                asyncio.run(api.enroll_device(self.request({**self.body, 'replacement': {'resolution_id': 92}})))
        self.assertEqual(error.exception.status_code, 400)
        cloud.assert_not_called()

    def test_csr_of_another_device_and_configuration_of_another_deployment_are_rejected(self):
        with patch.object(api.cloud_runtime,'request') as remote:
            for change in ({'device_uid':'010203040506'}, {'config':self.body['config'].replace('"id": 7','"id": 7, "deployment_id": "010203040506"')}):
                with self.assertRaises(api.HTTPException):api.enroll({**self.body,**change},'a'*64)
            remote.assert_not_called()

    def test_endpoint_in_another_deployment_cannot_receive_an_enrollment(self):
        endpoint = {'host': 'broker.example.test', 'port': 8883, 'deployment_id': '010203040506'}
        with patch.object(api.cloud_runtime, 'request', return_value=endpoint) as cloud:
            with self.assertRaises(api.HTTPException) as error:
                asyncio.run(api.enroll_device(self.request(self.body)))
        self.assertEqual(error.exception.detail, {'code': 'mqtt_configuration_invalid'})
        cloud.assert_called_once_with('GET', 'mqtt/endpoint')

    def test_automatically_renewed_certificate_can_be_confirmed_on_a_later_usb_visit(self):
        body={'device_uid':'aabbccddeeff','publisher_id':7,'fingerprint':'b'*64,'state':'connected'}
        with patch.object(api.cloud_runtime,'request',return_value={'state':'valid'}):
            result=asyncio.run(api.confirm_installation(self.request(body)))
        self.assertEqual(result['state'],'connected')
        self.assertEqual(self.buffer.conn.execute('SELECT fingerprint FROM mqtt_device_enrollments').fetchone()[0],'b'*64)
        with patch.object(api.cloud_runtime,'request',return_value={'state':'revoked'}):
            with self.assertRaises(api.HTTPException):asyncio.run(api.confirm_installation(self.request(body)))


if __name__=='__main__':unittest.main()
