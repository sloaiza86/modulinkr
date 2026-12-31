"""Comprueba aislamiento de Nginx, certificados, renovación y fallos de preparación."""
import json
import ssl
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from keycloak.artifacts import pinned_release
from keycloak.embedded.install import configuration_with_provider
from keycloak.https import (
    ACME_CONFIG, ACME_DIR, CERTIFICATE, HTTPS_STATE, NGINX_FILE, PRIVATE_KEY, RENEW_HOOK,
    RENEW_RUNNER, RENEW_SERVICE, RENEW_TIMER, HTTPSInstaller, configuration_path, global_acme_configurations,
    proxy_configuration,
)
from keycloak.installation import CONFIG_DIR, STATE_DIR, System, runtime_configuration
from keycloak.realm import STATE_FILE


class HTTPSSystem(System):
    def __init__(self, root):
        super().__init__(root)
        self.calls = []
        self.fail_nginx_test = False
        self.fail_probe = False
        self.fail_certbot = False
        self.timer = False
        self.missing = None
        self.mismatch = False
        self.api = Path('/etc/nginx/sites-enabled/api.conf')

    def require_root(self):
        pass

    def run(self, arguments, *, data=None, environment=None, visible=False, check=True):
        self.calls.append(list(arguments))
        code, output = 0, ''
        if arguments[0] == self.missing:
            raise FileNotFoundError(arguments[0])
        if arguments == ['nginx', '-T']:
            output = '# configuration file /etc/nginx/nginx.conf:\n' + self.path('/etc/nginx/nginx.conf').read_text()
            output += '\n# configuration file ' + str(self.api) + ':\n' + self.path(self.api).read_text()
            if self.path(NGINX_FILE).exists():
                output += '\n# configuration file ' + str(NGINX_FILE) + ':\n' + self.path(NGINX_FILE).read_text()
        elif arguments == ['nginx', '-t']:
            if self.fail_nginx_test:
                self.fail_nginx_test = False
                raise ValueError('identity_command_failed:nginx')
        elif arguments[0] == 'openssl':
            if '-ext' in arguments:
                output = 'X509v3 Subject Alternative Name:\n    DNS:login.example.test\n'
            elif '-pubkey' in arguments or '-pubin' in arguments:
                output = 'public-key\n'
            elif '-pubout' in arguments:
                output = 'different-key\n' if self.mismatch else 'public-key\n'
        elif arguments[:2] == ['certbot', 'certonly']:
            if self.fail_certbot:
                raise ValueError('identity_command_failed:certbot')
            for path, content, mode in ((CERTIFICATE, 'issued certificate', 0o644), (PRIVATE_KEY, 'issued test key', 0o600)):
                self.path(path).parent.mkdir(parents=True, exist_ok=True)
                self.path(path).write_text(content)
                self.path(path).chmod(mode)
        elif arguments[:3] in (['systemctl', 'is-active', '--quiet'], ['systemctl', 'is-enabled', '--quiet']):
            if arguments[-1] == RENEW_TIMER.name:
                code = 0 if self.timer else 1
        elif arguments[:3] == ['systemctl', 'enable', '--now']:
            self.timer = True
        elif arguments[:3] == ['systemctl', 'disable', '--now']:
            self.timer = False
        if check and code:
            raise ValueError('identity_command_failed:' + arguments[0])
        return SimpleNamespace(returncode=code, stdout=output)

    def mutations(self):
        return [call for call in self.calls if call[:2] == ['certbot', 'certonly']
                or call[0] == 'systemctl' and call[1] not in ('is-active', 'is-enabled')]


class HTTPSTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.system = HTTPSSystem(Path(self.temporary.name))
        release = pinned_release()
        self.metadata = {'state': 'runtime_installed', 'version': release.version, 'archive_sha256': release.sha256,
                         'hostname': 'initial.example.test', 'http_port': 9087, 'management_port': 9184, 'postgresql_port': 5432}
        self.write(STATE_DIR / 'install.json', json.dumps(self.metadata))
        self.write(STATE_FILE, json.dumps({'schema_version': 1, 'state': 'ready', 'realm': 'modulinkr',
                                          'admin_username': 'initial-admin', 'installation_id': 'a' * 32}))
        self.original_runtime = runtime_configuration('initial.example.test', 9087, 9184, 5432)
        self.write(CONFIG_DIR / 'keycloak.conf', self.original_runtime, 0o640)
        self.api_text = 'server { listen 443 ssl; server_name api.example.test; ssl_verify_client on; location /api/v1/ { return 200; } }\n'
        self.write(self.system.api, self.api_text, 0o644)
        self.write(Path('/etc/nginx/nginx.conf'), 'http { include /etc/nginx/sites-enabled/*; include /etc/nginx/conf.d/*.conf; }\n', 0o644)
        self.system.path(NGINX_FILE.parent).mkdir(parents=True, exist_ok=True)
        self.system.path(RENEW_SERVICE.parent).mkdir(parents=True, exist_ok=True)
        self.certificate = Path('/etc/deployment-tls/chain.pem')
        self.key = Path('/etc/deployment-tls/key.pem')
        self.write(self.certificate, 'test certificate', 0o644)
        self.write(self.key, 'test private key', 0o600)
        self.installer = HTTPSInstaller(self.system)
        self.request = patch('keycloak.https.request', side_effect=self.request_local).start()
        self.probe = patch.object(self.installer, 'probe', side_effect=self.probe_local).start()
        patch.object(self.installer, 'wait_for_proxy', side_effect=self.probe_local).start()
        self.addCleanup(patch.stopall)

    def write(self, path, content, mode=0o600):
        target = self.system.path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        target.chmod(mode)

    def request_local(self, base, path, **kwargs):
        if path == '/health/ready':
            return {'status': 'UP'}
        metadata = json.loads(self.system.path(STATE_DIR / 'install.json').read_text())
        return {'issuer': 'https://' + metadata['hostname'] + '/realms/modulinkr'}

    def probe_local(self, host, ca=None):
        if self.system.fail_probe:
            raise ValueError('identity_https_proxy_probe_failed')
        return {'/realms/modulinkr/.well-known/openid-configuration': 200, '/admin/': 404}

    def provided(self, host='login.example.test'):
        return self.installer.configure(host, self.certificate, self.key)

    def test_reload_waits_for_valid_tls_after_old_worker_certificate(self):
        with patch.object(self.installer, 'probe', side_effect=[ssl.SSLCertVerificationError('old worker'),
                                                               {'discovery': 200}]) as probe, \
                patch('keycloak.https.time.sleep'):
            self.assertEqual(HTTPSInstaller.wait_for_proxy(self.installer, 'login.example.test'), {'discovery': 200})
        self.assertEqual(probe.call_count, 2)

    def test_reload_does_not_accept_persistently_invalid_tls(self):
        with patch.object(self.installer, 'probe', side_effect=ssl.SSLCertVerificationError('invalid certificate')), \
                patch('keycloak.https.time.monotonic', side_effect=[0, 31]):
            with self.assertRaises(ssl.SSLCertVerificationError):
                HTTPSInstaller.wait_for_proxy(self.installer, 'login.example.test')

    def test_provided_tls_preserves_api_and_only_restarts_keycloak(self):
        result = self.provided()
        self.assertEqual(result['public_url'], 'https://login.example.test')
        self.assertEqual(self.system.path(self.system.api).read_text(), self.api_text)
        self.assertEqual([call for call in self.system.calls if call[:2] == ['systemctl', 'restart']],
                         [['systemctl', 'restart', 'modulinkr-keycloak.service']])
        self.assertTrue(all(call[2] == 'nginx.service' for call in self.system.calls if call[:2] == ['systemctl', 'reload']))
        self.assertFalse(any(call[0] == 'certbot' for call in self.system.calls))
        self.assertEqual(json.loads(self.system.path(STATE_DIR / 'install.json').read_text())['hostname'], 'login.example.test')
        self.assertEqual(json.loads(self.system.path(HTTPS_STATE).read_text())['state'], 'ready')
        self.assertEqual(self.system.path(HTTPS_STATE).stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.system.path(RENEW_SERVICE).exists())

    def test_enabling_mcp_updates_only_the_managed_proxy(self):
        self.provided()
        self.assertNotIn('/mcp', self.system.path(NGINX_FILE).read_text())
        self.write(Path('/etc/modulinkr/external-mcp.env'), 'MODULINKR_MCP_PORT=8082\n')
        self.provided()
        self.assertIn('location = /mcp {', self.system.path(NGINX_FILE).read_text())
        self.assertEqual(self.system.path(self.system.api).read_text(), self.api_text)

    def test_healthy_repeat_has_no_service_or_certificate_mutations(self):
        self.provided()
        state = self.system.path(HTTPS_STATE).read_bytes()
        self.system.calls.clear()
        self.installer.configure()
        self.assertFalse(self.system.mutations())
        self.assertEqual(self.system.path(HTTPS_STATE).read_bytes(), state)

    def test_missing_certificate_in_ready_install_does_not_withdraw_working_site(self):
        self.provided()
        original = self.system.path(NGINX_FILE).read_bytes()
        self.system.path(self.certificate).unlink()
        self.system.calls.clear()
        with self.assertRaisesRegex(ValueError, 'https_certificate_missing'):
            self.installer.configure()
        self.assertFalse(self.system.mutations())
        self.assertEqual(self.system.path(NGINX_FILE).read_bytes(), original)

    def test_existing_api_hostname_is_rejected_before_writes(self):
        with self.assertRaisesRegex(ValueError, 'hostname_conflict'):
            self.provided('api.example.test')
        self.assertFalse(self.system.path(NGINX_FILE).exists())
        self.assertFalse(self.system.path(HTTPS_STATE).exists())
        self.assertFalse(self.system.mutations())

    def test_wildcard_api_hostname_is_also_a_conflict(self):
        self.write(self.system.api, 'server { server_name *.example.test; }', 0o644)
        with self.assertRaisesRegex(ValueError, 'hostname_conflict'):
            self.provided()
        self.assertFalse(self.system.mutations())

    def test_unknown_identity_nginx_file_is_not_overwritten(self):
        self.write(NGINX_FILE, 'server { server_name unrelated.test; }', 0o644)
        original = self.system.path(NGINX_FILE).read_bytes()
        with self.assertRaisesRegex(ValueError, 'unmanaged_nginx_configuration'):
            self.provided()
        self.assertEqual(self.system.path(NGINX_FILE).read_bytes(), original)
        self.assertFalse(self.system.mutations())

    def test_certificate_key_mismatch_does_not_change_runtime_or_proxy(self):
        self.system.mismatch = True
        with self.assertRaisesRegex(ValueError, 'certificate_key_mismatch'):
            self.provided()
        self.assertEqual(self.system.path(CONFIG_DIR / 'keycloak.conf').read_text(), self.original_runtime)
        self.assertFalse(self.system.path(NGINX_FILE).exists())
        self.assertFalse(self.system.mutations())

    def test_world_readable_key_is_rejected(self):
        self.system.path(self.key).chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'owner_or_permissions_invalid'):
            self.provided()
        self.assertFalse(self.system.mutations())

    def test_key_symlink_in_writable_directory_is_rejected_even_if_target_is_private(self):
        directory = self.system.path('/etc/shared-certificate')
        directory.mkdir(mode=0o777)
        directory.chmod(0o777)
        (directory / 'key.pem').symlink_to(self.system.path(self.key))
        with self.assertRaisesRegex(ValueError, 'owner_or_permissions_invalid'):
            self.installer.configure('login.example.test', self.certificate, Path('/etc/shared-certificate/key.pem'))
        self.assertFalse(self.system.mutations())

    def test_root_managed_certificate_symlinks_are_supported(self):
        directory = self.system.path('/etc/certificate-live')
        directory.mkdir(mode=0o755)
        (directory / 'chain.pem').symlink_to(self.system.path(self.certificate))
        (directory / 'key.pem').symlink_to(self.system.path(self.key))
        result = self.installer.configure('login.example.test', Path('/etc/certificate-live/chain.pem'),
                                          Path('/etc/certificate-live/key.pem'))
        self.assertEqual(result['action'], 'identity_https_ready')

    def test_nginx_syntax_failure_restores_original_identity_configuration(self):
        self.system.fail_nginx_test = True
        with self.assertRaisesRegex(ValueError, 'command_failed:nginx'):
            self.provided()
        self.assertFalse(self.system.path(NGINX_FILE).exists())
        self.assertEqual(self.system.path(CONFIG_DIR / 'keycloak.conf').read_text(), self.original_runtime)
        self.assertEqual(json.loads(self.system.path(STATE_DIR / 'install.json').read_text()), self.metadata)
        self.assertEqual(self.system.path(self.system.api).read_text(), self.api_text)

    def test_proxy_probe_failure_restores_files_and_reloads_old_site(self):
        self.system.fail_probe = True
        with self.assertRaisesRegex(ValueError, 'proxy_probe_failed'):
            self.provided()
        self.assertFalse(self.system.path(NGINX_FILE).exists())
        self.assertEqual(self.system.path(CONFIG_DIR / 'keycloak.conf').read_text(), self.original_runtime)
        self.assertEqual(json.loads(self.system.path(HTTPS_STATE).read_text())['state'], 'preparing')
        self.assertEqual(self.system.path(self.system.api).read_text(), self.api_text)
        self.system.fail_probe = False
        self.assertEqual(self.provided()['action'], 'identity_https_ready')

    def test_acme_has_private_configuration_and_only_its_own_renewal_timer(self):
        result = self.installer.configure('login.example.test', acme_email='owner@example.test', accept_acme_terms=True)
        self.assertEqual(result['renewal'], 'dedicated_timer')
        calls = [call for call in self.system.calls if call[:2] == ['certbot', 'certonly']]
        self.assertEqual(len(calls), 1)
        self.assertNotIn('--nginx', calls[0])
        self.assertIn(str(ACME_CONFIG), calls[0])
        self.assertIn(str(ACME_DIR), calls[0])
        runner = self.system.path(RENEW_RUNNER).read_text()
        self.assertIn('--cert-name modulinkr-keycloak', runner)
        self.assertIn('--no-directory-hooks', runner)
        self.assertIn('--config ' + str(ACME_CONFIG), runner)
        self.assertIn('identity_global_acme_configuration_requires_review', runner)
        self.assertIn('ExecStart=' + str(RENEW_RUNNER), self.system.path(RENEW_SERVICE).read_text())
        self.assertEqual(self.system.path(RENEW_HOOK).stat().st_mode & 0o777, 0o700)
        self.assertTrue(self.system.timer)
        self.assertEqual(self.system.path(self.system.api).read_text(), self.api_text)
        self.system.calls.clear()
        self.installer.configure()
        self.assertFalse(self.system.mutations())

    def test_acme_terms_must_be_accepted_before_any_config_change(self):
        with self.assertRaisesRegex(ValueError, 'terms_acceptance_required'):
            self.installer.configure('login.example.test', acme_email='owner@example.test')
        self.assertFalse(self.system.path(HTTPS_STATE).exists())
        self.assertFalse(self.system.path(NGINX_FILE).exists())
        self.assertFalse(self.system.mutations())

    def test_global_certbot_options_are_rejected_without_changing_them(self):
        path = global_acme_configurations()[0]
        original = 'pre-hook = systemctl stop nginx.service\n'
        self.write(path, original, 0o600)
        with self.assertRaisesRegex(ValueError, 'global_acme_configuration_requires_review'):
            self.installer.configure('login.example.test', acme_email='owner@example.test', accept_acme_terms=True)
        self.assertEqual(self.system.path(path).read_text(), original)
        self.assertFalse(self.system.mutations())
        self.assertFalse(self.system.path(NGINX_FILE).exists())

    def test_comment_only_global_certbot_files_are_allowed(self):
        self.write(global_acme_configurations()[0], '# global options are absent\n\n', 0o644)
        self.assertEqual(self.installer.configure('login.example.test', acme_email='owner@example.test',
                                                accept_acme_terms=True)['action'], 'identity_https_ready')

    def test_ubuntu_packaged_global_options_are_allowed_and_preserved(self):
        original = 'max-log-backups = 0\npreconfigured-renewal = True\n'
        path = global_acme_configurations()[0]
        self.write(path, original, 0o644)
        self.assertEqual(self.installer.configure('login.example.test', acme_email='owner@example.test',
                                                accept_acme_terms=True)['action'], 'identity_https_ready')
        self.assertEqual(self.system.path(path).read_text(), original)

    def test_other_global_values_or_extra_hooks_remain_rejected(self):
        for content in ('max-log-backups = 1\n', 'preconfigured-renewal = False\n',
                        'max-log-backups = 0\nrenew-hook = unsafe-command\n'):
            with self.subTest(content=content):
                self.write(global_acme_configurations()[0], content, 0o644)
                with self.assertRaisesRegex(ValueError, 'global_acme_configuration_requires_review'):
                    self.installer.check_global_acme_configuration()

    def test_missing_dependency_is_reported_without_modifying_any_service(self):
        self.system.missing = 'certbot'
        with self.assertRaisesRegex(ValueError, 'dependency_missing:certbot'):
            self.installer.configure('login.example.test', acme_email='owner@example.test', accept_acme_terms=True)
        self.assertFalse(self.system.path(NGINX_FILE).exists())
        self.assertFalse(self.system.mutations())

    def test_failed_acme_issuance_withdraws_only_its_challenge_site(self):
        self.system.fail_certbot = True
        with self.assertRaisesRegex(ValueError, 'command_failed:certbot'):
            self.installer.configure('login.example.test', acme_email='owner@example.test', accept_acme_terms=True)
        self.assertFalse(self.system.path(NGINX_FILE).exists())
        self.assertEqual(self.system.path(self.system.api).read_text(), self.api_text)
        self.assertEqual(self.system.path(CONFIG_DIR / 'keycloak.conf').read_text(), self.original_runtime)
        self.assertFalse(self.system.timer)
        self.assertFalse(any(call[:2] == ['systemctl', 'restart'] for call in self.system.calls))

    def test_missing_nginx_include_does_not_modify_main_configuration(self):
        self.write(Path('/etc/nginx/nginx.conf'), 'http { include /etc/nginx/sites-enabled/*; }', 0o644)
        with self.assertRaisesRegex(ValueError, 'conf_directory_not_included'):
            self.provided()
        self.assertFalse(self.system.mutations())
        self.assertFalse(self.system.path(NGINX_FILE).exists())

    def test_probe_checks_the_issuer_using_sni_and_verified_tls(self):
        response = SimpleNamespace(status=200, begin=lambda: None,
                                   read=lambda size: b'{"issuer":"https://wrong.example/realms/modulinkr"}')
        with patch('keycloak.https.ssl.create_default_context') as context, \
                patch('keycloak.https.socket.create_connection'), \
                patch('keycloak.https.http.client.HTTPResponse', return_value=response):
            with self.assertRaisesRegex(ValueError, 'issuer_mismatch'):
                HTTPSInstaller.probe(self.installer, 'login.example.test')
            context.assert_called_once_with(cafile=None)
            self.assertEqual(context.return_value.wrap_socket.call_args.kwargs['server_hostname'], 'login.example.test')

    def test_probe_refuses_exposed_admin_routes_even_with_correct_discovery(self):
        responses = [SimpleNamespace(status=200, begin=lambda: None,
                                    read=lambda size: b'{"issuer":"https://login.example.test/realms/modulinkr"}'),
                     SimpleNamespace(status=200, begin=lambda: None, read=lambda size: b'admin console')]
        with patch('keycloak.https.ssl.create_default_context'), patch('keycloak.https.socket.create_connection'), \
                patch('keycloak.https.http.client.HTTPResponse', side_effect=responses):
            with self.assertRaisesRegex(ValueError, 'proxy_probe_failed'):
                HTTPSInstaller.probe(self.installer, 'login.example.test')

    def test_changed_runtime_is_not_silently_rebuilt(self):
        self.write(CONFIG_DIR / 'keycloak.conf', self.original_runtime + 'custom=true\n', 0o640)
        with self.assertRaisesRegex(ValueError, 'runtime_configuration_changed'):
            self.provided()
        self.assertFalse(self.system.mutations())

    def test_https_preserves_embedded_providers_when_hostname_changes(self):
        self.write(CONFIG_DIR / 'keycloak.conf', configuration_with_provider(self.original_runtime), 0o640)
        self.provided()
        expected = configuration_with_provider(runtime_configuration('login.example.test', 9087, 9184, 5432))
        self.assertEqual(self.system.path(CONFIG_DIR / 'keycloak.conf').read_text(), expected)
        self.system.calls.clear()
        self.installer.configure()
        self.assertFalse(self.system.mutations())

    def test_public_hostname_cannot_be_reassigned_by_repeating_install(self):
        self.provided()
        self.system.calls.clear()
        with self.assertRaisesRegex(ValueError, 'hostname_change_requires_review'):
            self.provided('different.example.test')
        self.assertFalse(self.system.mutations())

    def test_configuration_only_exposes_the_application_realm_and_resources(self):
        config = proxy_configuration('another.example.test', 9091, self.certificate, self.key)
        self.assertIn('server_name another.example.test;', config)
        self.assertIn('proxy_pass http://127.0.0.1:9091;', config)
        self.assertIn('location ^~ /realms/modulinkr/', config)
        self.assertIn('location ^~ /resources/', config)
        self.assertIn('location / { return 404; }', config)
        self.assertNotIn('/admin/', config)
        self.assertNotIn('9180', config)
        self.assertNotIn('broker.example.org', config)
        self.assertNotIn('/api/v1/', config)
        self.assertIn('proxy_set_header X-Forwarded-For $remote_addr;', config)
        self.assertNotIn('$proxy_add_x_forwarded_for', config)

    def test_injected_paths_and_domains_are_rejected(self):
        for host in ('login.test; include secrets', 'login.test\nserver {}'):
            with self.assertRaises(ValueError):
                proxy_configuration(host, 9080, self.certificate, self.key)
        for path in ('relative.pem', '/tmp/a;include', '/tmp/../secret', '/tmp/with space'):
            with self.assertRaises(ValueError):
                configuration_path(path)

    def test_renewed_provided_certificate_reloads_nginx_without_restarting_keycloak(self):
        self.provided()
        self.write(self.certificate, 'renewed test certificate', 0o644)
        self.system.calls.clear()
        self.installer.configure()
        self.assertIn(['systemctl', 'reload', 'nginx.service'], self.system.calls)
        self.assertFalse(any(call[:2] == ['systemctl', 'restart'] for call in self.system.calls))


if __name__ == '__main__':
    unittest.main()
