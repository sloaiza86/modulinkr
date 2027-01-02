"""Ejecución y puesta en marcha de los servicios de ModuLinkr en Compose."""

from contextlib import redirect_stdout
import grp
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import signal
import subprocess
import sys
import time
from urllib.parse import urlsplit

from api import initial_admin
from api.configuration import Settings
from api.configure_proxy import proxy_configuration as api_proxy
from api.identities import IdentityRegistry
from api.issuer import StepIssuer
from api.mcp_install import enable_proxy, provision_sql
from api.mqtt_certificate_operations import compose_signal, serve_mqtt
from api.mqtt_config import broker_configuration
from api.mqtt_consumer_identity import ensure_consumer_identity
from api.mqtt_endpoint import endpoint_metadata
from api.mqtt_installation import configure_client_trust
from api.mqtt_local_server import ensure_local_server
from api.mqtt_policy import synchronize
from api.pki import configure_client_profile, initialize_authority
from keycloak.activate import request
from keycloak.artifacts import pinned_release
from keycloak.embedded.client import prepare as prepare_client
from keycloak.https import proxy_configuration as identity_proxy
from keycloak.installation import STATE_DIR as KC_STATE
from keycloak.management import configure as prepare_management, write_configuration
from keycloak.realm import LocalIdentity
import setup_tls


ETC = Path('/etc/modulinkr')
KC_CONFIG = Path('/etc/modulinkr-keycloak')
STATE = Path('/var/lib/modulinkr')
DB = STATE / 'postgres'
SOCKET = Path('/var/run/postgresql')
PKI = STATE / 'pki'
KC = Path('/opt/modulinkr-identity/runtime/bin/kc.sh')
APP = Path('/opt/modulinkr')
TLS = ETC / 'server-tls'
REVERSE_PROXY = ETC / 'nginx.conf'
PG = Path('/usr/lib/postgresql/16/bin')
PYTHON = APP / '.venv/bin/python'
PRIVATE = ETC / 'bootstrap'
UID = re.compile(r'[a-f0-9]{12}\Z')
HOST = re.compile(r'[a-z0-9][a-z0-9.-]{0,252}\Z')


def command(argv, data=None, *, environment=None, timeout=160):
    return subprocess.run([str(value) for value in argv], input=data, text=True, env=environment,
                          check=True, capture_output=True, timeout=timeout).stdout


def ownership(path, user, group=None, mode=0o700):
    account = pwd.getpwnam(user)
    os.chown(path, account.pw_uid, grp.getgrnam(group).gr_gid if group else account.pw_gid)
    path.chmod(mode)


def directory(path, user='root', group=None, mode=0o700):
    path.mkdir(parents=True, mode=mode, exist_ok=True)
    ownership(path, user, group, mode)


def save(path, value, user='root', group=None, mode=0o600):
    temporary = path.with_name('.' + path.name + '-' + secrets.token_hex(8))
    try:
        with temporary.open('x') as output:
            output.write(value)
        ownership(temporary, user, group, mode)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def secret(name):
    path = PRIVATE / name
    if not path.is_file():
        save(path, secrets.token_hex(32))
    return path.read_text().strip()


def settings():
    return Settings.from_environment()


