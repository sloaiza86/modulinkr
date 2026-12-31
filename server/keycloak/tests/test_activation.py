"""Comprueba aislamiento de las pruebas de identidad y ocultación de credenciales."""
import io
import unittest
from unittest.mock import patch

from keycloak.activate import request, smoke_test


class ActivationTests(unittest.TestCase):
    def test_remote_destinations_are_rejected_before_sending_credentials(self):
        with patch('keycloak.activate.build_opener') as opener:
            for base,path in [('https://example.com','/token'),('http://127.0.0.1:9080','https://example.com'),('http://localhost:9080','/token')]:
                with self.assertRaises(ValueError):request(base,path,'POST',{'secret':'private'})
            opener.assert_not_called()

    def test_http_errors_do_not_include_sensitive_response_body(self):
        response=io.BytesIO(b'{"error_description":"sensitive-value"}')
        response.code=400
        with patch('keycloak.activate.build_opener') as opener:
            opener.return_value.open.return_value=response
            with self.assertRaisesRegex(ValueError,'identity_http_response_unexpected:400') as error:
                request('http://127.0.0.1:9080','/token','POST',{'secret':'sensitive-value'})
            self.assertNotIn('sensitive-value',str(error.exception))
            call=opener.return_value.open.call_args.args[0]
            self.assertNotIn('sensitive-value',call.full_url)

    def test_failed_smoke_cleans_only_its_created_realm(self):
        calls=[]
        def invoke(base,path,method='GET',data=None,token=None,form=False,expected=(200,)):
            calls.append((path,method))
            if '/users?' in path:return []
        with patch('keycloak.activate.request',side_effect=invoke):
            with self.assertRaisesRegex(ValueError,'validation_user_missing'):
                smoke_test('http://127.0.0.1:9080','private-token','identity.example.com')
        deleted=[path for path,method in calls if method=='DELETE']
        self.assertEqual(len(deleted),1)
        self.assertTrue(deleted[0].startswith('/admin/realms/modulinkr-validation-'))
        self.assertNotIn('/admin/realms/master',deleted)
        self.assertEqual(deleted[0],calls[-1][0])

    def test_failed_realm_creation_does_not_delete_an_existing_realm(self):
        with patch('keycloak.activate.request',side_effect=ValueError('creation_failed')) as invoke:
            with self.assertRaisesRegex(ValueError,'creation_failed'):
                smoke_test('http://127.0.0.1:9080','private-token','identity.example.com')
        self.assertEqual(invoke.call_count,1)

    def test_expected_not_found_is_distinct_from_a_resource_representation(self):
        response = io.BytesIO(b'{"error":"Realm does not exist."}')
        response.code = 404
        with patch('keycloak.activate.build_opener') as opener:
            opener.return_value.open.return_value = response
            self.assertIsNone(request('http://127.0.0.1:9080', '/admin/realms/modulinkr', expected=(200, 404)))


if __name__=='__main__':unittest.main()
