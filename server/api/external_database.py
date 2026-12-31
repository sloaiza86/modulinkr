"""Altas y revocaciones de lectores de PostgreSQL por despliegue."""
import base64
import hashlib
import re
import secrets
from contextlib import contextmanager

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, rsa
from fastapi import APIRouter, Request, Response
import psycopg2
from psycopg2.extensions import encrypt_password
from pydantic import BaseModel, ConfigDict, Field

from .errors import ApiError
from .mqtt_routes import broker_endpoint
from .smtp_settings import authorized
from .user_policy import integration_status

router = APIRouter(prefix='/external-database')
VIEWS = ['measurements', 'catalog', 'events', 'alarms']
USER = 'modulinkr-query'
PORT = 2222


class ClientInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    name: str = Field(max_length=64)
    public_key: str = Field(max_length=8192)


def fingerprint(value):
    try:
        text = value.strip()
        if '\n' in text or '\r' in text or not text.startswith(('ssh-ed25519 ', 'ssh-rsa ')):
            raise ValueError()
        key = serialization.load_ssh_public_key(text.encode())
        if not (isinstance(key, ed25519.Ed25519PublicKey)
                or isinstance(key, rsa.RSAPublicKey) and 3072 <= key.key_size <= 8192):
            raise ValueError()
        canonical = key.public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
        raw = base64.b64decode(canonical.split()[1], validate=True)
        return 'SHA256:' + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip('=')
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ApiError(400, 'external_database_invalid_key') from None


@contextmanager
def session(request, *, write=False):
    permission = 'integrations.database.credentials' if write else 'integrations.database.view'
    deployment, _ = authorized(request, permission)
    host = broker_endpoint(request)['host']
    try:
        with request.app.state.database.connection(deployment) as connection:
            if write:
                connection.set_session(readonly=False)
            with connection.cursor() as cursor:
                yield cursor, deployment, host
    except psycopg2.errors.UniqueViolation:
        raise ApiError(409, 'external_database_duplicate') from None
    except psycopg2.errors.ProgramLimitExceeded:
        raise ApiError(409, 'external_database_limit') from None
    except psycopg2.Error:
        raise ApiError(503, 'external_database_unavailable') from None


def snapshot(cursor, deployment, host):
    cursor.execute("""SELECT current_database(), h.host_key,
        h.updated_at > now() - interval '20 seconds'
        AND to_regclass(%s) IS NOT NULL AND to_regclass(%s) IS NOT NULL
        FROM (SELECT true AS singleton) t LEFT JOIN modulinkr_queries.health h USING(singleton)""",
        ('ml_' + deployment + '.identity_catalogs', 'ml_' + deployment + '.samples'))
    database, host_key, available = cursor.fetchone()
    cursor.execute("""SELECT client_id,name,fingerprint,created_at FROM modulinkr_queries.clients
                      WHERE deployment=%s ORDER BY created_at,client_id""", (deployment,))
    clients = [dict(client_id=client, name=name, fingerprint=key, created_at=timestamp)
               for client, name, key, timestamp in cursor.fetchall()]
    return dict(available=bool(available), enabled=bool(clients), host=host, port=PORT,
                host_key=host_key or '', username=USER, database=database,
                schema='query_' + deployment, views=VIEWS, clients=clients)


@router.get('/status')
def external_database_status(request: Request):
    with session(request) as scope:
        return integration_status(request, 'database', snapshot(*scope))


@router.post('/clients')
def create_external_database_client(request: Request, response: Response, body: ClientInput):
    with session(request, write=True) as (cursor, deployment, host):
        name = body.name.strip()
        if not name or not name.isprintable():
            raise ApiError(400, 'external_database_invalid_name')
        key = fingerprint(body.public_key)
        if not snapshot(cursor, deployment, host)['available']:
            raise ApiError(503, 'external_database_unavailable')
        client = 'mlq_' + secrets.token_hex(12)
        password = secrets.token_urlsafe(32)
        verifier = encrypt_password(password, client, cursor.connection, 'scram-sha-256')
        cursor.execute('SELECT modulinkr_queries.provision(%s,%s,%s,%s,%s)',
                       (deployment, client, name, key, verifier))
        status = snapshot(cursor, deployment, host)
    response.headers['Cache-Control'] = 'no-store'
    return dict(client_id=client, password=password, status=status)


@router.delete('/clients/{client_id}')
def revoke_external_database_client(request: Request, client_id: str):
    with session(request, write=True) as (cursor, deployment, host):
        if not re.fullmatch('mlq_[a-f0-9]{24}', client_id):
            raise ApiError(404, 'external_database_not_found')
        cursor.execute('SELECT modulinkr_queries.revoke_client(%s,%s)', (deployment, client_id))
        if not cursor.fetchone()[0]:
            raise ApiError(404, 'external_database_not_found')
        return snapshot(cursor, deployment, host)
