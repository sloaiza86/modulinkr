"""Publica el inventario de certificados y coordina operaciones autorizadas."""
from contextlib import contextmanager
import hashlib
from itertools import islice
import logging
import math
import os
from pathlib import Path
import re
import sqlite3
import time
from types import SimpleNamespace
from uuid import uuid4

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from certificate_timing import local_certificates
from cloud_client import CloudError
from cloud_identity import local_uid, private_directory
import cloud_renewal
import cloud_runtime
from keycloak_auth import AuthenticationError
import mqtt_identity
import netstatus
import viewer_identity
import viewer_renewal
from sqlite_contention import gateway_connect


router = APIRouter(prefix='/api/certificates', tags=['certificates'])
LOG = logging.getLogger('modulinkr.web.certificates')
UUID = re.compile('[0-9a-f]{32}')
FINGERPRINT = re.compile('[0-9a-f]{64}')
UID = re.compile('[0-9a-f]{12}')
ERROR_CODE = re.compile('[a-z][a-z0-9_]{0,95}')
CURRENT = frozenset(('active', 'expiring', 'critical'))
STATES = CURRENT | {'expired', 'not_yet_valid', 'not_installed', 'unavailable', 'revoked', 'unknown'}
DATES = ('not_before', 'not_after', 'renewal_at', 'warning_at', 'critical_at', 'revoked_at', 'observed_at')
LOCAL = {
    'viewer_https': ('viewer', 'viewer_out_of_band'),
    'gateway_api': ('api', 'gateway_api_admin'),
    'gateway_mqtt': ('mqtt', 'gateway_mqtt_reenroll'),
    'gateway_probe_mqtt': ('mqtt', 'gateway_mqtt_reenroll'),
}
REMOTE = {
    'api_server': ('api', 'vm', 'external_issuer'),
    'mqtt_server': ('mqtt', 'vm', 'external_issuer'),
    'mqtt_local_server': ('mqtt', 'vm', 'external_issuer'),
    'keycloak_server': ('identity', 'vm', 'external_issuer'),
    'consumer_mqtt': ('mqtt', 'vm', 'mqtt_consumer_admin'),
    'consumer_mqtt_issuer': ('mqtt', 'vm', 'external_issuer'),
    'equipment_mqtt_issuer': ('mqtt', 'vm', 'external_issuer'),
    'supernode_mqtt': ('mqtt', 'node', 'supernode_usb'),
}
BROKER_DIRECTORIES = {'gateway_mqtt': 'gateway', 'gateway_probe_mqtt': 'probe'}
SERVER_MANAGED = frozenset(('api_server', 'mqtt_server', 'mqtt_local_server', 'keycloak_server', 'consumer_mqtt', 'consumer_mqtt_issuer', 'equipment_mqtt_issuer'))
PUBLIC_TLS_TARGETS = frozenset(('api_server', 'mqtt_server', 'keycloak_server'))
PUBLIC_TRUST_PENDING = 'certificate_service_trust_destinations_unverified'
SERVER_OPERATIONS = 'certificates/service-operations'
SERVER_WORKER_STATES = frozenset(('requested', 'running', 'staged', 'validated', 'installing', 'completed', 'failed', 'awaiting_certificate'))
FIELDS = ('request_id', 'certificate_id', 'action', 'state', 'requested_at', 'updated_at', 'reason', 'mode',
          'candidate_fingerprint', 'retry_at', 'trust_fingerprint')
LEASE_SECONDS = 180
VIEWER_RETRY_SECONDS = {
    'viewer_issuance_pending': 5,
    'viewer_identity_busy': 5,
    'viewer_certificate_request_in_progress': 5,
    'viewer_organization_certificate_pending': 60,
}


class OperationRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    request_id: str = Field(pattern='^[0-9a-f]{32}$')
    certificate_id: str = Field(pattern='^[a-z][a-z0-9_:]{0,95}$')
    action: str = Field(pattern='^(stage_viewer|renew|enroll|revoke)$')
    expected_fingerprint: str | None = Field(pattern='^[0-9a-f]{64}$')
    mode: str | None = Field(default=None, pattern='^(modulinkr_private|organization|organization_manual|public_acme|local)$')


class CandidateRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    action: str = Field(pattern='^(upload|validate|install)$')
    certificate: str | None = Field(default=None, max_length=viewer_identity.MAX_PEM_SIZE)
    issuer_root: str | None = Field(default=None, max_length=viewer_identity.MAX_PEM_SIZE)
    approved_root_sha256: str | None = Field(default=None, pattern='^[0-9a-f]{64}$')


def _matches(pattern, value):
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _date(value):
    return value if type(value) in (int, float) and 0 <= value <= 253402300799 and math.isfinite(value) else None


def _public_text(value):
    return value if isinstance(value, str) and 0 < len(value) <= 512 and value.isprintable() else None


def _safe_code(error, default):
    if isinstance(error, CloudError):
        value = error.code
    elif isinstance(error, HTTPException):
        value = error.detail
    else:
        value = str(error) if isinstance(error, (ValueError, AuthenticationError)) else None
    return _matches(ERROR_CODE, value) or default


def _viewer_paths():
    return (os.environ.get('MODULINKR_WEB_CERT') or viewer_identity.LEGACY_DIRECTORY / viewer_identity.CERTIFICATE,
            os.environ.get('MODULINKR_WEB_KEY') or viewer_identity.LEGACY_DIRECTORY / viewer_identity.PRIVATE_KEY)


def _viewer_mode(path, installed):
    if not installed:
        return None
    path = Path(path)
    if path == viewer_identity.LEGACY_DIRECTORY / viewer_identity.CERTIFICATE and not os.environ.get('MODULINKR_VIEWER_TRUST_CERT'):
        return 'local'
    if path.parent.is_relative_to(viewer_identity.DIRECTORY):
        try:
            value = viewer_identity._read(path.parent / 'mode').decode()
            if value == 'local' or value in viewer_identity.ISSUER_MODES:
                return value
        except (OSError, ValueError):
            pass
    return None


def _signed_by(certificate, issuer):
    try:
        certificate.verify_directly_issued_by(issuer)
        return True
    except (ValueError, TypeError, InvalidSignature, UnsupportedAlgorithm):
        return False


