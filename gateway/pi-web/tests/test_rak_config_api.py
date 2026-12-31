"""El comisionamiento RAK por USB se ejecuta en el navegador."""
from pathlib import Path
from datetime import datetime, timedelta, timezone
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[2]/'pi-service')]
from fastapi import FastAPI
from fastapi.testclient import TestClient
import configapi

class BrowserOnlyUsbTests(unittest.TestCase):
    def test_certificate_download_serializes_only_public_certificates(self):
        import web_service

        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'gateway.local')])
        now = datetime.now(timezone.utc)
        leaf = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
                .serial_number(x509.random_serial_number()).public_key(key.public_key())
                .not_valid_before(now).not_valid_after(now + timedelta(days=1))
                .sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM))
        private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'download.pem'
            with patch.object(web_service, 'WEB_CERT', str(path)), patch.dict(web_service.os.environ, {'MODULINKR_VIEWER_TRUST_CERT': ''}):
                browser = TestClient(web_service.app)
                path.write_bytes(leaf + private)
                response = browser.get('/cert')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.content, leaf)
                path.write_bytes(private)
                self.assertEqual(browser.get('/cert').status_code, 404)

    def test_web_starts_without_service_directory_in_pythonpath(self):
        web = Path(__file__).resolve().parents[1]
        code = '''
import sys
sys.path.insert(0, sys.argv[1])
import web_service
from fastapi.testclient import TestClient
response = TestClient(web_service.app).get('/cert')
assert response.status_code == 404, response.status_code
'''
        result = subprocess.run([sys.executable, '-B', '-I', '-c', code, str(web)],
                                cwd=web, text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_gateway_node_usb_routes_are_absent(self):
        app=FastAPI();app.include_router(configapi.router)
        with TestClient(app) as client:
            for method,url in [('get','/puertos'),('get','/nodo'),('post','/detectar'),('post','/subir'),('post','/borrar'),('post','/flash'),('post','/rak/info'),('post','/rak/prepare'),('get','/rak/jobs/1')]:
                self.assertEqual(getattr(client,method)('/api/config'+url).status_code,404,url)

    def test_browser_retains_rak_preparation_before_configuration(self):
        source = (Path(__file__).resolve().parents[1] / 'frontend/src/lib/usb-config.ts').read_text()
        prepare = source[source.index('  async prepare(progress:'):source.index('  async installMqtt(')]
        self.assertIn('rak().prepareLocal(this, policy', prepare)
        put = source[source.index('  async put(config:'):source.index('export function nodeFlashParts(')]
        self.assertLess(put.index('await this.prepare(progress)'), put.index('CFG.PUT'))
