"""Conexión cloud activa y correspondencia con la identidad física del Gateway."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
import hashlib
import json
import os
import re
import sqlite3
import stat
import threading

import netstatus
import proxy_settings
import server_endpoint
from cloud_client import CloudClient, CloudError, CloudSettings, SharedCloudClient, IDENTITY_DIRECTORY, certificate_identity, file_signature

clients = SharedCloudClient()
_lock = threading.Lock()
_settings = CloudSettings.from_environment(select=False)


def container_deployment():
    return os.environ.get('MODULINKR_INSTALLATION_PLATFORM') == 'container'


def settings():
    with _lock:
        result = _settings
    if not result.url or not result.deployment_id or container_deployment():
        endpoint = IDENTITY_DIRECTORY / 'endpoint.json'
        try:
            info = endpoint.lstat()
            if stat.S_ISREG(info.st_mode) and not info.st_mode & 0o022 and info.st_size <= 4096:
                entry = json.loads(endpoint.read_text())
                if isinstance(entry, dict) and isinstance(entry.get('url'), str) and isinstance(entry.get('trusted_origin'), str):
                    deployment = entry.get('deployment_id', '')
                    if not isinstance(deployment, str) or (deployment and not re.fullmatch('[0-9a-f]{12}', deployment)):
                        raise ValueError()
                    candidate = replace(result, url=result.url if result.url and not container_deployment() else entry['url'],
                                        trusted_origin=result.trusted_origin or entry['trusted_origin'],
                                        deployment_id=result.deployment_id or deployment)
                    candidate.require_trusted_origin()
                    result = candidate
        except (OSError, ValueError, CloudError):
            pass
    if not result.ca_file and (IDENTITY_DIRECTORY / 'server-ca.pem').is_file():
        result = replace(result, ca_file=str(IDENTITY_DIRECTORY / 'server-ca.pem'))
    return server_endpoint.selected(result)


def normalize_url(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048:
        raise CloudError('api_url_invalid', 400)
    return replace(settings(), url=value.strip()).base_url().rstrip('/')


def set_url(value):
    global _settings
    url = normalize_url(value)
    current = settings()
    with _lock:
        _settings = replace(current, url=url)


def gateway_uid():
    try:
        with netstatus._conn() as conn:
            row = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=255').fetchone()
        if not row or not re.fullmatch('[0-9a-f]{12}', row[0] or '') or row[0] == '000000000000' or row[1]:
            raise ValueError()
        return row[0]
    except (sqlite3.Error, OSError, ValueError, TypeError):
        raise CloudError('api_gateway_identity_unavailable') from None


def deployment_id():
    return settings().deployment_id or gateway_uid()


def identity_status(configuration=None):
    configuration = configuration or settings()
    uid = None
    public = {}
    try:
        uid = gateway_uid()
        public = certificate_identity(configuration, require_current=False)
        if public['device_uid'] != uid: raise CloudError('api_gateway_identity_mismatch')
        certificate_identity(configuration)
        return dict(state='valid', device_uid=uid, fingerprint=public['fingerprint'], expires_at=public['expires_at'])
    except CloudError as error:
        return dict(state='missing' if error.code == 'api_client_identity_missing' else 'invalid',
                    device_uid=uid, expires_at=public.get('expires_at'), code=error.code)


def connection_id(configuration=None):
    configuration = configuration or settings()
    proxy_revision = proxy_settings.file_revision()
    signature = (configuration.url, configuration.deployment_id, file_signature(configuration))
    if proxy_revision is not None:
        signature += (proxy_revision,)
    encoded = json.dumps(signature, separators=(',', ':')).encode()
    return hashlib.sha256(encoded).hexdigest()


def connection_status():
    configuration = settings()
    identity = identity_status(configuration)
    return dict(config={'url': configuration.url}, identity=identity,
                configured=bool(configuration.url) and identity['state'] == 'valid',
                connection_id=connection_id(configuration))


@contextmanager
def lease(configuration=None):
    configuration = configuration or settings()
    if not configuration.url: raise CloudError('api_unconfigured')
    with clients.lease(configuration, expected_uid=gateway_uid()) as client:
        yield client


def request(method, path, params=None, body=None, actor=None, configuration=None, timeout=None, isolated=False, bearer=None):
    if isolated and configuration is not None and configuration != settings():
        uid = gateway_uid()
        client = CloudClient(configuration)
        try:
            if client.identity['device_uid'] != uid: raise CloudError('api_gateway_identity_mismatch')
            return client.request(method, path, params=params, body=body, actor=actor, timeout=timeout, bearer=bearer)
        finally:
            client.close()
    with lease(configuration) as client:
        return client.request(method, path, params=params, body=body, actor=actor, timeout=timeout, bearer=bearer)
