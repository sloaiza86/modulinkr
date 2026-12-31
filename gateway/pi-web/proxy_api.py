"""Lectura, comprobación y guardado del proxy desde el visor."""

from dataclasses import replace
import socket
import ssl
import threading

from fastapi import APIRouter, HTTPException
import httpx

import ai_settings
from cloud_client import CloudClient, CloudError
import cloud_runtime
from modbus_ai_provider import ProviderCallError, probe_connection
import proxy_settings


write_lock = threading.Lock()
probe_timeout = 5


def load_settings():
    try:
        return proxy_settings.load()
    except OSError:
        raise HTTPException(503, 'proxy_settings_unavailable') from None


def proposed_settings(body, current):
    try:
        draft = proxy_settings.ProxySettings(**body)
    except (TypeError, ValueError):
        raise HTTPException(400, 'proxy_invalid') from None
    if draft.revision != current.revision:
        raise HTTPException(409, 'proxy_changed')
    if not draft.username:
        return replace(draft, password=None)
    previous_connection = (current.host, current.port, current.username)
    if not draft.password and (draft.host, draft.port, draft.username) == previous_connection:
        draft = replace(draft, password=current.password)
    if draft.mode == 'manual' and not draft.password:
        raise HTTPException(400, 'proxy_password_required')
    return draft


def check_proxy(candidate):
    try:
        with socket.create_connection((candidate.host, candidate.port), timeout=probe_timeout):
            return True
    except OSError:
        return False


def check_server(settings, candidate):
    client = CloudClient(settings, proxy_configuration=candidate)
    try:
        if client.identity['device_uid'] != cloud_runtime.gateway_uid():
            return False
        client.request('GET', 'system/status', timeout=probe_timeout)
        return True
    finally:
        client.close()


def check_identity(settings, candidate):
    verify = ssl.create_default_context(cafile=settings.ca_certificate) if settings.ca_certificate else True
    with httpx.Client(timeout=probe_timeout, verify=verify, trust_env=False,
                      proxy=candidate.httpx_proxy(settings.issuer)) as client:
        result = client.get(settings.issuer + '/protocol/openid-connect/certs')
        result.raise_for_status()
        return bool(result.json().get('keys'))


def check_targets(candidate, identity, *, previous=None):
    server = cloud_runtime.settings()
    targets = []
    if server.url:
        targets.append(('server', server.url, lambda: check_server(server, candidate)))
    if identity is not None:
        targets.append(('identity', identity.issuer, lambda: check_identity(identity, candidate)))
    if previous is None:
        assistant, key = ai_settings.load_runtime_config()
        base_url = assistant['base_url']
        if key and base_url.startswith('https://'):
            targets.append(('assistant', base_url, lambda: probe_connection(base_url, candidate, timeout=probe_timeout)))
    results = []
    for service, url, check in targets:
        via_proxy = candidate.applies_to(url)
        if previous is not None and not via_proxy and not previous.applies_to(url):
            continue
        try:
            checked = check()
            if service == 'assistant':
                via_proxy = checked
                checked = True
        except (OSError, ValueError, AttributeError, CloudError, httpx.HTTPError, ProviderCallError):
            checked = False
        results.append({'service': service, 'route': 'proxy' if via_proxy else 'direct', 'available': checked})
    return results


def router_for(get_identity):
    router = APIRouter(prefix='/api/conexiones/proxy')

    @router.get('')
    def configuration():
        return load_settings().public()

    @router.post('/test')
    def test(body: dict):
        candidate = proposed_settings(body, load_settings())
        results = []
        if candidate.mode == 'manual':
            results.append({'service': 'proxy', 'route': 'proxy', 'available': check_proxy(candidate)})
        identity = get_identity()
        results.extend(check_targets(candidate, identity.settings if identity else None))
        return {'results': results}

    @router.post('')
    def save(body: dict):
        current = load_settings()
        candidate = proposed_settings(body, current)
        if candidate.mode == 'manual' and not check_proxy(candidate):
            raise HTTPException(400, 'proxy_unreachable')
        identity = get_identity()
        for result in check_targets(candidate, identity.settings if identity else None, previous=current):
            if not result['available']:
                raise HTTPException(400, 'proxy_' + result['service'] + '_unreachable')
        with write_lock:
            if current.revision != load_settings().revision:
                raise HTTPException(409, 'proxy_changed')
            candidate = replace(candidate, revision=candidate.revision + 1)
            try:
                proxy_settings.save(candidate)
            except OSError:
                raise HTTPException(503, 'proxy_settings_unavailable') from None
        return candidate.public()

    return router