def _local_viewer_chain(path, expected):
    if not expected:
        return []
    try:
        leaf, *available = viewer_identity._public_chain(viewer_identity._read(path))
    except (OSError, ValueError):
        return []
    if leaf.fingerprint(hashes.SHA256()).hex() != expected:
        return []
    trust = os.environ.get('MODULINKR_VIEWER_TRUST_CERT')
    candidates = (Path(trust) if trust else None, Path(path).parent / viewer_identity.ISSUER_ROOT)
    for candidate in candidates:
        if candidate is not None:
            try:
                available.extend(viewer_identity._public_chain(viewer_identity._read(candidate)))
            except (OSError, ValueError):
                pass
    chain = [leaf]
    while len(chain) < 10 and not _signed_by(chain[-1], chain[-1]):
        issuer = next((cert for cert in available if cert not in chain and _signed_by(chain[-1], cert)), None)
        if issuer is None:
            break
        chain.append(issuer)
    return [dict(role='leaf' if index == 0 else 'root' if _signed_by(cert, cert) else 'issuer',
                 fingerprint=cert.fingerprint(hashes.SHA256()).hex(), subject=cert.subject.rfc4514_string()[:512],
                 issuer=cert.issuer.rfc4514_string()[:512], not_before=cert.not_valid_before_utc.timestamp(),
                 not_after=cert.not_valid_after_utc.timestamp()) for index, cert in enumerate(chain)]


def _local(configuration, now):
    viewer_path, _ = _viewer_paths()
    observed = local_certificates(now, viewer_certificate=viewer_path, api_certificate=configuration.certificate,
                                  mqtt_directory=mqtt_identity.MQTT_DIRECTORY, include_identity=True)
    result = {}
    for kind, (service, recovery) in LOCAL.items():
        value = observed[kind]
        mode = _viewer_mode(viewer_path, value['fingerprint']) if kind == 'viewer_https' else None
        if mode == viewer_renewal.PUBLIC_MODE and viewer_renewal.automatic_renewal_available(viewer_identity.DIRECTORY):
            value.update(automatic_renewal=True, renewal_at=viewer_renewal.renewal_at(value['not_before'], value['not_after']))
        result[kind] = dict(**value, id=kind, purpose=kind, service=service, location='gateway', mode=mode,
                            evidence='installed' if value['fingerprint'] else 'unknown', source='gateway_public_leaf',
                            trust_download='/cert' if kind == 'viewer_https' and value['fingerprint'] else None,
                            recovery=recovery, observed_at=now, actions=[],
                            chain=_local_viewer_chain(viewer_path, value['fingerprint']) if kind == 'viewer_https' else [])
    return result


def _remote(configuration, now):
    if not configuration.url:
        return dict(state='unconfigured', checked_at=now, viewer_request=None), {}, []
    try:
        response = cloud_runtime.request('GET', 'certificates', configuration=configuration, timeout=4)
        if not isinstance(response, dict) or not isinstance(response.get('certificates'), list) or len(response['certificates']) > 1000:
            raise CloudError('certificate_inventory_invalid')
    except CloudError as error:
        return dict(state='unavailable', checked_at=now, viewer_request=None, reason=_safe_code(error, 'certificate_inventory_unavailable')), {}, []
    policy = response.get('viewer_policy')
    policy = policy if isinstance(policy, dict) else {}
    return (dict(state='available', checked_at=now, observed_at=_date(response.get('measured_at')), viewer_request=None,
                 revocation_available=response.get('revocation_available') is True), policy, response['certificates'])


def _chain(value):
    if not isinstance(value, list):
        return []
    result = []
    for item in value[:10]:
        if not isinstance(item, dict) or item.get('role') not in ('leaf', 'issuer', 'root'):
            continue
        fingerprint = _matches(FINGERPRINT, item.get('fingerprint'))
        subject, issuer = _public_text(item.get('subject')), _public_text(item.get('issuer'))
        begin, end = _date(item.get('not_before')), _date(item.get('not_after'))
        if fingerprint and subject and issuer and begin is not None and end is not None and begin < end:
            result.append(dict(role=item['role'], fingerprint=fingerprint, subject=subject, issuer=issuer,
                               not_before=begin, not_after=end))
    return result


def _remote_row(value):
    if not isinstance(value, dict) or not isinstance(value.get('kind'), str):
        return None
    kind = value['kind']
    if kind not in LOCAL and kind not in REMOTE:
        return None
    uid = _matches(UID, value.get('device_uid'))
    if kind == 'supernode_mqtt' and (uid is None or uid == '000000000000'):
        return None
    service, location, recovery = REMOTE[kind] if kind in REMOTE else (LOCAL[kind][0], 'gateway', LOCAL[kind][1])
    state = value.get('state')
    if state == 'valid':
        state = 'active'
    evidence = value.get('evidence')
    mode = value.get('mode')
    publisher = value.get('publisher_id')
    automatic = None
    if (kind in BROKER_DIRECTORIES or kind in ('gateway_api', 'supernode_mqtt', 'consumer_mqtt')
            or mode == 'public_acme' and value.get('renew_available') is True):
        automatic = True
    elif kind in SERVER_MANAGED and (mode == 'organization_manual' or
                                    mode == 'local' and value.get('renewal_group') == 'shared_public'):
        automatic = False
    return dict(id=f'{kind}:{uid}' if kind == 'supernode_mqtt' else kind, purpose=kind,
                service=service, location=location, recovery=recovery,
                state=state if isinstance(state, str) and state in STATES else 'unknown',
                mode=mode if mode in ('local', 'organization_manual') or mode in viewer_identity.ISSUER_MODES else None,
                fingerprint=_matches(FINGERPRINT, value.get('fingerprint')), issuer=_public_text(value.get('issuer')),
                evidence=evidence if evidence in ('observed', 'installed', 'issued', 'requested') else 'unknown',
                source=_matches(ERROR_CODE, value.get('source')), device_uid=uid,
                publisher_id=publisher if type(publisher) is int and 1 <= publisher <= 255 else None,
                request_id=_matches(UUID, value.get('request_id')), reason=_matches(ERROR_CODE, value.get('error_code')),
                revocation_available=value.get('revocation_available') is True,
                renew_available=value.get('renew_available') is True,
                renewal_group='shared_public' if value.get('renewal_group') == 'shared_public' else None,
                issuer_modes=[mode for mode in value['issuer_modes'] if mode in ('local', 'organization_manual',
                              'public_acme', 'modulinkr_private')] if isinstance(value.get('issuer_modes'), list) else [],
                automatic_renewal=automatic,
                trust_download=None, actions=[], chain=_chain(value.get('chain')), **{key: _date(value.get(key)) for key in DATES})


