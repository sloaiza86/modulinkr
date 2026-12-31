"""La identidad TLS solo se admite desde el proxy autenticado del despliegue."""
import secrets
import time
from urllib.parse import unquote

from starlette.responses import JSONResponse

from consumer import service_diagnostics

from .context import principal_context, database_context, registry_context
from .errors import ApiError

TRACE = service_diagnostics.TRACES['api']


class ClientIdentityMiddleware:
    def __init__(self, app, settings, registry, database, identity_mail_path=None):
        self.app, self.settings, self.registry, self.database = app, settings, registry, database
        self.identity_mail_path = identity_mail_path

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        if scope.get('method') == 'POST' and scope.get('path') == self.identity_mail_path:
            return await self.app(scope, receive, send)
        tokens = []
        try:
            pairs = scope.get('headers', ())
            headers = {}
            for raw, value in pairs:
                name = raw.decode('latin1').lower()
                if name in headers and name.startswith('x-modulinkr-'):
                    raise ApiError(401, 'proxy_identity_invalid')
                headers[name] = value.decode('latin1')
            supplied = headers.get('x-modulinkr-proxy-key', '')
            if not secrets.compare_digest(supplied.encode('utf-8'), self.settings.proxy_secret.encode('utf-8')):
                raise ApiError(401, 'proxy_identity_required')
            if headers.get('x-modulinkr-client-verify') != 'SUCCESS':
                raise ApiError(401, 'client_certificate_required')
            identity = self.registry.authenticate(unquote(headers.get('x-modulinkr-client-cert', '')))
            identity.require('data.read')
            tokens = [(principal_context, principal_context.set(identity)),
                      (database_context, database_context.set(self.database)),
                      (registry_context, registry_context.set(self.registry))]
            scope.setdefault('state', {})['principal'] = identity
        except ApiError as error:
            response = JSONResponse(status_code=error.status_code, content={'error': {'code': error.detail}})
            return await response(scope, receive, send)
        started = time.monotonic()

        async def identified_send(message):
            if message['type'] == 'http.response.start':
                if service_diagnostics.expiry('api'):
                    TRACE.debug('event=diagnostic.request status=%d duration_ms=%d write=%s',
                                message['status'], (time.monotonic() - started) * 1000,
                                scope.get('method') not in ('HEAD', 'GET'))
                protected = {b'x-modulinkr-gateway-uid', b'x-modulinkr-deployment-id'}
                message = {**message, 'headers': [(name, value) for name, value in message.get('headers', ()) if name.lower() not in protected]
                    + [(b'x-modulinkr-gateway-uid', identity.device_uid.encode()),
                       (b'x-modulinkr-deployment-id', identity.deployment_id.encode())]}
            await send(message)
        try:
            await self.app(scope, receive, identified_send)
        finally:
            for variable, token in reversed(tokens):
                variable.reset(token)
