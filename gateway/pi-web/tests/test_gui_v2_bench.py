"""Comprueba la publicación, sesión y límites de archivos de la interfaz."""
import gzip
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(WEB.parent / 'pi-service'))
import gui_v2


class BenchFilesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'assets').mkdir()
        (self.root / 'index.html').write_text('<main>V2</main>')
        ((self.root / 'assets' / 'app.js').resolve()).write_text('export {}')
        self.env = patch.dict(os.environ, MODULINKR_GUI_V2_DIST=str(self.root))
        self.env.start(); self.addCleanup(self.env.stop)

    def test_gui_uses_the_compiled_entry_point(self):
        self.assertEqual(gui_v2.index_path(), (self.root / 'index.html').resolve())
        (self.root / 'index.html').unlink()
        self.assertIsNone(gui_v2.index_path())
        self.assertIsNone(gui_v2.asset_path('app.js'))

    def test_assets_are_confined_to_the_distribution(self):
        self.assertEqual(gui_v2.asset_path('app.js'), (self.root / 'assets' / 'app.js').resolve())
        self.assertIsNone(gui_v2.asset_path('../index.html'))
        (self.root / 'assets' / 'escape').symlink_to(self.root / 'index.html')
        self.assertIsNone(gui_v2.asset_path('escape'))


