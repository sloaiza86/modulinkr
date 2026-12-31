"""Comprueba la vigencia de certificados públicos con hojas temporales."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(WEB.parent / 'pi-service'))

from certificate_timing import DAY, local_certificates
from event_observer import EventObserver
import systemapi


START = 1_800_000_000


def public_pem(begin, end):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'fixture.example.test')])
    return (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.fromtimestamp(begin, timezone.utc))
            .not_valid_after(datetime.fromtimestamp(end, timezone.utc))
            .sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM))


class CertificateTimingTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.directory = Path(workspace.name)
        self.api = self.directory / 'api.pem'
        self.viewer = self.directory / 'viewer.pem'
        self.mqtt = self.directory / 'mqtt'

    def certificates(self, now):
        return local_certificates(now, viewer_certificate=self.viewer, api_certificate=self.api,
                                  mqtt_directory=self.mqtt)

    def test_client_thresholds_and_validity_boundaries(self):
        end = START + 365 * DAY
        self.api.write_bytes(public_pem(START, end))
        for instant, state in ((START - 1, 'not_yet_valid'), (START, 'active'),
                               (end - 30 * DAY - 1, 'active'), (end - 30 * DAY, 'expiring'),
                               (end - 7 * DAY, 'critical'), (end, 'expired')):
            with self.subTest(state=state, instant=instant):
                client = self.certificates(instant)['gateway_api']
                self.assertEqual(client['state'], state)
                self.assertEqual(client['renewal_at'], end - 90 * DAY)
                self.assertTrue(client['automatic_renewal'])

    def test_short_certificate_bundle_and_rotation(self):
        end = START + 12 * DAY
        leaf = public_pem(START, end)
        bundle = self.directory / 'fullchain.pem'
        bundle.write_bytes(leaf + public_pem(START, START + 365 * DAY))
        self.viewer.symlink_to(bundle)
        self.api.write_bytes(leaf)
        data = self.certificates(START + 8 * DAY)
        self.assertEqual(data['viewer_https']['state'], 'expiring')
        self.assertEqual(data['viewer_https']['not_after'], end)
        self.assertEqual(data['viewer_https']['critical_at'], end - 1.2 * DAY)
        self.assertIsNone(data['viewer_https']['automatic_renewal'])
        self.assertIsNone(data['viewer_https']['renewal_at'])
        self.assertEqual(data['gateway_api']['renewal_at'], START)
        candidate = bundle.with_suffix('.new')
        candidate.write_bytes(public_pem(START, START + 365 * DAY))
        candidate.replace(bundle)
        self.assertEqual(self.certificates(START + 8 * DAY)['viewer_https']['state'], 'active')

    def certificate_events(self, path):
        with sqlite3.connect(path) as conn:
            rows = conn.execute('SELECT origin,source,data_json FROM operational_events '
                                "WHERE code='viewer.certificate.observed' ORDER BY rowid")
            return [(origin, source, json.loads(details)) for origin, source, details in rows]

    def test_observer_records_installed_dates_once_even_after_expiration(self):
        database = self.directory / 'events.sqlite'
        database.touch()
        end = START + 12 * DAY
        self.viewer.write_bytes(public_pem(START, end))
        with patch.dict(os.environ, {'MODULINKR_WEB_CERT': str(self.viewer)}):
            observer = EventObserver(database)
            observer.record({}, {}, (), START + DAY)
            observer.record({}, {}, (), end)
            EventObserver(database).record({}, {}, (), end + 1)
        expected = (255, 'supervision.certificate',
                    {'kind': 'installed', 'value': end, 'source_at': end - 4 * DAY})
        self.assertEqual(self.certificate_events(database), [expected, expected])

    def test_observer_marks_absence_and_future_certificates_and_reports_rotation(self):
        database = self.directory / 'events.sqlite'
        database.touch()
        first_end = START + 12 * DAY
        next_end = START + 30 * DAY + 1
        with patch.dict(os.environ, {'MODULINKR_WEB_CERT': str(self.viewer)}):
            observer = EventObserver(database)
            observer.record({'state': {'service_online': True}}, {}, (), START)
            self.viewer.write_bytes(public_pem(START, first_end))
            observer.record({}, {}, (), START + 1)
            self.viewer.write_bytes(public_pem(START + 2 * DAY, next_end))
            observer.record({}, {}, (), START + 2)
            observer.record({}, {}, (), START + 2 * DAY)
            self.viewer.unlink()
            observer.record({}, {}, (), START + 2 * DAY + 1)
            observer.record({}, {}, (), START + 2 * DAY + 2)
        self.assertEqual([details for _, _, details in self.certificate_events(database)], [
            {'kind': 'unavailable'},
            {'kind': 'installed', 'value': first_end, 'source_at': first_end - 4 * DAY},
            {'kind': 'unavailable'},
            {'kind': 'installed', 'value': next_end, 'source_at': next_end - 28 * DAY // 3},
            {'kind': 'unavailable'},
        ])
        with sqlite3.connect(database) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM operational_events WHERE code='communications.state'").fetchone()[0], 1)

    def test_snapshot_preserves_optional_and_unavailable_distinction(self):
        self.api.write_bytes(public_pem(START, START + 365 * DAY))
        self.viewer.write_bytes(b'Invalid PEM')
        publisher = self.mqtt / 'gateway'
        publisher.mkdir(parents=True)
        (publisher / 'client.pem').write_bytes(public_pem(START, START + DAY))
        with (patch.object(systemapi, 'MQTT_DIRECTORY', self.mqtt),
              patch.object(systemapi.netstatus, 'DB_PATH', str(self.directory / 'missing.db')),
              patch.object(systemapi.cloud_runtime, 'settings', return_value=SimpleNamespace(certificate=self.api)),
              patch.dict(systemapi.os.environ, {'MODULINKR_WEB_CERT': str(self.viewer)}),
              patch.object(systemapi.time, 'time', return_value=START + DAY)):
            measured = systemapi.local_status(START + DAY)
            with patch.object(systemapi.supervisor, 'local', measured):
                local = systemapi.estado()['local']
        self.assertIsNone(local['buffer'])
        data = local['certificates']
        self.assertEqual(data['viewer_https']['state'], 'unavailable')
        self.assertEqual(data['gateway_api']['state'], 'active')
        self.assertEqual(data['gateway_mqtt']['state'], 'expired')
        self.assertEqual(data['gateway_probe_mqtt']['state'], 'not_installed')
        self.assertIsNone(data['gateway_probe_mqtt']['not_after'])
        self.assertIsNone(data['viewer_https']['warning_at'])


if __name__ == '__main__':
    unittest.main()
