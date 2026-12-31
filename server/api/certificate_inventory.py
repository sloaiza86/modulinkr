"""Inventario de metadatos públicos de los certificados del despliegue."""
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
import stat
import time

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes
from cryptography.x509.oid import NameOID
from fastapi import APIRouter, Request

from .certificate_operation_routes import CONSUMER_ISSUER, EQUIPMENT_ISSUER, PUBLIC_TARGETS, deployment_is_exclusive, service_capabilities
from .certificate_policy import client_certificate_timing
from .context import principal, registry_context
from .equipment_authority import PURPOSES as EQUIPMENT_PURPOSES, certificate_publication
from .errors import ApiError
from .identities import authoritative_gateway, valid_uid
from .viewer_certificates import ViewerCertificateStore

router = APIRouter()
SERVER_KINDS = ('api_server', 'mqtt_server', 'mqtt_local_server', 'keycloak_server')
CLIENT_KINDS = ('gateway_api', 'gateway_mqtt', 'gateway_probe_mqtt', 'consumer_mqtt', 'supernode_mqtt')
SOURCE_KINDS = frozenset((*SERVER_KINDS, 'consumer_mqtt'))
MODES = frozenset(('modulinkr_private', 'organization', 'public_acme', 'local'))
MANUAL_INVENTORY_FILE = '/etc/modulinkr/certificate-inventory.json'
AUTO_INVENTORY_FILE = '/var/lib/modulinkr-certificate-inventory/manifest.json'
DEFAULT_LOCAL_SOURCES = {
    'mqtt_local_server': {'certificate': '/etc/mosquitto/modulinkr-local/server.pem', 'mode': 'local'},
    'consumer_mqtt': {'certificate': '/etc/modulinkr/mqtt-consumer/client.pem', 'mode': 'modulinkr_private'},
}
COMPOSE_TLS = Path('/etc/modulinkr/server-tls')
MAX_FILE_BYTES = 32768
OBSERVATION_MAX_AGE = 300
CERTIFICATE_START = b'-----BEGIN CERTIFICATE-----'
CERTIFICATE_END = b'-----END CERTIFICATE-----'


def load_sources(filename, deployment, *, owner=0):
    path = Path(filename)
    try:
        parent = path.parent.lstat()
        if not path.is_absolute() or not stat.S_ISDIR(parent.st_mode) or parent.st_uid != owner or parent.st_mode & 0o022:
            raise ValueError()
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, 'rb') as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != owner or info.st_mode & 0o022 or info.st_size > MAX_FILE_BYTES:
                raise ValueError()
            raw = source.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise ValueError()
        value = json.loads(raw)
        if (not isinstance(value, dict) or set(value) != {'deployment_id', 'sources'}
                or not valid_uid(value['deployment_id']) or not isinstance(value['sources'], dict)):
            raise ValueError()
        if value['deployment_id'] != deployment:
            return {}, 'certificate_inventory_scope_unavailable'
        for kind, item in value['sources'].items():
            base, observation = {'certificate', 'mode'}, {'observed_fingerprint', 'observed_at'}
            if (kind not in SOURCE_KINDS or not isinstance(item, dict) or set(item) - {'chain', 'authority'} not in (base, base | observation)
                    or (item['mode'] is not None and item['mode'] not in MODES)
                    or not isinstance(item['certificate'], str)
                    or not Path(item['certificate']).is_absolute()):
                raise ValueError()
            for field in ('chain', 'authority'):
                if field in item and (not isinstance(item[field], str) or not Path(item[field]).is_absolute()):
                    raise ValueError()
            if observation <= item.keys():
                fingerprint, timestamp = item['observed_fingerprint'], item['observed_at']
                if (not isinstance(fingerprint, str) or not re.fullmatch('[a-f0-9]{64}', fingerprint)
                        or type(timestamp) not in (int, float) or not math.isfinite(timestamp) or timestamp < 0):
                    raise ValueError()
        return value['sources'], None
    except FileNotFoundError:
        return {}, 'certificate_inventory_unconfigured'
    except (OSError, ValueError, TypeError):
        return {}, 'certificate_inventory_invalid'