def _viewer_root(mode, configuration, current_mode):
    if mode == 'modulinkr_private':
        return Path(configuration.certificate).parent / viewer_identity.ISSUER_ROOT
    if mode == 'organization':
        path = os.environ.get('MODULINKR_VIEWER_ORGANIZATION_CA')
        if not path and current_mode == 'organization':
            path = os.environ.get('MODULINKR_VIEWER_TRUST_CERT')
        return Path(path) if path else None
    return None


def _action(identifier, reason=None):
    return dict(id=identifier, available=reason is None, reason=reason)


def _actions(item, api_ready, viewer_allowed, configuration, now, admin, remote_revocation):
    kind, state = item['purpose'], item['state']
    if kind == 'viewer_https':
        mode = viewer_allowed[0] if viewer_allowed else None
        root = _viewer_root(mode, configuration, item['mode'])
        reason = ('viewer_certificate_policy_required' if not mode else
                  'certificate_api_identity_required' if mode != 'organization_manual' and not api_ready else
                  'viewer_issuer_root_unavailable' if mode in ('modulinkr_private', 'organization') and (root is None or not root.is_file()) else None)
        return [_action('stage_viewer', reason)]
    if kind == 'gateway_api' or kind in BROKER_DIRECTORIES:
        if kind in BROKER_DIRECTORIES and state == 'not_installed':
            return [_action('enroll', None if api_ready else 'certificate_api_identity_required')]
        reason = ('certificate_api_identity_required' if not api_ready else
                  'certificate_recovery_required' if state not in CURRENT | ({'expired'} if kind in BROKER_DIRECTORIES else set()) else
                  'certificate_renewal_not_due' if not admin and (item['renewal_at'] is None or now < item['renewal_at']) else None)
        return [_action('renew', reason), _action('revoke', 'certificate_active_revocation_protected')]
    if kind == 'supernode_mqtt':
        reason = ('certificate_administrator_required' if not admin else
                  'certificate_provider_operation_required' if not (remote_revocation or item['revocation_available']) else
                  'certificate_operation_not_applicable' if state not in CURRENT or not item['fingerprint']
                  or not item['device_uid'] or item['evidence'] not in ('issued', 'installed', 'observed') else None)
        renew = ('certificate_administrator_required' if not admin else
                 'certificate_api_identity_required' if not api_ready else
                 'certificate_operation_not_applicable' if state not in CURRENT or not item['fingerprint']
                 or not item['device_uid'] or not 1 <= (item.get('publisher_id') or 0) <= 254 else None)
        return [_action('renew', renew), _action('revoke', reason)]
    if kind in SERVER_MANAGED:
        reason = ('certificate_administrator_required' if not admin else
                  'certificate_api_identity_required' if not api_ready else
                  'certificate_provider_operation_required' if not item['renew_available'] or not item['fingerprint'] else None)
        result = [_action('renew', reason)]
        if kind == 'consumer_mqtt':
            result.append(_action('revoke', 'certificate_active_revocation_protected'))
        return result
    return [_action('renew', 'certificate_provider_operation_required')]


def inventory(now=None, *, admin=False):
    now = time.time() if now is None else now
    configuration = cloud_runtime.settings()
    certificates = _local(configuration, now)
    vm, policy, rows = _remote(configuration, now)
    allowed = [policy['mode']] if policy.get('state') == 'available' and policy.get('mode') in viewer_identity.ISSUER_MODES else []
    if admin and _viewer_activation_available():
        allowed.append('organization_manual')
    for value in rows:
        item = _remote_row(value)
        if item is None:
            continue
        identifier = item['id']
        if identifier == 'viewer_https' and item['request_id']:
            request_state = ('issued' if item['evidence'] == 'issued' else
                             'failed' if item['reason'] else 'requested')
            vm['viewer_request'] = dict(state=request_state, validity_state=item['state'],
                **{key: item[key] for key in ('request_id', 'mode', 'evidence', 'fingerprint', 'observed_at', 'reason')})
        if identifier in certificates:
            local = certificates[identifier]
            if item['device_uid']:
                local['device_uid'] = item['device_uid']
            if local['fingerprint'] and local['fingerprint'] == item['fingerprint']:
                if item['chain']:
                    local['chain'] = item['chain']
                if item['state'] == 'revoked':
                    local.update(state='revoked', revoked_at=item['revoked_at'])
        else:
            certificates[identifier] = item
    for kind in ('api_server', 'mqtt_server', 'mqtt_local_server', 'keycloak_server', 'consumer_mqtt'):
        if kind not in certificates:
            certificates[kind] = _remote_row({'kind': kind, 'state': 'unknown'})
    api_ready = bool(configuration.url) and certificates['gateway_api']['state'] in CURRENT
    if 'organization_manual' in allowed:
        viewer = certificates['viewer_https']
        root = _viewer_root(allowed[0], configuration, viewer['mode'])
        if not api_ready or (allowed[0] in ('modulinkr_private', 'organization') and (root is None or not root.is_file())):
            allowed = ['organization_manual']
    for item in certificates.values():
        item['actions'] = _actions(item, api_ready, allowed, configuration, now, admin, vm.get('revocation_available', False))
    return dict(local=dict(state='available', checked_at=now), vm=vm,
                viewer_modes=dict(current=certificates['viewer_https']['mode'], allowed=allowed, change_supported=len(allowed) > 1),
                certificates=list(certificates.values()))


@contextmanager
def _database(mode):
    connection = gateway_connect(Path(netstatus.DB_PATH).resolve().as_uri() + '?mode=' + mode, uri=True, timeout=3)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _initialize(connection):
    connection.execute('''CREATE TABLE IF NOT EXISTS certificate_operations (
        request_id TEXT PRIMARY KEY, actor TEXT NOT NULL, certificate_id TEXT NOT NULL, action TEXT NOT NULL,
        expected_fingerprint TEXT, mode TEXT, state TEXT NOT NULL, requested_at REAL NOT NULL, updated_at REAL NOT NULL,
        reason TEXT, candidate_fingerprint TEXT, retry_at REAL, lease TEXT, lease_until REAL, trust_fingerprint TEXT,
        candidate_issuer TEXT, candidate_not_after REAL, candidate_root_fingerprint TEXT, candidate_root_approval INTEGER)''')
    columns = {column['name'] for column in connection.execute('PRAGMA table_info(certificate_operations)')}
    if 'candidate_issuer' not in columns:
        connection.execute('ALTER TABLE certificate_operations ADD COLUMN candidate_issuer TEXT')
    if 'candidate_not_after' not in columns:
        connection.execute('ALTER TABLE certificate_operations ADD COLUMN candidate_not_after REAL')
    if 'candidate_root_fingerprint' not in columns:
        connection.execute('ALTER TABLE certificate_operations ADD COLUMN candidate_root_fingerprint TEXT')
    if 'candidate_root_approval' not in columns:
        connection.execute('ALTER TABLE certificate_operations ADD COLUMN candidate_root_approval INTEGER')


