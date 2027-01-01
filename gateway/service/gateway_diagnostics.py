"""Recogida local del journal con retención limitada y exclusión de secretos."""
from contextlib import closing
import argparse
import hashlib
import json
import logging
import re
import sqlite3
import subprocess
import time
import threading
import zlib
from pathlib import Path

MAX_BYTES = 50 * 1024 * 1024
MAX_AGE = 7 * 86400
_PRUNE_INTERVAL = 60
_FILTERS_PER_PAGE = 20
UNITS = {'modulinkr-gateway.service', 'modulinkr-web.service', 'modulinkr-bacnet.service',
         'modulinkr-wifi-recovery.service', 'NetworkManager.service', 'wpa_supplicant.service'}
SENSITIVE = re.compile(r'(?i)(?:password|passwd|passphrase|psk|secret|token|authorization|credential|contrase(?:ñ|n)a|clave|sec_key|mqtt_pass|cfg[:_ ]data|"security"\s*:|"transport"\s*:)')
URI_AUTH = re.compile(r'(?i)\b([a-z][a-z0-9+.-]*://)[^\s/@]+(?::[^\s/@]*)?@')
NETWORK_REASON = re.compile(r'''\breason[=\s]+['"]?(no-secrets|ssid-not-found|supplicant-timeout|supplicant-disconnect|supplicant-failed|WRONG_KEY|AUTH_FAILED)(?=['"\s,;)\]]|$)''')


def entry(record):
    message = record.get('MESSAGE')
    if not isinstance(message, str):
        return None
    unit = str(record.get('_SYSTEMD_UNIT', ''))
    boot = str(record.get('_BOOT_ID', ''))[:64]
    kernel = record.get('_TRANSPORT') == 'kernel'
    if unit not in UNITS and not kernel:
        return None
    cursor = record.get('__CURSOR')
    try:
        occurred = int(record['__REALTIME_TIMESTAMP']) / 1000000
        priority = int(record.get('PRIORITY', 6))
    except (ValueError, TypeError, KeyError, OverflowError):
        return None
    if not isinstance(cursor, str) or not cursor or occurred <= 0:
        return None
    if 'event=diagnostic.trace ' in message and 'modulinkr.diagnostic' in message:
        priority = 7
    message = URI_AUTH.sub(r'\1[credenciales omitidas]@', message)
    if SENSITIVE.search(message):
        # Solo se recuperan códigos públicos conocidos, nunca el resto del texto sensible.
        reason = NETWORK_REASON.search(message) if unit in ('NetworkManager.service', 'wpa_supplicant.service') else None
        message = '[Contenido omitido por contener datos de configuración o credenciales]'
        if reason:
            message += ' network_reason=' + reason[1]
    message = ''.join(char for char in message if char in '\n\t' or ord(char) >= 32)[:8192]
    return (cursor, occurred, 'kernel' if kernel else unit, boot, min(7, max(0, priority)), message)


# El colector acepta 8192 caracteres UTF-8 y 256 bytes para el servicio.
MAX_SEARCH_BYTES = 8192 * 4 + 256
BLOCK_SIZE = 1024
# Los 128 sellos caben en una página de 4096 bytes incluso con identificadores grandes.
_MAX_BLOCKS = 128
_SCHEMA = {
    'diagnostic_blocks': """CREATE TABLE diagnostic_blocks(block INTEGER PRIMARY KEY,
        version BLOB NOT NULL CHECK(typeof(version)='blob' AND length(version)=16))""",
    'block_insert': f'''CREATE TRIGGER block_insert AFTER INSERT ON diagnostic_lines
        BEGIN DELETE FROM diagnostic_blocks WHERE block = NEW.id / {BLOCK_SIZE}; END''',
    'block_delete': f'''CREATE TRIGGER block_delete AFTER DELETE ON diagnostic_lines
        BEGIN DELETE FROM diagnostic_blocks WHERE block = OLD.id / {BLOCK_SIZE}; END''',
    # REPLACE puede retirar una fila con el mismo cursor sin activar el disparador de borrado.
    'block_replace': f'''CREATE TRIGGER block_replace BEFORE INSERT ON diagnostic_lines
        BEGIN DELETE FROM diagnostic_blocks WHERE block =
            (SELECT id / {BLOCK_SIZE} FROM diagnostic_lines WHERE cursor=NEW.cursor); END''',
    'block_update': f'''CREATE TRIGGER block_update BEFORE UPDATE ON diagnostic_lines
        BEGIN DELETE FROM diagnostic_blocks WHERE block IN (OLD.id / {BLOCK_SIZE}, NEW.id / {BLOCK_SIZE},
            (SELECT id / {BLOCK_SIZE} FROM diagnostic_lines WHERE cursor=NEW.cursor)); END''',
}