@lru_cache(maxsize=128)
def parse_leaf(pem):
    if not isinstance(pem, (str, bytes)):
        raise ValueError()
    return x509.load_pem_x509_certificate(pem if isinstance(pem, bytes) else pem.encode())


def read_public_leaf(filename):
    path = Path(filename).resolve(strict=True)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb', buffering=0) as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or not 0 < info.st_size <= MAX_FILE_BYTES:
            raise ValueError()
        first = source.readline(128)
        if first.strip() != CERTIFICATE_START:
            raise ValueError()
        leaf = bytearray(first)
        remaining = MAX_FILE_BYTES - len(leaf)
        while remaining:
            line = source.readline(remaining)
            if not line:
                break
            leaf.extend(line)
            remaining -= len(line)
            if line.strip() == CERTIFICATE_END:
                return parse_leaf(bytes(leaf))
    raise ValueError()


def read_public_chain(filename):
    path = Path(filename).resolve(strict=True)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or not 0 < info.st_size <= MAX_FILE_BYTES:
            raise ValueError()
        raw = source.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES or not raw.startswith(CERTIFICATE_START):
        raise ValueError()
    return x509.load_pem_x509_certificates(raw)[:12]


def available_chain(path):
    if not path:
        return []
    try:
        return read_public_chain(path)
    except (OSError, ValueError, x509.DuplicateExtension):
        return []


def signed_by(certificate, issuer):
    try:
        certificate.verify_directly_issued_by(issuer)
        return True
    except (ValueError, TypeError, InvalidSignature, UnsupportedAlgorithm):
        return False


def describe_chain(certificates, issuers=()):
    if not certificates:
        return []
    leaf, *chain = certificates
    pool = [*chain, *issuers]
    ordered = [leaf]
    fingerprints = {leaf.fingerprint(hashes.SHA256())}
    while len(ordered) < 10 and not signed_by(ordered[-1], ordered[-1]):
        certificate = ordered[-1]
        issuer = next((item for item in pool if item.fingerprint(hashes.SHA256()) not in fingerprints
                       and signed_by(certificate, item)), None)
        if issuer is None:
            break
        ordered.append(issuer)
        fingerprints.add(issuer.fingerprint(hashes.SHA256()))
    return [dict(role='leaf' if index == 0 else 'root' if signed_by(item, item) else 'issuer',
                 fingerprint=item.fingerprint(hashes.SHA256()).hex(),
                 subject=item.subject.rfc4514_string()[:512], issuer=item.issuer.rfc4514_string()[:512],
                 not_before=item.not_valid_before_utc.timestamp(), not_after=item.not_valid_after_utc.timestamp())
            for index, item in enumerate(ordered)]


def source_chain(source, leaf):
    chain = available_chain(source.get('chain') or source['certificate'])
    if not chain or chain[0].fingerprint(hashes.SHA256()) != leaf.fingerprint(hashes.SHA256()):
        chain = [leaf]
    return describe_chain(chain, available_chain(source.get('authority')))


def registered_chain(pem, issuers):
    try:
        return describe_chain(x509.load_pem_x509_certificates(pem.encode() if isinstance(pem, str) else pem)[:12], issuers)
    except (TypeError, ValueError, x509.DuplicateExtension):
        return []


def source_leaf(source):
    if source is None:
        return None, 'certificate_source_unconfigured'
    try:
        return read_public_leaf(source['certificate']), None
    except FileNotFoundError:
        return None, 'certificate_not_installed'
    except (OSError, ValueError, x509.DuplicateExtension):
        return None, 'certificate_source_unavailable'


def entry(kind, *, uid=None, publisher=None, mode=None, state='not_installed', evidence='unknown',
          source='unknown', error=None, **details):
    metadata = dict(kind=kind, device_uid=uid, publisher_id=publisher, mode=mode, state=state, evidence=evidence,
                    source=source, issuer=None, fingerprint=None, not_before=None, not_after=None, renewal_at=None,
                    warning_at=None, critical_at=None, revoked_at=None, observed_at=None, request_id=None,
                    dns_names=[], ip_addresses=[], chain=[], error_code=error)
    metadata.update(details)
    return metadata


