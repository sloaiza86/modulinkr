"""Comprueba el aislamiento y la repetición del instalador sin tocar el sistema."""

import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


INSTALLER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(INSTALLER.parents[2] / 'tools/tests'))
from viewer_fixture import write_viewer


SHELL = r'''
set -euo pipefail
source "$1/lib/common.sh"
source "$2/runtime.sh"
INSTALLER_DIR=$1
SOURCE_APP_DIR="$2/source/pi-service"
SOURCE_WEB_DIR="$2/source/pi-web"
MODULINKR_ETC="$2/etc"
WEB_WANTED=0
WEB_GUI_SOURCE=''
SUDO_USER=operator

systemctl() {
    case "$3" in
        --property=LoadState) printf '%s\n' "$UNIT_STATE" ;;
        --property=User) printf '%s\n' "$UNIT_USER" ;;
        --property=WorkingDirectory)
            if [ "$2" = modulinkr-web.service ]; then printf '%s\n' "$WEB_DIR"; else printf '%s\n' "$APP_DIR"; fi ;;
        *) return 1 ;;
    esac
}

mock_account="$2/account"
getent() {
    [ "$2" = modulinkr-svc ] && [ -f "$mock_account" ] || return 1
    case "$1" in
        passwd) printf 'modulinkr-svc:x:976:976::/nonexistent:/usr/sbin/nologin\n' ;;
        shadow) printf 'modulinkr-svc:!:0:0:99999:7:::\n' ;;
        *) return 1 ;;
    esac
}
useradd() { printf '%s\n' "$*" >> "$mock_account"; }
id() {
    [ "$2" = modulinkr-svc ] || return 1
    case "$1" in
        -u) printf '976\n' ;;
        -gn) printf 'modulinkr-svc\n' ;;
        -Gn) printf 'modulinkr-svc dialout systemd-journal\n' ;;
        *) return 1 ;;
    esac
}
awk() { printf '999\n'; }
stat() {
    case "$2" in
        '%u %a') printf '0 755\n' ;;
        '%u') printf '976\n' ;;
        *) return 1 ;;
    esac
}
install() { /usr/bin/install -d -m "$7" "$8"; }

runtime_check_installation
runtime_check_database
runtime_prepare
'''


