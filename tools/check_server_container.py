"""Comprueba el alta del Servidor en un ejecutor Linux desechable."""

import json
from pathlib import Path
from secrets import token_urlsafe
import ssl
import subprocess
from tempfile import TemporaryDirectory
from threading import Event

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import paho.mqtt.client as mqtt

from build_install_bundle import build, sign
from cloud_client import CloudClient, CloudSettings
from cloud_identity import activate_certificate, create_request
from identity_session import IdentitySettings
from mqtt_identity import ensure_identity
from setup_bundle import load_bundle, remote_program
from setup_deployment import _verify_login


def install(workspace, uid, account):
    signer = Ed25519PrivateKey.generate()
    private_key = workspace / 'candidate.key'
    private_key.write_bytes(signer.private_bytes(serialization.Encoding.PEM,
                            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    private_key.chmod(0o600)
    public_key = workspace / 'candidate.pub'
    public_key.write_bytes(signer.public_key().public_bytes(serialization.Encoding.PEM,
                           serialization.PublicFormat.SubjectPublicKeyInfo))
    bundle = workspace / 'server-install.tar.gz'
    build(bundle, (Path(__file__).resolve().parents[1] / 'VERSION').read_text().strip())
    sign(bundle, private_key, workspace / 'server-install.sig')
    archive = load_bundle(workspace, public_key)
    gateway = workspace / 'gateway'
    request = create_request(gateway, uid)
    configuration = {**account, 'mode': 'container', 'host': '127.0.0.1',
                     'gateway_origin': 'https://127.0.0.1:8443',
                     'uid': uid, 'csr': Path(request['csr_file']).read_text()}
    program = remote_program(archive, configuration)
    result = subprocess.run(['sudo', '-n', 'env', 'MODULINKR_SERVER_BIND=127.0.0.1', 'python3', '-I', '-'],
                            input=program, stdout=subprocess.PIPE, check=True, timeout=2400)
    return gateway, json.loads(result.stdout)


def verify_mqtt(gateway, uid, api_settings):
    certificates = gateway / 'mqtt'
    endpoint = ensure_identity(api_settings, uid, certificates, 'gateway_mqtt')['broker']
    context = ssl.create_default_context(cafile=str(certificates / 'broker-ca.pem'))
    context.verify_flags |= ssl.VERIFY_X509_STRICT
    context.load_cert_chain(certificates / 'client.pem', certificates / 'client.key')
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='deployment-candidate-' + uid)
    client.tls_set_context(context)
    reply = Event()
    accepted = []

    def on_connect(_client, _userdata, _flags, reason, _properties):
        accepted.append(not reason.is_failure)
        reply.set()

    client.on_connect = on_connect
    client.connect(endpoint['host'], endpoint['port'], keepalive=12)
    client.loop_start()
    try:
        if not reply.wait(10) or accepted != [True]:
            raise RuntimeError('candidate_mqtt_connection_failed')
    finally:
        client.disconnect()
        client.loop_stop()


def main():
    uid = '02a003000001'
    account = {'admin': 'candidateadmin', 'password': token_urlsafe(32)}
    with TemporaryDirectory(prefix='modulinkr-candidate-') as temporary:
        gateway, profile = install(Path(temporary), uid, account)
        certificate = gateway / 'candidate-client.pem'
        issuer = gateway / 'candidate-issuer.pem'
        server_ca = gateway / 'candidate-server-ca.pem'
        certificate.write_text(profile['client_certificate'])
        issuer.write_text(profile['issuer_root'])
        server_ca.write_text(profile['server_ca'])
        activate_certificate(gateway, uid, certificate, issuer, server_ca)

        api_settings = CloudSettings(profile['api'], str(gateway / 'client.pem'), str(gateway / 'client.key'),
                                     str(gateway / 'server-ca.pem'), profile['api'])
        client = CloudClient(api_settings)
        try:
            if client.request('GET', 'system/status', timeout=12)['connected'] is not True:
                raise RuntimeError('candidate_api_database_unreachable')
        finally:
            client.close()
        print('server_api_mtls_and_postgresql_verified', flush=True)

        identity = IdentitySettings(**{**profile['identity'], 'ca_certificate': api_settings.ca_file})
        _verify_login(identity, account)
        print('keycloak_initial_account_verified', flush=True)

        verify_mqtt(gateway, uid, api_settings)
        print('mqtt_mtls_connack_verified', flush=True)


if __name__ == '__main__':
    main()