def leaf_details(leaf, now, *, revoked_at=None, automatic_renewal=False):
    begin = leaf.not_valid_before_utc.timestamp()
    end = leaf.not_valid_after_utc.timestamp()
    timing = client_certificate_timing(leaf)
    if not automatic_renewal:
        timing['renewal_at'] = None
    state = 'valid'
    if revoked_at is not None:
        state = 'revoked'
    elif now < begin:
        state = 'not_yet_valid'
    elif now >= end:
        state = 'expired'
    elif now >= timing['critical_at']:
        state = 'critical'
    elif now >= timing['warning_at']:
        state = 'expiring'
    issuer = leaf.issuer.get_attributes_for_oid(NameOID.COMMON_NAME)
    if not issuer:
        issuer = leaf.issuer.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
    name = ''.join(char for char in issuer[0].value if char.isprintable()).strip()[:128] if issuer else ''
    try:
        names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        dns = [name for name in names.get_values_for_type(x509.DNSName) if len(name) <= 253 and name.isprintable()][:16]
        ips = [str(address) for address in names.get_values_for_type(x509.IPAddress)][:16]
    except x509.ExtensionNotFound:
        dns, ips = [], []
    return dict(state=state, issuer=name or None, fingerprint=leaf.fingerprint(hashes.SHA256()).hex(),
                not_before=begin, not_after=end, revoked_at=revoked_at, dns_names=dns, ip_addresses=ips, **timing)


def source_evidence(source, fingerprint, now):
    at = source.get('observed_at')
    if source.get('observed_fingerprint') == fingerprint and at is not None and 0 <= now - at <= OBSERVATION_MAX_AGE:
        return 'observed', at
    return 'installed', None


def server_entries(sources, source_error, now):
    result = []
    for kind in SERVER_KINDS:
        source = sources.get(kind)
        leaf, code = source_leaf(source)
        if leaf is None:
            result.append(entry(kind, mode=source['mode'] if source else None,
                                state='not_installed' if code == 'certificate_not_installed' else 'unavailable',
                                error=source_error if source is None and source_error else code))
        else:
            try:
                details = leaf_details(leaf, now)
                details['chain'] = source_chain(source, leaf)
                evidence, observed_at = source_evidence(source, details['fingerprint'], now)
                result.append(entry(kind, mode=source['mode'], evidence=evidence, source='vm_public_leaf',
                                    observed_at=observed_at, **details))
            except (ValueError, TypeError, x509.DuplicateExtension):
                result.append(entry(kind, mode=source['mode'], state='unavailable', error='certificate_source_unavailable'))
    return result


