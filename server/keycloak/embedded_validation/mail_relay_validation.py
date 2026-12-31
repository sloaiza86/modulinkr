"""Valida la entrega desde Keycloak por el SMTP del despliegue y la API en loopback."""
from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict
from email import message_from_bytes
import json
import os
from pathlib import Path
import secrets
import socket
import tempfile
from threading import Thread
import time
from unittest.mock import patch

import uvicorn

from server.api.app import create_app
from server.api.configuration import Settings
from server.api.identity_mail import MAIL_PATH, MAX_PENDING
from server.api.smtp_settings import SmtpInput
from server.api.tests.smtp_fixture import smtp_sink
from server.api.user_provider import ManagementSettings
from server.keycloak.management import configure
from server.keycloak.realm import OWNER_ATTRIBUTE
from .email_validation import NativeMailChecks
from .run_validation import GatewayAdapter, prepare_realm, require


@contextmanager
def local_api(app):
    # Se reserva el puerto antes del envío para asegurar que el callback llega a esta instancia.
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 8081))
        config = uvicorn.Config(app, log_level='critical', proxy_headers=False, access_log=False)
        server = uvicorn.Server(config)
        thread = Thread(target=server.run, kwargs={'sockets': [listener]})
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started:
                require(thread.is_alive() and time.monotonic() < deadline, 'mail_callback_api_started')
                time.sleep(0.02)
            yield
        finally:
            server.should_exit = True
            thread.join(timeout=8)
            require(not thread.is_alive(), 'mail_callback_api_stopped')


def validate(base, api, certificate):
    realm, identity, _, _, _, client, client_secret, callback, _ = prepare_realm(api)
    issuer = base + '/realms/' + realm
    origin = callback.removesuffix('/auth/callback')
    deployment = '123456abcdef'
    recipient = 'relay-viewer@example.invalid'
    sender = 'relay-sender@example.invalid'
    with ExitStack() as stack:
        stack.callback(api.call, '/admin/realms/' + realm, 'DELETE', expected=(204,))
        owner = secrets.token_hex(16)
        identity.call('', 'PUT', {'attributes':{OWNER_ATTRIBUTE:owner}}, (204,))
        client_state = identity.call('/clients?clientId=' + client)[0]
        identity.call('/clients/' + client_state['id'], 'PUT', {'attributes':dict(client_state['attributes'], **{OWNER_ATTRIBUTE:owner})}, (204,))
        bindings = {client:dict(deployment_id=deployment, origin=origin)}
        secret = configure(identity, {'installation_id':owner}, bindings)
        require(not identity.call().get('smtpServer'), 'realm_smtp_unconfigured')
        identity.call('/users', 'POST', dict(username='relay-viewer', enabled=True, emailVerified=False, email=recipient), (201,))
        user = identity.call('/users?username=relay-viewer&exact=true')[0]
        root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='modulinkr-relay-')))
        sink = stack.enter_context(smtp_sink(root))
        stack.enter_context(patch.dict(os.environ, SSL_CERT_FILE=str(sink.root_certificate)))
        settings_file = root / 'management.json'
        management = ManagementSettings(issuer, base, 'modulinkr-management', secret, bindings,
                                        str(root/'users.sqlite'), str(certificate))
        with open(settings_file, 'x', opener=lambda name, flags: os.open(name, flags, 0o600)) as output:
            json.dump(asdict(management), output)
        settings = Settings(str(root/'registry.sqlite'), secrets.token_hex(32), user_management_config=str(settings_file))
        app = create_app(settings)
        provider = app.state.user_management.provider
        relay = app.state.identity_mail
        require(relay is provider.identity_mail and relay.workers.total_tokens == MAX_PENDING, 'synchronous_api_factory_creates_mail_limiter')
        app.state.smtp_store.save(deployment, SmtpInput(revision=0, host=sink.hostname, port=sink.port,
                                  security='starttls', sender_address=sender, sender_name='ModuLinkr', username=sink.username,
                                  password=sink.password))
        callback_status = []

        @app.middleware('http')
        async def observe_callback(request, call_next):
            response = await call_next(request)
            if request.url.path == MAIL_PATH:
                callback_status.append(response.status_code)
            return response

        stack.enter_context(local_api(app))

        def adapter():
            return stack.enter_context(closing(GatewayAdapter(issuer, client, client_secret, callback, ca_certificate=certificate)))

        class DeliveryLog:
            @property
            def messages(self):
                return [([entry['recipient']], entry['data']) for entry in sink.messages]

        mail = NativeMailChecks(DeliveryLog(), adapter, origin)
        for purpose, actions in [('invitation',['VERIFY_EMAIL','UPDATE_PASSWORD']), ('password_reset',['UPDATE_PASSWORD']), ('verify_email',['VERIFY_EMAIL'])]:
            if 'VERIFY_EMAIL' in actions:
                identity.call('/users/' + user['id'], 'PUT', {'emailVerified':False}, (204,))
            token, _ = mail.receive(recipient, lambda: provider.email(user['id'], client, actions, recipient))
            entry = sink.messages[-1]
            body = message_from_bytes(entry['data'])
            require(entry['sender'] == sender and entry['secured'] and entry['authenticated'], 'deployment_smtp_tls_auth_and_envelope')
            require(body.is_multipart() and {p.get_content_type() for p in body.walk()} >= {'text/plain','text/html'},
                    'rendered_identity_mail_includes_text_and_html')
            if purpose == 'verify_email':
                flow, completed = mail.confirm(token, purpose)
                require(completed['step'] == 'recovery_complete' and flow.tokens is None, 'relay_verify_email_completed')
                mail.reject(token)
            else:
                mail.set_password(token, purpose)
            require(identity.call('/users/' + user['id'])['emailVerified'], 'relay_verified_current_address')
        require(callback_status == [204, 204, 204] and not relay.pending, 'each_callback_consumed_once')
        return dict(keycloak_version='26.8.1', accepted_messages=len(sink.messages), callback_status=callback_status,
                    realm_smtp_configured=False, smtp_starttls=True, smtp_authenticated=True, external_deliveries=0)
