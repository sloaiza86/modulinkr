"""Configuración y envío de correo desde la VM."""
from contextlib import contextmanager
from dataclasses import dataclass, field
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate, make_msgid
from hashlib import sha256
import ipaddress
import os
from pathlib import Path
import re
import smtplib
import sqlite3
import ssl
import stat
import time
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from .context import principal, registry_context
from .errors import ApiError
from .identities import authoritative_gateway
from .user_routes import bearer, service


router = APIRouter(prefix='/smtp')
SMTP_SECONDS = 12
CONNECT_SECONDS = 4
TEST_INTERVAL_SECONDS = 20
DNS_LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')
SETTINGS_FIELDS = ('host', 'port', 'security', 'sender_address', 'sender_name', 'username')
AUTH_FIELDS = ('host', 'port', 'security', 'username')
DEFAULTS = dict(host='', port=587, security='starttls', sender_address='', sender_name='', username='')
FAILURE_STATUS = {
    'smtp_unreachable': 502, 'smtp_tls_failed': 502, 'smtp_auth_failed': 502,
    'smtp_recipient_rejected': 502, 'smtp_delivery_rejected': 502, 'smtp_test_unconfirmed': 502,
}


def host_name(value):
    value = value.strip().rstrip('.').lower()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        if not value or not all(DNS_LABEL.fullmatch(label) for label in value.split('.')):
            raise ValueError('smtp_host_invalid') from None
    return value


def mailbox(value):
    value = value.strip()
    try:
        if not value.isascii() or any(char.isspace() for char in value):
            raise ValueError()
        address = Address(addr_spec=value)
        if not address.username or not address.domain or address.addr_spec != value:
            raise ValueError()
        return address.username + '@' + host_name(address.domain)
    except (HeaderParseError, ValueError):
        raise ValueError('smtp_address_invalid') from None


class SmtpInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(strict=True, ge=0, le=2**63 - 2)
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(strict=True, ge=1, le=65535)
    security: Literal['starttls', 'tls']
    sender_address: str = Field(min_length=3, max_length=254)
    sender_name: str = Field(max_length=128)
    username: str = Field(max_length=254)
    password: SecretStr = Field(default=SecretStr(''), max_length=1024)

    @field_validator('host')
    @classmethod
    def validate_host(cls, value):
        return host_name(value)

    @field_validator('sender_address')
    @classmethod
    def validate_sender(cls, value):
        return mailbox(value)

    @field_validator('sender_name', 'username')
    @classmethod
    def validate_text(cls, value, info):
        if (value and not value.isprintable()) or (info.field_name == 'username' and not value.isascii()):
            raise ValueError('smtp_text_invalid')
        return value.strip()

    @field_validator('password')
    @classmethod
    def validate_password(cls, value):
        password = value.get_secret_value()
        if password and (not password.isascii() or not password.isprintable()):
            raise ValueError('smtp_password_invalid')
        return value


class SmtpTest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(strict=True, ge=0, le=2**63 - 2)
    recipient: str = Field(min_length=3, max_length=254)
    request_id: str = Field(pattern=r'^[0-9a-f]{32}$')

    @field_validator('recipient')
    @classmethod
    def validate_recipient(cls, value):
        return mailbox(value)


@dataclass(frozen=True)
class SmtpConfiguration:
    host: str
    port: int
    security: str
    sender_address: str
    sender_name: str
    username: str
    password: str = field(repr=False)


