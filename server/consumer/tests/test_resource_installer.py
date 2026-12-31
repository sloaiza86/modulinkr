"""Verifica la instalación y la recuperación de archivos sin servicios reales."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

SCRIPT=Path(__file__).resolve().parents[2]/'install_resource_observations.sh'


class InstallerTests(unittest.TestCase):
    def run_install(self,fail):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        root=Path(temporary.name);source=root/'source';target=root/'target';commands=root/'bin'
        for directory in (source/'consumer',source/'db/migrations',target,commands): directory.mkdir(parents=True)
        names=('gateway_metrics_ingest.py','resource_observations.py','monitor_service.py','durable_queue.py','server_health.py','host_resources.py')
        for name in names:
            (target/name).write_text('version = 1\n')
            ((source if name=='host_resources.py' else source/'consumer')/name).write_text('version = 2\n')
        (target/'consumer_service.py').write_text('version = 1\n')
        (source/'db/migrations/008_resource_observations.sql').write_text('SELECT 1;\n')
        (source/'db/apply_migrations.sh').write_text('exit 0\n')
        env_file=root/'consumer.env';env_file.write_text('MODULINKR_DB_NAME=temporary\nMODULINKR_DB_USER=test_writer\n')
        (source/'lib').mkdir()
        (source/'lib/consumer_runtime.py').write_text('import sys\nassert sys.argv[-1] == "--check"\n')
        script=source/'install_resource_observations.sh'
        script.write_text(SCRIPT.read_text().replace('/etc/modulinkr/consumer.env',str(env_file)).replace('/var/tmp/modulinkr-resources.XXXXXXXX',str(root/'backup.XXXXXXXX')).replace('sleep 2',':'))
        programs={
            'id':'#!/bin/sh\nif [ "$1" = -u ]; then echo 0; else echo staff; fi\n',
            'sudo':'#!/bin/sh\nif [ "$1" = -u ]; then shift 2; fi\nexec "$@"\n',
            'pg_dump':'#!/bin/sh\nprintf backup\n',
            'psql':'#!/bin/sh\ncat >/dev/null\n',
            'systemctl':'#!/bin/sh\nif [ "$1" = show ]; then case "$3" in --property=WorkingDirectory) echo "$TEST_TARGET";; *) echo test_user;; esac; fi\nif [ "$1" = is-active ] && [ "$TEST_FAIL" = 1 ]; then exit 1; fi\n',
            'install':'#!/usr/bin/env python3\nimport shutil,sys\nshutil.copy2(sys.argv[-2],sys.argv[-1])\n'}
        for name,text in programs.items():
            p=commands/name;p.write_text(text);p.chmod(0o755)
        result=subprocess.run(['bash',str(script)],env={**os.environ,'PATH':str(commands)+os.pathsep+os.environ['PATH'],'TEST_TARGET':str(target),'TEST_FAIL':'1' if fail else '0'},capture_output=True,text=True)
        return result,{name:(target/name).read_text() for name in names},list(root.glob('backup.*/database.dump'))
    def test_success_keeps_new_files_and_database_backup(self):
        result,files,backups=self.run_install(False)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertTrue(backups)
        self.assertTrue(all(value=='version = 2\n' for value in files.values()))
    def test_failed_service_check_restores_previous_files(self):
        result,files,backups=self.run_install(True)
        self.assertNotEqual(result.returncode,0)
        self.assertTrue(backups)
        self.assertTrue(all(value=='version = 1\n' for value in files.values()))


if __name__=='__main__':unittest.main()
