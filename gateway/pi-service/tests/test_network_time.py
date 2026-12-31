"""Simula la configuración NTP sin consultar ni cambiar el reloj del equipo."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from network_profile import NetworkInputError
from network_time import SystemTime


class NetworkTimeTests(unittest.TestCase):
    def test_gateway_only_distributes_time_while_synchronized(self):
        from gateway_service import GatewayService
        gateway = GatewayService.__new__(GatewayService)
        gateway._clock_synced_prev = None
        epoch = 1900000000
        with patch('gateway_service._clock_synced', side_effect=[False, True, False, True]), \
                patch('gateway_service.time.time', return_value=epoch):
            self.assertEqual([gateway._gw_epoch() for _ in range(4)], [0, epoch, 0, epoch])

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.base = Path(root.name)
        self.active = 'systemd-timesyncd.service'
        self.synced = 'yes'
        self.results = []
        self.calls = []

    def command(self, *args):
        self.calls.append(args)
        if args[1] == 'is-active':
            return SimpleNamespace(returncode=int(args[-1] != self.active))
        if args[1] == 'show':
            return SimpleNamespace(returncode=0, stdout=self.synced)
        return SimpleNamespace(returncode=self.results.pop(0) if self.results else 0)

    def test_time_source_and_synchronization_are_independent(self):
        service = SystemTime(self.base, self.command)
        self.assertEqual(service.status(), dict(server='', available=True, synchronized=True))
        self.synced = 'no'
        saved = service.save({'server':'Time.Example.org'})
        self.assertEqual(saved, dict(server='time.example.org', available=True, synchronized=False))
        self.assertEqual(service.path.read_text(), '[Time]\nNTP=\nNTP=time.example.org\n')
        self.synced = ''
        self.assertIsNone(SystemTime(self.base, self.command).status()['synchronized'])
        self.synced = 'yes'
        self.assertTrue(service.status()['synchronized'])
        self.assertEqual(service.save({'server':''})['server'], '')
        self.assertFalse(service.path.exists())

    def test_reload_failure_recovers_prior_settings(self):
        service = SystemTime(self.base, self.command)
        service.save({'server':'2001:db8::1'})
        self.results = [1, 0]
        with self.assertRaisesRegex(NetworkInputError, 'network_time_save_failed'):
            service.save({'server':'192.0.2.1'})
        self.assertEqual(service.status()['server'], '2001:db8::1')
        self.assertEqual(len([args for args in self.calls if args[1] == 'restart']), 3)
        self.results = [1, 1]
        with self.assertRaisesRegex(RuntimeError, 'time_service_recovery_failed'):
            service.save({'server':''})
        self.assertEqual(service.status()['server'], '2001:db8::1')

    def test_chrony_only_writes_a_managed_source_when_directory_enabled(self):
        self.active = 'chrony.service'
        config = self.base / 'chrony/chrony.conf'
        config.parent.mkdir()
        config.write_text('# sourcedir /etc/chrony/sources.d\n')
        self.assertFalse(SystemTime(self.base, self.command).status()['available'])
        config.write_text('sourcedir /etc/chrony/sources.d\n')
        service = SystemTime(self.base, self.command)
        service.save({'server':'time.example.org'})
        self.assertEqual(service.path.read_text(), 'server time.example.org iburst prefer\n')
        self.assertIn(('/usr/bin/chronyc', 'reload', 'sources'), self.calls)
        service.save({'server':''})
        self.assertEqual(config.read_text(), 'sourcedir /etc/chrony/sources.d\n')

    def test_invalid_source_does_not_change_any_file(self):
        service = SystemTime(self.base, self.command)
        for value in (None, False, '::', '127.0.0.1', '999.999.999.999', 'a b', 'host\nother', 'host/path', '.host'):
            with self.subTest(value=value), self.assertRaises(NetworkInputError):
                service.save({'server':value})
        self.assertFalse(service.path.exists())
