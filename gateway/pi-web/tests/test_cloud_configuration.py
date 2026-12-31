"""Persistencia protegida de la URL sin credenciales SQL ni ejecución de valores."""
from dataclasses import replace
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

WEB=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(WEB))
sys.path.insert(0,str(WEB.parent/'pi-service'))
from cloud_preflight import read_environment


class CloudConfigurationTests(unittest.TestCase):
    def test_container_saves_and_reloads_the_endpoint_with_its_provisioned_trust(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        import cloud_runtime
        import dbapi
        import systemapi
        from cloud_client import CloudSettings

        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        endpoint = directory / 'endpoint.json'
        ca = directory / 'server-ca.pem'
        ca.write_bytes(b'provisioned public CA')
        origin = 'https://api.example.test:8444'
        old_url = origin + '/api/v1'
        endpoint.write_text(json.dumps({'url': old_url, 'trusted_origin': origin}))
        endpoint.chmod(0o600)
        unconfigured = CloudSettings('', str(directory / 'client.pem'), str(directory / 'client.key'))
        self.enterContext(patch.dict(os.environ, {'MODULINKR_INSTALLATION_PLATFORM': 'container'}))
        self.enterContext(patch.object(cloud_runtime, 'IDENTITY_DIRECTORY', directory))
        self.enterContext(patch.object(cloud_runtime, '_settings', unconfigured))
        sudo = self.enterContext(patch.object(dbapi.subprocess, 'run'))
        clear_cache = self.enterContext(patch.object(dbapi.dataapi, 'clear_cache'))
        refresh_cloud = self.enterContext(patch.object(systemapi.supervisor, 'refresh_cloud'))
        app = FastAPI()
        app.include_router(dbapi.router)
        client = self.enterContext(TestClient(app))

        self.assertEqual(cloud_runtime.settings(), replace(unconfigured, url=old_url, trusted_origin=origin, ca_file=str(ca)))
        response = client.post('/api/cloud/connection', json={'url': 'https://API.example.test:8444/'})
        self.assertEqual(response.json(), {'ok': True})
        expected_url = 'https://API.example.test:8444/api/v1'
        expected = replace(unconfigured, url=expected_url, trusted_origin=origin, ca_file=str(ca))
        self.assertEqual(cloud_runtime.settings(), expected)
        self.assertEqual(json.loads(endpoint.read_text()), {'url': expected_url, 'trusted_origin': origin})
        self.assertEqual(endpoint.stat().st_mode & 0o777, 0o600)
        self.assertEqual(ca.read_bytes(), b'provisioned public CA')
        for url in ('http://api.example.test:8444', 'https://other.example.test:8444', 'https://api.example.test'):
            self.assertEqual(client.post('/api/cloud/connection', json={'url': url}).status_code, 400)

        with patch.object(cloud_runtime, '_settings', unconfigured):
            self.assertEqual(cloud_runtime.settings(), expected)
        with patch.object(cloud_runtime, '_settings', replace(unconfigured, url=old_url, trusted_origin=origin)):
            self.assertEqual(cloud_runtime.settings(), expected)
        sudo.assert_not_called()
        clear_cache.assert_called_once_with()
        refresh_cloud.assert_called_once_with()

    def test_container_endpoint_keeps_deployment_after_gateway_replacement(self):
        import cloud_runtime
        import dbapi
        import systemapi
        from cloud_client import CloudSettings

        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        endpoint = directory / 'endpoint.json'
        origin = 'https://api.example.test:8444'
        deployment = '010203040506'
        endpoint.write_text(json.dumps({'url': origin, 'trusted_origin': origin, 'deployment_id': deployment}))
        endpoint.chmod(0o600)
        self.enterContext(patch.dict(os.environ, {'MODULINKR_INSTALLATION_PLATFORM': 'container'}))
        self.enterContext(patch.object(cloud_runtime, 'IDENTITY_DIRECTORY', directory))
        self.enterContext(patch.object(cloud_runtime, '_settings', CloudSettings('', '', '')))
        self.enterContext(patch.object(cloud_runtime, 'gateway_uid', return_value='111213141516'))
        self.enterContext(patch.object(systemapi.supervisor, 'refresh_cloud'))
        self.enterContext(patch.object(dbapi.dataapi, 'clear_cache'))
        self.assertEqual(cloud_runtime.deployment_id(), deployment)
        self.assertEqual(dbapi._persist(origin + '/api/v1'), {'ok': True})
        self.assertEqual(cloud_runtime.deployment_id(), deployment)
        self.assertEqual(json.loads(endpoint.read_text())['deployment_id'], deployment)

    def test_runtime_url_change_retains_trust_loaded_from_the_endpoint_file(self):
        import cloud_runtime
        from cloud_client import CloudSettings

        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        origin = 'https://api.example.test:8444'
        endpoint = directory / 'endpoint.json'
        endpoint.write_text(json.dumps({'url': origin + '/api/v1', 'trusted_origin': origin}))
        ca = directory / 'server-ca.pem'
        ca.touch()
        unconfigured = CloudSettings('', str(directory / 'client.pem'), str(directory / 'client.key'))
        self.enterContext(patch.dict(os.environ, {'MODULINKR_INSTALLATION_PLATFORM': 'native'}))
        self.enterContext(patch.object(cloud_runtime, 'IDENTITY_DIRECTORY', directory))
        self.enterContext(patch.object(cloud_runtime, '_settings', unconfigured))

        url = 'https://API.example.test:8444/api/v1'
        cloud_runtime.set_url(url)
        self.assertEqual(cloud_runtime.settings(), replace(unconfigured, url=url, trusted_origin=origin, ca_file=str(ca)))

    def test_privileged_helper_keeps_other_settings_removes_sql_and_rejects_injection(self):
        source=(WEB.parent/'pi-service/set_db.sh').read_text()
        body=shlex.split(source.split('exec /usr/bin/python3 -I ',1)[1])[1]
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            environment=root/'web.env'
            endpoint = root / 'api-client' / 'endpoint.json'
            endpoint.parent.mkdir()
            pin='MODULINKR_API_TRUSTED_ORIGIN=https://api.example.test\n'
            original='MODULINKR_DB=/var/lib/modulinkr/buffer.db\nMODULINKR_MQTT_HOST=mqtt.example.test\nMODULINKR_PG_HOST=old.example.test\nMODULINKR_PG_PASSWORD=test-value\nMODULINKR_API_URL=https://old.example.test/api/v1\n'+pin
            environment.write_text(original)
            body=body.replace('/etc/modulinkr/web.env',str(environment)).replace('/etc/modulinkr/web-api.lock',str(root/'lock'))
            def run(value):return subprocess.run([sys.executable,'-c',body],input=value,text=True,capture_output=True)
            for url in ('http://wrong.test/api/v1','https://user:password@wrong.test/api/v1','https://$(id).test/api/v1','https://`id`.test/api/v1','https://api.test/api/v1?x=1',
                        'https://other.example.test/api/v1', 'https://api.example.test:8443/api/v1'):
                result=run('MODULINKR_API_URL='+url+'\n')
                self.assertNotEqual(result.returncode,0)
                self.assertEqual(environment.read_text(),original)
                self.assertNotIn('test-value',result.stdout+result.stderr)
            result=run('MODULINKR_API_URL=https://api.example.test/api/v1\n')
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(environment.read_text(),'MODULINKR_DB=/var/lib/modulinkr/buffer.db\nMODULINKR_MQTT_HOST=mqtt.example.test\n'+pin+'MODULINKR_API_URL=https://api.example.test/api/v1\n')
            self.assertEqual(environment.stat().st_mode & 0o777,0o600)
            self.assertEqual(json.loads(endpoint.read_text()), {
                'url': 'https://api.example.test/api/v1', 'trusted_origin': 'https://api.example.test',
            })

            binding = dict(json.loads(endpoint.read_text()), deployment_id='010203040506')
            endpoint.write_text(json.dumps(binding))
            result = run('MODULINKR_API_URL=https://API.example.test/api/v1\n')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(endpoint.read_text()), dict(binding, url='https://API.example.test/api/v1'))
            before = environment.read_bytes()
            damaged = json.dumps(dict(binding, deployment_id='invalid'))
            endpoint.write_text(damaged)
            self.assertNotEqual(run('MODULINKR_API_URL=https://api.example.test/api/v1\n').returncode, 0)
            self.assertEqual(environment.read_bytes(), before)
            self.assertEqual(endpoint.read_text(), damaged)

    def test_preflight_reads_only_api_and_identity_configuration_without_evaluating_shell(self):
        with tempfile.TemporaryDirectory() as directory:
            environment=Path(directory)/'web.env'
            environment.write_text('MODULINKR_DB="/var/lib/modulinkr/buffer.db"\nMODULINKR_WEB_PASS=ignored\nMODULINKR_API_URL=https://api.example.test/api/v1\nMODULINKR_API_CERT_FILE="/etc/modulinkr/api-client/client.pem"\n')
            self.assertEqual(read_environment(environment),{'MODULINKR_DB':'/var/lib/modulinkr/buffer.db','MODULINKR_API_URL':'https://api.example.test/api/v1','MODULINKR_API_CERT_FILE':'/etc/modulinkr/api-client/client.pem'})

    def test_installer_does_not_trust_a_previously_editable_endpoint(self):
        script = r'''
set -eu
APP_DIR="$1"
SOURCE_APP_DIR="$APP_DIR"
MODULINKR_MANAGEMENT_IPV4="192.0.2.7"
MODULINKR_ETC="$2"
ASSUME_YES=1
legacy_pin="$4"
if [ -n "$3" ]; then MODULINKR_API_URL="$3"; else unset MODULINKR_API_URL; fi
unset MODULINKR_API_TRUSTED_ORIGIN
source "$APP_DIR/installer/lib/common.sh"
source "$APP_DIR/installer/lib/web.sh"
step() { :; }
ask_secret() { :; }
web_select_gui() { :; }
web_load_env() {
    MODULINKR_API_URL=https://legacy.example.test/api/v1
    if [ -n "$legacy_pin" ]; then MODULINKR_API_TRUSTED_ORIGIN="$legacy_pin"; fi
}
gather_web
printf '%s\n' "$MODULINKR_API_URL"
'''
        with tempfile.TemporaryDirectory() as directory:
            for supplied, pinned, expected in (
                ('', '', ''),
                ('https://explicit.example.test', '', 'https://explicit.example.test/api/v1'),
                ('', 'https://pinned.example.test', 'https://pinned.example.test/api/v1'),
            ):
                result = subprocess.run(['bash', '-c', script, 'test', str(WEB.parent / 'pi-service'),
                                         directory, supplied, pinned], text=True, capture_output=True)
                if expected:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.strip(), expected)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn('legacy.example.test', result.stdout)


if __name__=='__main__':unittest.main()
