"""Comprueba la política de los ayudantes y la escritura de red sin tocar el sistema."""
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1]
HELPER_DIRECTORY = '/usr/local/libexec/modulinkr-web'


class WebHelpersInstallerTests(unittest.TestCase):
    def test_network_policy_install_and_failure_restore_the_expected_rule(self):
        source = (SOURCE / 'install_network_config.sh').read_text()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            rule = root / 'installed'
            script = source.replace('/var/tmp/modulinkr-network.XXXXXXXX', str(root / 'backup.XXXXXXXX'))
            script = script.replace('/etc/sudoers.d/modulinkr-network', str(rule))
            script = script.replace('/run/modulinkr-network-change', str(root / 'state'))
            script = script.replace('/usr/bin/python3 -I -', 'mock_python -I -')
            # Se simulan las comprobaciones del anfitrión y se prueba el reemplazo en un directorio temporal.
            helpers = """
id() { if [ "$#" = 1 ]; then echo 0; else echo 1001; fi; }
mock_python() { return 0; }
apt-get() { exit 1; }
visudo() { test -s "$2"; }
systemctl() { return 1; }
install() {
    if [ "$1" = -d ]; then return 0; fi
    test "$8" = "$RULE"
    cp "$7" "$8"
    test "$FAIL_INSTALL" = 0
}
"""
            for fail in (True, False):
                rule.write_text('previous\n')
                result = subprocess.run(['/bin/bash', '-p', '-c', helpers + script, 'test', 'web-user'],
                                        env={'RULE':str(rule), 'FAIL_INSTALL':str(int(fail)), 'PATH':'/usr/bin:/bin'},
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, not fail, result.stderr)
                if fail:
                    self.assertEqual(rule.read_text(), 'previous\n')
                else:
                    prefix = 'web-user ALL=(root) NOPASSWD: /usr/bin/python3 -I /opt/modulinkr/pi-service/network_config.py '
                    operations = ['inspect', 'profile', 'prepare', 'activate', 'confirm', 'status', 'time-status', 'time-save']
                    self.assertEqual(rule.read_text().splitlines(), [prefix + action for action in operations])

    def test_ai_helper_accepts_valid_base_urls_and_rejects_unsafe_characters(self):
        source = (SOURCE / 'set_ai.sh').read_text()
        patterns = [line for line in source.splitlines()
                    if line.startswith(('https_url_pattern=', 'loopback_url_pattern='))]
        guard = source.split('MODULINKR_AI_BASE_URL)\n', 1)[1].split(';;', 1)[0]
        command = '\n'.join([*patterns, 'val="$1"', guard])
        for value, accepted in (
            ('https://api.openai.com/v1', True),
            ('https://[2001:4860:4860::8888]:8443/v1', True),
            ('http://127.0.0.1:8888/v1', True),
            ('https://example.test/v1/$VALUE', False),
            ('https://example.test/v1?a=b', False),
            ('https://example.test/has space', False),
            ('http://example.test/v1', False),
        ):
            with self.subTest(value=value):
                result = subprocess.run(['/bin/bash', '-p', '-c', command, 'test', value],
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode == 0, accepted, result.stderr)

    def test_rule_only_allows_the_installed_helpers_and_exact_arguments(self):
        result = subprocess.run(
            ['/bin/bash', '-p', '-c', '. "$1"; write_web_helpers_rule "$2" "$3"',
             'test', str(SOURCE / 'install_web_helpers.sh'), 'modulinkr', HELPER_DIRECTORY],
            check=True, capture_output=True, text=True)
        prefix = f'modulinkr ALL=(root) NOPASSWD:NOSETENV: {HELPER_DIRECTORY}/'
        no_arguments = ('set_lora_port.sh', 'set_mqtt.sh', 'set_db.sh',
                        'set_ai.sh', 'get_net.sh', 'set_net.sh')
        self.assertEqual(
            result.stdout.splitlines(),
            [prefix + helper + ' ""' for helper in no_arguments]
            + [prefix + 'set_wifi.sh scan'])
        visudo = shutil.which('visudo')
        if visudo:
            with tempfile.TemporaryDirectory() as folder:
                rule = Path(folder) / 'modulinkr-web'
                rule.write_text(result.stdout)
                rule.chmod(0o440)
                subprocess.run([visudo, '-cf', str(rule)], check=True, capture_output=True)

    def test_network_helper_validates_values_and_preserves_unsubmitted_settings(self):
        source = (SOURCE / 'set_net.sh').read_text()
        code = shlex.split(source.split('exec /usr/bin/python3 -I -c ', 1)[1])[0]
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'gateway.env'
            original = 'MODULINKR_NETWORK_ID=4\nMODULINKR_MQTT_HOST=broker.example.test\n'
            target.write_text(original)
            service_control = Path(folder) / 'systemctl'
            marker = Path(folder) / 'systemctl.log'
            service_control.write_text(
                '#!/bin/sh\nprintf "%s\\n" "$*" > ' + shlex.quote(str(marker)) + '\n')
            service_control.chmod(0o700)
            code = code.replace('"/etc/modulinkr/gateway.env"', repr(str(target)))
            code = code.replace('"/usr/bin/systemctl"', repr(str(service_control)))
            for value in ('MODULINKR_NETWORK_ID=255\n', 'MODULINKR_SF=7\nMODULINKR_SF=8\n',
                          'MODULINKR_LORA_REGION=unknown\n', 'MODULINKR_MQTT_HOST=old.example.test\n'):
                result = subprocess.run([sys.executable, '-I', '-c', code], input=value, text=True,
                                        capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(target.read_text(), original)
                self.assertFalse(marker.exists())
            result = subprocess.run([sys.executable, '-I', '-c', code],
                                    input='MODULINKR_NETWORK_ID=6\nMODULINKR_SF=7\n',
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(target.read_text(),
                             'MODULINKR_MQTT_HOST=broker.example.test\nMODULINKR_NETWORK_ID=6\nMODULINKR_SF=7\n')
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(marker.read_text(), 'restart modulinkr-gateway\n')
