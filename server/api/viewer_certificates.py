"""Solicitud HTTPS del visor con política de nombres y auditoría independientes."""
from __future__ import annotations

from dataclasses import dataclass, replace
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from uuid import uuid4

from cryptography.hazmat.primitives import hashes, serialization
from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel, ConfigDict, Field

from .context import principal, registry_context
from .errors import ApiError
from .identities import authoritative_gateway, valid_uid
from .viewer_issuer import (
    MAX_CSR_BYTES, MAX_VIEWER_NAMES, ViewerCertificate, canonical_dns_name, canonical_ip_address,
    validate_viewer_certificate, validate_viewer_csr,
)

LOG = logging.getLogger('modulinkr.api.viewer_certificates')
POLICY_PATH = '/etc/modulinkr/viewer-certificate-policy.json'
MODES = frozenset(('modulinkr_private', 'organization', 'public_acme'))
MAX_POLICY_BYTES = 16384
SIGNING_LEASE_SECONDS = 180
PROVIDER_RETRY_SECONDS = 60
SAFE_ERROR_CODE = re.compile(r'[a-z][a-z0-9_]{0,95}')
router = APIRouter()


@dataclass(frozen=True)
class ViewerCertificatePolicy:
    mode: str
    deployment_id: str
    dns_names: tuple[str, ...]
    ip_addresses: tuple[str, ...]

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict) or set(value) != {'mode', 'deployment_id', 'dns_names', 'ip_addresses'}:
            raise ValueError()
        if value['mode'] not in MODES or not valid_uid(value['deployment_id']):
            raise ValueError()
        dns, ips = value['dns_names'], value['ip_addresses']
        if not isinstance(dns, list) or not isinstance(ips, list) or not 1 <= len(dns) + len(ips) <= MAX_VIEWER_NAMES:
            raise ValueError()
        dns = tuple(sorted(canonical_dns_name(name) for name in dns))
        ips = tuple(sorted(canonical_ip_address(address) for address in ips))
        if len(dns) != len(set(dns)) or len(ips) != len(set(ips)):
            raise ValueError()
        return cls(value['mode'], value['deployment_id'], dns, ips)


def load_viewer_policy(path=POLICY_PATH, *, owner=0):
    path = Path(path)
    try:
        parent = path.parent.lstat()
        if not path.is_absolute() or not stat.S_ISDIR(parent.st_mode) or parent.st_uid != owner or parent.st_mode & 0o022:
            raise ValueError()
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, 'rb') as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != owner or info.st_mode & 0o022 or info.st_size > MAX_POLICY_BYTES:
                raise ValueError()
            data = source.read(MAX_POLICY_BYTES + 1)
        if len(data) > MAX_POLICY_BYTES:
            raise ValueError()
        return ViewerCertificatePolicy.parse(json.loads(data))
    except FileNotFoundError:
        raise ApiError(503, 'viewer_certificate_policy_required') from None
    except (OSError, ValueError, TypeError):
        raise ApiError(503, 'viewer_certificate_policy_invalid') from None


class ViewerRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    request_id: str = Field(pattern='^[a-f0-9]{32}$', min_length=32, max_length=32)
    csr: str = Field(min_length=1, max_length=MAX_CSR_BYTES)


