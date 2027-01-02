"""Prepara la confianza TLS del Servidor mientras continúa la conexión vigente."""

import asyncio
from contextlib import ExitStack
from dataclasses import dataclass, replace
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import ssl
import stat
import time
from urllib.parse import urlsplit, urlunsplit

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
import httpx
from cohosted_identity import PrivateTransport

from cloud_client import CloudClient, CloudError, IDENTITY_DIRECTORY, certificate_identity, tls_peer_fingerprint
from cloud_identity import private_directory, write_atomic
from cloud_renewal import read_state, renewal_lock, save_state
import cloud_runtime
import server_endpoint
import netstatus
from mqtt_identity import MQTT_DIRECTORY, PUBLIC_TRUST_OBSERVATION, PUBLIC_TRUST_STATE, tls_probe
import proxy_settings

LOG = logging.getLogger('modulinkr.service_tls')
PLAN_PATH = 'certificates/public-trust-transition'
PROBE_PATH = '/modulinkr-tls-probe'
DIGEST = re.compile('[a-f0-9]{64}')
REQUEST_ID = re.compile('[a-f0-9]{32}')
MAX_BUNDLE = 10240
POLL_SECONDS = 15


def sha256(value):
    return hashlib.sha256(value).hexdigest()


def _known_digest(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def pem_bundle(contents, *, strict=True):
    if not isinstance(contents, bytes) or not 0 < len(contents) <= MAX_BUNDLE:
        raise ValueError('service_tls_bundle_invalid')
    try:
        certificates = x509.load_pem_x509_certificates(contents)
        if contents.count(b'-----BEGIN ') != len(certificates) or contents.count(b'-----END ') != len(certificates):
            raise ValueError()
        canonical = b''.join(certificate.public_bytes(serialization.Encoding.PEM) for certificate in certificates)
        if strict and canonical != contents:
            raise ValueError()
    except ValueError as error:
        raise ValueError('service_tls_bundle_invalid') from error
    return certificates


def _fingerprints(certificates):
    return {certificate.fingerprint(hashes.SHA256()).hex() for certificate in certificates}


@dataclass(frozen=True)
class Transition:
    request_id: str
    old_leaf: str
    new_leaf: str
    root: str
    bundle_fingerprint: str
    bundle: bytes
    new_root: bytes
    old_roots: frozenset[str]
    port: int

    @classmethod
    def load(cls, info, uid, observed):
        if (not isinstance(info, dict) or info.get('state') not in ('staging', 'verified')
                or info.get('deployment_id') != uid):
            raise ValueError('service_tls_plan_invalid')
        public = ('expected_fingerprint', 'candidate_fingerprint', 'next_root_fingerprint', 'bundle_fingerprint')
        if not _known_digest(REQUEST_ID, info.get('request_id')) or not all(_known_digest(DIGEST, info.get(name)) for name in public):
            raise ValueError('service_tls_plan_invalid')
        old, new, root, bundle_fingerprint = (info[name] for name in public)
        port, end = info.get('probe_port'), info.get('expires_at')
        if (observed != old or old == new or type(port) is not int or not 1024 <= port <= 65535
                or type(end) not in (int, float) or not math.isfinite(end) or end <= time.time()):
            raise ValueError('service_tls_plan_invalid')
        if not all(isinstance(info.get(name), str) and info[name].isascii() for name in ('old_ca', 'next_ca')):
            raise ValueError('service_tls_bundle_invalid')
        previous, candidate = (info[name].encode() for name in ('old_ca', 'next_ca'))
        bundle = previous + candidate
        previous_roots = _fingerprints(pem_bundle(previous))
        upcoming = pem_bundle(candidate)
        if len(upcoming) != 1 or _fingerprints(upcoming) != {root} or root in previous_roots:
            raise ValueError('service_tls_root_invalid')
        try:
            added = upcoming[0]
            added.verify_directly_issued_by(added)
            if (not added.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
                    or not added.not_valid_before_utc.timestamp() <= time.time() < added.not_valid_after_utc.timestamp()):
                raise ValueError()
        except (ValueError, TypeError, InvalidSignature, UnsupportedAlgorithm, x509.ExtensionNotFound) as error:
            raise ValueError('service_tls_root_invalid') from error
        if len(bundle) > MAX_BUNDLE or sha256(bundle) != bundle_fingerprint:
            raise ValueError('service_tls_bundle_invalid')
        return cls(info['request_id'], old, new, root, bundle_fingerprint, bundle, candidate, frozenset(previous_roots), port)

    def ack(self):
        return dict(request_id=self.request_id, candidate_fingerprint=self.new_leaf,
                    next_root_fingerprint=self.root, bundle_fingerprint=self.bundle_fingerprint)


@dataclass(frozen=True)
class LocalPaths:
    api: Path
    gateway_mqtt: Path
    probe_mqtt: Path
    host: str
    mqtt_port: int

    @property
    def roles(self):
        return self.gateway_mqtt, self.probe_mqtt


def _local_paths(configuration, identity, probe_port=None):
    api = private_directory(IDENTITY_DIRECTORY)
    api_root = api / 'server-ca.pem'
    parsed = urlsplit(configuration.base_url())
    login = urlsplit(identity.issuer)
    if (Path(configuration.ca_file) != api_root or Path(identity.ca_certificate or '') != api_root
            or parsed.hostname != login.hostname or probe_port in (parsed.port or 443, login.port or 443)):
        raise ValueError('service_tls_scope_unavailable')
    mqtt = server_endpoint.read(api).get('active') or json.loads(_read_public(MQTT_DIRECTORY / 'connection.json'))
    if not isinstance(mqtt, dict):
        raise ValueError('service_tls_scope_unavailable')
    host, port = mqtt.get('host'), mqtt.get('port')
    if (not isinstance(host, str) or host.lower() != parsed.hostname or type(port) is not int
            or not 1 <= port <= 65535 or port == probe_port):
        raise ValueError('service_tls_scope_unavailable')
    configured_ca = os.environ.get('MODULINKR_MQTT_CAFILE')
    if configured_ca and Path(configured_ca) != MQTT_DIRECTORY / 'gateway/broker-ca.pem':
        raise ValueError('service_tls_scope_unavailable')
    return LocalPaths(api, private_directory(MQTT_DIRECTORY / 'gateway'), private_directory(MQTT_DIRECTORY / 'probe'), host, port)


def _read_public(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022:
            raise ValueError('service_tls_bundle_permissions_invalid')
        contents = stream.read(MAX_BUNDLE + 1)
    if not contents or len(contents) > MAX_BUNDLE:
        raise ValueError('service_tls_bundle_invalid')
    return contents


def _sync_directory(directory):
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _probe_candidate(configuration, uid, paths, transition):
    anchor = paths.api / 'public-trust-canary.pem'
    parsed = urlsplit(configuration.base_url())
    # Solo el puerto anunciado puede variar. El host, la identidad local y la finalidad de la consulta ya son conocidos.
    hostname = f'[{parsed.hostname}]' if ':' in parsed.hostname else parsed.hostname
    url = urlunsplit(('https', f'{hostname}:{transition.port}', PROBE_PATH, '', ''))
    write_atomic(anchor, transition.new_root, mode=0o600)
    try:
        client = CloudClient(replace(configuration, ca_file=str(anchor), url=url.removesuffix(PROBE_PATH)))
        try:
            if client.identity['device_uid'] != uid:
                raise ValueError('service_tls_scope_unavailable')
            with client.session.stream('HEAD', url, timeout=8) as response:
                if response.status_code != 204 or tls_peer_fingerprint(response) != transition.new_leaf:
                    raise ValueError('service_tls_candidate_unverified')
        finally:
            client.close()
    finally:
        anchor.unlink(missing_ok=True)


def _preflight(paths, transition, recorded):
    files = (paths.api / 'server-ca.pem', *(role / 'broker-ca.pem' for role in paths.roles))
    for filename in files:
        if filename == paths.probe_mqtt / 'broker-ca.pem' and not filename.exists() and not filename.is_symlink():
            if not (paths.probe_mqtt / 'client.pem').exists():
                continue
        contents = _read_public(filename)
        effective = _fingerprints(pem_bundle(contents, strict=False))
        if not transition.old_roots <= effective:
            raise ValueError('service_tls_scope_unavailable')
        if effective <= transition.old_roots | {transition.root}:
            continue
        previous_root = recorded.get('next_root_fingerprint')
        previous = (transition.old_leaf in (recorded.get('expected_fingerprint'), recorded.get('candidate_fingerprint'))
                    or recorded.get('confirmed_at') and _known_digest(DIGEST, previous_root)
                    and previous_root in transition.old_roots)
        known_bundles = [recorded.get('bundle_fingerprint')]
        if recorded.get('published') is False and recorded.get('expected_fingerprint') == transition.old_leaf:
            known_bundles.append(recorded.get('replacing_bundle_fingerprint'))
        if not previous or sha256(contents) not in known_bundles:
            raise ValueError('service_tls_scope_unavailable')
    return files


def _receipt(paths, transition, *, published, acknowledged):
    return dict(**transition.ack(), expected_fingerprint=transition.old_leaf, host=paths.host, port=paths.mqtt_port,
                published=published, acknowledged=acknowledged)


def _publish(paths, transition, files, recorded):
    state = paths.api / PUBLIC_TRUST_STATE
    entry = _receipt(paths, transition, published=False, acknowledged=False)
    replaced = recorded.get('bundle_fingerprint')
    if recorded.get('published') is False and recorded.get('expected_fingerprint') == transition.old_leaf:
        replaced = recorded.get('replacing_bundle_fingerprint')
    entry['replacing_bundle_fingerprint'] = replaced
    save_state(state, entry)
    _sync_directory(state.parent)
    for path in files:
        write_atomic(path, transition.bundle, mode=0o600)
        _sync_directory(path.parent)
    if any(sha256(_read_public(path)) != transition.bundle_fingerprint for path in files):
        raise ValueError('service_tls_persistence_unverified')
    save_state(state, dict(entry, published=True))
    _sync_directory(state.parent)


def _verify_current(configuration, identity, uid, paths, expected_leaf, *, verify_gateway_mqtt=False):
    client = CloudClient(configuration)
    try:
        result, peer = client.request('GET', 'identity', timeout=5, observe_peer=True)
        if (peer != expected_leaf or not isinstance(result, dict)
                or result.get('device_uid') != uid or result.get('purpose') != 'gateway_api'
                or result.get('fingerprint') != client.identity['fingerprint']):
            raise ValueError('service_tls_active_unverified')
    finally:
        client.close()
    context = ssl.create_default_context(cafile=identity.ca_certificate)
    transport = PrivateTransport(identity.issuer, context) if getattr(identity, 'cohosted', False) else None
    proxy = None if transport else proxy_settings.load().httpx_proxy(identity.issuer)
    with httpx.Client(verify=context, timeout=5, trust_env=False, transport=transport,
                      follow_redirects=False, proxy=proxy) as session:
        with session.stream('GET', identity.issuer + '/.well-known/openid-configuration') as response:
            if response.status_code != 200 or tls_peer_fingerprint(response) != expected_leaf:
                raise ValueError('service_tls_keycloak_unverified')
            content = bytearray()
            for data in response.iter_bytes():
                content.extend(data)
                if len(content) > 32768:
                    raise ValueError('service_tls_keycloak_unverified')
            discovery = json.loads(content)
            if not isinstance(discovery, dict) or discovery.get('issuer') != identity.issuer:
                raise ValueError('service_tls_keycloak_unverified')
    if verify_gateway_mqtt:
        _verify_mqtt(configuration, uid, paths, paths.gateway_mqtt, 'gateway_mqtt', expected_leaf)
    if (paths.probe_mqtt / 'client.pem').is_file():
        _verify_mqtt(configuration, uid, paths, paths.probe_mqtt, 'gateway_probe_mqtt', expected_leaf)


def _verify_mqtt(configuration, uid, paths, role, purpose, expected_leaf):
    settings = replace(configuration, certificate=str(role / 'client.pem'),
                       key=str(role / 'client.key'), ca_file=str(role / 'broker-ca.pem'))
    if certificate_identity(settings, purpose=purpose)['device_uid'] != uid:
        raise ValueError('service_tls_scope_unavailable')
    if tls_probe(paths.host, paths.mqtt_port, settings) != expected_leaf:
        raise ValueError('service_tls_mqtt_unverified')

def _publisher_ready(paths, transition):
    observation = read_state(paths.gateway_mqtt / PUBLIC_TRUST_OBSERVATION)
    expected = (transition.request_id, paths.host, paths.mqtt_port, transition.bundle_fingerprint, transition.old_leaf)
    observed = tuple(observation.get(field) for field in ('request_id', 'host', 'port', 'bundle_fingerprint', 'peer_fingerprint'))
    return (observed == expected
            and netstatus.gateway_link_state().get('mqtt_connected') is True)


def _confirm_final(configuration, identity, uid, peer):
    state = IDENTITY_DIRECTORY / PUBLIC_TRUST_STATE
    recorded = read_state(state)
    expected = recorded.get('candidate_fingerprint')
    if (recorded.get('acknowledged') is not True or recorded.get('confirmed_at')
            or not _known_digest(DIGEST, expected) or expected != peer):
        return
    paths = _local_paths(configuration, identity)
    if (paths.host, paths.mqtt_port) != (recorded.get('host'), recorded.get('port')):
        raise ValueError('service_tls_scope_unavailable')
    with ExitStack() as locks:
        for directory in (paths.api, *paths.roles):
            if not locks.enter_context(renewal_lock(directory)):
                return
        files = (paths.api / 'server-ca.pem', *(role / 'broker-ca.pem' for role in paths.roles))
        if any(sha256(_read_public(path)) != recorded.get('bundle_fingerprint') for path in files):
            raise ValueError('service_tls_persistence_unverified')
        _verify_current(configuration, identity, uid, paths, expected, verify_gateway_mqtt=True)
        save_state(state, dict(recorded, confirmed_at=time.time()))
        _sync_directory(paths.api)
    LOG.info('event=service_tls.transition_confirmed')


def run_once(identity):
    configuration = cloud_runtime.settings()
    if not configuration.url or identity is None or server_endpoint.read(IDENTITY_DIRECTORY).get('operation'):
        return
    configuration.require_trusted_origin()
    uid = cloud_runtime.gateway_uid()
    client = CloudClient(configuration)
    try:
        if client.identity['device_uid'] != uid:
            raise ValueError('service_tls_scope_unavailable')
        info, peer = client.request('GET', PLAN_PATH, observe_peer=True, timeout=5)
    finally:
        client.close()
    if info == {'state': 'idle'}:
        _confirm_final(configuration, identity, uid, peer)
        return
    transition = Transition.load(info, uid, peer)
    paths = _local_paths(configuration, identity, transition.port)
    with ExitStack() as locks:
        for directory in (paths.api, *paths.roles):
            if not locks.enter_context(renewal_lock(directory)):
                return
        recorded = read_state(paths.api / PUBLIC_TRUST_STATE)
        files = _preflight(paths, transition, recorded)
        previous = {key: recorded.get(key) for key in transition.ack()}
        installed = (previous == transition.ack() and recorded.get('published') is True and
                     all(path.is_file() and sha256(_read_public(path)) == transition.bundle_fingerprint for path in files))
        if not installed:
            _probe_candidate(configuration, uid, paths, transition)
            _publish(paths, transition, files, recorded)
        elif recorded.get('acknowledged') is True:
            return
        if not _publisher_ready(paths, transition):
            return
        for directory in {path.parent for path in files}:
            _sync_directory(directory)
        if installed:
            _probe_candidate(configuration, uid, paths, transition)
        _verify_current(configuration, identity, uid, paths, transition.old_leaf)
        client = CloudClient(configuration)
        try:
            reply, current_peer = client.request('POST', PLAN_PATH + '/ack', body=transition.ack(),
                                                 timeout=5, observe_peer=True)
            if (current_peer != transition.old_leaf or not isinstance(reply, dict) or reply.get('state') != 'staged'
                    or reply.get('request_id') != transition.request_id
                    or reply.get('client_fingerprint') != client.identity['fingerprint']):
                raise ValueError('service_tls_ack_unverified')
        finally:
            client.close()
        save_state(paths.api / PUBLIC_TRUST_STATE, _receipt(paths, transition, published=True, acknowledged=True))
        _sync_directory(paths.api)


async def watch(identity):
    while True:
        try:
            await asyncio.to_thread(run_once, identity())
        except CloudError as error:
            if error.status not in (404, 503):
                LOG.warning('event=service_tls.transition_failed code=%s', error.code)
        except (OSError, ValueError, httpx.HTTPError):
            LOG.warning('event=service_tls.transition_failed')
        await asyncio.sleep(POLL_SECONDS)