class RuntimeInstallerTests(unittest.TestCase):
    def test_gateway_and_viewer_do_not_wait_for_their_own_boot_target(self):
        for path in (INSTALLER / 'lib/gateway.sh', INSTALLER / 'lib/web.sh',
                     INSTALLER.parent / 'systemd/modulinkr-gateway.service'):
            with self.subTest(path=path):
                unit = path.read_text().split('[Unit]', 1)[1].split('\nEOF', 1)[0].splitlines()
                self.assertIn('WantedBy=multi-user.target', unit)
                self.assertIn('Wants=network-online.target', unit)
                after = {name for line in unit if line.startswith('After=')
                         for name in line.removeprefix('After=').split()}
                self.assertIn('network-online.target', after)
                self.assertNotIn('multi-user.target', after)

    def test_gateway_unit_keeps_access_to_mqtt_before_wifi_setup(self):
        destination = self.root / 'gateway.service'
        script = '''
set -eu
source "$1/lib/common.sh"
source "$1/lib/runtime.sh"
source "$1/lib/gateway.sh"
GW_VENV="$APP_DIR/.venv"
GW_UNIT="$2"
gw_write_unit
'''
        subprocess.run(['bash', '-c', script, 'test', str(INSTALLER), str(destination)],
                       capture_output=True, check=True)
        lines = destination.read_text().splitlines()
        self.assertIn('Group=dialout', lines)
        self.assertIn('SupplementaryGroups=modulinkr-svc', lines)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        runtime = (INSTALLER / 'lib/runtime.sh').read_text().replace(
            'readonly INSTALL_ROOT=/opt/modulinkr', f'readonly INSTALL_ROOT="{self.root}/opt/modulinkr"').replace(
            'readonly GW_HOME=/var/lib/modulinkr-data', f'readonly GW_HOME="{self.root}/data"')
        (self.root / 'runtime.sh').write_text(runtime)
        self.app_source = self.root / 'source/pi-service'
        self.web_source = self.root / 'source/pi-web'
        self.app_source.mkdir(parents=True)
        self.web_source.mkdir()
        (self.root / 'opt').mkdir()
        (self.app_source / 'gateway_service.py').write_text('version = 1\n')
        (self.web_source / 'firmwaremeta.py').write_text('version = 1\n')
        (self.app_source / '.venv').mkdir()
        (self.app_source / '.venv/private.py').write_text('private = True\n')
        (self.app_source / 'private.json').write_text('{}\n')

    def install(self, status='not-found', user='', database=''):
        environment = {**os.environ, 'UNIT_STATE': status, 'UNIT_USER': user, 'MODULINKR_DB': database}
        return subprocess.run(['/bin/bash', '-c', SHELL, 'runtime-test', str(INSTALLER), str(self.root)],
                              env=environment, text=True, capture_output=True)

    def test_gateway_installs_the_collector_in_the_updated_service_directory(self):
        setup = (INSTALLER / 'lib/web.sh').read_text()
        self.assertIn('bash "$APP_DIR/install_gateway_diagnostics.sh"', setup)
        collector = (INSTALLER.parent / 'install_gateway_diagnostics.sh').read_text()
        self.assertIn('ml_directory=/opt/modulinkr/pi-service', collector)
        self.assertIn('ml_program="$ml_directory/gateway_diagnostics.py"', collector)
        self.assertIn('WorkingDirectory=$ml_directory', collector)
        self.assertIn('ExecStart=/usr/bin/python3 -I $ml_program', collector)
        self.assertNotIn('/usr/local/lib/modulinkr/gateway_diagnostics.py', collector)

    def test_viewer_installer_requires_the_distribution_used_by_package_updates(self):
        selector = r'''
set -eu
MODULINKR_ETC="$1"
SOURCE_WEB_DIR="$2"
WEB_DIR="$3"
SOURCE_APP_DIR="$4/.."
source "$4/lib/web.sh"
web_select_gui
printf '%s\n' "$WEB_GUI_SOURCE" "$WEB_GUI_DIST"
'''
        arguments = ['/bin/bash', '-c', selector, 'viewer-test', str(self.root / 'etc'),
                     str(self.web_source), str(self.root / 'opt/pi-web'), str(INSTALLER)]
        for relative in ('gui-v2', 'frontend/dist'):
            dist = self.web_source / relative
            (dist / 'assets').mkdir(parents=True)
            (dist / 'index.html').write_text('<main></main>')
            result = subprocess.run(arguments, capture_output=True, text=True)
            if relative == 'gui-v2':
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('identity_gui_build_required', result.stderr)
            else:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('viewer_build_incomplete', result.stderr)
                write_viewer(dist)
                result = subprocess.run(arguments, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines(),
                                 [str(dist), str(self.root / 'opt/pi-web/frontend/dist')])

    def test_upgrade_retires_obsolete_assistants_and_viewer_files(self):
        destination = self.root / "install"
        destination.mkdir()
        web = destination / "pi-web"
        web.mkdir()
        (web / "sessions.sqlite3").write_bytes(b"existing data")
        (web / "assistant_engine.py").write_text("retired = True")
        (web / "aiapi.py").write_text("retired = True")
        (self.web_source / "aiapi.py").write_text("retired = True")
        (self.web_source / "assistant_catalog_v3.py").write_text("current = True")
        (self.web_source / "static").mkdir()
        (self.web_source / "static/rak-onboarding.js").write_text("shared serial helper")
        (self.web_source / "static/locales").mkdir()
        (self.web_source / "static/locales/supervision.es.json").write_text("{}")
        (self.web_source / "static/locales/old.js").write_text("retired")
        for name in ('static/mdi/manifest.json', 'static/img/logo.svg', 'static/vendor/echarts.min.js',
                     'static/vendor/cally-0.9.2/dist/cally.js', 'static/vendor/webawesome-3.11.0/theme.css'):
            path = self.web_source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('old cached resource')
        (self.web_source / 'static/vendor/esptool-bundle.js').write_text('shared USB tool')
        for name in ('pako.min.js', 'vis-network.min.js', 'cally', 'webawesome'):
            (self.web_source / 'static/vendor' / name).write_text('development only')
        (web / "static").mkdir()
        (web / "static/app.js").write_text("previous viewer")
        dist = self.web_source / "frontend/dist"
        dist.mkdir(parents=True)
        write_viewer(dist)
        assets = web / 'frontend/dist/assets'
        assets.mkdir(parents=True)
        (assets / 'retired-hash.js').write_bytes(b'fetch("/api/ai/sessions")')
        (assets / 'retired-hash.js.gz').write_bytes(b"old compression")
        (assets / 'other-hash.js').write_bytes(b"other feature")
        (assets.parent / 'bench-bar.js').write_text('old selector bar')
        (web / '__pycache__').mkdir()
        (web / '__pycache__/aiapi.cpython-312.pyc').write_bytes(b"old bytecode")
        for _ in range(2):
            subprocess.run([sys.executable, "-B", str(INSTALLER / "lib/install_runtime.py"),
                            str(self.app_source), str(destination / "pi-service"), str(dist)], check=True)
            self.assertFalse((web / "aiapi.py").exists())
            self.assertFalse((web / "static/app.js").exists())
            self.assertFalse((assets.parent / "bench-bar.js").exists())
            self.assertEqual((web / "static/rak-onboarding.js").read_text(), "shared serial helper")
            self.assertEqual((web / 'static/vendor/esptool-bundle.js').read_text(), 'shared USB tool')
            self.assertEqual(os.listdir(web / 'static/vendor'), ['esptool-bundle.js'])
            self.assertEqual(os.listdir(web / 'static/locales'), ['supervision.es.json'])
            for name in ('static/mdi', 'static/img', 'static/vendor/echarts.min.js',
                         'static/vendor/cally-0.9.2', 'static/vendor/webawesome-3.11.0'):
                self.assertFalse((web / name).exists(), name)
            self.assertFalse((web / "assistant_engine.py").exists())
            self.assertEqual((web / "assistant_catalog_v3.py").read_text(), "current = True")
            self.assertEqual((web / "sessions.sqlite3").read_bytes(), b"existing data")
            self.assertFalse((assets / 'retired-hash.js').exists())
            self.assertFalse((assets / 'retired-hash.js.gz').exists())
            self.assertFalse((web / '__pycache__/aiapi.cpython-312.pyc').exists())
            self.assertEqual((assets / 'other-hash.js').read_bytes(), b"other feature")

    def test_verification_does_not_add_python_cache_to_the_installer_on_retry(self):
        # La reanudación coteja el directorio entero con el inventario del paquete.
        (self.app_source / 'firmware_images.py').write_text(
            'def verify_node_pair(stage, *, sources): return "test", "digest"\n')
        for name in ('nodo-app.bin', 'nodo-app.bin.sha256', 'nodo-app.bin.version', 'nodo.bin', 'nodo.bin.version'):
            (self.app_source / name).write_bytes(b'test')
        initial = set(self.app_source.rglob('*'))
        for _ in range(2):
            result = self.install()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('node_package version=test', result.stdout)
            self.assertEqual(set(self.app_source.rglob('*')), initial)

    def test_new_install_and_repeat_keep_data_and_use_the_same_service_account(self):
        first = self.install()
        self.assertEqual(first.returncode, 0, first.stderr)
        source = self.root / 'opt/modulinkr/pi-service'
        self.assertEqual((source / 'gateway_service.py').read_text(), 'version = 1\n')
        self.assertFalse((source / '.venv').exists())
        self.assertFalse((source / 'private.json').exists())
        self.assertEqual((source / 'gateway_service.py').stat().st_mode & 0o777, 0o644)
        database = self.root / 'data/modulinkr_buffer.db'
        with sqlite3.connect(database) as connection:
            connection.execute('CREATE TABLE readings (value INTEGER)')
            connection.execute('INSERT INTO readings VALUES (15)')
        (self.app_source / 'gateway_service.py').write_text('version = 2\n')
        repeat = self.install('loaded', 'modulinkr-svc', str(database))
        self.assertEqual(repeat.returncode, 0, repeat.stderr)
        self.assertEqual((source / 'gateway_service.py').read_text(), 'version = 2\n')
        self.assertEqual((self.root / 'account').read_text().splitlines(), [
            '--system --user-group --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin --password ! --groups dialout,systemd-journal modulinkr-svc'])
        with sqlite3.connect(database) as connection:
            self.assertEqual(connection.execute('SELECT value FROM readings').fetchall(), [(15,)])

    def test_legacy_account_and_buffer_stop_before_creating_state(self):
        for status, user, database in [('loaded', 'operator', ''), ('not-found', '', '/home/operator/state.db')]:
            result = self.install(status, user, database)
            self.assertEqual(result.returncode, 1)
            self.assertIn('migración', result.stderr)
            self.assertFalse((self.root / 'account').exists())
            self.assertFalse((self.root / 'data').exists())