def client_entries(connection, gateway, now, consumer_leaf, consumer_source, issuers=(), *, settings=None):
    consumer_fingerprint = consumer_leaf.fingerprint(hashes.SHA256()).hex() if consumer_leaf else ''
    observed = (gateway.fingerprint, consumer_fingerprint)
    rows = connection.execute('''WITH selected AS (
            SELECT c.*, r.observed_at AS mqtt_renewal_observed_at, ROW_NUMBER() OVER (PARTITION BY c.purpose,c.device_uid
                ORDER BY (c.fingerprint IN (?,?)) DESC,c.rowid DESC) AS rank
            FROM certificates c LEFT JOIN mqtt_supernode_renewals r ON r.candidate_fingerprint=c.fingerprint
            WHERE c.deployment_id=? AND c.purpose IN (?,?,?,?,?) AND (r.request_id IS NULL OR r.observed_at IS NOT NULL))
        SELECT * FROM selected WHERE rank=1''', (*observed, gateway.deployment_id, *CLIENT_KINDS)).fetchall()
    bindings = {(row['purpose'], row['device_uid']): row['publisher_id'] for row in connection.execute(
        'SELECT purpose,device_uid,publisher_id FROM mqtt_bindings WHERE deployment_id=?', (gateway.deployment_id,))}
    slots = {('gateway_api', gateway.device_uid), ('gateway_mqtt', gateway.device_uid),
             ('gateway_probe_mqtt', gateway.device_uid), ('consumer_mqtt', gateway.deployment_id)}
    slots.update((kind, uid) for kind, uid in bindings if kind in CLIENT_KINDS)
    selected = {(row['purpose'], row['device_uid']): row for row in rows}
    slots.update(selected)
    result = []
    for kind, uid in sorted(slots):
        publisher = bindings.get((kind, uid))
        row = selected.get((kind, uid))
        if row is None:
            result.append(entry(kind, uid=uid, publisher=publisher, mode='modulinkr_private'))
            continue
        evidence, source, observed_at = 'issued', 'registry', None
        if row['fingerprint'] == gateway.fingerprint and kind == 'gateway_api':
            evidence, source, observed_at = 'observed', 'gateway_mtls', now
        elif row['fingerprint'] == consumer_fingerprint and kind == 'consumer_mqtt' and uid == gateway.deployment_id:
            evidence, observed_at = source_evidence(consumer_source, consumer_fingerprint, now)
            source = 'vm_public_leaf'
        elif kind == 'supernode_mqtt' and row['mqtt_renewal_observed_at'] is not None:
            evidence, source, observed_at = 'observed', 'supernode_mqtt_session', row['mqtt_renewal_observed_at']
        try:
            details = leaf_details(parse_leaf(row['certificate']), now, revoked_at=row['revoked_at'], automatic_renewal=True)
            if details['fingerprint'] != row['fingerprint']:
                raise ValueError()
            chain_issuers = issuers
            if settings is not None and kind in EQUIPMENT_PURPOSES:
                try:
                    _, publication = certificate_publication(settings, row['certificate'])
                    anchor = parse_leaf(publication.get('issuer_root'))
                    chain_issuers = [*issuers, anchor]
                except (AttributeError, OSError, ValueError):
                    pass
            details['chain'] = registered_chain(row['certificate'], chain_issuers)
            result.append(entry(kind, uid=uid, publisher=publisher, mode='modulinkr_private',
                                evidence=evidence, source=source, observed_at=observed_at, **details))
        except (ValueError, TypeError, x509.DuplicateExtension):
            result.append(entry(kind, uid=uid, publisher=publisher, mode='modulinkr_private',
                                state='unavailable', source='registry', error='certificate_registry_leaf_invalid'))
    return result


def viewer_policy(loader, gateway, authoritative):
    try:
        policy = loader()
        if authoritative and policy.deployment_id == gateway.deployment_id:
            return dict(state='available', mode=policy.mode)
    except ApiError as error:
        if error.detail == 'viewer_certificate_policy_required':
            return dict(state='unconfigured', mode=None)
    return dict(state='unavailable', mode=None)


def viewer_entry(registry, gateway, now, policy):
    current = ViewerCertificateStore(registry).latest(gateway)
    if current is None:
        return entry('viewer_https', uid=gateway.device_uid, mode=policy['mode'],
                     state='unavailable', error='viewer_certificate_installation_unknown')
    uid, mode, identifier = gateway.device_uid, current['mode'], current['request_id']
    if current['state'] != 'issued':
        error = current['error_code']
        return entry('viewer_https', uid=uid, mode=mode, request_id=identifier, evidence='requested',
                     source='viewer_request', state='unavailable' if error else 'not_installed',
                     dns_names=current['dns_names'], ip_addresses=current['ip_addresses'], error=error)
    with registry.connection() as connection:
        row = connection.execute('''SELECT certificate FROM viewer_certificate_requests
            WHERE request_id=? AND gateway_uid=? AND deployment_id=?''', (identifier, uid, gateway.deployment_id)).fetchone()
    try:
        details = leaf_details(parse_leaf(row['certificate'] if row else None), now)
        if details['fingerprint'] != current['fingerprint']:
            raise ValueError()
        return entry('viewer_https', uid=uid, mode=mode, request_id=identifier,
                     evidence='issued', source='viewer_request', **details)
    except (ValueError, TypeError, x509.DuplicateExtension):
        return entry('viewer_https', uid=uid, mode=mode, request_id=identifier, source='viewer_request',
                     state='unavailable', error='certificate_registry_leaf_invalid')


