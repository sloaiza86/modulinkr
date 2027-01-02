"""Prueba de pertenencia al mismo despliegue antes de usar la identidad del Gateway."""
import base64
from dataclasses import replace
import hashlib
from http.client import HTTPConnection, HTTPException
import math
import sqlite3
import socket
import ssl
import time
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from cloud_client import CloudClient, CloudError
import cloud_runtime
from cohosted_identity import PRIVATE_HOST
import mqttapi
import proxy_settings
import server_endpoint
import service_tls_trust

STATES = ('preparing', 'prepared', 'applying', 'applied', 'confirmed', 'cancelling', 'cancelled',
          'rolled_back', 'failed', 'recovery_required')
REASONS = ('invalid', 'unchanged', 'forbidden', 'unsupported', 'unavailable', 'certificate_invalid',
           'mismatch', 'pending', 'expired', 'rolled_back', 'recovery_required')


class AddressError(Exception):
    def __init__(self, reason, status=409):
        self.code = 'server_address_' + reason
        self.status = status
        super().__init__(self.code)


def reason(code, default='unavailable'):
    return next((name for name in REASONS if code == 'server_address_' + name), default)


def validate(result, operation):
    fields = {'request_id', 'previous', 'host', 'state', 'reason', 'expires_at', 'certificate_sha256', 'certificate_pem'}
    if (not isinstance(result, dict) or set(result) != fields
            or any(result[k] != operation[k] for k in ('request_id', 'previous', 'host'))
            or result['state'] not in STATES or type(result['expires_at']) not in (int, float)
            or not math.isfinite(result['expires_at'])):
        raise AddressError('mismatch')
    return result


def exchange(client, operation, action, bearer=None):
    body = dict(action=action, request_id=operation['request_id'])
    if action == 'prepare':
        body.update(previous=operation['previous'], host=operation['host'])
    result = client.request('POST', 'server-address', body=body, bearer=bearer, timeout=8)
    return validate(result, operation)


def public_leaf(result):
    pem = result['certificate_pem']
    if not isinstance(pem, str) or not pem.isascii() or len(pem) > 16384:
        raise AddressError('certificate_invalid')
    try:
        leaf, = service_tls_trust.pem_bundle(pem.encode(), strict=False)
        if leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            raise ValueError()
    except x509.ExtensionNotFound:
        pass
    except ValueError:
        raise AddressError('certificate_invalid') from None
    der = leaf.public_bytes(serialization.Encoding.DER)
    if hashlib.sha256(der).hexdigest() != result['certificate_sha256']:
        raise AddressError('mismatch')
    return der, leaf.public_bytes(serialization.Encoding.PEM).decode()


def check_tls(host, port, ca, expected, *, private=False, proxy=False):
    # Esta conexión no carga claves de cliente ni envía una petición HTTP al candidato.
    context = ssl.create_default_context(cafile=ca or None)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    target = PRIVATE_HOST if private else host
    tunnel = None
    settings = proxy_settings.load() if proxy and not private else None
    try:
        if settings and settings.applies_to(f'https://{host}:{port}'):
            tunnel = HTTPConnection(settings.host, settings.port, timeout=5)
            headers = {}
            if settings.credentials():
                token = base64.b64encode(':'.join(settings.credentials()).encode()).decode()
                headers['Proxy-Authorization'] = 'Basic ' + token
            tunnel.set_tunnel(host, port, headers)
            tunnel.connect()
            connection = tunnel.sock
        else:
            connection = socket.create_connection((target, port), timeout=5)
        with connection, context.wrap_socket(connection, server_hostname=host) as channel:
            if channel.getpeercert(binary_form=True) != expected:
                raise AddressError('mismatch')
    except ssl.SSLError:
        raise AddressError('certificate_invalid') from None
    except (OSError, HTTPException):
        raise AddressError('unavailable', 503) from None
    finally:
        if tunnel:
            tunnel.close()


