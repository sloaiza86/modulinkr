"""Seguimiento de transacciones y espera acotada para el Gateway."""
import logging
import sqlite3
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import count

LOG = logging.getLogger('modulinkr.sqlite')
SLOW_SECONDS = 0.2


class GatewayCursor(sqlite3.Cursor):
    """Mide la lectura de las filas sin sumar las pausas de quien consume el cursor."""

    def execute(self, sql, /, *args):
        self._elapsed = self._cpu = 0
        return self.connection._start(super().execute, sql, *args)

    def _fetch(self, call, *args, **kwargs):
        start = time.perf_counter()
        cpu = time.thread_time()
        try:
            return call(*args, **kwargs)
        finally:
            self._cpu += time.thread_time() - cpu
            self._elapsed += time.perf_counter() - start
            if self._elapsed >= SLOW_SECONDS:
                self.connection._slow('fetch', self._elapsed, self._cpu)
                self._elapsed = self._cpu = 0

    _elapsed = _cpu = 0

    def fetchone(self):
        return self._fetch(super().fetchone)

    def fetchmany(self, *args, **kwargs):
        return self._fetch(super().fetchmany, *args, **kwargs)

    def fetchall(self):
        return self._fetch(super().fetchall)

    def __next__(self):
        return self._fetch(super().__next__)


class GatewayConnection(sqlite3.Connection):
    """Identifica al escritor por el código que inicia la transacción, sin registrar valores SQL."""

    _writer = None

    def _start(self, call, sql, *args):
        active = self.in_transaction
        started = time.monotonic()
        cpu = time.thread_time()
        try:
            result = call(sql, *args)
        except sqlite3.Error as error:
            elapsed = time.monotonic() - started
            if is_busy(error) and elapsed >= SLOW_SECONDS:
                LOG.warning('event=sqlite.wait_failed operation=%s duration_ms=%d sqlite_errorcode=%d',
                            self._operation(), elapsed*1000, error.sqlite_errorcode)
            raise
        now = time.monotonic()
        if active and not self.in_transaction:
            self._report('end')
        elif not active and self.in_transaction:
            self._writer = (self._operation(), now)
        if now - started >= SLOW_SECONDS:
            self._slow('execute', now-started, time.thread_time()-cpu)
        return result

    def _slow(self, phase, duration, cpu):
        LOG.warning('event=sqlite.slow_statement operation=%s duration_ms=%d phase=%s cpu_ms=%d transaction=%d',
                    self._operation(), duration*1000, phase, cpu*1000, self.in_transaction)

    @staticmethod
    def _operation():
        frame = sys._getframe(1)
        while frame.f_back and frame.f_globals is globals():
            frame = frame.f_back
        return frame.f_globals.get('__name__', '') + '.' + frame.f_code.co_name

    def cursor(self, factory=GatewayCursor):
        return super().cursor(factory)

    def execute(self, sql, /, *args):
        return self.cursor().execute(sql, *args)

    def executemany(self, sql, /, *args):
        return self._start(super().executemany, sql, *args)

    def executescript(self, sql, /):
        # SQLite confirma una transacción anterior antes de ejecutar el script.
        try:
            return super().executescript(sql)
        finally:
            if not self.in_transaction:
                self._report('script')

    def _report(self, outcome, finishing=None):
        if self._writer:
            operation, since = self._writer
            self._writer = None
            ended = time.monotonic()
            duration = ended - since
            if duration >= SLOW_SECONDS:
                finish_ms = (ended - finishing) * 1000 if finishing is not None else -1
                LOG.warning('event=sqlite.long_transaction operation=%s duration_ms=%d outcome=%s finish_ms=%d',
                            operation, duration*1000, outcome, finish_ms)

    def commit(self):
        finishing = time.monotonic() if self._writer else None
        super().commit()
        self._report('commit', finishing)

    def rollback(self):
        finishing = time.monotonic() if self._writer else None
        super().rollback()
        self._report('rollback', finishing)

    def __exit__(self, kind, value, tb):
        # La salida nativa de sqlite3 puede revertir sin pasar por rollback().
        _finish_owned(self, value)

    def close(self):
        super().close()
        self._report('close')


def gateway_connect(database, **options):
    return sqlite3.connect(database, factory=GatewayConnection, **options)


def is_busy(error):
    # El byte bajo permite reconocer también BUSY_SNAPSHOT y los códigos extendidos.
    return getattr(error, 'sqlite_errorcode', 0) & 0xff in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


class TransactionRecoveryError(RuntimeError):
    """Se ha cerrado la conexión que no se pudo revertir."""

    def __init__(self, connection):
        super().__init__('sqlite_transaction_cleanup_failed')
        self.connection = connection


_savepoints = count()