def _table_exists(connection):
    return connection.execute("SELECT 1 FROM sqlite_master WHERE name='certificate_operations'").fetchone() is not None


def _material_path(request_id, material):
    if material == 'csr':
        return viewer_identity.DIRECTORY / 'requests' / request_id / 'request.csr'
    directory = viewer_identity.DIRECTORY / 'staged' / request_id
    root = directory / viewer_identity.ISSUER_ROOT
    return root if root.is_file() else directory / viewer_identity.CERTIFICATE


def _viewer_activation_available():
    try:
        return viewer_renewal.activation_site() is not None
    except (OSError, ValueError, KeyError):
        return False


def _candidate_details(request_id, expected):
    if expected is None:
        return None
    path = viewer_identity.DIRECTORY / 'staged' / request_id / viewer_identity.CERTIFICATE
    try:
        if path.parent.is_symlink() or path.parent.parent.is_symlink():
            return None
        leaf = viewer_identity._public_chain(viewer_identity._read(path))[0]
        if leaf.fingerprint(hashes.SHA256()).hex() != expected:
            return None
        return dict(fingerprint=expected, issuer=leaf.issuer.rfc4514_string(),
                    not_before=leaf.not_valid_before_utc.timestamp(), not_after=leaf.not_valid_after_utc.timestamp())
    except (OSError, ValueError):
        return None


def _operation(row, now=None, *, actor=None):
    now = time.time() if now is None else now
    result = {key: row[key] for key in FIELDS}
    if result['state'] in ('requested', 'running') and row['lease_until'] <= now:
        if row['action'] == 'stage_viewer' and row['candidate_fingerprint']:
            result.update(state='validated', reason='viewer_install_interrupted')
        else:
            result.update(state='waiting', reason='certificate_operation_interrupted', retry_at=now)
    if result['state'] == 'waiting':
        if actor == row['actor'] and not _is_supernode_renewal(row):
            result.update(retry_allowed=True, expected_fingerprint=row['expected_fingerprint'])
        else:
            result.pop('retry_at', None)
            result.pop('mode', None)
    if _is_server_operation(row) or _is_supernode_renewal(row):
        state = result['state']
        owned = actor == row['actor']
        keys = row.keys()
        if owned and state in ('awaiting_certificate', 'staged', 'validated') and row['mode'] == 'organization_manual':
            result['csr_download'] = f"/api/certificates/operations/{row['request_id']}/csr"
            result['candidate_actions'] = {'upload': state == 'awaiting_certificate'}
        if row['candidate_fingerprint'] and 'candidate_issuer' in keys and row['candidate_issuer']:
            result['candidate'] = dict(fingerprint=row['candidate_fingerprint'], issuer=row['candidate_issuer'],
                                       not_after=row['candidate_not_after'])
            if 'candidate_root_fingerprint' in keys and row['candidate_root_fingerprint']:
                result['candidate'].update(root_fingerprint=row['candidate_root_fingerprint'],
                                           root_requires_approval=bool(row['candidate_root_approval']))
            if not _is_supernode_renewal(row):
                result['candidate_actions'] = {'validate': owned and state == 'staged',
                                               'install': owned and state == 'validated'
                                               and result['reason'] != PUBLIC_TRUST_PENDING}
    if result['action'] == 'stage_viewer':
        state = result['state']
        result['candidate'] = _candidate_details(row['request_id'], row['candidate_fingerprint'])
        owned = actor == row['actor']
        result['candidate_actions'] = {
            'upload': owned and state == 'awaiting_certificate',
            'validate': owned and state in ('staged', 'validated') and result['candidate'] is not None,
            'install': owned and state == 'validated' and result['candidate'] is not None and _viewer_activation_available(),
        }
        for material in ('csr', 'trust'):
            if (material == 'csr' or state in ('staged', 'validated', 'completed')) and _material_path(row['request_id'], material).is_file():
                result[material + '_download'] = f"/api/certificates/operations/{row['request_id']}/{material}"
    return result


def _operations(actor):
    try:
        with _database('ro') as connection:
            return ([_operation(row, actor=actor) for row in connection.execute('''SELECT * FROM certificate_operations
                       ORDER BY updated_at DESC,request_id LIMIT 30''')] if _table_exists(connection) else []), True
    except sqlite3.Error:
        return [], False


def _row(request_id):
    with _database('ro') as connection:
        if _table_exists(connection):
            return connection.execute('SELECT * FROM certificate_operations WHERE request_id=?', (request_id,)).fetchone()
    return None


def _same_operation(row, body, actor):
    if (row['actor'] != actor or row['certificate_id'] != body.certificate_id or row['action'] != body.action
            or row['expected_fingerprint'] != body.expected_fingerprint or body.mode is not None and body.mode != row['mode']):
        raise HTTPException(409, 'certificate_operation_conflict')


def _replay(row, body, actor, now):
    if row is None:
        return None
    _same_operation(row, body, actor)
    if row['state'] in ('requested', 'running') and row['lease_until'] <= now:
        return None
    if row['state'] == 'waiting' and not _is_supernode_renewal(row) and (row['retry_at'] or 0) <= now:
        return None
    return _operation(row, now, actor=actor)


