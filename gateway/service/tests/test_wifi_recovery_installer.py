"""Comprueba permisos y restauración del instalador sin servicios reales."""
import grp
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'install_wifi_recovery.sh'


class WifiInstallerTests(unittest.TestCase):
    def run_installer(self, existing_override=False, missing_group=False, distinct_web_uid=False):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        source, target, binaries = [root / name for name in ('source', 'target', 'bin')]
        for path in (source, target, binaries):
            path.mkdir()
        for name in ('gateway_service.py', 'wifi_recovery_client.py', 'wifi_recovery.py',
                     'network_config.py', 'network_profile.py', 'firmware_release.py',
                     'mesh_config.py', 'protocol.py', 'lora-radio.bin'):
            (source / name).write_text('version=2\n')
            (target / name).write_text('version=1\n')
        override = root / 'etc/systemd/system/modulinkr-gateway.service.d/wifi-recovery.conf'
        if existing_override:
            override.parent.mkdir(parents=True)
            override.write_text('[Service]\nSupplementaryGroups=original-group\n')
        process = root / 'proc/1234/status'
        process.parent.mkdir(parents=True)
        group = os.getgid()
        process.write_text('Gid:\t{0} {0} {0} {0}\nGroups:\t{0}\n'.format(group + 1 if missing_group else group))
        script = SOURCE.read_text()
        for original, replacement in (
            ('/var/tmp/modulinkr-wifi.XXXXXXXX', str(root / 'backup.XXXXXXXX')),
            ('/usr/local/lib/modulinkr', str(root / 'lib')),
            ('/etc/systemd/system', str(root / 'etc/systemd/system')),
            ('/etc/modulinkr', str(root / 'etc/modulinkr')),
            ('/etc/tmpfiles.d', str(root / 'etc/tmpfiles.d')),
            ('/usr/bin/python3 -I -c', 'python3 -I -c'),
            ('/run/modulinkr-network-change', str(root / 'network-change')),
            ('/var/lib/modulinkr-wifi', str(root / 'state')),
            ('/run/NetworkManager/system-connections', str(root / 'connections')),
            ('/proc/', str(root / 'proc') + '/'),
        ):
            script = script.replace(original, replacement)
        path = source / SOURCE.name
        path.write_text(script)
        python = shlex.quote(sys.executable)
        (binaries / 'python3').write_text('#!/bin/sh\ncase "$1" in\n *firmwaremeta.py) printf "0.4.0\\n"; exit 0;;\n *wifi_recovery.py) printf \'{"interface":"wlan0","ap_supported":true}\\n\'; exit 0;;\n -I) exit 0;;\nesac\nexec ' + python + ' "$@"\n')
        (binaries / 'id').write_text('#!/bin/sh\ncase "$1" in\n -gn) printf "%s\\n" "$TEST_GROUP";;\n -u) if [ "$2" = web-user ]; then printf "1001\\n"; else printf "0\\n"; fi;;\nesac\n')
        (binaries / 'systemctl').write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$SERVICE_LOG"\nif [ "$1" = show ]; then\n case "$3" in\n --property=WorkingDirectory) printf "%s\\n" "$TEST_TARGET";;\n --property=User) if [ "$2" = modulinkr-web.service ] && [ "$TEST_DISTINCT_WEB_UID" = yes ]; then printf "web-user\\n"; else printf "test-user\\n"; fi;;\n --property=MainPID) printf "1234\\n";;\n esac\nfi\n')
        (binaries / 'install').write_text('#!/usr/bin/env python3\nimport shutil, sys\nfrom pathlib import Path\nargs=sys.argv[1:]; directories=False; mode=0o755; paths=[]\nwhile args:\n value=args.pop(0)\n if value=="-d": directories=True\n elif value in ("-o","-g","-m"):\n  option=args.pop(0)\n  if value=="-m": mode=int(option,8)\n elif value!="-v": paths.append(Path(value))\nif directories:\n for path in paths: path.mkdir(parents=True,exist_ok=True); path.chmod(mode)\nelse:\n shutil.copyfile(*paths); paths[-1].chmod(mode)\n')
        (binaries / 'realpath').write_text('#!/usr/bin/env python3\nfrom pathlib import Path\nimport sys\nprint(Path(sys.argv[-1]).resolve())\n')
        for name in ('dnsmasq', 'nft', 'iw', 'ip', 'sleep', 'systemd-tmpfiles'):
            (binaries / name).write_text('#!/bin/sh\nexit 0\n')
        for executable in binaries.iterdir():
            executable.chmod(0o755)
        result = subprocess.run(['bash', str(path)], capture_output=True, text=True, env={**os.environ,
            'PATH':str(binaries) + os.pathsep + os.environ['PATH'], 'TEST_TARGET':str(target),
            'TEST_GROUP':grp.getgrgid(group).gr_name, 'SERVICE_LOG':str(root / 'services.log'),
            'TEST_DISTINCT_WEB_UID':'yes' if distinct_web_uid else 'no'})
        return result, target, override, grp.getgrgid(group).gr_name

    def test_dropin_adds_control_group_without_changing_primary_group(self):
        result, target, override, group = self.run_installer()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(override.read_text(), '[Service]\nSupplementaryGroups=' + group + '\n')
        self.assertEqual(override.stat().st_mode & 0o777, 0o644)
        self.assertEqual((target / 'gateway_service.py').read_text(), 'version=2\n')
        self.assertIn('Gateway Wi-Fi control group: verified', result.stdout)
        self.assertEqual((target.parent / 'lib/network_config.py').read_text(), 'version=2\n')
        self.assertEqual((target.parent / 'lib/network_profile.py').read_text(), 'version=2\n')
        self.assertIn('0700 root root', (target.parent / 'etc/tmpfiles.d/modulinkr-network-change.conf').read_text())

    def test_distinct_web_user_gets_only_its_provisioning_socket_identity(self):
        result, target, _, group = self.run_installer(distinct_web_uid=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        dropin = target.parent / 'etc/systemd/system/modulinkr-web.service.d/wifi-recovery.conf'
        self.assertEqual(dropin.read_text(), '[Service]\nSupplementaryGroups=' + group + '\n')
        config = target.parent / 'etc/modulinkr/wifi-recovery.json'
        self.assertIn('"provision_uid": 1001', config.read_text())
        self.assertIn('try-restart modulinkr-web.service', (target.parent / 'services.log').read_text())

    def test_missing_runtime_group_restores_existing_files_and_override(self):
        result, target, override, _ = self.run_installer(existing_override=True, missing_group=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('gateway_wifi_group_missing', result.stderr)
        self.assertEqual(override.read_text(), '[Service]\nSupplementaryGroups=original-group\n')
        self.assertEqual((target / 'gateway_service.py').read_text(), 'version=1\n')

    def test_failure_removes_new_override(self):
        result, target, override, _ = self.run_installer(missing_group=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('gateway_wifi_group_missing', result.stderr)
        self.assertFalse(override.exists())
        self.assertEqual((target / 'wifi_recovery_client.py').read_text(), 'version=1\n')


if __name__ == '__main__':
    unittest.main()
