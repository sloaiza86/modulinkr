"""Entrega local de correos de identidad por el SMTP del despliegue."""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import re
import secrets
from threading import Lock
import time

import anyio
from fastapi import APIRouter, Request, Response

from .errors import ApiError
from .smtp_settings import SmtpFailure, mailbox, send_mail

MAIL_PATH = '/internal/identity-mail'
MAIL_HEADER = 'x-modulinkr-identity-mail'
MAX_BODY_BYTES = 64 * 1024
MAX_PENDING = 4
router = APIRouter()


@dataclass
class Delivery:
    deployment: str
    recipient: str
    expires: float
    claimed: bool = False
    accepted: bool = False


class IdentityMail:
    def __init__(self, smtp_store):
        self.smtp_store = smtp_store
        self.pending = {}
        self.lock = Lock()
        self.workers = anyio.CapacityLimiter(MAX_PENDING)

    def available(self, deployment):
        return self.smtp_store.load(deployment)[1] is not None

    @contextmanager
    def reserve(self, deployment, recipient):
        try:
            recipient = mailbox(recipient)
        except (ValueError, AttributeError):
            raise ApiError(409, 'user_email_address_unavailable') from None
        if not self.available(deployment):
            raise ApiError(409, 'user_email_unavailable')
        delivery = Delivery(deployment, recipient, time.monotonic() + 18)
        nonce = secrets.token_hex(32)
        with self.lock:
            if len(self.pending) >= MAX_PENDING:
                raise ApiError(503, 'user_email_delivery_failed')
            self.pending[nonce] = delivery
        try:
            yield nonce
            if not delivery.accepted:
                raise ApiError(503, 'user_email_delivery_failed')
        finally:
            with self.lock:
                self.pending.pop(nonce, None)

    def claim(self, nonce):
        with self.lock:
            delivery = self.pending.get(nonce)
            if delivery is None or delivery.claimed or delivery.expires <= time.monotonic():
                raise ApiError(404, 'identity_mail_unavailable')
            delivery.claimed = True
        return delivery

    def deliver(self, delivery, message):
        try:
            if not isinstance(message, dict) or set(message) != {'recipient', 'subject', 'text', 'html'}:
                raise ValueError()
            address, subject, text, html = (message[key] for key in ('recipient', 'subject', 'text', 'html'))
            if (not isinstance(address, str) or mailbox(address) != delivery.recipient
                    or not isinstance(subject, str) or not 0 < len(subject) <= 255 or not subject.isprintable()
                    or not isinstance(text, str) or not text or not isinstance(html, str)):
                raise ValueError()
            _, configuration = self.smtp_store.load(delivery.deployment)
            if configuration is None:
                raise ValueError()
            send_mail(configuration, delivery.recipient, subject, text, html=html or None)
        except (ValueError, SmtpFailure):
            raise ApiError(502, 'user_email_delivery_failed') from None
        delivery.accepted = True


@router.post(MAIL_PATH, include_in_schema=False, status_code=204)
async def deliver_identity_mail(request: Request):
    relay = request.app.state.identity_mail
    values = request.headers.getlist(MAIL_HEADER)
    if (relay is None or request.client is None or request.client.host != '127.0.0.1'
            or len(values) != 1 or not re.fullmatch(r'[0-9a-f]{64}', values[0])):
        raise ApiError(404, 'identity_mail_unavailable')
    delivery = relay.claim(values[0])
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > MAX_BODY_BYTES:
            raise ApiError(413, 'identity_mail_message_too_large')
    try:
        message = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ApiError(400, 'identity_mail_message_invalid') from None
    # La operación que pidió el correo espera a Keycloak en otro grupo de hilos.
    await anyio.to_thread.run_sync(relay.deliver, delivery, message, limiter=relay.workers)
    return Response(status_code=204)