def _schema(connection):
    return dict(connection.execute("""SELECT name,sql FROM sqlite_master WHERE name IN
        ('diagnostic_blocks','block_insert','block_delete','block_replace','block_update')"""))


def indexed_blocks(connection):
    """Devuelve los sellos válidos de los bloques cerrados en la instantánea del visor."""
    if not connection.in_transaction or _schema(connection) != _SCHEMA:
        return []
    rows = connection.execute('''SELECT block,
            CASE WHEN typeof(version)='blob' AND length(version)=16 THEN version END
        FROM diagnostic_blocks WHERE block >= 0 AND block < (SELECT max(id) / ? FROM diagnostic_lines)
        ORDER BY block DESC LIMIT ?''', (BLOCK_SIZE, _MAX_BLOCKS)).fetchall()
    result = [(block, version) for block, version in reversed(rows) if version is not None]
    if len({version for _, version in result}) != len(result):
        return []
    return result


def block_is_current(connection, block, version):
    """Se comprueba un único sello sin reconstruir el catálogo en cada página."""
    if not connection.in_transaction or _schema(connection) != _SCHEMA:
        return False
    rows = connection.execute("""SELECT block FROM diagnostic_blocks WHERE version=?
        AND block>=0 AND block < (SELECT max(id) / ? FROM diagnostic_lines) LIMIT 2""",
                              (version, BLOCK_SIZE)).fetchall()
    return len(rows) == 1 and rows[0][0] == block


# El cambio de alfabeto invalida la huella de los filtros anteriores.
# Hasta que el colector los renueva se consulta el texto con los permisos del lector.
_SEARCH_TABLE = """CREATE TABLE diagnostic_pairs(block INTEGER PRIMARY KEY, pairs BLOB NOT NULL)"""
_ALPHABET = bytes(c - 97 if 97 <= c <= 122 else 26 if 48 <= c <= 57 else min(30, 27 + c % 5)
                  for c in bytes(range(256)).lower())
_PAIR_BYTES = 32 * 32 // 8
_BOUNDARY = re.compile(rb'([a-z]{5}[^a-z0-9])(?=([a-z]{5}))')
_RUNS = tuple(bytes([26]) * n for n in range(4, 33, 4))
_WINDOW = 16 * 1024


def _pairs(value):
    pairs = set()
    # El solapamiento conserva las secuencias de hasta 32 bytes entre ventanas.
    for start in range(0, len(value), _WINDOW):
        part = value[start:start + _WINDOW + 31]
        symbols = part.translate(_ALPHABET)
        pairs.update(zip(symbols, symbols[1:]))
        # La última fila se reserva para las longitudes de las series de cifras.
        for bit, run in enumerate(_RUNS):
            if run not in symbols:
                break
            pairs.add((31, bit))
        # Se marcan dos posiciones por cada secuencia de cinco letras a cada
        # lado de un separador. Una colisión solo añade candidatos a la consulta.
        for left, right in set(_BOUNDARY.findall(part.lower())):
            code = zlib.crc32(left + right)
            pairs.add(divmod(code % (31 * 32), 32))
            pairs.add(divmod((code >> 16) % (31 * 32), 32))
    return pairs


def _mask(pairs):
    mask = 0
    for first, second in pairs:
        mask |= 1 << (32 * first + second)
    return mask


