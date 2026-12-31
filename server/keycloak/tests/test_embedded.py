"""Comprueba el cliente delimitado y la selección explícita del proveedor de formularios."""
import unittest
from keycloak.embedded.client import client_definition
from keycloak.embedded.install import configuration_with_provider
from keycloak.management import gateway_definition


class EmbeddedConfigurationTests(unittest.TestCase):
    def test_client_has_exact_callbacks_pkce_and_no_administration(self):
        value = client_definition('gateway-north', 'https://Gateway.local:8443', 'synthetic-owner')
        self.assertFalse(value['publicClient'])
        self.assertFalse(value['directAccessGrantsEnabled'])
        self.assertFalse(value['serviceAccountsEnabled'])
        self.assertFalse(value['implicitFlowEnabled'])
        self.assertFalse(value['fullScopeAllowed'])
        self.assertEqual(value['redirectUris'], ['https://gateway.local:8443/auth/callback'])
        self.assertEqual(value['attributes']['post.logout.redirect.uris'], 'https://gateway.local:8443/auth/logout/callback')
        self.assertEqual(value['attributes']['pkce.code.challenge.method'], 'S256')
        self.assertEqual(value['webOrigins'], [])
        self.assertEqual(value['protocolMappers'][0]['config']['id.token.claim'], 'true')

    def test_gateway_origin_cannot_contain_wildcards_paths_or_credentials(self):
        for origin in ('https://*.gateway.test', 'https://%2A.gateway.test', 'http://gateway.test', 'https://user@gateway.test', 'https://gateway.test/callback',
                       'https://gateway.test?x=1', 'https://gateway.test/#fragment'):
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                client_definition('gateway', origin, 'owner')

    def test_provider_configuration_is_idempotent_and_preserves_other_settings(self):
        original = 'db=postgres\nhttp-port=9080\n'
        value = configuration_with_provider(original)
        self.assertTrue(value.startswith(original))
        self.assertEqual(configuration_with_provider(value), value)
        self.assertEqual(value.count('spi-login--provider='), 1)

    def test_another_login_provider_is_not_silently_replaced(self):
        with self.assertRaises(ValueError):
            configuration_with_provider('spi-login--provider=another-provider\n')

    def test_managed_gateway_keeps_recovery_audience_and_deployment_without_duplicates(self):
        original = client_definition('gateway', 'https://gateway.test', 'owner')
        binding = dict(origin='https://gateway.test', deployment_id='010203040506')
        value = gateway_definition(original, binding)
        self.assertEqual(gateway_definition(value, binding), value)
        self.assertEqual(value['redirectUris'], ['https://gateway.test/auth/callback', 'https://gateway.test/auth/recovery/complete'])
        self.assertEqual(len(value['protocolMappers']), 3)
        self.assertEqual(value['protocolMappers'][-1]['config']['claim.value'], binding['deployment_id'])
        self.assertFalse(value['serviceAccountsEnabled'])
