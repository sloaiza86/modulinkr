"""Transporte TLS privado y rutas de identidad del Servidor alojado en el mismo equipo."""
import os
import re
import ssl
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool


REALM_PATH = '/realms/modulinkr'
PRIVATE_HOST = 'modulinkr-identity'
REQUEST_HEADERS = ('accept', 'accept-language', 'content-type', 'origin', 'authorization', 'user-agent')
RESPONSE_HEADERS = frozenset(('content-type', 'location', 'content-security-policy', 'x-frame-options',
                              'www-authenticate', 'referrer-policy', 'vary', 'content-language'))
COOKIE = re.compile(r'(?:AUTH_SESSION_ID(?:_LEGACY)?|KC_[A-Z0-9_]+|KEYCLOAK_[A-Z0-9_]+)')
MAX_BODY = 1024 * 1024


def allowed_path(path):
    if any(item in ('.', '..') for item in path.split('/')) or '\\' in path or '%' in path or '//' in path:
        return False
    return path == REALM_PATH or path.startswith((REALM_PATH + '/', '/resources/'))


class PrivateTransport(httpx.HTTPTransport):
    """Cambia solo el destino TCP y conserva la identidad pública para Host, SNI y TLS."""
    def __init__(self, issuer, context):
        parsed = urlsplit(issuer)
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.port not in (443, None)
                or parsed.path != REALM_PATH or parsed.username is not None or parsed.query or parsed.fragment):
            raise ValueError('identity_https_issuer_required')
        self.host = parsed.hostname
        super().__init__(verify=context, trust_env=False)

    def handle_request(self, request):
        if (request.url.scheme != 'https' or request.url.host != self.host or request.url.port not in (None, 443)
                or not allowed_path(request.url.path)):
            raise httpx.RequestError('identity_target_invalid', request=request)
        headers = request.headers.copy()
        headers['host'] = self.host
        private = httpx.Request(request.method, request.url.copy_with(host=PRIVATE_HOST), headers=headers,
                                stream=request.stream, extensions={**request.extensions, 'sni_hostname': self.host})
        return super().handle_request(private)


def _forward(settings, method, path, query, headers, body):
    context = ssl.create_default_context(cafile=settings.ca_certificate)
    transport = PrivateTransport(settings.issuer, context)
    url = httpx.URL(settings.issuer).copy_with(path=path, query=query or None)
    with httpx.Client(transport=transport, follow_redirects=False, trust_env=False, timeout=15) as client:
        upstream = client.request(method, url, headers=headers, content=body)
    response = Response(upstream.content, status_code=upstream.status_code, headers={
        'cache-control': 'no-store', 'x-content-type-options': 'nosniff',
    })
    for name, value in upstream.headers.multi_items():
        if name in RESPONSE_HEADERS or (name == 'set-cookie' and COOKIE.fullmatch(value.partition('=')[0])):
            response.headers.append(name, value)
    return response


def router_for(get_identity):
    router = APIRouter()

    @router.api_route(REALM_PATH, methods=['GET', 'HEAD', 'POST', 'OPTIONS'])
    @router.api_route(REALM_PATH + '/{tail:path}', methods=['GET', 'HEAD', 'POST', 'OPTIONS'])
    @router.api_route('/resources/{tail:path}', methods=['GET', 'HEAD'])
    async def proxy(request: Request):
        manager = get_identity()
        if (manager is None or not manager.settings.cohosted
                or os.environ.get('MODULINKR_INSTALLATION_PLATFORM') != 'container'):
            return Response(status_code=404)
        settings = manager.settings
        host = urlsplit(settings.issuer).hostname
        path = request.scope['path']
        if not allowed_path(path):
            return Response(status_code=404)
        if (request.url.scheme != 'https' or request.headers.getlist('host') not in ([host], [host + ':443'])
                or request.headers.getlist('origin') not in ([], ['https://' + host])
                or request.method == 'POST' and request.headers.get('sec-fetch-site') not in (None, 'same-origin')):
            return Response(status_code=403)
        length = request.headers.get('content-length', '0')
        if not length.isascii() or not length.isdigit():
            return Response(status_code=400)
        if len(length) > 8 or int(length) > MAX_BODY:
            return Response(status_code=413)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY:
                return Response(status_code=413)
            body.extend(chunk)
        headers = {key: request.headers[key] for key in REQUEST_HEADERS if key in request.headers}
        # La sesión del visor y la de puesta en marcha nunca salen hacia Keycloak.
        cookies = [item.strip() for item in request.headers.get('cookie', '').split(';')
                   if COOKIE.fullmatch(item.strip().partition('=')[0])]
        if cookies:
            headers['cookie'] = '; '.join(cookies)
        try:
            return await run_in_threadpool(_forward, settings, request.method, path,
                                           request.scope['query_string'], headers, bytes(body))
        except (httpx.HTTPError, OSError, ValueError):
            return Response(status_code=502, headers={'cache-control': 'no-store'})

    return router
