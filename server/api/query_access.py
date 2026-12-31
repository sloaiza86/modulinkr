"""Túneles SSH de consulta sin sesiones interactivas ni reenvíos arbitrarios."""
import asyncio
from contextlib import closing, suppress
import logging
import os
from pathlib import Path
import stat
import struct
import sys
import time

import asyncssh
import psycopg2

HOST = '127.0.0.1'
PORT = 2222
USER = 'modulinkr-query'
STATE = Path('/var/lib/modulinkr-query')
COMPOSE_STATE = Path('/var/lib/modulinkr/query')
HEALTH = Path('/var/lib/modulinkr/health-external_database')
LOG = logging.getLogger('modulinkr.query')


def identity(path):
    if not path.exists():
        key = asyncssh.generate_private_key('ssh-ed25519')
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as stream:
            stream.write(key.export_private_key())
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError('query_host_key_invalid')
    return asyncssh.read_private_key(path)


def synchronize(database, fingerprint, listening):
    with closing(psycopg2.connect(dbname=database, host='/var/run/postgresql', user=USER,
                                  connect_timeout=3, options='-c statement_timeout=3000')) as connection:
        with connection, connection.cursor() as cursor:
            cursor.execute("""SELECT fingerprint, client_id FROM modulinkr_queries.clients c
                JOIN pg_roles r ON r.oid=c.role_id AND r.rolname=c.client_id
                WHERE r.rolcanlogin AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication
                OR r.rolbypassrls) AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member=r.oid)""")
            clients = dict(cursor.fetchall())
            if clients and not listening:
                return clients
            cursor.execute("""INSERT INTO modulinkr_queries.health(host_key,updated_at) VALUES(%s,now())
                ON CONFLICT (singleton) DO UPDATE SET host_key=excluded.host_key,updated_at=now()""", (fingerprint,))
            return clients


async def startup(reader, writer, role, database):
    """Fija el rol y la base de datos de la clave SSH antes de abrir la conexión local."""
    for _ in range(3):
        length, version = struct.unpack('!II', await reader.readexactly(8))
        if length == 8 and version in (80877103, 80877104):
            # El cifrado termina en el túnel. El servidor local exige autenticación SCRAM.
            writer.write(b'N')
            await writer.drain()
            continue
        if not 10 <= length <= 10000 or version not in (196608, 196610):
            break
        fields = (await reader.readexactly(length - 8)).split(b'\0')
        if fields[-2:] != [b'', b''] or len(fields) % 2:
            break
        parameters = dict(zip(fields[:-2:2], fields[1:-2:2]))
        if (parameters.get(b'user') != role.encode() or parameters.get(b'database') != database.encode()
                or len(parameters) != len(fields) // 2 - 1):
            break
        # Se crea un inicio limpio. Las opciones del cliente no alteran la sesión del servidor.
        data = b'user\0' + role.encode() + b'\0database\0' + database.encode() + b'\0client_encoding\0UTF8\0\0'
        return struct.pack('!II', len(data) + 8, 196608) + data
    raise ValueError('query_target_invalid')


async def relay(reader, writer):
    while chunk := await reader.read(65536):
        writer.write(chunk)
        await writer.drain()


async def tunnel(reader, writer, role, database, port=5432):
    upstream = None
    tasks = []
    try:
        async with asyncio.timeout(12):
            packet = await startup(reader, writer, role, database)
            server, upstream = await asyncio.open_connection(HOST, port)
            upstream.write(packet)
            await upstream.drain()
            challenge = await server.readexactly(9)
            # Evita aceptar una conexión si la configuración local permite omitir la contraseña.
            if challenge[:1] != b'R' or int.from_bytes(challenge[5:], 'big') != 10:
                return
            writer.write(challenge)
            await writer.drain()
        tasks = [asyncio.create_task(relay(reader, upstream)), asyncio.create_task(relay(server, writer))]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except (OSError, EOFError, ValueError, asyncssh.Error):
        pass
    finally:
        for task in tasks:
            task.cancel()
        if upstream:
            upstream.close()
        writer.close()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if upstream:
            with suppress(OSError):
                await upstream.wait_closed()


class QueryServer(asyncssh.SSHServer):
    def __init__(self, policy, database):
        self.policy = policy
        self.database = database
        self.key = None
        self.connection = None
        self.open_channels = 0

    def connection_made(self, connection):
        self.connection = connection
        self.policy.sessions.add(self)
        if len(self.policy.sessions) > 128:
            connection.close()

    def connection_lost(self, exc):
        self.policy.sessions.discard(self)

    def public_key_auth_supported(self):
        return True

    def validate_public_key(self, username, key):
        self.key = key.get_fingerprint() if username == USER else None
        return self.key in self.policy.clients

    def connection_requested(self, dest_host, dest_port, orig_host, orig_port):
        role = self.policy.clients.get(self.key)
        if role is None or (dest_host, dest_port) != (HOST, 5432) or self.open_channels >= 4:
            return False

        async def open_channel(reader, writer):
            if self.open_channels >= 4 or self.policy.clients.get(self.key) != role:
                writer.close()
                return
            self.open_channels += 1
            try:
                await tunnel(reader, writer, role, self.database)
            finally:
                self.open_channels -= 1
        return open_channel


class Policy:
    def __init__(self):
        self.clients = {}
        self.sessions = set()

    def update(self, clients):
        for session in list(self.sessions):
            if session.key is not None and (session.key not in clients or self.clients.get(session.key) != clients[session.key]):
                session.connection.abort()
        self.clients = clients


async def serve(directory):
    key = identity(directory / 'host-key')
    database = os.environ.get('MODULINKR_API_DB_NAME', 'modulinkr')
    policy = Policy()
    listener = None
    while True:
        try:
            clients = await asyncio.to_thread(synchronize, database, key.get_fingerprint(), listener is not None)
            policy.update(clients)
            if clients and listener is None:
                listener = await asyncssh.create_server(lambda: QueryServer(policy, database), '', PORT,
                    server_host_keys=[key], login_timeout=15, keepalive_interval=30, keepalive_count_max=3,
                    password_auth=False, kbdint_auth=False, agent_forwarding=False, x11_forwarding=False)
            if not clients and listener:
                listener.close()
                await listener.wait_closed()
                listener = None
            marker = directory / '.ready'
            marker.write_text('enabled' if clients else 'disabled')
            marker.chmod(0o644)
            marker.replace(directory / 'ready')
        except (psycopg2.Error, OSError):
            policy.update({})
            if listener:
                listener.close()
                await listener.wait_closed()
                listener = None
            with suppress(FileNotFoundError):
                (directory / 'ready').unlink()
            LOG.error('event=query_access_unavailable')
        await asyncio.sleep(3)


if __name__ == '__main__':
    if '--health' in sys.argv:
        marker = COMPOSE_STATE / 'ready'
        if not marker.exists() or time.time() - marker.stat().st_mtime > 20:
            raise SystemExit(1)
        HEALTH.touch()
    else:
        asyncio.run(serve(COMPOSE_STATE if '--compose' in sys.argv else STATE))