def _pair_table(connection):
    row = connection.execute("SELECT sql FROM sqlite_master WHERE name='diagnostic_pairs'").fetchone()
    return row[0] if row else None


def _fingerprint(block, version, data):
    return hashlib.sha256(_ALPHABET + block.to_bytes(8, 'big') + version + data).digest()


def _search_masks(connection, versions):
    """Solo se admiten filtros de la misma instantánea y del mismo bloque."""
    masks = {}
    if not versions or not connection.in_transaction or _pair_table(connection) != _SEARCH_TABLE:
        return masks
    length = _PAIR_BYTES + 32
    for block, raw in connection.execute("""SELECT block, pairs FROM diagnostic_pairs
            WHERE typeof(pairs)='blob' AND length(pairs)=? ORDER BY block DESC LIMIT ?""",
                                         (length, _MAX_BLOCKS)):
        if block in versions:
            data = raw[:_PAIR_BYTES]
            if raw[_PAIR_BYTES:] == _fingerprint(block, versions[block], data):
                masks[block] = int.from_bytes(data, 'big')
    return masks


def excluded_blocks(connection, versions, search):
    needed = _mask(_pairs(search.encode()))
    if not needed:
        return set()
    return {b for b, mask in _search_masks(connection, versions).items() if mask & needed != needed}


def _block_pairs(connection, block, version):
    first = block * BLOCK_SIZE
    end = first + BLOCK_SIZE
    pairs = set()
    while first < end:
        # Se comprueba el sello en cada página, también si se queda vacía.
        # La lectura termina antes de calcular los pares o reservar la escritura.
        rows = connection.execute(f"""SELECT d.id,
                CASE WHEN typeof(d.message)='text' AND typeof(d.source)='text'
                       AND length(CAST(d.message AS BLOB)) + length(CAST(d.source AS BLOB)) <= {MAX_SEARCH_BYTES}
                     THEN CAST(d.message AS BLOB) END,
                CASE WHEN length(CAST(d.source AS BLOB)) <= {MAX_SEARCH_BYTES} THEN CAST(d.source AS BLOB) END
            FROM diagnostic_blocks b LEFT JOIN diagnostic_lines d ON d.id>=? AND d.id<?
            WHERE b.block=? AND b.version=? ORDER BY d.id LIMIT 64""",
                                  (first, end, block, version)).fetchall()
        if not rows:
            return None
        if rows[0][0] is None:
            break
        chunk = bytearray()
        for _, message, source in rows:
            if message is None or source is None or b'\x00' in message or b'\x00' in source:
                return None
            chunk.extend(message)
            chunk.extend(source)
            # La vista pública de Lirki puede unir el texto anterior al actor
            # con el servicio. Se conserva a cada lado la longitud máxima
            # que puede comprobar el filtro.
            actor = message.find(b' actor=')
            if actor > 0 and source:
                chunk.extend(message[max(0, actor - 32):actor])
                chunk.extend(source[:32])
        pairs.update(_pairs(chunk))
        first = rows[-1][0] + 1
        if len(rows) < 64:
            break
    data = _mask(pairs).to_bytes(_PAIR_BYTES, 'big')
    return data + _fingerprint(block, version, data)


def _filter_capacity(free, stored, known):
    # Se reserva una página para la tabla y se reutiliza el espacio de los filtros caducados.
    return max(0, free - 1) * _FILTERS_PER_PAGE + stored - len(known)


def _commit_capture(connection):
    # Si un lector demora el cierre, SQLite conserva la transacción. Se repite
    # solo la confirmación una vez. Si sigue ocupada, el contexto revierte la
    # escritura y el colector vuelve a intentarla sin retener la base.
    try:
        connection.commit()
    except sqlite3.OperationalError as error:
        if getattr(error, 'sqlite_errorcode', 0) != sqlite3.SQLITE_BUSY or not connection.in_transaction:
            raise
        connection.commit()


