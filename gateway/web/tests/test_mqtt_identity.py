"""Identidades propias del Gateway sobre la API HTTPS autenticada real de pruebas."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import test_cloud_renewal
from cloud_client import CloudClient, CloudError, CloudSettings
from cloud_identity import create_request
from mqtt_identity import ensure_identity, main


class MqttIdentityTests(unittest.TestCase):
    setUp=test_cloud_renewal.CloudRenewalTests.setUp

    def provision(self,purpose='gateway_mqtt',**kwargs):
        return ensure_identity(self.settings,test_cloud_renewal.UID,self.root/purpose,purpose,**kwargs)

    def test_api_and_both_mqtt_keys_are_separate_and_private(self):
        for purpose,publisher in [('gateway_mqtt',255),('gateway_probe_mqtt',0)]:
            result=self.provision(purpose)
            self.assertEqual(result['state'],'installed')
            self.registry.require_unrevoked_key(__import__('cryptography').x509.load_pem_x509_csr((self.root/purpose/'request.csr').read_bytes()),test_cloud_renewal.UID,purpose)
            with self.registry.connection() as conn:
                row=conn.execute('SELECT publisher_id FROM mqtt_bindings WHERE purpose=?',(purpose,)).fetchone()
            self.assertEqual(row[0],publisher)
            self.assertNotEqual((self.root/purpose/'client.key').read_bytes(),self.key)
            self.assertEqual((self.root/purpose/'client.key').stat().st_mode&0o077,0)
            self.assertEqual(self.provision(purpose)['fingerprint'],result['fingerprint'])
        self.assertNotEqual((self.root/'gateway_mqtt/client.key').read_bytes(),(self.root/'gateway_probe_mqtt/client.key').read_bytes())
        self.assertEqual(self.issuer.calls,2);self.assertEqual(self.database.calls,0)

    def test_renewal_keeps_the_key_and_failed_candidate_keeps_the_working_certificate(self):
        directory=self.root/'gateway_mqtt';create_request(directory,test_cloud_renewal.UID,'gateway_mqtt')
        original=self.issuer.sign((directory/'request.csr').read_text(),initial=True)
        (directory/'client.pem').write_text(original)
        self.registry.register(original,test_cloud_renewal.UID,test_cloud_renewal.UID,'gateway_mqtt')
        key=(directory/'client.key').read_bytes()
        with patch('mqtt_identity.validate_client_certificate',side_effect=CloudError('api_certificate_invalid')):
            with self.assertRaises(CloudError):self.provision()
        self.assertEqual((directory/'client.pem').read_text(),original)
        issued=self.issuer.calls
        self.assertEqual(self.provision()['state'],'installed')
        self.assertEqual(self.issuer.calls,issued)
        self.assertEqual((directory/'client.key').read_bytes(),key)

    def test_a_revoked_key_cannot_obtain_another_serial_automatically(self):
        result=self.provision()
        self.registry.revoke_identity(test_cloud_renewal.UID,'gateway_mqtt')
        current_request=CloudClient.request
        def failed_get(client,method,path,**kwargs):
            if path=='mqtt/endpoint':raise CloudError('api_unavailable')
            return current_request(client,method,path,**kwargs)
        before=(self.root/'gateway_mqtt/client.pem').read_bytes()
        with patch.object(CloudClient,'request',failed_get):
            with self.assertRaises(CloudError):self.provision()
        self.assertEqual((self.root/'gateway_mqtt/client.pem').read_bytes(),before)
        # La fecha simulada fuerza el intento de emisión sin modificar el reloj del sistema.
        with self.assertRaises(CloudError) as error:self.provision(now=result['not_after'])
        self.assertEqual(error.exception.code,'mqtt_identity_revoked')


class MqttIdentityMaintenanceTests(unittest.TestCase):
    def test_each_identity_is_attempted_after_the_other_fails(self):
        directory = Path('/synthetic/mqtt')
        configuration = CloudSettings('https://example.test', '/synthetic/api/client.pem',
                                      '/synthetic/api/client.key', '/synthetic/api/server-ca.pem')
        purposes = ('gateway_mqtt', 'gateway_probe_mqtt')
        for failing in purposes:
            expected = next(purpose for purpose in purposes if purpose != failing)
            results = [CloudError('api_unavailable') if purpose == failing else dict(state='installed', purpose=purpose)
                       for purpose in purposes]
            output, errors = StringIO(), StringIO()
            with self.subTest(failing=failing), \
                 patch.object(CloudSettings, 'from_environment', return_value=configuration), \
                 patch('mqtt_identity.local_uid', return_value=test_cloud_renewal.UID), \
                 patch('mqtt_identity.ensure_identity', side_effect=results) as provision, \
                 redirect_stdout(output), redirect_stderr(errors):
                result = main(['--database', '/synthetic.sqlite', '--directory', str(directory)])
            self.assertEqual(result, 1)
            self.assertEqual([call.args for call in provision.call_args_list], [
                (configuration, test_cloud_renewal.UID, directory / 'gateway', purposes[0]),
                (configuration, test_cloud_renewal.UID, directory / 'probe', purposes[1]),
            ])
            self.assertEqual(json.loads(output.getvalue()), dict(state='installed', purpose=expected,
                                                               fingerprint=None, expires_at=None))
            self.assertEqual(errors.getvalue(), 'ERROR: mqtt_identity_provisioning_failed\n')


if __name__=='__main__':unittest.main()