def tls(host, certificate_choice=None):
    directory(TLS, mode=0o755)
    if (TLS / 'server.pem').is_file():
        if (TLS / 'host').read_text().strip() != host:
            raise ValueError('bootstrap_hostname_changed')
        return
    try:
        san = 'IP:' + str(ipaddress.IPv4Address(host))
    except ValueError:
        san = 'DNS:' + host
    key, ca, leaf, csr = (TLS / name for name in ('server.key', 'service-ca.pem', 'server.pem', 'server.csr'))
    if certificate_choice and certificate_choice['mode'] != 'local':
        material, private, authority = setup_tls.server_material(certificate_choice, PRIVATE / 'acme')
        save(ca, authority.decode(), mode=0o644)
        save(key, private.decode(), 'root', 'mosquitto', 0o640)
        save(TLS / 'host', host + '\n')
        save(leaf, material.decode(), mode=0o644)
        save(TLS / 'generation', secrets.token_hex(12))
        if certificate_choice['mode'] == 'public_acme':
            save(TLS / 'acme-host', host + '\n')
        return
    ca_key = PRIVATE / 'service-ca.key'
    command(['openssl', 'req', '-x509', '-newkey', 'rsa:3072', '-nodes', '-days', '1825',
             '-addext', 'basicConstraints=critical,CA:TRUE',
             '-addext', 'keyUsage=critical,keyCertSign,cRLSign',
             '-addext', 'subjectKeyIdentifier=hash',
             '-subj', '/O=ModuLinkr/CN=ModuLinkr Server CA', '-keyout', ca_key, '-out', ca])
    command(['openssl', 'req', '-new', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=' + host, '-keyout', key, '-out', csr])
    extension = PRIVATE / 'service-cert.ext'
    save(extension, 'subjectAltName=' + san + '\nkeyUsage=digitalSignature,keyEncipherment\n'
         'extendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n'
         'subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n')
    command(['openssl', 'x509', '-req', '-in', csr, '-CA', ca, '-CAkey', ca_key, '-CAcreateserial',
             '-days', '397', '-extfile', extension, '-out', leaf])
    ownership(key, 'root', 'mosquitto', 0o640)
    ca.chmod(0o644)
    leaf.chmod(0o644)
    save(TLS / 'generation', secrets.token_hex(12))
    csr.unlink()
    save(TLS / 'host', host + '\n')


def prepare(data):
    host = data['host']
    if not isinstance(host, str) or not HOST.fullmatch(host):
        raise ValueError('bootstrap_hostname_invalid')
    directory(ETC, mode=0o755)
    directory(PRIVATE)
    directory(STATE, mode=0o755)
    directory(STATE / 'api', 'modulinkr-api')
    directory(STATE / 'query', 'modulinkr-query', mode=0o711)
    directory(STATE / 'api/step', 'modulinkr-api')
    directory(DB, 'postgres')
    directory(SOCKET, 'postgres', mode=0o755)
    directory(STATE / 'broker', 'mosquitto')
    directory(STATE / 'consumer', 'modulinkr-consumer')
    directory(KC_STATE, 'root', 'modulinkr-keycloak', 0o750)
    directory(KC_STATE / 'data', 'modulinkr-keycloak')
    directory(KC_CONFIG, 'root', 'modulinkr-keycloak', 0o750)
    tls(host, data.get('server_certificate'))
    if data.get('gateway_certificate_mode') == 'public_acme':
        policy, provider = setup_tls.viewer_policy(urlsplit(data['gateway_origin']).hostname, data['uid'])
        base = ETC / 'viewer-certificates'
        directory(base, 'root', 'modulinkr-api', 0o750)
        directory(base / data['uid'], 'root', 'modulinkr-api', 0o750)
        save(base / data['uid'] / 'certbot.ini', provider.decode(), 'root', 'modulinkr-api', 0o640)
        save(ETC / 'viewer-certificate-policy.json', json.dumps(policy) + '\n', mode=0o644)
    backup = STATE / 'root-backup'
    directory(backup)
    if not (PKI / 'initialized.json').exists():
        initialize_authority(PKI, ETC / 'pki', backup, secret('root-backup-passphrase').encode())
    configure_client_profile(PKI)
    for path in [PKI, *PKI.rglob('*')]:
        account = pwd.getpwnam('modulinkr-pki')
        os.chown(path, account.pw_uid, account.pw_gid)
    ownership(ETC / 'pki', 'root', 'modulinkr-api', 0o750)
    ownership(ETC / 'pki/provisioner-password', 'modulinkr-api')
    save(ETC / 'api-proxy-secret', secret('api-proxy'), 'modulinkr-api')
    secret('postgres-consumer')
    secret('postgres-identity')
    secret('identity-bootstrap')
    if not re.fullmatch(r'[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}', data['version']):
        raise ValueError('bootstrap_artifact_incompatible')
    save(STATE / 'server-version', data['version'] + '\n', mode=0o644)
    release = pinned_release()
    metadata = {'version': release.version, 'archive_sha256': release.sha256, 'state': 'runtime_installed',
                'hostname': host, 'http_port': 9080, 'management_port': 9180, 'postgresql_port': 5432}
    save(KC_STATE / 'install.json', json.dumps(metadata))
    save(KC_CONFIG / 'keycloak.conf', f'''hostname=https://{host}
http-enabled=true
http-host=127.0.0.1
http-port=9080
http-management-port=9180
proxy-headers=xforwarded
health-enabled=true
db=postgres
db-url=jdbc:postgresql://127.0.0.1:5432/modulinkr_identity
db-username=modulinkr_identity
spi-login--provider=modulinkr-embedded
spi-email-template--provider=modulinkr-embedded
''', 'root', 'modulinkr-keycloak', 0o640)


def wait_for(probe, timeout=150):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if probe():
                return
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        time.sleep(2)
    raise ValueError('bootstrap_service_unavailable')


def psql(database, *, data=None, sql=None):
    target = ['runuser', '-u', 'postgres', '--', 'psql', '-X', '-qAt', '-v', 'ON_ERROR_STOP=1',
              '-h', SOCKET, '-d', database]
    if sql is not None:
        target.extend(('-c', sql))
    return command(target, data)


def prepare_database():
    wait_for(lambda: psql('postgres', sql='SELECT 1').strip() == '1')
    roles = (('modulinkr_consumer', 'postgres-consumer', 'modulinkr'),
             ('modulinkr_identity', 'postgres-identity', 'modulinkr_identity'))
    for name, credential, database in roles:
        if not psql('postgres', sql=f"SELECT 1 FROM pg_roles WHERE rolname='{name}'").strip():
            psql('postgres', sql=f'CREATE ROLE {name} LOGIN')
        psql('postgres', data=f"ALTER ROLE {name} PASSWORD '{secret(credential)}';")
        if not psql('postgres', sql=f"SELECT 1 FROM pg_database WHERE datname='{database}'").strip():
            psql('postgres', sql=f'CREATE DATABASE {database} OWNER {name}')
    command(['bash', APP / 'db/apply_migrations.sh', '--db', 'modulinkr'], environment={
        **os.environ, 'MODULINKR_PSQL': f'runuser -u postgres -- psql -h {SOCKET}',
    })
    psql('modulinkr', data=(APP / 'api/database_role.sql').read_text())
    psql('modulinkr', data=(APP / 'api/query_access.sql').read_text())
    psql('modulinkr', data='''BEGIN;
GRANT USAGE ON SCHEMA public TO modulinkr_consumer;
GRANT ALL ON ALL TABLES IN SCHEMA public TO modulinkr_consumer;
REVOKE ALL ON public.schema_migrations, public.deployment_readers FROM modulinkr_consumer;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO modulinkr_consumer;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO modulinkr_consumer;
COMMIT;
''')


class ContainerIdentity(LocalIdentity):
    def _require_active_service(self):
        port = self.metadata['management_port']
        if request(f'http://127.0.0.1:{port}', '/health/ready').get('status') != 'UP':
            raise ValueError('identity_active_service_required')


def mqtt_policy(configuration, *, apply=None, local_crl=None):
    local_crl = local_crl or STATE / 'broker/consumer.crl.pem'
    synchronize(configuration, STATE / 'broker/modulinkr.acl', STATE / 'broker/clients.crl.pem',
                PKI / 'certs/intermediate_ca.crt', STATE / 'broker/policy.json',
                group=grp.getgrnam('mosquitto').gr_gid, status_path=configuration.mqtt_policy_status_file,
                apply=apply, consumer_crl_path=local_crl if apply is None or local_crl.is_file() else None)


def finish(data):
    if not UID.fullmatch(data['uid']) or data['uid'] == '000000000000':
        raise ValueError('bootstrap_gateway_uid_invalid')
    wait_for(lambda: request('http://127.0.0.1:9180', '/health/ready')['status'] == 'UP')
    wait_for(lambda: command(['curl', '-fsS', '--cacert', ETC / 'pki/root_ca.crt', 'https://localhost:9000/health']))
    configuration = settings()
    registry = IdentityRegistry(configuration.registry_path)
    csrfile = PRIVATE / 'gateway.csr'
    certificate = PRIVATE / 'gateway.pem'
    if csrfile.exists() and csrfile.read_text() != data['csr']:
        raise ValueError('bootstrap_gateway_request_changed')
    if not certificate.is_file():
        issuer = StepIssuer(configuration)
        try:
            signed = issuer.issue(data['csr'], data['uid'], 'gateway_api')
            registry.register(signed, data['uid'], data['uid'], 'gateway_api')
            save(csrfile, data['csr'])
            save(certificate, signed)
        finally:
            issuer.close()
    for filename in Path(configuration.registry_path).parent.iterdir():
        if filename.name.startswith('identities.sqlite'):
            ownership(filename, 'modulinkr-api')
    ca, leaf, key = TLS / 'service-ca.pem', TLS / 'server.pem', TLS / 'server.key'
    identity = ContainerIdentity()
    identity.provision(data['admin'], supplied_password=data['password'], permanent_password=True)
    client_id = 'gateway-' + data['uid']
    handoff = prepare_client(client_id, data['gateway_origin'], identity=identity)
    clients = {client_id: {'deployment_id': data['uid'], 'origin': data['gateway_origin']}}
    secret_value = prepare_management(identity, identity.state(), clients)
    write_configuration(identity, {'issuer': 'https://' + data['host'] + '/realms/modulinkr',
                        'local_url': identity.base, 'client_id': 'modulinkr-management', 'client_secret': secret_value,
                        'gateway_clients': clients}, pwd.getpwnam('modulinkr-api'))
    metadata = endpoint_metadata(data['host'], 8883, leaf, ca)
    save(Path(configuration.mqtt_endpoint_file), json.dumps(metadata), mode=0o644)
    local_trust_file = ETC / 'mqtt-consumer/broker-ca.pem'
    local = ensure_local_server(STATE / 'broker/local', group=grp.getgrnam('mosquitto').gr_gid, trust=local_trust_file)
    consumer = pwd.getpwnam('modulinkr-consumer')
    ensure_consumer_identity(configuration, ETC / 'mqtt-consumer',
                             owner=(consumer.pw_uid, consumer.pw_gid),
                             broker_ca=Path(local['certificate']).read_bytes() if local['changed'] or not local_trust_file.is_file()
                             else local_trust_file.read_bytes())
    broker = STATE / 'broker'
    local_trust = configure_client_trust(configuration, broker, broker / 'client-ca.pem', PKI / 'certs/intermediate_ca.crt')
    mqtt_policy(configuration, local_crl=local_trust[1] if local_trust else None)
    save(broker / 'mosquitto.conf', 'persistence true\npersistence_location ' + str(broker) + '/\n' +
         broker_configuration(8883, leaf, key, broker / 'client-ca.pem', broker / 'modulinkr.acl',
                              broker / 'clients.crl.pem', local_listener=(8884, local['certificate'], local['key']),
                              local_trust=local_trust),
         'mosquitto')
    psql('modulinkr', data=provision_sql(data['uid'], data['host'], 'modulinkr_consumer'))
    save(ETC / 'mcp-deployment', data['uid'] + '\n')
    nginx = api_proxy(data['host'], str(leaf), str(key), configuration.proxy_secret, 8444)
    nginx += '\n' + identity_proxy(data['host'], 9080, leaf, key, mcp=True)
    save(REVERSE_PROXY, 'worker_processes 1;\nevents { worker_connections 256; }\nhttp {\n' + nginx + '\n}\n')
    save(ETC / 'mqtt-mtls.enabled', 'client_certificate\n', mode=0o644)
    return {'api': 'https://' + data['host'] + ':8444/api/v1', 'client_certificate': certificate.read_text(),
            'issuer_root': Path(configuration.ca_root).read_text(), 'server_ca': ca.read_text(),
            'identity': json.loads(Path(handoff['handover_file']).read_text())}


def runtime(argv, user=None, environment=None):
    full = (['runuser', '-u', user, '--'] if user else []) + [str(value) for value in argv]
    os.execvpe(full[0], full, environment or os.environ)


def identity_service():
    marker = KC_CONFIG / 'bootstrap.json'
    environment = {**os.environ, 'KC_DB_PASSWORD': secret('postgres-identity'),
                   'KC_BOOTSTRAP_ADMIN_CLIENT_SECRET': secret('identity-bootstrap'),
                   'KC_HOME_DIR': str(KC_STATE)}
    data = KC.parent.parent / 'data'
    directory(data, 'modulinkr-keycloak')
    flags = [KC, '--config-file=' + str(KC_CONFIG / 'keycloak.conf')]
    if not marker.is_file():
        command(['runuser', '-u', 'modulinkr-keycloak', '--', *flags,
                 'bootstrap-admin', 'service', '--optimized', '--client-id', 'modulinkr-bootstrap',
                 '--client-secret:env=KC_BOOTSTRAP_ADMIN_CLIENT_SECRET'], environment=environment, timeout=900)
        save(marker, json.dumps({'state': 'created', 'client_id': 'modulinkr-bootstrap',
                                 'secret': environment['KC_BOOTSTRAP_ADMIN_CLIENT_SECRET']}))
    environment.pop('KC_BOOTSTRAP_ADMIN_CLIENT_SECRET')
    runtime([*flags, 'start', '--optimized'], 'modulinkr-keycloak', environment)


def maintenance():
    configuration = settings()
    while True:
        try:
            mqtt_policy(configuration, apply=lambda action: compose_signal('broker', action))
            (STATE / 'health-mqtt_policy').touch()
        except (OSError, ValueError):
            print('event=mqtt.policy_unavailable', file=sys.stderr)
        time.sleep(60)


def serve_tls(argv, user=None):
    marker = TLS / 'generation'
    address = ETC / 'server-address-generation'
    previous = address.read_bytes() if address.is_file() else None
    options = {}
    if user:
        account = pwd.getpwnam(user)
        options = {'user': account.pw_uid, 'group': account.pw_gid, 'extra_groups': os.getgrouplist(user, account.pw_gid)}
    generation = marker.read_text() if marker.is_file() else ''
    with subprocess.Popen([str(item) for item in argv], **options) as service:
        for event in (signal.SIGTERM, signal.SIGINT):
            signal.signal(event, lambda number, _frame: service.send_signal(number) if service.poll() is None else None)
        while service.poll() is None:
            try:
                service.wait(timeout=3)
            except subprocess.TimeoutExpired:
                current = marker.read_text() if marker.is_file() else ''
                active = address.read_bytes() if address.is_file() else None
                if previous != active:
                    local_proxy()
                if generation != current or previous != active:
                    service.send_signal(signal.SIGHUP)
                    generation = current
                    previous = active
        raise SystemExit(service.returncode)


def local_proxy():
    # La configuración persistente sigue siendo válida si se vuelve a la imagen anterior.
    prefix, marker, site = REVERSE_PROXY.read_text().partition('# modulinkr-keycloak-https\n')
    if not marker or not site.endswith('\n}\n'):
        raise ValueError('mcp_proxy_unmanaged')
    host = json.loads((KC_STATE / 'install.json').read_text())['hostname']
    candidate = enable_proxy(marker + site[:-3], host)
    target = Path('/run/modulinkr-nginx.conf')
    save(target, prefix + candidate + '\n}\n')
    return target


def address_service(action):
    # Cada contenedor relee su configuración local cuando el gestor confirma una generación.
    # El volumen solo contiene una marca de cambio. El proceso que se inicia es fijo.
    marker = ETC / 'server-address-generation'
    stopping = False

    def stop(_signal, _frame):
        nonlocal stopping
        stopping = True

    for event in (signal.SIGTERM, signal.SIGINT):
        signal.signal(event, stop)
    while not stopping:
        generation = marker.read_bytes() if marker.is_file() else None
        with subprocess.Popen([sys.executable, __file__, action, '--service']) as child:
            while not stopping and child.poll() is None:
                try:
                    child.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    if generation != (marker.read_bytes() if marker.is_file() else None):
                        break
            if child.poll() is not None:
                raise SystemExit(child.returncode)
            child.terminate()
            try:
                child.wait(timeout=30)
            except subprocess.TimeoutExpired:
                child.kill()
                raise SystemExit(1) from None


def main(action):
    os.umask(0o077)
    if action in ('api', 'monitor', 'consumer', 'alarms'):
        os.environ['MODULINKR_DIAGNOSTIC_DIRECTORY'] = str(STATE / 'diagnostics')
    os.environ.setdefault('MODULINKR_API_DB_HOST', str(SOCKET))
    if action == 'namespace':
        while True:
            signal.pause()
    if action == 'database':
        if not (DB / 'PG_VERSION').is_file():
            command(['runuser', '-u', 'postgres', '--', PG / 'initdb', '-D', DB, '--auth-local=peer', '--auth-host=scram-sha-256'])
        runtime([PG / 'postgres', '-D', DB, '-k', SOCKET, '-h', '127.0.0.1'], 'postgres')
    if action == 'authority':
        runtime(['step-ca', PKI / 'config/ca.json', '--password-file', PKI / 'intermediate-password'], 'modulinkr-pki', {**os.environ, 'STEPPATH': str(PKI)})
    if action == 'identity':
        identity_service()
    if action == 'api':
        directory(initial_admin.RUNTIME.parent, mode=0o711)
        initial_admin.prepare()
        os.environ['MODULINKR_USER_MANAGEMENT_CONFIG'] = str(initial_admin.RUNTIME)
        directory(STATE / 'diagnostics', 'modulinkr-api', mode=0o755)
        runtime([PYTHON, '-m', 'uvicorn', 'api.app:create_app', '--factory', '--host', '127.0.0.1', '--port', 8081,
                 '--no-access-log', '--no-proxy-headers'], 'modulinkr-api', {**os.environ, 'MODULINKR_SERVER_PLATFORM': 'compose',
                                                       'MODULINKR_MCP_PORT': '8082'})
    if action == 'mcp-registration':
        from keycloak.mcp_registration import serve
        directory(Path('/run/modulinkr-mcp-registration'), 'root', 'modulinkr-api', 0o750)
        directory(ETC / 'mcp-registrations', 'root', 'modulinkr-api', 0o750)
        directory(ETC / 'viewer-address', 'root', 'modulinkr-api', 0o750)
        serve(ContainerIdentity)
    if action == 'external-mcp':
        runtime([PYTHON, '-m', 'api.mcp_service'], 'modulinkr-mcp',
                {**os.environ, 'MODULINKR_MCP_PORT': '8082',
                 'MODULINKR_MCP_DEPLOYMENT': (ETC / 'mcp-deployment').read_text().strip(),
                 'MODULINKR_MCP_CA': str(TLS / 'service-ca.pem')})
    if action == 'query-access':
        runtime([PYTHON, '-m', 'api.query_access', '--compose'], 'modulinkr-query')
    if action == 'external-mqtt':
        runtime([PYTHON, '-m', 'api.external_mqtt_service', '--compose'])
    if action == 'alarms':
        runtime([PYTHON, '-m', 'api.alarm_worker'], 'modulinkr-api',
                {**os.environ, 'MODULINKR_ALARM_HEARTBEAT': str(STATE / 'api/heartbeat')})
    if action == 'proxy':
        serve_tls(['nginx', '-g', 'daemon off;', '-c', local_proxy()])
    if action == 'broker':
        serve_mqtt(['mosquitto', '-c', STATE / 'broker/mosquitto.conf'], 'broker', 'mosquitto',
                   public_generation=TLS / 'generation')
    if action in ('consumer', 'monitor'):
        certificates = ETC / 'mqtt-consumer'
        directory(STATE / 'consumer', 'modulinkr-consumer')
        environment = {**os.environ, 'MODULINKR_DB_HOST': '127.0.0.1', 'MODULINKR_DB_USER': 'modulinkr_consumer',
                       'MODULINKR_DB_PASSWORD': secret('postgres-consumer'), 'MODULINKR_MQTT_HOST': 'localhost',
                       'MODULINKR_MQTT_PORT': '8884', 'MODULINKR_MQTT_AUTHENTICATION': 'client_certificate',
                       'MODULINKR_CONSUMER_STATUS': str(STATE / 'consumer/status.json'),
                       'MODULINKR_MQTT_CAFILE': str(certificates / 'broker-ca.pem'),
                       'MODULINKR_MQTT_CERTFILE': str(certificates / 'client.pem'), 'MODULINKR_MQTT_KEYFILE': str(certificates / 'client.key')}
        if action == 'monitor':
            directory(STATE / 'monitor', 'modulinkr-consumer', mode=0o755)
            environment.update(MODULINKR_SERVER_PLATFORM='compose', MODULINKR_DATA_VOLUME=str(STATE))
            runtime([PYTHON, APP / 'consumer/monitor_service.py'], 'modulinkr-consumer', environment)
        serve_mqtt([PYTHON, APP / 'consumer/consumer_service.py'], 'consumer', 'modulinkr-consumer',
                   environment=environment)
    if action == 'maintenance':
        maintenance()
    if action == 'tls-renewal':
        from api.certificate_operation_worker import serve
        operations = STATE / 'certificate-operations'
        serve('compose', directory=operations / 'private', socket_path=operations / 'certificates.sock')
    with redirect_stdout(sys.stderr):
        if action == 'prepare':
            prepare(json.load(sys.stdin))
            return
        if action == 'database-initialize':
            prepare_database()
            return
        if action != 'complete':
            raise ValueError('container_entrypoint_invalid')
        result = finish(json.load(sys.stdin))
    print(json.dumps(result))


if __name__ == '__main__':
    try:
        if len(sys.argv) == 2 and sys.argv[1] in ('identity', 'api', 'external-mcp'):
            address_service(sys.argv[1])
        else:
            main(sys.argv[1])
    except (OSError, ValueError, subprocess.SubprocessError, KeyError) as error:
        print('event=server.container_failed type=' + type(error).__name__, file=sys.stderr)
        raise SystemExit(1) from None
