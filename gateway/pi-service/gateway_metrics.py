"""Histórico de ocupación del transmisor y conectividad de Red Mesh."""
from collections import deque
from sqlite_contention import transaction
import json
import time
import sqlite3
import node_commands


DISPLAY_VALIDITY_S = 35


def initialize_observations(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS gateway_display_status(
        id INTEGER PRIMARY KEY CHECK(id=1), observed_at REAL NOT NULL, online INTEGER, total INTEGER)""")
    conn.execute('''CREATE TABLE IF NOT EXISTS gateway_observations(
        id INTEGER PRIMARY KEY AUTOINCREMENT, sample_id TEXT NOT NULL UNIQUE,
        ts REAL NOT NULL, valid_until REAL NOT NULL, resources TEXT NOT NULL,
        nodes TEXT NOT NULL, published INTEGER NOT NULL DEFAULT 0)''')
    conn.execute('CREATE INDEX IF NOT EXISTS gateway_observations_ts ON gateway_observations(ts)')
    conn.execute('CREATE INDEX IF NOT EXISTS gateway_observations_pending '
                 'ON gateway_observations(id) WHERE published=0')


def initialize(conn):
    from operational_events import install_operation_triggers
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS gateway_airtime(ts REAL NOT NULL, toa_ms REAL NOT NULL);
        CREATE INDEX IF NOT EXISTS gateway_airtime_ts ON gateway_airtime(ts);
        CREATE TABLE IF NOT EXISTS gateway_metrics(
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL,
            duty_pct REAL NOT NULL, online_lora INTEGER NOT NULL,
            online_nbiot INTEGER NOT NULL, online_total INTEGER NOT NULL,
            connections TEXT NOT NULL, published INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS gateway_metrics_pending
            ON gateway_metrics(id) WHERE published=0;
    ''')
    initialize_observations(conn)
    install_operation_triggers(conn)
    conn.commit()


def record(service, toa_ms=None):
    # La radio ya transmitió. Una espera al guardar la ocupación no debe
    # comunicar al emisor que la transmisión falló ni repetirla.
    from sqlite_contention import DatabaseTurns
    if not hasattr(service, '_metric_turns'):
        service._metric_turns = DatabaseTurns(service.buf.conn)
        service._pending_airtime = deque()
    now = time.time()
    pending = service._pending_airtime
    if toa_ms is not None:
        pending.append((now, toa_ms))
    while pending and pending[0][0] <= now - 3600:
        pending.popleft()
    # Si el envío forma parte de otra operación, su transacción la cierra quien la abrió.
    if service.buf.conn.in_transaction:
        return
    if service._metric_turns.run('gateway_metrics', _persist, service, now, pending):
        pending.clear()


def _persist(service, now, pending):
    from operational_events import observe, runtime_started
    c = service.buf.conn
    with transaction(c):
        starting = not getattr(service, '_events_started', False)
        if starting:
            runtime_started(c, 'communications', now=now)
        status = c.execute('SELECT lora_link,mqtt_enabled,mqtt_connected FROM gateway_status WHERE id=1').fetchone()
        if status:
            observe(c, 'gateway.radio', bool(status[0]), code='gateway.radio.state', source='communications', observed_at=now, initial=True)
            if status[1]:
                observe(c, 'gateway.mqtt', bool(status[2]), code='gateway.mqtt.state', source='communications', observed_at=now, initial=True)
        if pending:
            c.executemany('INSERT INTO gateway_airtime VALUES(?,?)', pending)
        if c.execute('SELECT 1 FROM gateway_airtime WHERE ts<=? LIMIT 1', (now-3600,)).fetchone():
            c.execute('DELETE FROM gateway_airtime WHERE ts<=?', (now-3600,))
        duty = c.execute('SELECT COALESCE(SUM(toa_ms),0)/36000.0 FROM gateway_airtime').fetchone()[0]
        nodes = c.execute('SELECT origin FROM identity_bindings WHERE origin BETWEEN 1 AND 254').fetchall()
        radio_ready = service.radio_link_ready()
        connections = []
        for (origin,) in nodes:
            lora = bool(radio_ready and node_commands.route(c, origin, 'lora', now))
            cellular = bool(service.mqtt and service.mqtt.connected and node_commands.route(c, origin, 'nbiot', now))
            connections.append((origin, lora, cellular))
        # Las vías se cuentan por separado; un nodo con dos rutas cuenta una vez en el total.
        signature = json.dumps(sorted(connections), separators=(',', ':'))
        counts = (sum(n[1] for n in connections), sum(n[2] for n in connections), sum(n[1] or n[2] for n in connections))
        previous = c.execute('SELECT duty_pct,connections FROM gateway_metrics ORDER BY id DESC LIMIT 1').fetchone()
        if previous is None or (duty, signature) != previous:
            c.execute('INSERT INTO gateway_metrics(ts,duty_pct,online_lora,online_nbiot,online_total,connections) VALUES(?,?,?,?,?,?)', (now, duty, *counts, signature))
    service._events_started = True


def publish(publisher):
    from operational_events import publish as publish_events
    publish_events(publisher)
    publish_observations(publisher)
    c = publisher.buf.conn
    rows = c.execute('SELECT id,ts,duty_pct,online_lora,online_nbiot,online_total FROM gateway_metrics WHERE published=0 ORDER BY id LIMIT 100').fetchall()
    if not rows:
        return
    payload = json.dumps(dict(schema_version='4.0', deployment_id=publisher.deployment,
        gateway_metrics=[dict(zip(('id','ts','duty_pct','online_lora','online_nbiot','online_total'), row)) for row in rows]), separators=(',', ':'))
    def confirmed():
        with transaction(c):
            c.executemany('UPDATE gateway_metrics SET published=1 WHERE id=?', [(r[0],) for r in rows])
    publisher._publish(f'{publisher.topic_prefix}/255/metrics', payload, qos=1, retain=False, confirmed=confirmed)


def publish_observations(publisher):
    c = publisher.buf.conn
    try:
        rows = c.execute('SELECT id,ts,valid_until,resources,nodes FROM gateway_observations WHERE published=0 ORDER BY id LIMIT 100').fetchall()
    except sqlite3.OperationalError as error:
        if str(error) != 'no such table: gateway_observations':
            raise
        return
    if not rows:
        return
    # La cantidad pendiente puede exceder el límite de 65536 bytes del broker.
    # Cada observación completa admite hasta 254 nodos. Solo se confirma el lote enviado.
    envelope = json.dumps(dict(schema_version='4.0', deployment_id=publisher.deployment,
                               gateway_observations=[]), separators=(',', ':'))
    observations = []
    size = len(envelope)
    for _, ts, until, resources, nodes in rows:
        item = json.dumps(dict(ts=ts, valid_until=until, resources=json.loads(resources),
                               nodes=json.loads(nodes)), separators=(',', ':'))
        size += len(item) + int(bool(observations))
        if size > 65536:
            break
        observations.append(item)
    if not observations:
        return
    rows = rows[:len(observations)]
    payload = envelope[:-2] + ','.join(observations) + ']}'

    def confirmed():
        with transaction(c):
            c.executemany('UPDATE gateway_observations SET published=1 WHERE id=?',[(row[0],) for row in rows])
    publisher._publish(f'{publisher.topic_prefix}/255/metrics',payload,qos=1,retain=False,confirmed=confirmed)