def candidate(configuration, operation):
    return replace(configuration, url=server_endpoint.at_host(configuration.url, operation['host']),
                   approved_host=operation['host'], deployment_id=operation['deployment_id'])


def verify_target(configuration, identity, operation, result, *, applied=False):
    """Verifica el certificado de cada servicio y la operación por mTLS sin transferir la sesión."""
    der, pem = public_leaf(result)
    if operation.get('fingerprint', result['certificate_sha256']) != result['certificate_sha256']:
        raise AddressError('mismatch')
    host = operation['host']
    proposed = candidate(configuration, operation)
    proposed.require_trusted_origin()
    login = replace(identity, issuer=server_endpoint.at_host(identity.issuer, host))
    check_tls(host, urlsplit(proposed.url).port or 443, proposed.ca_file, der, proxy=True)
    check_tls(host, urlsplit(login.issuer).port or 443, login.ca_certificate, der, private=login.cohosted, proxy=True)
    paths = service_tls_trust.LocalPaths(server_endpoint.directory(), mqttapi.MQTT_DIRECTORY / 'gateway',
                                        mqttapi.MQTT_DIRECTORY / 'probe', host, operation['port'])
    check_tls(host, paths.mqtt_port, paths.gateway_mqtt / 'broker-ca.pem', der)
    if operation.get('external_port'):
        check_tls(host, operation['external_port'], proposed.ca_file, der)
    if not identity.cohosted and operation.get('mcp_port') and operation['mcp_port'] != (urlsplit(login.issuer).port or 443):
        check_tls(host, operation['mcp_port'], proposed.ca_file, der, proxy=True)
    uid = cloud_runtime.gateway_uid()
    client = CloudClient(proposed, pinned_leaf=pem)
    try:
        if client.identity['device_uid'] != uid:
            raise AddressError('mismatch')
        status = exchange(client, operation, 'status')
        if (status['state'] != result['state'] or status['certificate_sha256'] != result['certificate_sha256']
                or status['expires_at'] <= time.time()):
            raise AddressError('mismatch')
        if applied:
            health = client.request('GET', 'system/status', timeout=5)
            if not isinstance(health, dict) or health.get('connected') is not True or health.get('current') is not True:
                raise AddressError('unavailable', 503)
    finally:
        client.close()
    if applied:
        service_tls_trust._verify_current(proposed, login, uid, paths, result['certificate_sha256'],
                                          verify_gateway_mqtt=True)


def affected(operation, bearer):
    import netstatus
    incomplete = False
    try:
        from cellular_endpoint import affected_nodes
        nodes, incomplete = affected_nodes(netstatus.DB_PATH, operation['deployment_id'],
                                           operation['host'], operation['port'])
    except (ImportError, OSError, ValueError, RuntimeError, sqlite3.Error):
        nodes, incomplete = [], True
    clients = set()
    for service in ('database', 'mqtt', 'mcp'):
        try:
            status = cloud_runtime.request('GET', f'external-{service}/status', bearer=bearer, timeout=4)
            if service == 'mqtt' and status.get('available'):
                port = status['port']
                if type(port) is not int or not 1 <= port <= 65535:
                    raise ValueError()
                operation['external_port'] = port
            if service == 'mcp' and status.get('available') and status.get('resource'):
                resource = urlsplit(status['resource'])
                if resource.scheme == 'https' and resource.hostname == operation['previous']:
                    operation['mcp_port'] = resource.port or 443
            if not isinstance(status['clients'], list):
                raise ValueError()
            for item in status['clients']:
                name = item['name']
                if not isinstance(name, str) or not name.isprintable() or not 1 <= len(name.strip()) <= 128:
                    raise ValueError()
                clients.add(name.strip())
                if len(clients) > 64:
                    clients.remove(name.strip())
                    incomplete = True
                    break
        except (AttributeError, CloudError, OSError, KeyError, TypeError, ValueError):
            incomplete = True
    return dict(nodes=sorted(set(nodes)), clients=sorted(clients),
                incomplete=bool(incomplete or nodes and len(operation['host']) > 48))
