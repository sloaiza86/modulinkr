"""Emisión real con step-ca temporal, sin clave raíz en el servicio emisor."""
from __future__ import annotations

from datetime import datetime, timezone
import errno
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import quote
from uuid import uuid4

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from fastapi.testclient import TestClient

from test_security import CertificateFactory, NoDatabase

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'gateway/pi-web'))
from cloud_identity import activate_certificate, create_request
import viewer_identity
from api.app import create_app
from api.configuration import Settings
from api.identities import IdentityRegistry
from api.issuer import StepIssuer
from api.pki import initialize_authority, configure_client_profile, CLIENT_CRL_URL, CLIENT_TEMPLATE
from api.mqtt_policy import synchronize, verify_crl
from api.viewer_certificates import ViewerCertificatePolicy
from api.viewer_issuer import ViewerStepIssuer, validate_viewer_certificate
from api import viewer_provisioning


class ClientProfileTests(unittest.TestCase):
    def test_existing_profile_updates_certificate_and_crl_scope_without_replacing_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory); (state / 'config').mkdir()
            (state / 'initialized.json').write_text('{}')
            config = state / 'config/ca.json'
            config.write_text(json.dumps({'address': '127.0.0.1:9000', 'authority': {}}))
            template = state / 'config/client.tpl'; template.write_text('{}')
            key = state / 'intermediate-key'; key.write_bytes(b'preserved-key-marker')
            self.assertTrue(configure_client_profile(state))
            self.assertEqual(json.loads(config.read_text())['crl']['idpURL'], CLIENT_CRL_URL)
            self.assertEqual(template.read_text(), CLIENT_TEMPLATE)
            self.assertIn(CLIENT_CRL_URL, template.read_text())
            self.assertEqual(key.read_bytes(), b'preserved-key-marker')
            self.assertFalse(configure_client_profile(state))


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_STEP') and os.environ.get('MODULINKR_TEST_STEP_CA'),
                     'Herramientas step y step-ca de pruebas no configuradas')
