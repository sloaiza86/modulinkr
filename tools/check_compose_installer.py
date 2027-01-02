"""Comprueba el instalador de Compose en un ejecutor desechable con imágenes de prueba."""

from functools import partial
import hashlib
from http.client import HTTPSConnection
from http.server import HTTPServer, SimpleHTTPRequestHandler
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


ROOT = Path(__file__).resolve().parents[1]
HOST = '127.0.0.2'


def prepare(directory, package, version):
    files = directory / 'releases' / 'download' / ('v' + version)
    files.mkdir(parents=True)
    os.link(package, files / package.name)
    with package.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    sums = f'{digest}  {package.name}\n'.encode()
    (files / 'SHA256SUMS').write_bytes(sums)
    key = Ed25519PrivateKey.generate()
    (files / 'SHA256SUMS.sig').write_bytes(key.sign(sums))
    return key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def candidate(script, public, port):
    # Solo la copia temporal usa la clave de ensayo y las dos direcciones de bucle local.
    source = script.read_bytes()
    keys = re.findall(rb'-----BEGIN PUBLIC KEY-----.*?-----END PUBLIC KEY-----', source, re.S)
    if len(keys) != 1 or keys[0] == (ROOT / 'gateway/service/update-catalog.pub').read_bytes().strip():
        raise ValueError('compose_test_catalog_required')
    for original, value in ((keys[0], public.strip()),
                            (b'releases=https://github.com/sloaiza86/modulinkr/releases',
                             f'releases=https://127.0.0.1:{port}'.encode()),
                            (b'ip = address()', f"ip = '{HOST}'".encode())):
        if source.count(original) != 1:
            raise ValueError('compose_installer_fixture_invalid')
        source = source.replace(original, value)
    return source


def install(directory, script, package):
    version = (ROOT / 'VERSION').read_text().strip()
    public = prepare(directory, package, version)
    cert = directory / 'localhost.pem'
    key = directory / 'localhost.key'
    subprocess.run(['openssl', 'req', '-x509', '-nodes', '-newkey', 'rsa:2048', '-days', '1',
                    '-subj', '/CN=localhost', '-addext', 'subjectAltName=IP:127.0.0.1',
                    '-keyout', key, '-out', cert], check=True, stderr=subprocess.DEVNULL)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    handler = partial(SimpleHTTPRequestHandler, directory=directory / 'releases')
    with HTTPServer(('127.0.0.1', 0), handler) as server:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        (directory / 'install.sh').write_bytes(candidate(script, public, server.server_port))
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            # La terminal nunca se copia al registro, ni siquiera si falla la instalación.
            result = subprocess.run(['script', '-qec', 'bash install.sh --docker', '/dev/null'],
                                    cwd=directory, env=dict(os.environ, CURL_CA_BUNDLE=str(cert), NO_PROXY='127.0.0.1'),
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    timeout=2700)
        finally:
            server.shutdown()
            worker.join()
    return result