def _claim(body, actor, mode, now):
    lease = uuid4().hex
    with _database('rw') as connection:
        connection.execute('BEGIN IMMEDIATE')
        _initialize(connection)
        previous = connection.execute('SELECT * FROM certificate_operations WHERE request_id=?', (body.request_id,)).fetchone()
        replay = _replay(previous, body, actor, now)
        if replay is not None:
            return replay, None
        if body.action == 'renew' and body.certificate_id.startswith('supernode_mqtt:'):
            pending = connection.execute('''SELECT 1 FROM certificate_operations WHERE certificate_id=? AND action='renew'
                AND state IN ('waiting', 'installing') LIMIT 1''', (body.certificate_id,)).fetchone()
            if pending:
                raise HTTPException(409, 'certificate_operation_busy')
            connection.execute('''INSERT INTO certificate_operations (request_id,actor,certificate_id,action,
                expected_fingerprint,state,requested_at,updated_at,reason) VALUES (?,?,?,?,?,'waiting',?,?,
                'supernode_renewal_waiting_for_device')''',
                (body.request_id, actor, body.certificate_id, body.action, body.expected_fingerprint, now, now))
            row = connection.execute('SELECT * FROM certificate_operations WHERE request_id=?', (body.request_id,)).fetchone()
            return _operation(row, now, actor=actor), None
        pending = connection.execute('''SELECT 1 FROM certificate_operations WHERE certificate_id=? AND request_id!=?
             AND state IN ('requested','running') AND lease_until>? LIMIT 1''', (body.certificate_id, body.request_id, now)).fetchone()
        if pending is not None:
            raise HTTPException(409, 'certificate_operation_busy')
        if previous is not None and previous['mode'] != mode:
            raise HTTPException(409, 'viewer_certificate_mode_changed')
        connection.execute('''INSERT INTO certificate_operations (request_id,actor,certificate_id,action,
            expected_fingerprint,mode,state,requested_at,updated_at,lease,lease_until)
            VALUES (?,?,?,?,?,?,'requested',?,?,?,?) ON CONFLICT(request_id) DO UPDATE SET
            state='requested',updated_at=excluded.updated_at,reason=NULL,retry_at=NULL,lease=excluded.lease,lease_until=excluded.lease_until''',
            (body.request_id, actor, body.certificate_id, body.action, body.expected_fingerprint, mode,
             now, now, lease, now + LEASE_SECONDS))
        row = connection.execute('SELECT * FROM certificate_operations WHERE request_id=?', (body.request_id,)).fetchone()
    return _operation(row, now, actor=actor), lease


def _record(request_id, lease, state, reason=None, fingerprint=None, retry_at=None, trust_fingerprint=None):
    with _database('rw') as connection:
        if state == 'running':
            count = connection.execute('''UPDATE certificate_operations SET state=?,updated_at=?
                WHERE request_id=? AND lease=? AND state='requested' AND lease_until>?''',
                (state, time.time(), request_id, lease, time.time())).rowcount
        else:
            count = connection.execute('''UPDATE certificate_operations SET state=?,updated_at=?,reason=?,candidate_fingerprint=?,
                retry_at=?,trust_fingerprint=?,lease=NULL,lease_until=NULL WHERE request_id=? AND lease=?''',
                (state, time.time(), reason, fingerprint, retry_at, trust_fingerprint, request_id, lease)).rowcount
    return bool(count)


def _is_supernode_renewal(row):
    return row['action'] == 'renew' and row['certificate_id'].startswith('supernode_mqtt:')


def _is_server_operation(row):
    return row['action'] == 'renew' and row['certificate_id'] in SERVER_MANAGED


def _server_payload(row):
    return dict(target=row['certificate_id'], request_id=row['request_id'], expected_fingerprint=row['expected_fingerprint'])


def _server_submit(request, row, action, candidate=None):
    body = dict(**_server_payload(row), action=action)
    if action == 'stage' and row['mode']:
        body['mode'] = row['mode']
    elif action == 'upload':
        if not candidate or not candidate.certificate or not candidate.issuer_root:
            raise HTTPException(400, 'certificate_candidate_root_required')
        body.update(certificate=candidate.certificate, ca_bundle=candidate.issuer_root)
    elif action == 'validate' and candidate and candidate.approved_root_sha256 is not None:
        body['approved_root_sha256'] = candidate.approved_root_sha256
    try:
        return request.state.run_certificate_admin(
            lambda bearer: cloud_runtime.request('POST', SERVER_OPERATIONS, body=body, bearer=bearer, timeout=5),
            request.headers.get('x-modulinkr-csrf'))
    except (CloudError, AuthenticationError, HTTPException) as error:
        code = _safe_code(error, 'certificate_service_worker_unavailable')
        status = error.status if isinstance(error, CloudError) else getattr(error, 'status_code', 403)
        raise HTTPException(status, code) from None


def _server_record(row, reply):
    if not isinstance(reply, dict) or reply.get('state') not in SERVER_WORKER_STATES:
        raise ValueError('certificate_service_response_invalid')
    candidate = reply.get('candidate')
    fingerprint, issuer, expiry, root, approval = None, None, None, None, False
    if isinstance(candidate, dict):
        fingerprint = _matches(FINGERPRINT, candidate.get('fingerprint'))
        issuer, expiry = _public_text(candidate.get('issuer')), _date(candidate.get('not_after'))
        root = _matches(FINGERPRINT, candidate.get('root_fingerprint'))
        approval = candidate.get('root_requires_approval') is True
        if approval and root is None:
            raise ValueError('certificate_service_response_invalid')
    remote_state = reply['state']
    if remote_state in ('staged', 'validated', 'installing', 'completed') and (not fingerprint or not issuer or expiry is None):
        raise ValueError('certificate_service_response_invalid')
    state = 'running' if remote_state == 'installing' else remote_state
    error = _matches(ERROR_CODE, reply.get('reason'))
    now = time.time()
    with _database('rw') as connection:
        _initialize(connection)
        connection.execute('''UPDATE certificate_operations SET state=?,reason=?,updated_at=?,candidate_fingerprint=?,
            candidate_issuer=?,candidate_not_after=?,candidate_root_fingerprint=?,candidate_root_approval=?,
            lease_until=?,retry_at=NULL WHERE request_id=? AND updated_at=?''',
            (state, error, now, fingerprint, issuer, expiry, root, int(approval),
             now + 300 if state in ('requested', 'running') else None,
             row['request_id'], row['updated_at']))
    return _row(row['request_id'])


def _needs_server_sync(row):
    if not _is_server_operation(row):
        return False
    if row['state'] in ('requested', 'running'):
        return True
    return row['state'] == 'validated' and (
        row['reason'] == PUBLIC_TRUST_PENDING or
        row['certificate_id'] in PUBLIC_TLS_TARGETS and 'candidate_root_approval' in row.keys()
        and row['candidate_root_approval'] == 1)