class StepIssuerTests(unittest.TestCase):
    def check_viewer_names(self, settings, public, client_state, gateway_uid):
        issuer = ViewerStepIssuer(settings, public / 'viewer-provisioner-password')
        for host in ('g' * 51 + '.gateway.test', 'g' * 52 + '.gateway.test',
                     '.'.join(['g' * 63] * 3 + ['x' * 61])):
            with self.subTest(length=len(host)):
                policy = ViewerCertificatePolicy('modulinkr_private', gateway_uid, (host,), ())
                operation = uuid4().hex
                key, csr = viewer_identity._request(client_state, operation, host, None)
                issued = issuer.issue(operation, csr.decode(), policy)
                _, leaf = validate_viewer_certificate(issued, x509.load_pem_x509_csr(csr), policy,
                                                      ca_root=settings.ca_root)
                self.assertEqual(bool(leaf.subject.get_attributes_for_oid(NameOID.COMMON_NAME)), len(host) <= 64)
                self.assertEqual(leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).critical,
                                 len(host) > 64)
                viewer_identity.validate_material(host, policy.mode, issued.certificate.encode(), key,
                                                  issued.issuer_root.encode())

    def test_real_signing_and_restart_without_root_key(self):
        with socket.socket() as probe:
            try: probe.bind(('127.0.0.1', 9000))
            except OSError as error:
                if error.errno == errno.EADDRINUSE: self.skipTest('Puerto local 9000 ocupado')
                raise
        with tempfile.TemporaryDirectory(prefix='modulinkr-step-issuer-') as directory:
            root = Path(directory)
            state, public, backup, client_state = [root / value for value in ('ca', 'public', 'offline', 'client')]
            backup.mkdir(mode=0o700)
            client_state.mkdir(mode=0o700)
            password = secrets.token_urlsafe(32).encode()
            fingerprint = initialize_authority(state, public, backup, password, os.environ['MODULINKR_TEST_STEP'])
            viewer_provisioning.configure(state, public, api_uid=os.getuid(), api_gid=os.getgid(),
                                          step=os.environ['MODULINKR_TEST_STEP'])
            self.assertFalse((state / 'secrets/root_ca_key').exists())
            self.assertFalse(configure_client_profile(state))
            self.assertEqual(len(fingerprint), 64)
            serialization.load_pem_private_key((backup / 'root_ca_key.pem').read_bytes(), password)
            with self.assertRaises(TypeError): serialization.load_pem_private_key((backup / 'root_ca_key.pem').read_bytes(), None)
            with self.assertRaises(ValueError): initialize_authority(state, public, backup, password, os.environ['MODULINKR_TEST_STEP'])
            environment = {**os.environ, 'STEPPATH': str(state)}
            old_path = os.environ.get('PATH', '')
            os.environ['PATH'] = str(Path(os.environ['MODULINKR_TEST_STEP']).parent) + os.pathsep + old_path
            self.addCleanup(os.environ.__setitem__, 'PATH', old_path)
            log = (root / 'ca.log').open('wb')
            settings = Settings(str(root / 'registry.sqlite'), secrets.token_urlsafe(48),
                ca_root=str(public / 'root_ca.crt'), ca_password_file=str(public / 'provisioner-password'), ca_path=str(client_state))
            registry = IdentityRegistry(settings.registry_path)
            factory = CertificateFactory()
            gateway_uid = '112233445566'
            gateway_state = root / 'gateway'
            create_request(gateway_state, gateway_uid)
            csr = (gateway_state / 'request.csr').read_text()
            gateway_key = (gateway_state / 'client.key').read_bytes()
            certificates = []
            try:
                for iteration in range(2):
                    process = subprocess.Popen([os.environ['MODULINKR_TEST_STEP_CA'], str(state / 'config/ca.json'),
                                                '--password-file', str(state / 'intermediate-password')],
                                               env=environment, stdout=log, stderr=log)
                    try:
                        context = ssl.create_default_context(cafile=settings.ca_root)
                        with httpx.Client(verify=context, trust_env=False, timeout=1) as probe:
                            for attempt in range(100):
                                if process.poll() is not None: self.fail('step_ca_exited_before_ready')
                                try:
                                    if probe.get('https://localhost:9000/health').status_code == 200: break
                                except httpx.HTTPError: pass
                                time.sleep(0.1)
                            else: self.fail('step_ca_startup_timeout')
                        if iteration == 0:
                            self.check_viewer_names(settings, public, client_state, gateway_uid)
                        issuer = StepIssuer(settings)
                        try:
                            if iteration == 0:
                                certificate = issuer.issue(csr, gateway_uid, 'gateway_api')
                                signed = root / 'gateway-public.pem'
                                signed.write_text(certificate)
                                activate_certificate(gateway_state, gateway_uid, signed, public / 'root_ca.crt')
                                self.assertEqual((gateway_state / 'client.key').read_bytes(), gateway_key)
                                registry.register(certificate, gateway_uid, gateway_uid, 'gateway_api')
                                header = {'x-modulinkr-proxy-key': settings.proxy_secret, 'x-modulinkr-client-verify': 'SUCCESS',
                                          'x-modulinkr-client-cert': quote(certificate), 'x-modulinkr-actor': 'a' * 64}
                                _, device_csr = factory.request('102030405060', 'supernode_mqtt')
                                body = {'request_id': uuid4().hex, 'device_uid': '102030405060', 'publisher_id': 7, 'csr': device_csr}
                            with TestClient(create_app(settings, NoDatabase(), registry, issuer,
                                    mqtt_endpoint={'host': 'localhost', 'port': 8883, 'server_ca': (public / 'root_ca.crt').read_text()})) as client:
                                if iteration == 0:
                                    renewal = client.post('/api/v1/identity/renewals', headers=header,
                                        json={'request_id': uuid4().hex, 'csr': csr})
                                    self.assertEqual(renewal.status_code, 200, renewal.text)
                                    renewed = registry.authenticate(renewal.json()['certificate'])
                                    self.assertEqual((renewed.device_uid, renewed.deployment_id, renewed.purpose),
                                                     (gateway_uid, gateway_uid, 'gateway_api'))
                                response = client.post('/api/v1/devices/enrollments', headers=header, json=body)
                                self.assertEqual(response.status_code, 200, response.text)
                                certificates.append(response.json()['certificate'])
                            chain = x509.load_pem_x509_certificates(certificates[-1].encode())
                            self.assertEqual(len(chain), 2)
                            chain[0].verify_directly_issued_by(chain[1])
                            chain[1].verify_directly_issued_by(x509.load_pem_x509_certificate((public / 'root_ca.crt').read_bytes()))
                            self.assertEqual(set(chain[0].extensions.get_extension_for_class(x509.ExtendedKeyUsage).value),
                                             {ExtendedKeyUsageOID.CLIENT_AUTH})
                            self.assertLessEqual((chain[0].not_valid_after_utc - datetime.now(timezone.utc)).total_seconds(), 365 * 86400 + 60)
                            self.assertGreater((chain[0].not_valid_after_utc - datetime.now(timezone.utc)).total_seconds(), 364 * 86400)
                            if iteration == 0:
                                _, mqtt_csr = factory.request(gateway_uid, 'gateway_mqtt')
                                retired = issuer.issue(mqtt_csr, gateway_uid, 'gateway_mqtt')
                                fingerprint = registry.register(retired, gateway_uid, gateway_uid, 'gateway_mqtt')
                                registry.bind_mqtt(gateway_uid, gateway_uid, 'gateway_mqtt', 255)
                                registry.revoke_identity(gateway_uid, 'gateway_mqtt')
                                actions = []
                                status = synchronize(settings, root / 'broker.acl', root / 'clients.crl',
                                    state / 'certs/intermediate_ca.crt', root / 'policy.json', apply=actions.append)
                                crl = verify_crl((root / 'clients.crl').read_bytes(), state / 'certs/intermediate_ca.crt')
                                self.assertIn(x509.load_pem_x509_certificate(retired.encode()).serial_number,
                                    {item.serial_number for item in crl})
                                self.assertEqual(status['pending_revocations'], 0)
                                self.assertIn(fingerprint, status['revoked'])
                                self.assertEqual(actions, ['restart'])
                                current_file = root / 'current-mqtt.pem'; current_file.write_text(certificates[-1])
                                retired_file = root / 'retired-mqtt.pem'; retired_file.write_text(retired)
                                command = ['openssl', 'verify', '-purpose', 'sslclient', '-CAfile', settings.ca_root,
                                    '-untrusted', str(state / 'certs/intermediate_ca.crt'), '-crl_check',
                                    '-CRLfile', str(root / 'clients.crl')]
                                accepted = subprocess.run(command + [str(current_file)], capture_output=True, text=True)
                                self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
                                rejected = subprocess.run(command + [str(retired_file)], capture_output=True, text=True)
                                self.assertNotEqual(rejected.returncode, 0)
                                self.assertIn('certificate revoked', rejected.stdout + rejected.stderr)
                        finally: issuer.close()
                    finally:
                        process.terminate()
                        process.wait(timeout=10)
                self.assertEqual(certificates[0], certificates[1])
            finally: log.close()


if __name__ == '__main__': unittest.main()