class SmtpStore:
    def __init__(self, path):
        self.path = Path(path).absolute()

    @contextmanager
    def connection(self, *, write=False):
        try:
            try:
                flags = (os.O_RDWR | os.O_CREAT if write else os.O_RDONLY) | os.O_NOFOLLOW | os.O_NONBLOCK
                descriptor = os.open(self.path, flags, 0o600)
            except FileNotFoundError:
                if write:
                    raise
                yield None
                return
            try:
                info = os.fstat(descriptor)
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
                    raise OSError('smtp_store_permissions_invalid')
            finally:
                os.close(descriptor)
            conn = sqlite3.connect(self.path.as_uri() + ('?mode=rw' if write else '?mode=ro'), uri=True, timeout=3)
            conn.row_factory = sqlite3.Row
            try:
                with conn:
                    if write:
                        conn.execute('BEGIN IMMEDIATE')
                        conn.execute('''CREATE TABLE IF NOT EXISTS smtp_config (
                            deployment_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, host TEXT NOT NULL, port INTEGER NOT NULL,
                            security TEXT NOT NULL, sender_address TEXT NOT NULL, sender_name TEXT NOT NULL, username TEXT NOT NULL,
                            password TEXT NOT NULL)''')
                        conn.execute('''CREATE TABLE IF NOT EXISTS smtp_test_requests (
                            deployment_id TEXT NOT NULL, request_id TEXT NOT NULL, actor TEXT NOT NULL, revision INTEGER NOT NULL,
                            recipient_hash TEXT NOT NULL, created_at REAL NOT NULL, result TEXT NOT NULL,
                            PRIMARY KEY (deployment_id, request_id))''')
                    yield conn
            finally:
                conn.close()
        except (OSError, sqlite3.Error):
            raise ApiError(503, 'smtp_store_unavailable') from None

    @staticmethod
    def current(conn, deployment):
        if conn is None or conn.execute("SELECT 1 FROM sqlite_master WHERE name='smtp_config'").fetchone() is None:
            return 0, None
        row = conn.execute('SELECT * FROM smtp_config WHERE deployment_id=?', (deployment,)).fetchone()
        if row is None:
            return 0, None
        return row['revision'], SmtpConfiguration(**{key: row[key] for key in (*SETTINGS_FIELDS, 'password')})

    def load(self, deployment):
        with self.connection() as conn:
            return self.current(conn, deployment)

    def save(self, deployment, body):
        with self.connection(write=True) as conn:
            revision, previous = self.current(conn, deployment)
            if revision != body.revision:
                raise ApiError(409, 'smtp_revision_conflict')
            password = body.password.get_secret_value()
            if not body.username:
                password = ''
            elif not password:
                if previous is None or not all(getattr(previous, name) == getattr(body, name) for name in AUTH_FIELDS):
                    raise ApiError(400, 'smtp_password_required')
                password = previous.password
            value = SmtpConfiguration(**{key: getattr(body, key) for key in SETTINGS_FIELDS}, password=password)
            conn.execute('''INSERT INTO smtp_config VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(deployment_id) DO UPDATE SET revision=excluded.revision, host=excluded.host,
                port=excluded.port, security=excluded.security, sender_address=excluded.sender_address,
                sender_name=excluded.sender_name, username=excluded.username, password=excluded.password''',
                (deployment, revision + 1, *(getattr(value, key) for key in SETTINGS_FIELDS), password))
            return revision + 1, value

    def claim_test(self, deployment, actor, body):
        now = time.time()
        recipient_hash = sha256(body.recipient.encode()).hexdigest()
        with self.connection(write=True) as conn:
            previous = conn.execute('SELECT * FROM smtp_test_requests WHERE deployment_id=? AND request_id=?',
                                    (deployment, body.request_id)).fetchone()
            if previous is not None:
                if (previous['actor'], previous['revision'], previous['recipient_hash']) != (actor, body.revision, recipient_hash):
                    raise ApiError(409, 'smtp_test_conflict')
                return None, previous['result']
            revision, value = self.current(conn, deployment)
            if revision != body.revision:
                raise ApiError(409, 'smtp_revision_conflict')
            if value is None:
                raise ApiError(409, 'smtp_not_configured')
            if conn.execute('SELECT 1 FROM smtp_test_requests WHERE deployment_id=? AND created_at>? LIMIT 1',
                            (deployment, now - TEST_INTERVAL_SECONDS)).fetchone():
                raise ApiError(429, 'smtp_test_rate_limited')
            conn.execute('INSERT INTO smtp_test_requests VALUES(?,?,?,?,?,?,?)',
                         (deployment, body.request_id, actor, body.revision, recipient_hash, now, 'smtp_test_unconfirmed'))
            return value, None

    def finish_test(self, deployment, request_id, result):
        with self.connection(write=True) as conn:
            conn.execute('UPDATE smtp_test_requests SET result=? WHERE deployment_id=? AND request_id=?',
                         (result, deployment, request_id))


def snapshot(revision, value):
    settings = DEFAULTS.copy() if value is None else {key: getattr(value, key) for key in SETTINGS_FIELDS}
    settings['password_configured'] = bool(value and value.password)
    return dict(revision=revision, state='configured' if value else 'unconfigured', settings=settings)


class SmtpFailure(Exception):
    pass