def _sync_server_operations():
    try:
        with _database('ro') as connection:
            if not _table_exists(connection):
                return
            rows = connection.execute('''SELECT * FROM certificate_operations
                WHERE action='renew' AND state IN ('requested','running','validated')
                ORDER BY updated_at DESC''')
            pending = list(islice((row for row in rows if _needs_server_sync(row)), 8))
        for row in pending:
            try:
                reply = cloud_runtime.request('GET', SERVER_OPERATIONS, params=_server_payload(row), timeout=3)
                _server_record(row, reply)
            except CloudError as error:
                if error.code == 'certificate_service_operation_not_found' and (row['lease_until'] or 0) <= time.time():
                    _server_record(row, dict(state='failed', reason='certificate_service_operation_interrupted'))
            except ValueError:
                LOG.warning('event=certificate_service_status_invalid request_id=%s', row['request_id'])
    except sqlite3.Error:
        LOG.error('event=certificate_service_status_storage_unavailable')


def _stage_viewer(body, configuration, mode, origin, observed):
    cert, key = _viewer_paths()
    if not Path(cert).exists() and not Path(key).exists():
        key_path = None
    else:
        key_path = key
    if mode == 'organization_manual':
        directory = private_directory(viewer_identity.DIRECTORY)
        host = viewer_identity._origin_host(origin)
        with cloud_renewal.renewal_lock(directory) as acquired:
            if not acquired:
                raise ValueError('viewer_identity_busy')
            viewer_identity._request(directory, body.request_id, host, key_path)
        return 'awaiting_certificate', None, None, None
    args = SimpleNamespace(action='request-vm', directory=viewer_identity.DIRECTORY,
                           active_certificate=cert, active_key=key, origin=origin, identity_config=None,
                           key=key_path, issuer_root=_viewer_root(mode, configuration, observed['mode']),
                           request_id=body.request_id, system_trust=False, bootstrap=False, expected_mode=mode)
    result = viewer_identity.provision(args, configuration)
    if result['state'] != 'staged':
        raise ValueError('viewer_staging_result_invalid')
    leaf = x509.load_pem_x509_certificate(viewer_identity._read(result['certificate_file']))
    trust = x509.load_pem_x509_certificate(viewer_identity._read(result['issuer_root_file'])) if result['issuer_root_file'] else leaf
    return 'staged', None, leaf.fingerprint(hashes.SHA256()).hex(), None, trust.fingerprint(hashes.SHA256()).hex()


def _renew(body, configuration, admin):
    uid = local_uid(netstatus.DB_PATH)
    if body.certificate_id == 'gateway_api':
        result = cloud_renewal.renew_identity(configuration, uid, expected_fingerprint=body.expected_fingerprint, force=admin)
    else:
        directory = mqtt_identity.MQTT_DIRECTORY / BROKER_DIRECTORIES[body.certificate_id]
        result = mqtt_identity.ensure_identity(configuration, uid, directory, body.certificate_id,
                                               expected_fingerprint=body.expected_fingerprint, force=admin and body.action == 'renew')
    state = result.get('state')
    if state in ('busy', 'waiting', 'retry'):
        reason = _matches(ERROR_CODE, result.get('code')) or ('certificate_operation_busy' if state == 'busy' else 'certificate_renewal_waiting')
        return 'waiting', reason, None, _date(result.get('retry_at')) or time.time() + 5
    if state in ('installed', 'renewed', 'current'):
        fingerprint = _matches(FINGERPRINT, result.get('fingerprint'))
        return 'completed', ('certificate_current' if state == 'current' else None), fingerprint, None
    raise ValueError('certificate_operation_result_invalid')


def _work(body, lease, mode, origin, admin):
    try:
        if not _record(body.request_id, lease, 'running'):
            return
        configuration = cloud_runtime.settings()
        item = _local(configuration, time.time())[body.certificate_id]
        if item['fingerprint'] != body.expected_fingerprint:
            raise ValueError('certificate_fingerprint_changed')
        result = (_stage_viewer(body, configuration, mode, origin, item) if body.action == 'stage_viewer'
                  else _renew(body, configuration, admin))
    except Exception as error:
        reason = _safe_code(error, 'certificate_operation_failed')
        retry_seconds = VIEWER_RETRY_SECONDS.get(reason)
        result = ('waiting' if retry_seconds else 'failed', reason, None,
                  time.time() + retry_seconds if retry_seconds else None)
    try:
        _record(body.request_id, lease, *result)
    except sqlite3.Error:
        LOG.error('event=certificate_operation.record_failed request_id=%s', body.request_id)


def _revoke(request, body, lease):
    if not _record(body.request_id, lease, 'running'):
        return
    uid = body.certificate_id.removeprefix('supernode_mqtt:')
    def send(bearer):
        return cloud_runtime.request('POST', 'certificates/mqtt/revocations', bearer=bearer, timeout=10,
                                     body={'request_id': body.request_id, 'device_uid': uid,
                                           'expected_fingerprint': body.expected_fingerprint})
    try:
        reply = request.state.run_certificate_admin(send, request.headers.get('x-modulinkr-csrf'))
        if not isinstance(reply, dict) or reply.get('state') != 'recorded' or _date(reply.get('revoked_at')) is None:
            raise ValueError('certificate_revocation_unconfirmed')
        result = ('recorded', 'certificate_revocation_recorded', body.expected_fingerprint, None)
        with _database('rw') as connection:
            connection.execute('''UPDATE certificate_operations SET state='failed',reason='certificate_fingerprint_changed',
                updated_at=? WHERE certificate_id=? AND action='renew' AND expected_fingerprint=?
                AND state IN ('waiting','installing')''',
                (time.time(), body.certificate_id, body.expected_fingerprint))
    except (CloudError, ValueError, AuthenticationError, HTTPException) as error:
        reason = _safe_code(error, 'certificate_revocation_unconfirmed')
        wait = (isinstance(error, CloudError) and error.status >= 500 or reason == 'certificate_revocation_unconfirmed')
        result = ('waiting' if wait else 'failed', reason, None, time.time() + 5 if wait else None)
    _record(body.request_id, lease, *result)


@router.get('')
def get_certificates(request: Request):
    result = inventory(admin=bool(getattr(request.state, 'identity_can_manage', False)))
    subject = getattr(request.state, 'identity_subject', None)
    actor = hashlib.sha256(subject.encode()).hexdigest() if subject else None
    if result.get('vm', {}).get('state') == 'available':
        _sync_server_operations()
    result['operations'], result['operations_available'] = _operations(actor)
    return result