def _cleanup(connection, failure, statement=None):
    if isinstance(failure, TransactionRecoveryError) and failure.connection is connection:
        return
    # Se repite solo la limpieza, nunca la confirmación ni la operación original.
    for attempt in range(2):
        if not connection.in_transaction:
            return
        try:
            if statement is None:
                connection.rollback()
            else:
                connection.execute(statement)
            return
        except sqlite3.Error as error:
            if not connection.in_transaction:
                return
            if attempt:
                # Si ya se revirtió el bloque, un fallo al liberar su marca no
                # justifica descartar las escrituras anteriores del llamador.
                if statement is not None and statement.startswith('RELEASE'):
                    raise RuntimeError('sqlite_savepoint_release_failed') from error
                # El cierre también puede fallar. La conexión queda descartada en ambos casos.
                try:
                    connection.close()
                except sqlite3.Error as close_error:
                    raise TransactionRecoveryError(connection) from close_error
                raise TransactionRecoveryError(connection) from error


def rollback_owned(connection, error=None):
    _cleanup(connection, error)


def _finish_owned(connection, error):
    if error is not None:
        rollback_owned(connection, error)
        return
    try:
        connection.commit()
    except sqlite3.Error as error:
        if is_busy(error) and not connection.in_transaction:
            # La escritura pudo quedar confirmada antes de recibir el error.
            raise sqlite3.DatabaseError('sqlite_commit_outcome_unknown') from error
        rollback_owned(connection)
        raise


@contextmanager
def transaction(connection):
    """Si la transacción pertenece al llamador, solo se deshacen los cambios de este bloque."""
    if not connection.in_transaction:
        try:
            yield connection
        except BaseException as error:
            _finish_owned(connection, error)
            raise
        else:
            _finish_owned(connection, None)
        return
    # Una liberación ambigua no debe alcanzar la marca de una operación exterior.
    name = f'gateway_operation_{next(_savepoints)}'
    connection.execute(f'SAVEPOINT {name}')
    try:
        yield connection
        connection.execute(f'RELEASE {name}')
    except BaseException as error:
        _cleanup(connection, error, f'ROLLBACK TO {name}')
        _cleanup(connection, error, f'RELEASE {name}')
        raise


@dataclass
class Wait:
    start: float
    retry_at: float = 0
    attempts: int = 0
    last_error: int = 0


class DatabaseTurns:
    """Aplaza el trabajo hasta otra vuelta. Nunca vuelve a ejecutar una función por su cuenta."""

    def __init__(self, connection=None):
        self.connection = connection
        self.waits = {}

    def defer(self, phase, error, *, retry_io=False):
        code = getattr(error, 'sqlite_errorcode', 0) & 0xff
        # Un fallo de disco puede dejar la confirmación en duda. Solo se aplazan
        # operaciones que admiten repetición incluso si ya quedaron guardadas.
        if not is_busy(error) and not (retry_io and code == sqlite3.SQLITE_IOERR):
            raise error
        now = time.monotonic()
        wait = self.waits.get(phase)
        if wait is None:
            wait = self.waits[phase] = Wait(now)
        if wait.last_error != code:
            wait.last_error = code
            event = 'sqlite.io_failed' if code == sqlite3.SQLITE_IOERR else 'sqlite.busy'
            LOG.warning('event=%s phase=%s sqlite_errorcode=%d retry=true', event, phase, error.sqlite_errorcode)
        wait.attempts += 1
        if code == sqlite3.SQLITE_IOERR:
            wait.retry_at = now + min(0.05 * 2 ** min(wait.attempts - 1, 7), 5.0)
        else:
            wait.retry_at = now + min(0.05 * wait.attempts, 0.5)

    def cancel(self, phase):
        return self.waits.pop(phase, None)

    def complete(self, phase):
        wait = self.cancel(phase)
        if wait is not None:
            LOG.info('event=sqlite.resumed phase=%s duration_ms=%d attempts=%d',
                     phase, (time.monotonic() - wait.start) * 1000, wait.attempts)

    def _invoke(self, operation, args):
        connection = self.connection
        if connection is not None and connection.in_transaction:
            with transaction(connection):
                return operation(*args)
        try:
            return operation(*args)
        except BaseException as error:
            if connection is not None:
                rollback_owned(connection, error)
            raise

    def initialize(self, operation, *args):
        """Espera antes de activar la radio. Solo se usa para preparar el almacén local."""
        while True:
            try:
                result = self._invoke(operation, args)
            except sqlite3.Error as error:
                self.defer('startup', error)
                time.sleep(max(0, self.waits['startup'].retry_at - time.monotonic()))
            else:
                self.complete('startup')
                return result

    def run(self, phase, operation, *args, retry_io=False):
        wait = self.waits.get(phase)
        if wait and time.monotonic() < wait.retry_at:
            return False
        try:
            self._invoke(operation, args)
        except sqlite3.Error as error:
            self.defer(phase, error, retry_io=retry_io)
            return False
        self.complete(phase)
        return True