def verify(result):
    output = result.stdout.replace(b'\r', b'')
    if result.returncode:
        # Solo se publican etiquetas conocidas. El terminal podría incluir el código inicial.
        stages = (
            (b'.tar.gz: OK', 'package'), (b'Loaded image', 'images'),
            (b'Las im\xc3\xa1genes no coinciden', 'image_identity'),
            (b'compose.updates.yml', 'compose_config'),
            (b'modulinkr-gateway-gateway', 'containers'),
            (b'install_compose_updates.py', 'updates'),
            (b'Servicio de actualizaciones activo.', 'communications'),
            (b'Comunicaciones en ejecuci', 'https'), (b'Visor disponible por HTTPS.', 'code'),
        )
        stage = next((name for marker, name in reversed(stages) if marker in output), 'download')
        reasons = ('path_invalid', 'path_untrusted', 'gateway_not_running', 'volume_invalid',
                   'directory_untrusted', 'client_group_invalid', 'worker_unavailable', 'host_install_failed')
        reason = next((s for s in reasons if ('update_compose_' + s).encode() in output), 'unknown')
        if stage == 'updates':
            base = Path('/usr/local/libexec/modulinkr-compose-updates/gateway')
            print('worker', base.is_dir(), 'dependencies', (base / 'dependencies-ready').is_file(),
                  'unit', Path('/etc/systemd/system/modulinkr-compose-updates-gateway.service').is_file())
        if reason == 'path_untrusted':
            kit = Path('/opt/modulinkr-compose')
            files = [kit / 'deploy/gateway' / name for name in
                     ('compose.yml', 'compose.usb.yml', 'compose.installation.yml', 'compose.updates.yml', '.env')]
            files.append(kit / 'gateway/service/update-catalog.pub')
            parents = {parent for file in (*files, base) for parent in file.parents}
            for path in sorted(parents.union(files)):
                if path.exists():
                    info = path.lstat()
                    if info.st_uid or info.st_mode & 0o022 or path.is_dir() != (path in parents):
                        print('unexpected_mode', path, info.st_uid, oct(info.st_mode))
        raise RuntimeError(f'compose_check_failed_{stage}_{reason}')
    if (f'URL https://{HOST}/setup'.encode() not in output.splitlines()
            or len(re.findall(rb'^CODE [0-9]{8}$', output, re.M)) != 1):
        raise RuntimeError('compose_setup_output_invalid')
    subprocess.run(['systemctl', 'is-active', '--quiet', 'modulinkr-compose-updates-gateway.service'], check=True)
    services = subprocess.check_output(['docker', 'ps', '-a', '--filter', 'label=com.docker.compose.project=modulinkr-gateway',
                                        '--format', '{{.Label "com.docker.compose.service"}} {{.State}} {{.ID}}'],
                                       text=True).splitlines()
    running = {name: identifier for name, state, identifier in (line.split() for line in services) if state == 'running'}
    if len(services) != 3 or set(running) != {'gateway', 'communications', 'bacnet'}:
        raise RuntimeError('compose_services_unavailable')
    subprocess.run(['docker', 'exec', running['gateway'], 'test', '-S', '/run/modulinkr-container-updates/control.sock'],
                   check=True)
    pem = subprocess.check_output(['docker', 'exec', running['gateway'], 'openssl', 'x509', '-in',
                                   '/var/lib/modulinkr-web/tls/live/web-cert.pem', '-outform', 'PEM'], text=True)
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
    if f'TLS SHA-256 {digest}'.encode() not in output.splitlines():
        raise RuntimeError('compose_setup_certificate_mismatch')
    tls = ssl.create_default_context(cadata=pem)
    for path in ('/setup', '/api/setup'):
        client = HTTPSConnection(HOST, timeout=10, context=tls)
        try:
            client.request('GET', path)
            response = client.getresponse()
            body = response.read()
            if response.status != 200 or 'no-store' not in response.getheader('Cache-Control', ''):
                raise RuntimeError('compose_setup_unavailable')
            if path == '/setup':
                if b'id="root"' not in body or b'type="module"' not in body:
                    raise RuntimeError('compose_setup_page_invalid')
            else:
                status = json.loads(body)
                if status.get('platform') != 'container' or status['locale'] is not None or 'startupFailure' in status:
                    raise RuntimeError('compose_setup_state_invalid')
        finally:
            client.close()


if __name__ == '__main__':
    runner = Path(os.environ['RUNNER_TEMP'])
    if os.environ.get('GITHUB_ACTIONS') != 'true' or not (runner / 'material/test-catalog.pub').is_file():
        raise SystemExit('compose_integration_runner_required')
    with TemporaryDirectory(dir=runner) as temp:
        verify(install(Path(temp), runner / 'linux-installer/install.sh', Path(sys.argv[1])))
    print('compose_installer_https_and_setup_verified')
