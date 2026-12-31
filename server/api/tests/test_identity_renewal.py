"""La renovación solo emite para la identidad API que autentica la petición."""
from pathlib import Path
import sys
import unittest
from uuid import uuid4
from cryptography import x509

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security


class GatewayRenewalTests(unittest.TestCase):
    setUpClass = classmethod(test_security.SecurityTests.setUpClass.__func__)
    setUp = test_security.SecurityTests.setUp

    def renewal(self, csr=None, **extra):
        if csr is None:
            _, csr = self.factory.request(self.uid, 'gateway_api')
        return {'request_id': uuid4().hex, 'csr': csr, **extra}

    def test_renewal_is_idempotent_without_an_operator_or_postgresql(self):
        body = self.renewal()
        headers = {key: value for key, value in self.headers.items() if key != 'x-modulinkr-actor'}
        first = self.client.post('/api/v1/identity/renewals', headers=headers, json=body)
        self.assertEqual(first.status_code, 200, first.text)
        retry = self.client.post('/api/v1/identity/renewals', headers=headers, json=body)
        self.assertEqual(retry.json(), first.json())
        self.assertEqual(self.issuer.calls, 1)
        self.assertEqual(self.database.calls, 0)
        issued = self.registry.authenticate(first.json()['certificate'])
        self.assertEqual((issued.device_uid, issued.deployment_id, issued.purpose),
                         (self.uid, self.deployment, 'gateway_api'))
        self.assertNotEqual(issued.fingerprint, self.fingerprint)
        self.assertEqual(self.registry.authenticate(self.pem).fingerprint, self.fingerprint)
        self.assertNotIn('PRIVATE KEY', first.text)
        result = first.json()
        leaf = x509.load_pem_x509_certificate(result['certificate'].encode())
        start = leaf.not_valid_before_utc.timestamp()
        end = leaf.not_valid_after_utc.timestamp()
        self.assertEqual(result['renewal_at'], max(start, end - 90 * 86400))
        self.assertEqual(result['warning_at'], end - min(30 * 86400, (end - start) / 3))
        self.assertEqual(result['critical_at'], end - min(7 * 86400, (end - start) / 10))

    def test_renewal_cannot_select_another_uid_purpose_or_deployment(self):
        for uid, purpose in (('112233445566', 'gateway_api'), (self.uid, 'gateway_mqtt')):
            _, csr = self.factory.request(uid, purpose)
            result = self.client.post('/api/v1/identity/renewals', headers=self.headers, json=self.renewal(csr))
            self.assertEqual(result.status_code, 400)
        for key in ('device_uid', 'deployment_id', 'purpose', 'private_key'):
            result = self.client.post('/api/v1/identity/renewals', headers=self.headers,
                                      json=self.renewal(**{key: 'other'}))
            self.assertEqual(result.status_code, 422)
        self.assertEqual(self.issuer.calls, 0)

    def test_revoked_identity_cannot_renew_or_confirm_activation(self):
        self.registry.revoke(self.fingerprint)
        for method, path, body in (('POST', '/api/v1/identity/renewals', self.renewal()),
                                   ('GET', '/api/v1/identity', None)):
            response = self.client.request(method, path, headers=self.headers, json=body)
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.issuer.calls, 0)

    def test_identity_confirmation_returns_the_authenticated_fingerprint_without_database(self):
        response = self.client.get('/api/v1/identity', headers=self.headers)
        self.assertEqual(response.json(), {'device_uid': self.uid, 'deployment_id': self.deployment,
            'purpose': 'gateway_api', 'fingerprint': self.fingerprint})
        self.assertEqual(self.database.calls, 0)