@router.post('/operations', status_code=202)
def start_operation(body: OperationRequest, request: Request, background: BackgroundTasks):
    verify = getattr(request.state, 'verify_identity_csrf', None)
    subject = getattr(request.state, 'identity_subject', None)
    if not verify or not subject:
        raise HTTPException(403, 'operator_session_required')
    try:
        verify(request.headers.get('x-modulinkr-csrf'))
    except AuthenticationError as error:
        raise HTTPException(403, str(error)) from None
    if body.mode is not None and not (body.action == 'stage_viewer' or body.action == 'renew' and body.certificate_id in SERVER_MANAGED):
        raise HTTPException(400, 'viewer_certificate_mode_invalid')
    admin = bool(getattr(request.state, 'identity_can_manage', False))
    if body.action == 'revoke' and not admin:
        raise HTTPException(403, 'certificate_administrator_required')
    actor = hashlib.sha256(subject.encode()).hexdigest()
    now = time.time()
    try:
        previous = _row(body.request_id)
        replay = _replay(previous, body, actor, now)
        if replay is not None:
            return {'operation': replay}
        result = inventory(now, admin=admin)
        item = next((row for row in result['certificates'] if row['id'] == body.certificate_id), None)
        if item is None:
            raise HTTPException(404, 'certificate_not_found')
        if item['fingerprint'] != body.expected_fingerprint:
            raise HTTPException(409, 'certificate_fingerprint_changed')
        action = next((value for value in item['actions'] if value['id'] == body.action), None)
        recovering_revocation = body.action == 'revoke' and previous is not None and item['purpose'] == 'supernode_mqtt' and item['state'] == 'revoked'
        if not recovering_revocation and (not action or not action['available']):
            raise HTTPException(409, action['reason'] if action else 'certificate_operation_not_applicable')
        mode = None
        if body.action == 'stage_viewer':
            allowed = result['viewer_modes']['allowed']
            mode = body.mode or allowed[0]
            if mode not in allowed:
                raise HTTPException(409, 'viewer_certificate_mode_changed')
            if mode == 'organization_manual' and not admin:
                raise HTTPException(403, 'certificate_administrator_required')
        elif body.action == 'renew' and body.certificate_id in SERVER_MANAGED:
            allowed = item.get('issuer_modes', [])
            mode = body.mode or (allowed[0] if len(allowed) == 1 else None)
            if mode is not None and mode not in allowed:
                raise HTTPException(409, 'certificate_issuer_mode_changed')
        operation, lease = _claim(body, actor, mode, now)
        if lease is not None and body.action == 'revoke':
            _revoke(request, body, lease)
            return {'operation': _operation(_row(body.request_id), actor=actor)}
        if lease is not None and body.action == 'renew' and body.certificate_id in SERVER_MANAGED:
            row = _row(body.request_id)
            try:
                reply = _server_submit(request, row, 'stage')
                row = _server_record(row, reply)
            except HTTPException as error:
                waiting = error.status_code >= 500
                _record(body.request_id, lease, 'waiting' if waiting else 'failed', error.detail,
                        retry_at=time.time() + 5 if waiting else None)
                row = _row(body.request_id)
            return {'operation': _operation(row, actor=actor)}
    except sqlite3.Error:
        raise HTTPException(503, 'certificate_operation_storage_unavailable') from None
    if lease is not None:
        background.add_task(_work, body, lease, mode, request.state.identity_origin, admin)
    return {'operation': operation}


async def _read_candidate_request(request):
    limit = 2 * viewer_identity.MAX_PEM_SIZE + 2000
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, 'certificate_material_too_large')
        data.extend(chunk)
    try:
        body = CandidateRequest.model_validate_json(data)
    except ValidationError:
        raise HTTPException(400, 'certificate_candidate_request_invalid') from None
    if ((body.action == 'upload') != (body.certificate is not None) or body.issuer_root is not None and body.action != 'upload'
            or body.approved_root_sha256 is not None and body.action != 'validate'):
        raise HTTPException(400, 'certificate_candidate_request_invalid')
    return body


def _stage_uploaded_viewer(request_id, origin, body):
    directory = viewer_identity.DIRECTORY
    host = viewer_identity._origin_host(origin)
    key, _ = viewer_identity._request(directory, request_id, host, _viewer_paths()[1])
    configured_root = _viewer_root('organization', None, _viewer_mode(_viewer_paths()[0], True))
    pinned = viewer_identity._read(configured_root) if configured_root and configured_root.is_file() else None
    supplied = body.issuer_root.encode() if body.issuer_root else None
    if pinned is not None and supplied is not None and viewer_renewal._fingerprint(pinned) != viewer_renewal._fingerprint(supplied):
        raise ValueError('viewer_issuer_root_mismatch')
    trust = pinned or supplied
    if trust is None:
        raise ValueError('viewer_issuer_root_unavailable')
    certificate = viewer_identity.validate_material(host, 'organization', body.certificate.encode(), key, trust)
    trust = viewer_identity._pem(viewer_identity._public_chain(trust)[0])
    viewer_identity._install(directory / 'staged' / request_id, 'organization', certificate, key, trust, staged=True)
    return viewer_renewal._fingerprint(certificate), viewer_renewal._fingerprint(trust)


def _run_install(request_id, lease, site, expected, fingerprint, trust):
    try:
        installed = viewer_renewal.activate_candidate(site, request_id, expected, fingerprint, trust)
        state, reason = ('completed', None) if installed else ('validated', 'viewer_renewal_https_unverified')
    except (OSError, ValueError, x509.ExtensionNotFound) as error:
        state, reason = 'validated', _safe_code(error, 'viewer_renewal_installation_failed')
    try:
        _record(request_id, lease, state, reason, fingerprint, trust_fingerprint=trust)
    except sqlite3.Error:
        LOG.error('event=certificate_operation.record_failed request_id=%s', request_id)


@router.post('/operations/{request_id}/candidate')
async def change_viewer_candidate(request_id: str, request: Request, background: BackgroundTasks):
    verify = getattr(request.state, 'verify_identity_csrf', None)
    subject = getattr(request.state, 'identity_subject', None)
    if not verify or not subject:
        raise HTTPException(403, 'operator_session_required')
    try:
        verify(request.headers.get('x-modulinkr-csrf'))
    except AuthenticationError as error:
        raise HTTPException(403, str(error)) from None
    if not UUID.fullmatch(request_id):
        raise HTTPException(404, 'certificate_not_found')
    body = await _read_candidate_request(request)
    actor = hashlib.sha256(subject.encode()).hexdigest()
    admin = bool(getattr(request.state, 'identity_can_manage', False))
    try:
        return await run_in_threadpool(_change_candidate, request_id, actor, request, admin, body, background)
    except sqlite3.Error:
        raise HTTPException(503, 'certificate_operation_storage_unavailable') from None
    except (OSError, ValueError, x509.ExtensionNotFound) as error:
        raise HTTPException(409, _safe_code(error, 'viewer_candidate_invalid')) from None


