"""Comprueba la interfaz de preparación sin publicar servicios ni secretos."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import unittest
from unittest.mock import patch
from urllib.error import URLError

from keycloak.prepare import main


class PreparationCliTests(unittest.TestCase):
    def test_release_reports_pinned_metadata(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(['release']), 0)
        values = json.loads(output.getvalue())
        self.assertEqual(values['version'], '26.8.1')
        self.assertEqual(len(values['sha256']), 64)
        self.assertTrue(values['url'].startswith('https://github.com/keycloak/keycloak/'))

    def test_network_error_does_not_echo_signed_download_url(self):
        output = io.StringIO()
        with patch('keycloak.prepare.download_archive', side_effect=URLError('signed-url-private-data')):
            with redirect_stderr(output):
                self.assertEqual(main(['download', '--archive', '/tmp/unused-distribution']), 1)
        self.assertNotIn('signed-url-private-data', output.getvalue())
        self.assertEqual(json.loads(output.getvalue())['error']['code'], 'keycloak_preparation_failed')

    def test_prepare_requires_explicit_output(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(['prepare', '--archive', '/tmp/unused-distribution'])


if __name__ == '__main__':
    unittest.main()