def send_mail(configuration, recipient, subject, text, *, tls_context=None, html=None):
    """Entrega un mensaje y exige aceptación SMTP del contenido."""
    message = EmailMessage(policy=SMTP)
    message['From'] = Address(configuration.sender_name, addr_spec=configuration.sender_address)
    message['To'] = Address(addr_spec=recipient)
    message['Subject'] = subject
    message['Date'] = formatdate()
    message['Message-ID'] = make_msgid(domain='modulinkr.local')
    message.set_content(text, cte='quoted-printable')
    if html is not None:
        message.add_alternative(html, subtype='html', cte='quoted-printable')
    context = tls_context or ssl.create_default_context()
    deadline = time.monotonic() + SMTP_SECONDS
    session = None
    phase = 'connect'

    def budget():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        session.sock.settimeout(min(CONNECT_SECONDS, remaining))

    try:
        if configuration.security == 'tls':
            session = smtplib.SMTP_SSL(configuration.host, configuration.port, local_hostname='modulinkr.local',
                                       timeout=CONNECT_SECONDS, context=context)
        else:
            session = smtplib.SMTP(configuration.host, configuration.port, local_hostname='modulinkr.local',
                                   timeout=CONNECT_SECONDS)
            phase = 'tls'
            budget()
            session.starttls(context=context)
        if configuration.username:
            phase = 'auth'
            budget()
            session.login(configuration.username, configuration.password)
        else:
            phase = 'mail'
            budget()
            if session.ehlo()[0] != 250:
                raise SmtpFailure('smtp_delivery_rejected')
        phase = 'mail'
        budget()
        if session.mail(configuration.sender_address)[0] != 250:
            raise SmtpFailure('smtp_delivery_rejected')
        budget()
        if session.rcpt(recipient)[0] not in (250, 251, 252):
            raise SmtpFailure('smtp_recipient_rejected')
        phase = 'data'
        budget()
        if session.data(message.as_bytes())[0] != 250:
            raise SmtpFailure('smtp_delivery_rejected')
    except ssl.SSLError:
        raise SmtpFailure('smtp_test_unconfirmed' if phase == 'data' else 'smtp_tls_failed') from None
    except smtplib.SMTPDataError:
        raise SmtpFailure('smtp_delivery_rejected') from None
    except smtplib.SMTPException:
        code = {'tls': 'smtp_tls_failed', 'auth': 'smtp_auth_failed'}
        if phase == 'data':
            # El servidor puede haber aceptado el contenido antes de cerrar la conexión.
            raise SmtpFailure('smtp_test_unconfirmed') from None
        raise SmtpFailure(code.get(phase, 'smtp_unreachable')) from None
    except OSError:
        raise SmtpFailure('smtp_test_unconfirmed' if phase == 'data' else 'smtp_unreachable') from None
    finally:
        if session is not None:
            session.close()


def authorized(request, *permissions):
    gateway = principal()
    gateway.require('identity.renew')
    with registry_context.get().connection() as conn:
        if not authoritative_gateway(conn, gateway):
            raise ApiError(403, 'permission_denied')
    management = service(request)
    with management.store.connection() as conn:
        if permissions:
            actor = management.actor(bearer(request), gateway, conn, permissions=permissions)
        else:
            actor = management.actor(bearer(request), gateway, conn, admin=True)
        request.state.integration_admin = actor.get('profile', {}).get('administrator') is True
        request.state.integration_permissions = actor.get('permissions', ())
    return gateway.deployment_id, actor['user']['id']


@router.get('')
def get_smtp_settings(request: Request):
    deployment, _ = authorized(request)
    return snapshot(*request.app.state.smtp_store.load(deployment))


@router.post('')
def save_smtp_settings(body: SmtpInput, request: Request):
    deployment, _ = authorized(request)
    return snapshot(*request.app.state.smtp_store.save(deployment, body))


@router.post('/test')
def send_smtp_test(body: SmtpTest, request: Request):
    deployment, actor = authorized(request)
    store = request.app.state.smtp_store
    configuration, result = store.claim_test(deployment, actor, body)
    if configuration is not None:
        try:
            send_mail(configuration, body.recipient, 'Correo de prueba de ModuLinkr',
                      'Este mensaje confirma que el servidor SMTP recibió el correo de prueba de ModuLinkr.')
            result = 'accepted'
        except SmtpFailure as error:
            result = str(error)
        store.finish_test(deployment, body.request_id, result)
    if result != 'accepted':
        raise ApiError(FAILURE_STATUS[result], result)
    return {'state': result}