def _change_candidate(request_id, actor, request, admin, body, background):
    row = _row(request_id)
    if row is None or row['actor'] != actor:
        raise HTTPException(404, 'certificate_not_found')
    if _is_server_operation(row):
        if not admin:
            raise HTTPException(403, 'certificate_administrator_required')
        return {'operation': _operation(_server_record(row, _server_submit(request, row, body.action, body)), actor=actor)}
    if row['action'] != 'stage_viewer':
        raise HTTPException(404, 'certificate_not_found')
    origin = request.state.identity_origin
    if body.action == 'upload' and not admin:
        raise HTTPException(403, 'certificate_administrator_required')
    now = time.time()
    state, fingerprint, expected = row['state'], row['candidate_fingerprint'], row['expected_fingerprint']
    if state == 'completed' and body.action == 'install':
        return {'operation': _operation(row, actor=actor)}
    interrupted = state == 'running' and fingerprint and (row['lease_until'] or 0) <= now
    if interrupted:
        state = 'validated'
    allowed = {'upload': ('awaiting_certificate', 'staged'), 'validate': ('staged', 'validated'), 'install': ('validated',)}
    if state not in allowed[body.action]:
        raise HTTPException(409, 'certificate_operation_not_applicable')
    site = viewer_renewal.activation_site(origin) if body.action == 'install' else None
    if body.action == 'install' and site is None:
        raise HTTPException(409, 'viewer_activation_unavailable')
    with cloud_renewal.renewal_lock(viewer_identity.DIRECTORY) as acquired:
        if not acquired:
            raise HTTPException(409, 'viewer_identity_busy')
        current = viewer_renewal._fingerprint(viewer_identity._read(_viewer_paths()[0]))
        trust, lease, until = row['trust_fingerprint'], None, None
        if interrupted and body.action == 'install' and current == fingerprint:
            if (site.directory / 'renewal' / 'manual-trial').exists():
                raise HTTPException(409, 'viewer_renewal_recovery_pending')
            next_state = 'completed'
        elif current != expected:
            raise HTTPException(409, 'certificate_fingerprint_changed')
        elif body.action == 'upload':
            if row['mode'] != 'organization_manual':
                raise HTTPException(409, 'viewer_issuer_mode_invalid')
            fingerprint, trust = _stage_uploaded_viewer(request_id, origin, body)
            next_state = 'staged'
        else:
            viewer_renewal.validate_candidate(viewer_identity.DIRECTORY, origin, request_id, fingerprint, trust)
            if body.action == 'install':
                next_state, lease, until = 'running', uuid4().hex, now + LEASE_SECONDS
            else:
                next_state = 'validated'
        with _database('rw') as connection:
            updated = connection.execute('''UPDATE certificate_operations SET state=?, reason=NULL, updated_at=?,
                candidate_fingerprint=?, trust_fingerprint=?, lease=?, lease_until=?
                WHERE request_id=? AND actor=? AND state=? AND updated_at=?''',
                (next_state, now, fingerprint, trust, lease, until, request_id, actor, row['state'], row['updated_at'])).rowcount
            if not updated:
                raise HTTPException(409, 'certificate_operation_busy')
    if lease:
        background.add_task(_run_install, request_id, lease, site, expected, fingerprint, trust)
    return {'operation': _operation(_row(request_id), actor=actor)}


@router.get('/operations/{request_id}/{material}')
def download_material(request_id: str, material: str, request: Request):
    if not UUID.fullmatch(request_id) or material not in ('csr', 'trust'):
        raise HTTPException(404, 'certificate_material_not_found')
    try:
        row = _row(request_id)
        subject = getattr(request.state, 'identity_subject', None)
        actor = hashlib.sha256(subject.encode()).hexdigest() if subject else None
        if row is not None and _is_server_operation(row) and material == 'csr':
            if row['actor'] != actor or row['mode'] != 'organization_manual':
                raise HTTPException(404, 'certificate_material_not_found')
            params = dict(**_server_payload(row), material=True)
            try:
                value = cloud_runtime.request('GET', SERVER_OPERATIONS, params=params, timeout=4)
                csr = value.get('csr')
                if not isinstance(csr, str) or len(csr) > viewer_identity.MAX_PEM_SIZE:
                    raise ValueError()
                parsed = x509.load_pem_x509_csr(csr.encode())
                if not parsed.is_signature_valid:
                    raise ValueError()
            except (CloudError, AttributeError, ValueError):
                raise HTTPException(404, 'certificate_material_not_found') from None
            return Response(parsed.public_bytes(serialization.Encoding.PEM), media_type='application/pkcs10',
                            headers={'Content-Disposition': 'attachment; filename="modulinkr-server.csr"',
                                     'Cache-Control': 'no-store'})
        if row is None or row['action'] != 'stage_viewer' or material == 'trust' and row['state'] not in ('staged', 'validated', 'completed'):
            raise FileNotFoundError()
        path = _material_path(request_id, material)
        if path.is_symlink() or not path.resolve().is_relative_to(viewer_identity.DIRECTORY.resolve()):
            raise ValueError()
        content = viewer_identity._read(path)
        if material == 'csr':
            public = x509.load_pem_x509_csr(content)
            host = viewer_identity._origin_host(request.state.identity_origin)
            if not viewer_identity.request_matches(public, host):
                raise ValueError()
            result = public.public_bytes(serialization.Encoding.PEM)
        else:
            chain = viewer_identity._public_chain(content)
            if chain[0].fingerprint(hashes.SHA256()).hex() != row['trust_fingerprint']:
                raise ValueError()
            if path.name == viewer_identity.ISSUER_ROOT:
                chain = chain[:1]
            result = b''.join(leaf.public_bytes(serialization.Encoding.PEM) for leaf in chain)
    except (OSError, ValueError, sqlite3.Error, x509.ExtensionNotFound):
        raise HTTPException(404, 'certificate_material_not_found') from None
    filename = 'modulinkr-viewer.csr' if material == 'csr' else 'modulinkr-viewer-trust.pem'
    return Response(result, media_type='application/x-pem-file', headers={
        'Content-Disposition': f'attachment; filename="{filename}"', 'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
    })
