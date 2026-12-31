"""Comprueba instalación y restauración de la cola sin servicios reales."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]/'install_event_log.sh'


class EventInstallerTests(unittest.TestCase):
    def run_installer(self, fail):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        source, service, web, binaries = [root/name for name in ('source','pi-service','pi-web','bin')]
        for path in (source, service, web, binaries):
            path.mkdir()
        (service/'gateway_service.py').write_text('original')
        (web/'web_service.py').write_text('original')
        for name in ('buffer.py','gateway_metrics.py'):
            (service/name).write_text('version=1\n')
        for name in ('buffer.py','gateway_metrics.py','operational_events.py','gateway_service.py','protocol.py','firmware_release.py','mesh_config.py','wifi_recovery_client.py','sqlite_contention.py','nodo.bin','nodo-app.bin','nodo.bin.version','nodo-app.bin.sha256','nodo-app.bin.version'):
            (source/name).write_text('version=2\n')
        script = source/'install_event_log.sh'
        script.write_text(SOURCE.read_text().replace('/var/tmp/modulinkr-events.XXXXXXXX',str(root/'backup.XXXXXXXX')))
        (binaries/'sudo').write_text('#!/bin/sh\nexec "$@"\n')
        (binaries/'sleep').write_text('#!/bin/sh\nexit 0\n')
        (binaries/'systemctl').write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$SERVICE_LOG"\nif [ "$1" = show ]; then\n case "$2" in modulinkr-web.service) printf "%s\\n" "$TEST_WEB";; *) printf "%s\\n" "$TEST_SERVICE";; esac\nfi\nif [ "$1" = is-active ]; then exit "$TEST_FAIL"; fi\n')
        for path in binaries.iterdir():
            path.chmod(0o755)
        log = root/'services.log'
        result = subprocess.run(['bash',str(script)],capture_output=True,text=True,env={**os.environ,
            'PATH':str(binaries)+os.pathsep+os.environ['PATH'],'TEST_WEB':str(web),
            'TEST_SERVICE':str(service),'SERVICE_LOG':str(log),'TEST_FAIL':'1' if fail else '0'})
        self.assertEqual((web/'web_service.py').read_text(),'original')
        return result, service

    def test_service_failure_restores_files_and_removes_the_new_module(self):
        result, service = self.run_installer(True)
        self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual((service/'buffer.py').read_text(),'version=1\n')
        self.assertEqual((service/'gateway_metrics.py').read_text(),'version=1\n')
        self.assertFalse((service/'operational_events.py').exists())
        self.assertFalse((service/'sqlite_contention.py').exists())

    def test_installation_uses_detected_service_directory(self):
        result, service = self.run_installer(False)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual((service/'buffer.py').read_text(),'version=2\n')
        self.assertEqual((service/'operational_events.py').read_text(),'version=2\n')
        self.assertEqual((service/'sqlite_contention.py').read_text(),'version=2\n')


if __name__ == '__main__':
    unittest.main()
