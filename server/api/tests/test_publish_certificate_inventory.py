"""Publicación de metadatos TLS con rutas y registro temporales."""
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest

from test_security import CertificateFactory
from api.certificate_inventory import load_sources, read_public_leaf
from api.identities import IdentityRegistry
from api.publish_certificate_inventory import publish

DEPLOYMENT = '112233445566'


class PublishCertificateInventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.authority = CertificateFactory()
        cls.gateway = cls.authority.identity(DEPLOYMENT, 'gateway_api')
        cls.server = cls.authority.identity(DEPLOYMENT, 'gateway_api', server=True)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        registry = self.root / 'registry.sqlite'
        self.registry = IdentityRegistry(registry)
        self.registry.register(self.gateway, DEPLOYMENT, DEPLOYMENT, 'gateway_api')
        self.api_leaf = self.root / 'nginx-public.pem'
        self.api_leaf.write_text(self.server + self.authority.root())
        self.broker_leaf = self.root / 'mqtt-public.pem'
        self.broker_leaf.write_text(self.server)
        self.local_leaf = self.root / 'local-public.pem'
        self.local_leaf.write_text(self.server)
        self.consumer = self.root / 'consumer-public.pem'
        self.consumer.write_text(self.authority.identity(DEPLOYMENT, 'consumer_mqtt'))
        self.nginx = self.root / 'nginx.conf'
        self.nginx.write_text(f'ssl_certificate {self.api_leaf};\n'
                              'ssl_certificate_key /missing-nginx-key.pem;\n')
        self.mqtt = self.root / 'mqtt.conf'
        self.mqtt.write_text(f'listener 8883\ncertfile {self.broker_leaf}\nkeyfile /missing-mqtt-key.pem\n'
                             f'listener 8884 127.0.0.1\ncertfile {self.local_leaf}\nkeyfile /missing-local-key.pem\n')
        self.manual = self.root / 'certificate-inventory.json'
        self.manifest = self.root / 'generated/manifest.json'
        self.arguments = dict(registry=registry, nginx_configuration=self.nginx, mqtt_configuration=self.mqtt,
                              consumer_certificate=self.consumer, manual_file=self.manual, manifest=self.manifest,
                              owner=os.getuid(), group=os.getgid(), boundary=self.root)

    def test_publishes_public_leaves_and_only_generated_manifest(self):
        result = publish(**self.arguments, api_mode='public_acme')
        self.assertEqual(result['state'], 'published')
        self.assertEqual(result['sources'], ['api_server', 'consumer_mqtt', 'mqtt_local_server', 'mqtt_server'])
        self.assertEqual(result['unavailable'], [])
        stored, error = load_sources(self.manifest, DEPLOYMENT, owner=os.getuid())
        self.assertIsNone(error)
        certificate = Path(stored['api_server']['certificate'])
        self.assertEqual(stored['api_server']['mode'], 'public_acme')
        self.assertIsNone(stored['mqtt_server']['mode'])
        self.assertEqual(certificate.read_text(), self.server)
        self.assertEqual(read_public_leaf(certificate), read_public_leaf(self.api_leaf))
        self.assertEqual(stat.S_IMODE(certificate.stat().st_mode), 0o640)
        self.assertEqual(stat.S_IMODE(self.manifest.parent.stat().st_mode), 0o750)
        previous = self.manifest.stat()
        publish(**self.arguments, api_mode='public_acme')
        self.assertEqual(previous.st_ino, self.manifest.stat().st_ino)
        self.assertFalse(self.manual.exists())

    def test_keeps_previous_manifest_on_invalid_source_and_omits_missing_leaf(self):
        publish(**self.arguments)
        previous = self.manifest.read_bytes()
        self.broker_leaf.write_text('-----BEGIN PRIVATE KEY-----\nsynthetic\n')
        with self.assertRaises(ValueError):
            publish(**self.arguments)
        self.assertEqual(self.manifest.read_bytes(), previous)
        self.broker_leaf.unlink()
        result = publish(**self.arguments)
        self.assertEqual(result['unavailable'], ['mqtt_server'])
        stored = json.loads(self.manifest.read_text())['sources']
        self.assertNotIn('mqtt_server', stored)
        self.assertIn('mqtt_local_server', stored)

    def test_manual_manifest_skips_publication(self):
        self.manual.write_text('operator-managed')
        result = publish(**self.arguments)
        self.assertEqual(result, {'state': 'manual'})
        self.assertEqual(self.manual.read_text(), 'operator-managed')
        self.assertFalse(self.manifest.parent.exists())

    def test_multiple_deployments_do_not_replace_previous_publication(self):
        publish(**self.arguments)
        previous = self.manifest.read_bytes()
        other = '66778899aabb'
        certificate = self.authority.identity(other, 'gateway_api')
        self.registry.register(certificate, other, other, 'gateway_api')
        with self.assertRaises(ValueError):
            publish(**self.arguments)
        self.assertEqual(self.manifest.read_bytes(), previous)


if __name__ == '__main__':
    unittest.main()