class ViewerCertificateStore:
    def __init__(self, registry):
        self.registry = registry

    def acquire(self, request_id, gateway, policy, csr):
        now = time.time()
        lease = uuid4().hex
        expected = (gateway.device_uid, gateway.deployment_id, policy.mode,
                    sha256(csr.public_bytes(serialization.Encoding.DER)).hexdigest(),
                    json.dumps(policy.dns_names), json.dumps(policy.ip_addresses))
        with self.registry.connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            connection.execute('''CREATE TABLE IF NOT EXISTS viewer_certificate_requests (
                request_id TEXT PRIMARY KEY, gateway_uid TEXT NOT NULL, deployment_id TEXT NOT NULL,
                mode TEXT NOT NULL, csr_hash TEXT NOT NULL, dns_names TEXT NOT NULL, ip_addresses TEXT NOT NULL,
                created_at REAL NOT NULL, lease TEXT, lease_until REAL,
                error_code TEXT, error_status INTEGER, retry_at REAL,
                certificate TEXT, issuer_root TEXT, fingerprint TEXT, serial TEXT,
                not_before REAL, expires_at REAL, issued_at REAL
            )''')
            previous = connection.execute('''SELECT * FROM viewer_certificate_requests WHERE request_id=?''',
                                          (request_id,)).fetchone()
            if previous is not None:
                fields = ('gateway_uid', 'deployment_id', 'mode', 'csr_hash', 'dns_names', 'ip_addresses')
                if tuple(previous[field] for field in fields) != expected:
                    raise ApiError(409, 'viewer_certificate_request_conflict')
                if previous['certificate'] is not None:
                    if previous['expires_at'] <= now:
                        raise ApiError(409, 'viewer_certificate_request_expired')
                    return ViewerCertificate(previous['certificate'], previous['issuer_root']), None
                if previous['lease_until'] is not None and previous['lease_until'] > now:
                    if policy.mode == 'public_acme':
                        return None, None
                    raise ApiError(409, 'viewer_certificate_request_in_progress')
                # Una reserva sin cierre puede corresponder a una emisión ya realizada.
                if previous['lease'] is not None:
                    raise ApiError(409, 'viewer_certificate_request_expired')
                if previous['retry_at'] is not None and previous['retry_at'] > now:
                    raise ApiError(previous['error_status'], previous['error_code'])
            if policy.mode == 'public_acme' and connection.execute('''SELECT 1 FROM viewer_certificate_requests
                    WHERE mode='public_acme' AND gateway_uid=? AND deployment_id=? AND lease_until>?
                    AND request_id<>? LIMIT 1''', (gateway.device_uid, gateway.deployment_id, now, request_id)).fetchone():
                raise ApiError(409, 'viewer_certificate_request_in_progress')
            if previous is not None:
                connection.execute('''UPDATE viewer_certificate_requests
                                   SET lease=?,lease_until=?,error_code=NULL,error_status=NULL,retry_at=NULL WHERE request_id=?''',
                                   (lease, now + SIGNING_LEASE_SECONDS, request_id))
            else:
                connection.execute('''INSERT INTO viewer_certificate_requests
                    (request_id,gateway_uid,deployment_id,mode,csr_hash,dns_names,ip_addresses,created_at,lease,lease_until)
                    VALUES (?,?,?,?,?,?,?,?,?,?)''', (request_id, *expected, now, lease, now + SIGNING_LEASE_SECONDS))
        return None, lease

    def complete(self, request_id, lease, result, leaf):
        fingerprint = leaf.fingerprint(hashes.SHA256()).hex()
        with self.registry.connection() as connection:
            updated = connection.execute('''UPDATE viewer_certificate_requests
                SET certificate=?,issuer_root=?,fingerprint=?,serial=?,not_before=?,expires_at=?,issued_at=?,
                    lease=NULL,lease_until=NULL,error_code=NULL,error_status=NULL,retry_at=NULL
                WHERE request_id=? AND lease=? AND certificate IS NULL''',
                (result.certificate, result.issuer_root, fingerprint, str(leaf.serial_number),
                 leaf.not_valid_before_utc.timestamp(), leaf.not_valid_after_utc.timestamp(), time.time(), request_id, lease))
            if updated.rowcount != 1:
                raise ApiError(409, 'viewer_certificate_request_conflict')
        return fingerprint

    def release(self, request_id, lease, failure=None):
        retry_at = time.time() + PROVIDER_RETRY_SECONDS if failure is not None else None
        code, status = failure if failure is not None else (None, None)
        try:
            with self.registry.connection() as connection:
                connection.execute('''UPDATE viewer_certificate_requests
                    SET lease=NULL,lease_until=NULL,error_code=?,error_status=?,retry_at=?
                    WHERE request_id=? AND lease=? AND certificate IS NULL''', (code, status, retry_at, request_id, lease))
        except sqlite3.Error:
            LOG.error('event=viewer_certificate.release_failed')

    def latest(self, gateway):
        with self.registry.connection() as connection:
            if connection.execute("SELECT 1 FROM sqlite_master WHERE name='viewer_certificate_requests'").fetchone() is None:
                return None
            row = connection.execute('''SELECT request_id,mode,created_at,issued_at,not_before,expires_at,fingerprint,
                    dns_names,ip_addresses,error_code,retry_at FROM viewer_certificate_requests
                    WHERE deployment_id=? AND gateway_uid=? ORDER BY rowid DESC LIMIT 1''',
                    (gateway.deployment_id, gateway.device_uid)).fetchone()
        if row is None:
            return None
        result = dict(row)
        for field in ('dns_names', 'ip_addresses'):
            result[field] = json.loads(result[field])
        result['state'] = 'issued' if row['issued_at'] is not None else 'failed' if row['error_code'] else 'requested'
        return result