class DiagnosticStore:
    def __init__(self, path, max_bytes=MAX_BYTES, max_age=MAX_AGE):
        self.path, self.max_bytes, self.max_age = Path(path), max_bytes, max_age
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Solo el hilo de mantenimiento calcula los filtros. Conserva como máximo
        # un resultado por bloque cerrado hasta que se confirme la escritura.
        self._prepared = {}
        with closing(self.connect()) as connection, connection:
            connection.execute('PRAGMA auto_vacuum=FULL')
            connection.execute('PRAGMA journal_mode=DELETE')
            connection.execute('PRAGMA max_page_count=%d' % (max_bytes // 4096))
            connection.execute('CREATE TABLE IF NOT EXISTS diagnostic_lines (id INTEGER PRIMARY KEY, cursor TEXT UNIQUE NOT NULL, occurred REAL NOT NULL, source TEXT NOT NULL, boot TEXT NOT NULL, priority INTEGER NOT NULL, message TEXT NOT NULL)')
            connection.execute('CREATE INDEX IF NOT EXISTS diagnostic_time ON diagnostic_lines(occurred)')
            connection.execute('CREATE TABLE IF NOT EXISTS collector_state (id INTEGER PRIMARY KEY CHECK(id=1), cursor TEXT NOT NULL)')

    def connect(self):
        # Con el diario DELETE, una confirmación pendiente bloquea a los lectores
        # nuevos. Se libera la reserva antes de la primera pausa de _store_operation.
        return sqlite3.connect(self.path, timeout=0.05)

    def index_pending(self):
        # Se conserva el margen de la poda para la siguiente escritura del colector.
        limit = (self.max_bytes - 65536) // 4096
        with closing(self.connect()) as connection:
            pages = connection.execute('PRAGMA page_count').fetchone()[0]
            if pages > limit:
                return
            last = connection.execute('SELECT max(id) FROM diagnostic_lines').fetchone()[0]
            if last is None or last < BLOCK_SIZE:
                return
            schema = _schema(connection)
            if (not schema and pages == limit) or (schema and schema != _SCHEMA):
                return
            known = set()
            if schema:
                known = {row[0] for row in connection.execute(
                    'SELECT block FROM diagnostic_blocks ORDER BY block DESC LIMIT ?', (_MAX_BLOCKS,))}
            # Se salta al último identificador de cada bloque ocupado sin reservar la escritura.
            stop = last // BLOCK_SIZE * BLOCK_SIZE
            pending = []
            for _ in range(_MAX_BLOCKS):
                row = connection.execute('''SELECT id FROM diagnostic_lines
                    WHERE id >= 0 AND id < ? ORDER BY id DESC LIMIT 1''', (stop,)).fetchone()
                if not row:
                    break
                block = row[0] // BLOCK_SIZE
                stop = block * BLOCK_SIZE
                if block not in known:
                    pending.append((block, stop, stop + BLOCK_SIZE))
            if not pending:
                return
            # Una rotación puede haber vaciado o reabierto un bloque durante la lectura.
            with connection:
                connection.execute('BEGIN IMMEDIATE')
                if not schema:
                    for statement in _SCHEMA.values():
                        connection.execute(statement)
                elif len(known) + len(pending) > _MAX_BLOCKS:
                    # Solo se retiran sellos fuera de la ventana del visor.
                    connection.execute('DELETE FROM diagnostic_blocks WHERE block < ?', (stop // BLOCK_SIZE,))
                connection.executemany('''INSERT OR IGNORE INTO diagnostic_blocks(block,version)
                    SELECT ?1,randomblob(16)
                    WHERE EXISTS (SELECT 1 FROM diagnostic_lines WHERE id >= ?2 AND id < ?3)
                      AND EXISTS (SELECT 1 FROM diagnostic_lines WHERE id >= ?3)''', pending)
                if connection.execute('PRAGMA page_count').fetchone()[0] > limit:
                    connection.rollback()

    def index_search(self, deadline=None):
        """Añade filtros sin retirar registros ni consumir la reserva del colector."""
        limit = (self.max_bytes - 65536) // 4096
        with closing(self.connect()) as connection:
            with connection:
                connection.execute('BEGIN')
                versions = dict(indexed_blocks(connection))
                table = _pair_table(connection)
                if table not in (None, _SEARCH_TABLE) or (not table and not versions):
                    return
                known = _search_masks(connection, versions)
                stored = (connection.execute('SELECT count(*) FROM diagnostic_pairs').fetchone()[0]
                          if table else 0)
                free = limit - connection.execute('PRAGMA page_count').fetchone()[0]
            missing = sorted(versions.keys() - known.keys(), reverse=True)
            self._prepared = {b: self._prepared[b] for b in missing
                              if b in self._prepared and self._prepared[b][0] == versions[b]}
            if free < 0 or (not table and free <= 1) or (not missing and len(known) == stored):
                return
            # Se conserva el trabajo de los bloques sellados. Al arrancar se
            # prepara como máximo una página de filtros por turno de mantenimiento.
            capacity = _filter_capacity(free, stored, known)
            if deadline is not None:
                capacity = min(capacity, _FILTERS_PER_PAGE)
            for block in missing:
                if len(self._prepared) >= capacity:
                    break
                if block in self._prepared:
                    continue
                if deadline is not None and time.monotonic() >= deadline:
                    break
                data = _block_pairs(connection, block, versions[block])
                if data is not None:
                    self._prepared[block] = (versions[block], data)
            if (not self._prepared or free <= 1) and len(known) == stored:
                return
            with connection:
                connection.execute('BEGIN IMMEDIATE')
                current = dict(indexed_blocks(connection))
                if _pair_table(connection) != table:
                    return
                if not current:
                    if table:
                        connection.execute('DELETE FROM diagnostic_pairs')
                    return
                # La recopilación puede haber consumido espacio durante el cálculo.
                free = limit - connection.execute('PRAGMA page_count').fetchone()[0]
                capacity = _filter_capacity(free, stored, known)
                pending = [(b, data) for b, (seal, data) in self._prepared.items()
                           if current.get(b) == seal][:capacity]
                if not pending and len(known) == stored:
                    return
                if table is None:
                    connection.execute(_SEARCH_TABLE)
                connection.execute('DELETE FROM diagnostic_pairs WHERE block NOT IN (SELECT block FROM diagnostic_blocks)')
                connection.executemany('INSERT OR REPLACE INTO diagnostic_pairs VALUES(?,?)', pending)
                if connection.execute('PRAGMA page_count').fetchone()[0] > limit:
                    connection.rollback()

    def cursor(self):
        with closing(self.connect()) as connection, connection:
            row = connection.execute('SELECT cursor FROM collector_state WHERE id=1').fetchone()
        return row[0] if row else None

    def reset_cursor(self):
        with closing(self.connect()) as connection, connection:
            connection.execute('DELETE FROM collector_state')

    def prune(self, now=None):
        with closing(self.connect()) as connection, connection:
            cutoff = (time.time() if now is None else now) - self.max_age
            if connection.execute('SELECT 1 FROM diagnostic_lines WHERE occurred<? LIMIT 1', (cutoff,)).fetchone():
                connection.execute('DELETE FROM diagnostic_lines WHERE occurred<?', (cutoff,))
                _commit_capture(connection)
        while True:
            with closing(self.connect()) as connection, connection:
                if connection.execute('PRAGMA page_count').fetchone()[0] * 4096 <= self.max_bytes - 65536:
                    return
                if not connection.execute('DELETE FROM diagnostic_lines WHERE id IN (SELECT id FROM diagnostic_lines ORDER BY occurred,id LIMIT 100)').rowcount:
                    return
                _commit_capture(connection)

    def ingest(self, record, now=None):
        value = entry(record)
        cursor = record.get('__CURSOR')
        now = time.time() if now is None else now
        self.prune(now)
        with closing(self.connect()) as connection, connection:
            if value and value[1] >= now - self.max_age:
                connection.execute('INSERT OR IGNORE INTO diagnostic_lines(cursor,occurred,source,boot,priority,message) VALUES (?,?,?,?,?,?)', value)
            if isinstance(cursor, str) and cursor:
                connection.execute('INSERT OR REPLACE INTO collector_state VALUES(1,?)', (cursor,))
            _commit_capture(connection)


LOG = logging.getLogger('modulinkr.diagnostics')


def _store_operation(operation, *args, retry_until=None, deferred=None):
    # El proceso se ejecuta con Python aislado. Solo se repiten operaciones locales
    # idempotentes, incluida la inserción identificada por el cursor de journald.
    started, attempts = time.monotonic(), 0
    if deferred is not None:
        started, attempts = deferred.pop(operation, (started, 0))
    if retry_until is None:
        retry_until = started + _PRUNE_INTERVAL
    while True:
        try:
            result = operation(*args)
        except sqlite3.Error as error:
            if getattr(error, 'sqlite_errorcode', 0) & 0xff not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            if attempts == 0:
                LOG.warning('event=sqlite.busy phase=%s sqlite_errorcode=%d retry=true',
                            operation.__name__, error.sqlite_errorcode)
            attempts += 1
            delay = min(0.1 * attempts, 5 if deferred is not None else 1)
            if time.monotonic() + delay >= retry_until:
                if deferred is None:
                    LOG.error('event=sqlite.retry_exhausted phase=%s sqlite_errorcode=%d attempts=%d',
                              operation.__name__, error.sqlite_errorcode, attempts)
                    raise
                # La poda interrumpe los reintentos, pero no cierra el episodio.
                deferred[operation] = started, attempts
                if retry_until - started >= 4 * _PRUNE_INTERVAL:
                    LOG.warning('event=diagnostic.index_failed sqlite_errorcode=%d phase=%s attempts=%d',
                                error.sqlite_errorcode, operation.__name__, attempts)
                else:
                    LOG.info('event=diagnostic.index_deferred phase=%s attempts=%d', operation.__name__, attempts)
                return
            time.sleep(delay)
        else:
            if attempts:
                LOG.info('event=sqlite.resumed phase=%s duration_ms=%d attempts=%d',
                         operation.__name__, (time.monotonic()-started)*1000, attempts)
            return result


def collect(path):
    store = _store_operation(DiagnosticStore, path)
    def rotate():
        deferred = {}
        while True:
            # El índice puede esperar a la siguiente vuelta sin retrasar la poda.
            next_prune = time.monotonic() + _PRUNE_INTERVAL
            try:
                _store_operation(store.index_pending, retry_until=next_prune, deferred=deferred)
                if store.index_pending not in deferred and time.monotonic() < next_prune:
                    _store_operation(store.index_search, next_prune, retry_until=next_prune, deferred=deferred)
            except sqlite3.Error as error:
                LOG.warning('event=diagnostic.index_failed sqlite_errorcode=%d',
                            getattr(error, 'sqlite_errorcode', 0))
            time.sleep(max(0, next_prune - time.monotonic()))
            try:
                _store_operation(store.prune)
            except sqlite3.Error as error:
                LOG.warning('event=diagnostic.prune_failed sqlite_errorcode=%d',
                            getattr(error, 'sqlite_errorcode', 0))
    threading.Thread(target=rotate, daemon=True).start()
    while True:
        command = ['journalctl', '--no-pager', '--output=json', '--follow', '--no-tail']
        cursor = _store_operation(store.cursor)
        command += ['--after-cursor', cursor] if cursor else ['--since', '7 days ago']
        command += ['_SYSTEMD_UNIT=' + unit for unit in sorted(UNITS)] + ['+', '_TRANSPORT=kernel']
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as process:
            try:
                for line in process.stdout:
                    try:
                        record = json.loads(line)
                        if isinstance(record, dict):
                            _store_operation(store.ingest, record)
                    except (ValueError, TypeError):
                        continue
            finally:
                if process.poll() is None:
                    process.terminate()
                code = process.wait()
        if code and cursor:
            _store_operation(store.reset_cursor)
        time.sleep(3)


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument('--database', default='/var/lib/modulinkr-diagnostics/diagnostic.sqlite')
    collect(parser.parse_args().database)
