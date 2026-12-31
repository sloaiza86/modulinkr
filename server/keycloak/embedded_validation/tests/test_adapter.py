"""Comprueba rechazo de continuaciones ajenas, callbacks y tokens inválidos."""
import json
from pathlib import Path
import secrets
import sys
import time
import unittest
from urllib.parse import urlencode

from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'gateway/pi-web'))
from keycloak_auth import GatewayAdapter, AuthenticationError


class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.jwk = dict(json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(cls.key.public_key())), kid='prototype-key')

    def setUp(self):
        self.issuer = 'https://127.0.0.1:18180/realms/modulinkr-embedded-test-unit'
        self.callback = 'https://127.0.0.1:18181/auth/callback'
        self.requests = []
        self.changes = {}
        self.signer = self.key
        self.provider_failure = ''
        self.provider_status = 503

        def handle(request):
            self.requests.append(request)
            if self.provider_failure and request.url.path.endswith('/' + self.provider_failure):
                return httpx.Response(self.provider_status, text='synthetic provider failure')
            if request.url.path.endswith('/certs'):
                return httpx.Response(200, json={'keys': [self.jwk]})
            if request.url.path.endswith('/token'):
                claims = {'iss': self.issuer, 'aud': 'prototype-client', 'sub': 'synthetic-subject',
                          'exp': int(time.time()) + 120, 'iat': int(time.time()), 'nonce': self.adapter.nonce}
                claims.update(self.changes)
                token = jwt.encode(claims, self.signer, algorithm='RS256', headers={'kid': 'prototype-key'})
                return httpx.Response(200, json={'id_token': token, 'access_token': secrets.token_urlsafe(32), 'refresh_token': secrets.token_urlsafe(32)})
            return httpx.Response(200, json={'schema_version': 1, 'step': 'credentials',
                                            'action': self.issuer + '/login-actions/authenticate?session_code=synthetic'})

        self.adapter = GatewayAdapter(self.issuer, 'prototype-client', secrets.token_urlsafe(32), self.callback,
                                      transport=httpx.MockTransport(handle))
        self.addCleanup(self.adapter.close)

    def finish(self):
        return self.adapter.finish(self.callback + '?' + urlencode({'code': 'synthetic-code', 'state': self.adapter.state}))

    def test_insecure_issuer_is_refused(self):
        with self.assertRaisesRegex(AuthenticationError, 'https_issuer_required'):
            GatewayAdapter('http://identity.example/realms/modulinkr', 'client', '', self.callback)

    def test_login_uses_pkce_and_never_the_password_grant(self):
        state = self.adapter.start()
        query = dict(self.requests[0].url.params)
        self.assertEqual(query['code_challenge_method'], 'S256')
        self.assertGreaterEqual(len(query['code_challenge']), 43)
        self.assertEqual(query['response_type'], 'code')
        self.assertNotIn('action', state)
        self.assertNotIn('session_code', json.dumps(state))

    def test_external_origin_and_unexpected_provider_paths_are_refused(self):
        for url in ('https://other.example/login-actions/test', self.issuer.replace('/realms/', '/admin/realms/'),
                    self.issuer + '/login-actions/test#fragment', self.issuer + '/login-actions/../../admin',
                    self.issuer + '/login-actions/%2e%2e/admin'):
            with self.subTest(url=url), self.assertRaises(AuthenticationError):
                self.adapter.provider_url(url)

    def test_untrusted_action_is_rejected_before_submission(self):
        response = httpx.Response(200, json={'schema_version': 1, 'step': 'credentials',
                                             'action': 'https://other.example/collect'},
                                  request=httpx.Request('GET', self.issuer))
        with self.assertRaisesRegex(AuthenticationError, 'provider_origin_invalid'):
            self.adapter.consume(response)
        self.assertEqual(self.requests, [])

    def test_unknown_steps_fail_closed(self):
        response = httpx.Response(200, json={'schema_version': 1, 'step': 'unknown'},
                                  request=httpx.Request('GET', self.issuer))
        with self.assertRaisesRegex(AuthenticationError, 'step_unsupported'):
            self.adapter.consume(response)

    def test_state_and_duplicate_code_are_checked_before_exchange(self):
        for query in ({'code': 'test', 'state': 'wrong'}, {'code': ['one', 'two'], 'state': self.adapter.state}):
            with self.subTest(query=query), self.assertRaisesRegex(AuthenticationError, 'callback_invalid'):
                self.adapter.finish(self.callback + '?' + urlencode(query, doseq=True))
        self.assertEqual(self.requests, [])

    def test_valid_id_token_and_replay_protection(self):
        self.finish()
        self.assertEqual(self.adapter.public_state(), {'step': 'authenticated', 'subject': 'synthetic-subject'})
        with self.assertRaisesRegex(AuthenticationError, 'callback_invalid'):
            self.finish()

    def test_wrong_issuer_is_rejected(self):
        self.changes['iss'] = 'https://other.example/realm'
        with self.assertRaisesRegex(AuthenticationError, 'id_token_invalid'):
            self.finish()

    def test_wrong_audience_is_rejected(self):
        self.changes['aud'] = 'different-client'
        with self.assertRaisesRegex(AuthenticationError, 'id_token_invalid'):
            self.finish()

    def test_expired_id_token_is_rejected(self):
        self.changes['exp'] = int(time.time()) - 60
        with self.assertRaisesRegex(AuthenticationError, 'id_token_invalid'):
            self.finish()

    def test_wrong_nonce_is_rejected(self):
        self.changes['nonce'] = secrets.token_urlsafe(32)
        with self.assertRaisesRegex(AuthenticationError, 'nonce_invalid'):
            self.finish()

    def test_wrong_signature_is_rejected(self):
        self.signer = self.other_key
        with self.assertRaisesRegex(AuthenticationError, 'id_token_invalid'):
            self.finish()

    def test_refresh_distinguishes_provider_failure_from_token_rejection(self):
        self.finish()
        self.provider_failure = 'token'
        tokens = self.adapter.tokens
        for status in (429, 500, 503):
            with self.subTest(status=status):
                self.provider_status = status
                with self.assertRaises(httpx.HTTPStatusError):
                    self.adapter.refresh()
                self.assertIs(self.adapter.tokens, tokens)
        self.provider_status = 400
        with self.assertRaisesRegex(AuthenticationError, 'identity_refresh_failed'):
            self.adapter.refresh()

    def test_unavailable_signing_keys_are_not_invalid_identity_tokens(self):
        self.finish()
        self.provider_failure = 'certs'
        with self.assertRaises(httpx.HTTPStatusError):
            self.adapter.refresh()

    def test_browser_cannot_replace_native_hidden_totp_secret(self):
        self.adapter.challenge = {'step': 'configure_totp', 'totp_secret': secrets.token_urlsafe(20),
                                  'action': self.issuer + '/login-actions/required-action'}
        with self.assertRaisesRegex(AuthenticationError, 'form_fields_invalid'):
            self.adapter.submit({'totp': 'synthetic', 'totpSecret': 'replaced'})
        self.assertEqual(self.requests, [])


if __name__ == '__main__':
    unittest.main()
