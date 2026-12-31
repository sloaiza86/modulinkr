"""Pruebas locales de los límites de instalación de la VM."""
import base64
import importlib.util
import os
from pathlib import Path
import shutil
import shlex
import socket
import threading
import time
import subprocess
import tempfile
import unittest


SERVER = Path(__file__).resolve().parents[2]
LIB = SERVER / 'lib'


def load(name):
    spec = importlib.util.spec_from_file_location(name, LIB / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = load('consumer_runtime')
postgres = load('postgres_local')


class ServerInstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def shell(self, text, **env):
        return subprocess.run(['bash', '-eu', '-o', 'pipefail', '-c', text],
                              cwd=self.root, env={**os.environ, 'LIB': str(LIB), **env},
                              capture_output=True, text=True, check=True)

    def test_database_uses_standard_postgres_and_preserves_existing_preload(self):
        conf = self.root/'conf'/'99-modulinkr.conf'
        script = """
            . "$LIB/common.sh"
            . "$LIB/database.sh"
            apt-get() { printf '%s\\n' "$@" > packages; }
            systemctl() { :; }
            sleep() { :; }
            pg_isready() { :; }
            db_install_packages
            db_apply_tuning
        """
        self.shell(script, PG_CONFD=str(conf.parent), ENABLE_TIMESCALEDB='1')
        self.assertEqual((self.root/'packages').read_text().splitlines(),
                         ['install', '-y', 'postgresql-16', 'postgresql-client-16'])
        self.assertNotIn('shared_preload_libraries', conf.read_text())
        self.assertNotIn('timescale', (LIB/'database.sh').read_text().lower())
        self.assertNotIn('timescale', (SERVER/'config/modulinkr-server.conf.example').read_text().lower())
        docker = (SERVER.parent/'deploy/server/Dockerfile').read_text()
        self.assertIn('postgresql-16 postgresql-client-16', docker)
        self.assertNotIn('timescale', docker.lower())
        preload = "shared_preload_libraries = 'timescaledb,pg_stat_statements'"
        conf.write_text(preload + '\n')
        self.shell(script, PG_CONFD=str(conf.parent), PG_SHARED_BUFFERS='192MB')
        self.assertEqual(conf.read_text().count(preload), 1)
        self.assertIn('shared_buffers = 192MB', conf.read_text())

    def test_database_password_only_enters_psql_by_stdin(self):
        password = "sample's secret data"
        self.shell("""
            . "$LIB/common.sh"
            . "$LIB/database.sh"
            _psql_super() { printf '%s\\n' "$@" > args; cat > input; }
            db_set_role_password reader "$TEST_VALUE"
        """, TEST_VALUE=password)
        encoded = base64.b64encode(password.encode()).decode()
        self.assertNotIn(password, (self.root/'args').read_text())
        self.assertNotIn(encoded, (self.root/'args').read_text())
        self.assertEqual((self.root/'input').read_text().splitlines()[0], r'\set role_secret ' + encoded)

    def test_saved_secrets_round_trip_and_stay_private(self):
        sample = "  sample's \"test\" value $X \\ `demo`  "
        self.shell("""
            . "$LIB/common.sh"
            write_private_environment env TEST_SECRET "$TEST_VALUE"
            . ./env
            [ "$TEST_SECRET" = "$TEST_VALUE" ]
        """, TEST_VALUE=sample)
        env_file = self.root/'env'
        self.assertEqual(env_file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(env_file.read_text(), 'TEST_SECRET=' + shlex.quote(sample) + '\n')
        self.assertEqual(shlex.split(env_file.read_text().partition('=')[2]), [sample])

    def test_database_env_preserves_access_to_existing_service_directory(self):
        etc = self.root / 'etc'
        etc.mkdir()
        etc.chmod(0o751)
        self.shell("""
            . "$LIB/common.sh"
            . "$LIB/database.sh"
            MODULINKR_DB_PASSWORD="$TEST_PASSWORD"
            MODULINKR_DB_RO_PASSWORD="$TEST_PASSWORD"
            db_save_env
            . "$DB_ENV_FILE"
            [ "$MODULINKR_DB_PASSWORD" = "$TEST_PASSWORD" ]
        """, MODULINKR_ETC=str(etc), TEST_PASSWORD="fixture's test")
        self.assertEqual(etc.stat().st_mode & 0o777, 0o751)
        self.assertEqual((etc/'database.env').stat().st_mode & 0o777, 0o600)

    def test_database_reinstall_restricts_only_previous_installer_rules(self):
        dropin, hba = self.root/'98.conf', self.root/'pg_hba.conf'
        dropin.write_text("# Acceso remoto del visor del Pi. Generado por el\nlisten_addresses = '*'\n")
        manual = 'hostssl other other 10.0.1.0/24 scram-sha-256\n'
        hba.write_text(manual + postgres.MARKER + '\n\n'
                       'hostssl ml modulinkr_ro 0.0.0.0/0 scram-sha-256\n\n'
                       'hostssl ml modulinkr_ro ::/0      scram-sha-256\n')
        postgres.configure(dropin, hba, 'ml')
        postgres.configure(dropin, hba, 'ml')
        self.assertEqual(dropin.read_text(), postgres.LOCAL)
        self.assertEqual(hba.read_text(), manual + '\n\n')
        self.assertIn("'*'", (self.root/'98.conf.modulinkr.bak').read_text())
        dropin.write_text("listen_addresses = '10.0.0.1'\n")
        with self.assertRaisesRegex(ValueError, 'custom_listener'):
            postgres.configure(dropin, hba, 'ml')
        self.assertEqual(dropin.read_text(), "listen_addresses = '10.0.0.1'\n")

    def test_legacy_tree_is_rebuilt_without_importing_any_of_its_contents(self):
        target = self.root / 'consumer'
        target.mkdir()
        (target/'unmanaged.txt').write_text('old')
        calls = []
        def build(destination):
            calls.append(destination)
            (destination/'bin').mkdir()
        options = dict(owner=os.getuid(), check_parent=lambda path, owner, create: None, build=build)
        with self.assertRaisesRegex(ValueError, 'install_required'):
            runtime.install_distribution(SERVER, target, check_only=True, **options)
        def failed(destination):
            raise OSError('dependency unavailable')
        with self.assertRaises(OSError):
            runtime.install_distribution(SERVER, target, **dict(options, build=failed))
        self.assertEqual((target/'unmanaged.txt').read_text(), 'old')
        runtime.install_distribution(SERVER, target, **options)
        runtime.install_distribution(SERVER, target, check_only=True, **options)
        self.assertEqual(len(calls), 1)
        self.assertTrue((target/'.venv/bin').is_dir())
        self.assertFalse((target/'unmanaged.txt').exists())
        self.assertEqual((target/'consumer_service.py').read_bytes(), (SERVER/'consumer/consumer_service.py').read_bytes())
        previous, = self.root.glob('.modulinkr-previous.*')
        self.assertEqual(previous.stat().st_mode & 0o777, 0o700)
        self.assertTrue((previous/'consumer/unmanaged.txt').exists())
        target.chmod(0o777)
        with self.assertRaisesRegex(ValueError, 'install_required'):
            runtime.install_distribution(SERVER, target, check_only=True, **options)

    @unittest.skipUnless(shutil.which('mosquitto_passwd'), 'mosquitto_passwd unavailable')
    def test_mosquitto_hash_rotation_preserves_other_accounts_and_private_staging(self):
        password_file = self.root/'passwd'
        self.shell("""
            . "$LIB/common.sh"
            . "$LIB/mosquitto.sh"
            chown() { :; }
            mosquitto_passwd() {
                test "$#" -eq 2 && test "$1" = -U
                command mosquitto_passwd "$@"
            }
            MODULINKR_MQTT_USER=first
            MODULINKR_MQTT_PASSWORD="$TEST_VALUE"
            broker_set_password
            cp "$PASSWD_FILE" first
            MODULINKR_MQTT_USER=second
            broker_set_password
            MODULINKR_MQTT_PASSWORD=another
            broker_set_password
        """, PASSWD_FILE=str(password_file), TEST_VALUE='local test passphrase')
        lines = password_file.read_text().splitlines()
        self.assertEqual(lines[0], (self.root/'first').read_text().strip())
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[1].startswith('second:$'))
        self.assertNotIn('local test passphrase', password_file.read_text())
        self.assertEqual(password_file.stat().st_mode & 0o777, 0o640)
        self.assertFalse(list(self.root.glob('.modulinkr-password.*')))

    def test_initial_listener_and_client_share_loopback_certificate(self):
        certs = self.root/'certs'
        certs.mkdir()
        config = self.root/'mosquitto.conf'
        self.shell("""
            . "$LIB/common.sh"
            . "$LIB/mosquitto.sh"
            . "$LIB/consumer.sh"
            chown() { :; }
            broker_write_config
            MODULINKR_BROKER_BOOTSTRAP_CA="$CERT_DIR/bootstrap-local.crt"
            MODULINKR_MQTT_PASSWORD=local
            gather_consumer
            test "$MODULINKR_MQTT_HOST" = 127.0.0.1
            test "$MODULINKR_MQTT_PORT" = "$MQTT_TLS_PORT"
            openssl verify -CAfile "$MODULINKR_BROKER_BOOTSTRAP_CA" -verify_ip "$MODULINKR_MQTT_HOST" "$CERT_DIR/bootstrap-local.crt"
        """, CERT_DIR=str(certs), CONF_FILE=str(config))
        self.assertIn('listener 8883 127.0.0.1\n', config.read_text())
        self.assertIn('allow_anonymous false', config.read_text())

    def test_signing_key_is_private_on_reconfiguration_and_rejects_symlinks(self):
        key = self.root / 'ca.key'
        key.touch()
        key.chmod(0o640)
        protect = """
            . "$LIB/mosquitto.sh"
            chown() { test "$1" = root:root; }
            broker_protect_signing_key ca.key
        """
        self.shell(protect)
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        key.rename(self.root / 'original')
        key.symlink_to('original')
        with self.assertRaises(subprocess.CalledProcessError):
            self.shell(protect)
        key.unlink()
        self.shell(protect)
        self.assertFalse(key.exists())

    def test_broker_certificate_chain_passes_strict_tls_verification(self):
        self.shell("""
            . "$LIB/common.sh"
            . "$LIB/mosquitto.sh"
            chown() { :; }
            BROKER_ADDR=192.0.2.22
            CERT_SAN="IP:$BROKER_ADDR"
            broker_selfsigned
            openssl verify -x509_strict -purpose sslserver -verify_ip "$BROKER_ADDR" \
                -CAfile "$CERT_DIR/ca.crt" "$CERT_DIR/server.crt"
        """, CERT_DIR=str(self.root/'certs'))
        self.assertEqual((self.root / 'certs/ca.key').stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.root / 'certs/server.key').stat().st_mode & 0o777, 0o640)

    @unittest.skipUnless(shutil.which('mosquitto') and shutil.which('mosquitto_passwd'), 'Mosquitto unavailable')
    def test_local_broker_accepts_an_authenticated_tls_client(self):
        from paho.mqtt import client as mqtt
        certs = self.root/'certs'
        certs.mkdir()
        config = self.root/'mosquitto.conf'
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        self.shell("""
            . "$LIB/common.sh"
            . "$LIB/mosquitto.sh"
            chown() { :; }
            MODULINKR_MQTT_USER=fixture
            MODULINKR_MQTT_PASSWORD="local fixture"
            broker_set_password
            broker_write_config
        """, CERT_DIR=str(certs), CONF_FILE=str(config), PASSWD_FILE=str(self.root/'passwd'), MQTT_TLS_PORT=str(port))
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        client.username_pw_set('fixture', 'local fixture')
        client.tls_set(str(certs/'bootstrap-local.crt'))
        connected = threading.Event()
        def on_connect(client, userdata, flags, result, properties):
            if result == 0:
                connected.set()
        client.on_connect = on_connect
        with subprocess.Popen([shutil.which('mosquitto'), '-c', str(config)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) as broker:
            try:
                for _ in range(60):
                    if broker.poll() is not None:
                        self.fail(broker.stderr.read())
                    try:
                        client.connect('127.0.0.1', port)
                        break
                    except ConnectionRefusedError:
                        time.sleep(0.05)
                client.loop_start()
                try:
                    self.assertTrue(connected.wait(5))
                finally:
                    client.disconnect()
                    client.loop_stop()
            finally:
                broker.terminate()


if __name__ == '__main__':
    unittest.main()
