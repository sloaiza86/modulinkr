"""Fallos de activación, custodia retenida y revocación sin autoridad disponible."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'server'))
with patch.object(sys, 'path', [str(ROOT / 'gateway/pi-web/tests'), *sys.path]):
    from test_cloud_client import TestAuthority
    from test_cloud_renewal import RenewalIssuer
from test_security import CertificateFactory
from api.configuration import Settings
from api.identities import IdentityRegistry
from api.mqtt_installation import activate, read_environment, prepare_apparmor, public_keyfile
from api.mqtt_policy import synchronize, render_acl, retained_sources


class InstallationTests(unittest.TestCase):
    def test_preparation_keeps_the_public_key_separate_from_local_bootstrap(self):
        current = '/certs/previous.key'
        self.assertEqual(public_keyfile({}, current), current)
        broker = {'MODULINKR_BROKER_BOOTSTRAP_CA': '/certs/bootstrap-local.crt'}
        with self.assertRaisesRegex(ValueError, 'mqtt_public_key_required'):
            public_keyfile(broker, '/certs/bootstrap-local.key')
        broker['MODULINKR_BROKER_KEY'] = '/certs/public.key'
        self.assertEqual(public_keyfile(broker, '/certs/bootstrap-local.key'), '/certs/public.key')

    def test_apparmor_preserves_local_rules_and_grants_only_the_local_tls_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'local').mkdir()
            profile = root / 'mosquitto'; profile.write_text('include if exists <local/mosquitto>')
            local = root / 'local/mosquitto'; local.write_text('/existing/file r,\n')
            calls, plan = [], {}
            self.assertEqual(prepare_apparmor('/etc/mosquitto', profile_directory=root, control=calls.append,
                                              plan=plan), 'pending')
            self.assertEqual(calls, [])
            self.assertEqual(local.read_text(), '/existing/file r,\n')
            self.assertEqual(prepare_apparmor('/etc/mosquitto', profile_directory=root, control=calls.append), 'updated')
            self.assertEqual(plan, {str(local): local.read_text()})
            self.assertEqual(local.read_text(), '/existing/file r,\nfile "/etc/mosquitto/modulinkr-local/server.pem" r,\nfile "/etc/mosquitto/modulinkr-local/server.key" r,\n')
            before = local.read_bytes()
            self.assertEqual(prepare_apparmor('/etc/mosquitto', profile_directory=root, control=calls.append), 'current')
            self.assertEqual(local.read_bytes(), before)
            self.assertEqual(calls, [profile, profile])

    def test_apparmor_reload_failure_restores_the_existing_override(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'local').mkdir()
            (root / 'usr.sbin.mosquitto').write_text('#include <local/usr.sbin.mosquitto>')
            local = root / 'local/usr.sbin.mosquitto'; local.write_text('/existing/file r,\n')
            def fail(_): raise OSError('profile_reload_failed')
            with self.assertRaises(OSError):
                prepare_apparmor('/etc/mosquitto', profile_directory=root, control=fail)
            self.assertEqual(local.read_text(), '/existing/file r,\n')
            local.unlink()
            with self.assertRaises(OSError):
                prepare_apparmor('/etc/mosquitto', profile_directory=root, control=fail)
            self.assertFalse(local.exists())

    def test_apparmor_does_not_enable_a_missing_or_disabled_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); calls = []
            self.assertEqual(prepare_apparmor('/etc/mosquitto', profile_directory=root, control=calls.append), 'not_enabled')
            (root / 'mosquitto').write_text('include if exists <local/mosquitto>')
            (root / 'disable').mkdir(); (root / 'disable/mosquitto').symlink_to('../mosquitto')
            self.assertEqual(prepare_apparmor('/etc/mosquitto', profile_directory=root, control=calls.append), 'not_enabled')
            self.assertEqual(calls, [])
            self.assertFalse((root / 'local').exists())

    def test_failed_activation_restores_broker_and_consumer_without_marking_active(self):
        with tempfile.TemporaryDirectory(prefix='modulinkr-mqtt-install-') as directory:
            root=Path(directory);(root/'conf.d').mkdir()
            conf=root/'conf.d/modulinkr.conf';conf.write_text('previous broker')
            env=root/'consumer.env';env.write_text("MODULINKR_DB_NAME=modulinkr\nMODULINKR_MQTT_HOST=previous.example.test\n");env.chmod(0o600)
            candidate=root/'modulinkr-mtls.conf.pending';candidate.write_text('prepared broker')
            marker=root/'enabled';before=env.read_bytes();calls=[]
            def control(action,service):
                calls.append((action,service))
                if len(calls)==2:raise OSError('test_failure')
            with self.assertRaises(OSError):activate(env,root,marker,control=control)
            self.assertEqual(conf.read_text(),'previous broker');self.assertEqual(env.read_bytes(),before)
            self.assertFalse(marker.exists())
            activate(env,root,marker,control=lambda *args:None)
            self.assertTrue(marker.exists());self.assertEqual(conf.read_text(),'prepared broker')
            current=read_environment(env)
            self.assertEqual(current['MODULINKR_MQTT_HOST'],'localhost');self.assertEqual(current['MODULINKR_DB_NAME'],'modulinkr')
            self.assertEqual(current['MODULINKR_MQTT_AUTHENTICATION'],'client_certificate')

    def test_retained_source_names_cannot_impersonate_an_issued_certificate(self):
        with tempfile.TemporaryDirectory() as directory:
            registry=IdentityRegistry(Path(directory)/'registry.sqlite')
            registry.remember_retained_source('old-bank-publisher','112233445566')
            with self.assertRaises(ValueError):registry.remember_retained_source('supernode-mqtt-aabbccddeeff','112233445566')
            text=render_acl([],[],retained=retained_sources(registry.filename))
            self.assertIn('topic write modulinkr/v2/112233445566/+/register/#',text)
            self.assertNotIn('telemetry',text);self.assertNotIn('topic read',text)

    def test_revoked_identity_loses_all_permissions_when_ca_is_unavailable(self):
        with tempfile.TemporaryDirectory(prefix='modulinkr-mqtt-policy-') as directory:
            root=Path(directory);authority=TestAuthority(root);issuer=RenewalIssuer(authority)
            registry=IdentityRegistry(root/'registry.sqlite');_,csr=CertificateFactory().request('aabbccddeeff','supernode_mqtt')
            for _ in range(2):registry.register(issuer.sign(csr),'aabbccddeeff','112233445566','supernode_mqtt')
            registry.bind_mqtt('aabbccddeeff','112233445566','supernode_mqtt',7)
            with registry.connection() as conn:fingerprint=conn.execute('SELECT fingerprint FROM certificates LIMIT 1').fetchone()[0]
            registry.revoke(fingerprint)
            now=datetime.now(timezone.utc)
            crl=(x509.CertificateRevocationListBuilder().issuer_name(authority.name).last_update(now)
                .next_update(now+timedelta(days=1)).sign(authority.key,hashes.SHA256()))
            crl_path=root/'clients.crl';crl_path.write_bytes(crl.public_bytes(serialization.Encoding.PEM))
            settings=Settings(registry.filename,'a'*64)
            actions=[]
            with patch('api.mqtt_policy.httpx.Client',side_effect=httpx.ConnectError('offline')):
                result=synchronize(settings,root/'acl',crl_path,authority.root,root/'state.json',apply=actions.append)
            self.assertEqual(result['pending_revocations'],1);self.assertEqual(actions,['restart'])
            self.assertIn('user supernode-mqtt-aabbccddeeff',(root/'acl').read_text())
            self.assertNotIn('topic ',(root/'acl').read_text())


if __name__=='__main__':unittest.main()