def viewer_gateway():
    gateway = principal()
    gateway.require('identity.renew')
    with registry_context.get().connection() as connection:
        if not authoritative_gateway(connection, gateway):
            raise ApiError(403, 'viewer_certificate_deployment_mismatch')
    return gateway


def issue_certificate(store, issuer, request_id, csr_pem, csr, policy, ca_root, lease):
    issued = issuer.issue(request_id, csr_pem, policy)
    candidate, leaf = validate_viewer_certificate(issued, csr, policy, ca_root=ca_root)
    fingerprint = store.complete(request_id, lease, candidate, leaf)
    LOG.info('event=viewer_certificate.issued mode=%s deployment_id=%s request_id=%s fingerprint=%s',
             policy.mode, policy.deployment_id, request_id, fingerprint)
    return candidate


def issue_public_certificate(store, issuer, request_id, csr_pem, csr, policy, ca_root, lease):
    try:
        issue_certificate(store, issuer, request_id, csr_pem, csr, policy, ca_root, lease)
    except sqlite3.Error:
        LOG.error('event=viewer_certificate.completion_unconfirmed request_id=%s', request_id)
        return
    except Exception as error:
        failure = ('viewer_acme_issuance_failed', 503)
        if isinstance(error, ApiError) and isinstance(error.detail, str) and SAFE_ERROR_CODE.fullmatch(error.detail):
            failure = (error.detail, error.status_code)
        store.release(request_id, lease, failure)
        LOG.warning('event=viewer_certificate.issuance_failed reason=%s', failure[0])


@router.get('/certificates/viewer')
def viewer_certificate_status():
    gateway = viewer_gateway()
    return {'request': ViewerCertificateStore(registry_context.get()).latest(gateway)}


@router.post('/certificates/viewer/requests')
def request_viewer_certificate(body: ViewerRequest, request: Request, background: BackgroundTasks):
    gateway = viewer_gateway()
    policy = request.app.state.viewer_policy_loader()
    if policy.deployment_id != gateway.deployment_id:
        raise ApiError(403, 'viewer_certificate_deployment_mismatch')
    csr, dns, ips = validate_viewer_csr(body.csr, policy)
    policy = replace(policy, dns_names=dns, ip_addresses=ips)
    store = ViewerCertificateStore(registry_context.get())
    previous, lease = store.acquire(body.request_id, gateway, policy, csr)
    ca_root = request.app.state.settings.ca_root
    if previous is not None:
        candidate, _ = validate_viewer_certificate(previous, csr, policy, ca_root=ca_root)
    elif policy.mode == 'public_acme':
        if lease is not None:
            background.add_task(issue_public_certificate, store, request.app.state.viewer_external_issuer,
                                body.request_id, body.csr, csr, policy, ca_root, lease)
        return dict(request_id=body.request_id, mode=policy.mode, state='pending')
    else:
        try:
            if policy.mode == 'modulinkr_private':
                issuer = request.app.state.viewer_step_issuer
            else:
                issuer = request.app.state.viewer_external_issuer
            candidate = issue_certificate(store, issuer, body.request_id, body.csr, csr, policy, ca_root, lease)
        except sqlite3.Error:
            LOG.error('event=viewer_certificate.completion_unconfirmed request_id=%s', body.request_id)
            raise ApiError(503, 'viewer_certificate_issuer_unavailable') from None
        except Exception:
            store.release(body.request_id, lease)
            raise
    return dict(request_id=body.request_id, mode=policy.mode, state='issued',
                certificate=candidate.certificate, issuer_root=candidate.issuer_root)