class BenchRoutesTests(BenchFilesTests):
    def setUp(self):
        super().setUp()
        from fastapi.testclient import TestClient
        import web_service
        self.web = web_service
        from identity_fixture import manager
        self.manager = manager()
        self.addCleanup(self.manager.close)
        self.auth = patch.object(web_service, 'IDENTITY', self.manager)
        self.auth.start(); self.addCleanup(self.auth.stop)
        self.client = TestClient(web_service.app, base_url='https://gateway.example', follow_redirects=False)
        self.addCleanup(self.client.close)

    def authenticate(self):
        from identity_fixture import authenticate
        self.client.cookies.set('modulinkr_s', authenticate(self.manager))

    def test_alias_redirects_before_login_and_never_accepts_credentials(self):
        primary = 'https://192.0.2.10:8443'
        alias = 'https://gateway.local:8443'
        (self.root / 'index.html').write_text('<html lang="es"><body></body></html>')
        from dataclasses import replace
        self.manager.settings = replace(self.manager.settings, public_origin=primary)
        pair = self.web.viewer_identity._local_pair(self.root / 'tls', '192.0.2.10',
                                                    ('gateway.local', 'planta.empresa.test'))
        with patch.object(self.web, 'WEB_CERT', pair['certificate_file']):
            for url in (alias + '/login', alias + '/', alias + '/setup',
                        'https://planta.empresa.test:8443/login?next=https://other.example'):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 303)
                self.assertEqual(response.headers['location'], primary + '/login')
                self.assertNotIn('set-cookie', response.headers)
                self.assertEqual(response.headers['cache-control'], 'no-store')
            self.assertEqual(self.client.get(alias + '/login?recovery=1').headers['location'],
                             primary + '/login?recovery=1')
            self.assertEqual(self.client.get(primary + '/login').status_code, 200)
            self.assertEqual(self.client.get(alias + '/auth/session').status_code, 403)
            csrf = self.client.get(primary + '/auth/session').json()['csrf_token']
            headers = {'origin': alias, 'x-modulinkr-csrf': csrf}
            denied = self.client.post(primary + '/auth/start', headers=headers, json={'fields': {}})
            self.assertEqual(denied.status_code, 403)
            headers['origin'] = primary
            self.assertEqual(self.client.post(primary + '/auth/start', headers=headers,
                                              json={'fields': {}}).status_code, 200)
            for url in ('https://gateway.local:8444', 'https://other.example:8443', 'http://gateway.local:8443'):
                response = self.client.get(url + '/login', headers={'x-forwarded-host': 'gateway.local:8443'})
                self.assertEqual(response.status_code, 421)
                self.assertNotIn('location', response.headers)
                self.assertIn('data-invalid-origin="true"', response.text)
                self.assertNotIn('set-cookie', response.headers)

    def test_dns_primary_does_not_redirect_the_management_ip(self):
        with patch.dict(os.environ, MODULINKR_MANAGEMENT_IPV4='192.0.2.10'):
            for origin in ('https://gateway.example', 'https://192.0.2.10'):
                self.assertEqual(self.client.get(origin + '/login').status_code, 200)
                session = self.client.get(origin + '/auth/session')
                self.assertEqual(session.status_code, 200)
                headers = {'origin': origin, 'sec-fetch-site': 'same-origin',
                           'x-modulinkr-csrf': session.json()['csrf_token']}
                self.assertEqual(self.client.post(origin + '/auth/start', headers=headers,
                                                  json={'fields': {}}).status_code, 200)

    def test_language_precedes_login_setup_and_authenticated_ui(self):
        page = '<html lang="es"><main>ModuLinkr</main></html>'
        (self.root / 'index.html').write_text(page)
        with patch.object(self.web.settingsapi, 'load_settings', return_value={'locale': 'ca-valencia', 'other': 'private'}):
            expected = page.replace('"es"', '"ca-valencia"')
            self.assertEqual(self.client.get('/login').text, expected)
            with patch.object(self.web.setup_api, 'context', return_value=object()), patch.object(self.web, 'IDENTITY', None):
                setup = self.client.get('/setup')
                self.assertEqual(setup.text, expected)
                self.assertEqual(setup.headers['cache-control'], 'no-store')
            self.authenticate()
            self.assertEqual(self.client.get('/').text, expected)
        self.assertEqual((self.root / 'index.html').read_text(), page)
        self.assertNotIn('" data-', gui_v2.index_response(self.root / 'index.html', 'en" data-test="x').body.decode())

    def test_setup_keeps_video_connections_when_live_reload_is_verified(self):
        import signal
        with patch.object(self.web.viewer_renewal, 'setup_certificate_active') as active, \
                patch.object(self.web.os, 'kill') as stop:
            active.return_value = True
            self.web.reload_setup_tls()
            stop.assert_not_called()
            active.return_value = False
            self.web.reload_setup_tls()
            stop.assert_called_once_with(os.getpid(), signal.SIGTERM)

    def test_installed_version_is_visible_only_in_the_authenticated_workspace(self):
        (self.root / 'index.html').write_text('<html lang="es"><main>ModuLinkr</main></html>')
        with patch.object(self.web.update_gateway, 'gateway_version', return_value='1.2.3'):
            self.assertNotIn('data-gateway-version', self.client.get('/login').text)
            self.authenticate()
            self.assertIn('data-gateway-version="1.2.3"', self.client.get('/').text)

    def test_current_gui_is_the_only_entry_point(self):
        for path in ('/api/red/resumen', '/api/conexiones/red', '/api/logs/diagnostico'):
            self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.client.get('/').headers['location'], '/login')
        self.assertEqual(self.client.get('/login').text, '<main>V2</main>')
        self.assertEqual(self.client.get('/assets/app.js').status_code, 200)
        self.authenticate()
        home = self.client.get('/')
        self.assertEqual(home.status_code, 200)
        self.assertEqual(home.text, '<main>V2</main>')
        self.assertEqual(home.headers['cache-control'], 'no-store')
        self.client.cookies.set('modulinkr_gui', 'v1')
        self.assertEqual(self.client.get('/').text, '<main>V2</main>')
        self.assertEqual(self.client.get('/login?next=https://example.org').headers['location'], '/')
        self.assertEqual(self.client.get('/login?recovery=1').text, '<main>V2</main>')

    def test_setup_opens_before_login_only_during_bootstrap(self):
        with patch.object(self.web.setup_api, 'context', return_value=object()) as context:
            with patch.object(self.web, 'IDENTITY', None):
                for path in ('/', '/login'):
                    response = self.client.get(path)
                    self.assertEqual(response.status_code, 303)
                    self.assertEqual(response.headers['location'], '/setup')
                setup = self.client.get('/setup')
                self.assertEqual(setup.status_code, 200)
                self.assertEqual(setup.text, '<main>V2</main>')
                self.assertEqual(setup.headers['cache-control'], 'no-store')
                self.assertEqual(self.client.get('/v2/setup').status_code, 404)
                context.return_value = None
                self.assertEqual(self.client.get('/setup').status_code, 404)
                self.assertEqual(self.client.get('/').headers['location'], '/login')
            context.return_value = object()
            closed = self.client.get('/setup')
            self.assertEqual(closed.status_code, 303)
            self.assertEqual(closed.headers['location'], '/login')
            self.assertEqual(self.client.get('/setup', headers={'host': 'other.example'}).status_code, 404)

    def test_stale_gui_files_are_unavailable(self):
        from fastapi.staticfiles import StaticFiles

        (self.root / 'bench-bar.js').write_text('export {}')
        static = self.root / 'static'
        (static / 'vendor').mkdir(parents=True)
        for asset in ('index.html', 'login.html', 'app.js', 'rak-onboarding.js', 'vendor/esptool-bundle.js'):
            (static / asset).write_text(asset)
        self.authenticate()
        with patch.object(self.web, 'STATIC_FILES', StaticFiles(directory=static)):
            for path in ('/v2', '/v2/', '/v2/assets/app.js', '/v2/bench-bar.js', '/bench-bar.js',
                         '/static/index.html', '/static/login.html', '/static/app.js'):
                with self.subTest(path=path):
                    self.assertEqual(self.client.get(path).status_code, 404)
            for asset in ('rak-onboarding.js', 'vendor/esptool-bundle.js'):
                path = '/static/' + asset
                self.assertEqual(self.client.get(path).text, asset)
                self.assertEqual(self.client.head(path).status_code, 200)

    def test_summary_skips_the_hour_only_on_explicit_request(self):
        from buffer import GatewayBuffer
        path = str(self.root / 'buffer.db')
        buffer = GatewayBuffer(path)
        self.addCleanup(buffer.close)
        with buffer.conn as db:
            db.execute("""INSERT INTO buffer(origin_id,ts,seq,t_recv,reads_json,published)
                          VALUES(1,9900,1,9950,'[21]',1)""")
        url = '/api/red/resumen'
        compact = url + '?include_series=false'
        self.assertEqual(self.client.get(compact).status_code, 401)
        self.authenticate()
        net = self.web.netstatus
        queries = []
        connect = net.gateway_connect

        def traced(*args, **kwargs):
            conn = connect(*args, **kwargs)
            conn.set_trace_callback(queries.append)
            return conn

        with patch.object(net, 'DB_PATH', path), patch.object(net.time, 'time', return_value=10000), \
                patch.object(net, 'gateway_connect', traced), \
                patch.object(self.web.settingsapi, 'gateway_name', return_value='Planta Sur'):
            current = net.snapshot()
            reduced = self.client.get(compact).json()
            self.assertEqual(reduced['latest'], current['latest'])
            self.assertFalse(any('SELECT origin_id, t_recv, reads_json' in sql for sql in queries))
            full = self.client.get(url).json()
            self.assertTrue(any('SELECT origin_id, t_recv, reads_json' in sql for sql in queries))
            self.assertEqual(full['latest'], self.client.get('/api/red/ultimos').json())
            for query in ('?include_series=true', '?include_series=false&include_series=true'):
                self.assertEqual(self.client.get(url + query).json(), full)
        self.assertEqual(full['latest']['window_s'], 3600)
        channel = full['latest']['nodes'][0]['channels'][0]
        self.assertEqual(channel['serie'], [[9950, 21]])
        channel['serie'] = []
        full['latest']['window_s'] = 0
        self.assertEqual(reduced, full)

    def test_network_summary_negotiates_compression_after_authorizing(self):
        url = '/api/red/resumen'
        headers = {'Accept-Encoding': 'gzip'}
        payload = {'state': {}, 'latest': {'nodes': [{'origin': 1, 'values': list(range(1200))}]}}
        with patch.object(self.web.netstatus, 'snapshot', return_value=payload) as snapshot, \
                patch.object(self.web.settingsapi, 'gateway_name', return_value='Planta Sur'):
            self.assertEqual(self.client.get(url, headers=headers).status_code, 401)
            snapshot.assert_not_called()
            self.authenticate()
            compressed = self.client.get(url, headers=headers)
            plain = self.client.get(url, headers={'Accept-Encoding': 'gzip;q=0'})
        self.assertEqual(compressed.status_code, 200)
        self.assertEqual(compressed.headers['Content-Encoding'], 'gzip')
        self.assertEqual(compressed.headers['Vary'], 'Accept-Encoding')
        self.assertLess(int(compressed.headers['Content-Length']), len(plain.content))
        self.assertNotIn('Content-Encoding', plain.headers)
        self.assertEqual(compressed.json(), plain.json())
        self.assertEqual(plain.json()['state']['gateway_name'], 'Planta Sur')
        self.assertEqual(plain.json()['latest'], payload['latest'])

    def test_logout_get_serves_gui_and_post_performs_protected_logout(self):
        self.authenticate()
        self.assertEqual(self.client.get('/logout').text, '<main>V2</main>')
        self.assertEqual(self.client.get('/').status_code, 200)
        csrf = self.client.get('/auth/session').json()['csrf_token']
        result = self.client.post('/auth/logout', json={'fields': {}}, headers={'origin': 'https://gateway.example', 'x-modulinkr-csrf': csrf})
        self.assertTrue(result.json()['provider_logout_confirmed'])
        self.assertEqual(self.client.get('/').headers['location'], '/login')

    def test_missing_gui_does_not_restore_shared_password_login(self):
        (self.root / 'index.html').unlink()
        self.assertEqual(self.client.get('/login').status_code, 503)
        self.assertEqual(self.client.get('/logout').status_code, 503)
        self.assertEqual(self.client.post('/login', data={}).status_code, 405)
        self.authenticate()
        self.assertEqual(self.client.get('/').status_code, 503)

    def test_compressed_assets_negotiate_content_and_validators(self):
        for name, source, kind in [('app.js', b'export const value = 1;\n', 'javascript'),
                                   ('app.css', b'.visible { display: block }\n', 'text/css')]:
            with self.subTest(name=name):
                path = self.root / 'assets' / name
                raw = source * 500
                packed = gzip.compress(raw, mtime=0)
                path.write_bytes(raw)
                path.with_suffix(path.suffix + '.gz').write_bytes(packed)
                url = '/assets/' + name
                encoded = self.client.get(url, headers={'Accept-Encoding': 'br, GZip'})
                self.assertEqual(encoded.status_code, 200)
                self.assertEqual(encoded.content, raw)
                self.assertEqual(encoded.headers['Content-Encoding'], 'gzip')
                self.assertEqual(int(encoded.headers['Content-Length']), len(packed))
                self.assertIn(kind, encoded.headers['Content-Type'])
                self.assertIn('immutable', encoded.headers['Cache-Control'])
                self.assertIn('Accept-Encoding', encoded.headers['Vary'])
                for encoding in ('gzip;q=0', '*;q=1, gzip;q=0', 'notgzip', 'gzip;q=0.2, identity;q=1'):
                    plain = self.client.get(url, headers={'Accept-Encoding': encoding})
                    self.assertNotIn('Content-Encoding', plain.headers)
                    self.assertEqual(plain.content, raw)
                    self.assertIn('Accept-Encoding', plain.headers['Vary'])
                self.assertNotEqual(plain.headers['ETag'], encoded.headers['ETag'])
                self.assertEqual(self.client.get(url, headers={'Accept-Encoding': '*', 'If-None-Match': plain.headers['ETag']}).status_code, 200)
                cached = self.client.get(url, headers={'Accept-Encoding': 'gzip', 'If-None-Match': encoded.headers['ETag']})
                self.assertEqual(cached.status_code, 304)
                self.assertEqual(cached.content, b'')
                self.assertIn('Accept-Encoding', cached.headers['Vary'])
                self.assertEqual(self.client.get(url + '.gz').status_code, 404)

    def test_ranges_and_invalid_or_absent_sidecars_keep_original_asset(self):
        path = self.root / 'assets' / 'app.js'
        url = '/assets/app.js'
        raw = b'const first = 1;\n' * 500
        packed = gzip.compress(raw, mtime=0)
        path.write_bytes(raw)
        sidecar = path.with_suffix('.js.gz')
        headers = {'Accept-Encoding': 'gzip'}
        self.assertNotIn('Content-Encoding', self.client.get(url, headers=headers).headers)
        sidecar.write_bytes(packed)
        encoded = self.client.get(url, headers=headers)
        ranged = self.client.get(url, headers={**headers, 'Range': 'bytes=1-6'})
        self.assertEqual(ranged.status_code, 206)
        self.assertEqual(ranged.content, raw[1:7])
        self.assertNotIn('Content-Encoding', ranged.headers)
        self.assertEqual(ranged.headers['Content-Range'], f'bytes 1-6/{len(raw)}')
        self.assertEqual(self.client.get(url, headers={**headers, 'Range': 'bytes=1-6', 'If-Range': encoded.headers['ETag']}).status_code, 200)
        self.assertEqual(self.client.get(url, headers={**headers, 'Range': f'bytes={len(raw)}-'}).status_code, 416)
        self.assertEqual(self.client.head(url, headers=headers).status_code, 405)
        for invalid in (packed[:-4], gzip.compress(b'x' * len(raw)), b'corrupt'):
            sidecar.write_bytes(invalid)
            plain = self.client.get(url, headers=headers)
            self.assertNotIn('Content-Encoding', plain.headers)
            self.assertEqual(plain.content, raw)
        external = self.root / 'outside.gz'
        external.write_bytes(packed)
        sidecar.unlink()
        sidecar.symlink_to(external)
        self.assertNotIn('Content-Encoding', self.client.get(url, headers=headers).headers)

    def test_missing_configuration_is_closed_and_old_cookie_is_invalid(self):
        self.client.cookies.set('modulinkr_s', 'legacy|9999999999|invalid')
        self.assertEqual(self.client.get('/').headers['location'], '/login')
        with patch.object(self.web, 'IDENTITY', None):
            self.assertEqual(self.client.get('/api/red/resumen').status_code, 503)


if __name__ == '__main__':
    unittest.main()