def deployment_local_sources():
    result = dict(DEFAULT_LOCAL_SOURCES)
    if os.environ.get('MODULINKR_SERVER_PLATFORM') == 'compose':
        shared = COMPOSE_TLS / 'server.pem'
        mode = 'public_acme' if (COMPOSE_TLS / 'acme-host').is_file() else None
        for kind in ('api_server', 'mqtt_server', 'keycloak_server'):
            result[kind] = dict(certificate=str(shared), authority=str(COMPOSE_TLS / 'service-ca.pem'), mode=mode)
        result['mqtt_local_server'] = dict(certificate='/var/lib/modulinkr/broker/local/server.pem', mode='local')
    return result


@router.get('/certificates')
def certificate_inventory(request: Request):
    gateway = principal()
    gateway.require('data.read')
    registry = registry_context.get()
    now = time.time()
    manifest = request.app.state.settings.certificate_inventory_file
    sources, source_error = load_sources(manifest, gateway.deployment_id)
    if manifest == MANUAL_INVENTORY_FILE and source_error == 'certificate_inventory_unconfigured':
        sources, source_error = load_sources(AUTO_INVENTORY_FILE, gateway.deployment_id)
    with registry.connection() as connection:
        local_scope = deployment_is_exclusive(connection, gateway, now)
        if source_error in (None, 'certificate_inventory_unconfigured'):
            if local_scope:
                sources = {**deployment_local_sources(), **sources}
        consumer_source = sources.get('consumer_mqtt')
        consumer_leaf, _ = source_leaf(consumer_source)
        root = Path(request.app.state.settings.ca_root)
        issuers = available_chain(root)
        issuers.extend(available_chain(root.parent / 'consumer-issuer/certificate.pem'))
        clients = client_entries(connection, gateway, now, consumer_leaf, consumer_source, issuers,
                                 settings=request.app.state.settings)
        authoritative = authoritative_gateway(connection, gateway)
    policy = viewer_policy(request.app.state.viewer_policy_loader, gateway, authoritative)
    servers = server_entries(sources, source_error, now)
    authorities = []
    if local_scope and request.app.state.user_management is not None:
        available, modes, current_modes, authority_details = service_capabilities()
        if isinstance(authority_details, dict):
            for identifier in (CONSUMER_ISSUER, EQUIPMENT_ISSUER):
                detail = authority_details.get(identifier)
                if isinstance(detail, dict) and detail.get('fingerprint') == available.get(identifier):
                    authorities.append(entry(identifier, evidence='installed', source='vm_public_leaf', **detail))
                    if identifier == CONSUMER_ISSUER and len(detail['chain']) > 1:
                        for row in clients:
                            chain = row['chain']
                            if (row['kind'] == 'consumer_mqtt' and chain and chain[-1]['role'] == 'issuer'
                                    and chain[-1]['fingerprint'] == detail['fingerprint']):
                                row['chain'] = [*chain, *detail['chain'][1:]]
        for row in (*servers, *clients, *authorities):
            identifier = row['kind']
            if row['fingerprint'] and row['fingerprint'] == available.get(identifier):
                row['renew_available'] = True
                row['issuer_modes'] = modes.get(identifier, []) if isinstance(modes, dict) else []
                if isinstance(current_modes, dict) and current_modes.get(identifier) in ('local', 'modulinkr_private',
                                                                                        'organization_manual', 'public_acme'):
                    row['mode'] = current_modes[identifier]
                if identifier in PUBLIC_TARGETS:
                    row['renewal_group'] = 'shared_public'
    viewer = viewer_entry(registry, gateway, now, policy)
    revocation_available = bool(getattr(request.app.state, 'certificate_revocation_available', False)
                                and request.app.state.user_management is not None)
    return dict(deployment_id=gateway.deployment_id, measured_at=now, viewer_policy=policy,
                revocation_available=revocation_available, certificates=[*servers, *clients, *authorities, viewer])
