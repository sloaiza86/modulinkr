"""Sirve la API RAW real con respuestas de bus simuladas y SQLite temporal."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / 'pi-service')]
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
import uvicorn
from buffer import GatewayBuffer
import identity
import modbus_raw
import modbusrawapi
import netstatus


def create_app(state_file, dist=WEB / 'frontend/dist'):
    directory = tempfile.TemporaryDirectory(prefix='modulinkr-raw-browser-')
    database = str(Path(directory.name) / 'fixture.db')
    buffer = GatewayBuffer(database)
    for origin in (255, 7, 23):
        identity.observe(buffer.conn, origin, format(origin, '012x'), 1)
    buffer.conn.commit()
    for origin in (7, 23):
        capability = dict(signature=42, devices=[dict(name='Sensor del laboratorio', slave_id=1), dict(name='Contador de energía', slave_id=5)]) if origin == 7 else None
        definitions = [
            dict(id='correction', name='Corrección de temperatura', unit='C', function='write_single_register',
                 address=259, scale=0.1, type='int16', ui=dict(kind='number', min=-10, max=10, step=0.1)),
            dict(id='relay', name='Relé', function='write_single_coil', address=10, type=None),
            dict(id='outputs', name='Salidas', function='write_multiple_coils', address=20, type=None, count=2,
                 ui=dict(kind='switch', labels=['Bomba', 'Ventilador'])),
            dict(id='mode', name='Modo', function='write_single_register', address=21,
                 ui=dict(kind='select', options=[dict(label='Manual', value=1), dict(label='Auto', value=2)])),
            dict(id='reset', name='Reiniciar contador', function='write_single_register', address=22,
                 ui=dict(kind='action', value=99)),
            dict(id='power', name='Potencia', function='write_multiple_registers', address=23, unit='kW',
                 type='float32', byte_order='CDAB', count=2),
        ]
        writes = [dict(dict(device=0, type='uint16', offset=0, scale=1, count=1), **entry) for entry in definitions]
        reads = [dict(name='Temperatura', id='temperature', device=0, slave_id=1, unit='C',
                      function=4, address=1, count=1, type='int16', scale=0.1, offset=0),
                 dict(name='Energía acumulada', id='energy', device=1, slave_id=5, unit='kWh',
                      function=3, address=120, count=2, type='uint32', byte_order=1, scale=1, offset=0)]
        buffer.catalog_upsert(origin, dict(device_uid=format(origin, '012x'), raw_modbus=capability,
                                           write_capable=True, reads=reads, writes=writes))
    buffer.close()
    netstatus.DB_PATH = database
    scenario = lambda: Path(state_file).read_text().strip() if Path(state_file).exists() else 'normal'
    netstatus.network_state = lambda: dict(service_online=True, nodes=[] if scenario() == 'empty' else [dict(origin=7, name='Sensor del laboratorio', delivery_online=True), dict(origin=23, name='Nodo con catálogo sin capacidad RAW', delivery_online=True)])
    app = FastAPI()
    app.state.directory = directory

    def advance():
        now = time.time()
        with sqlite3.connect(database) as conn:
            for identifier, request_hex, created in conn.execute("SELECT id,request_hex,created FROM modbus_raw_requests WHERE state IN ('queued','accepted')"):
                if scenario() == 'pending':
                    continue
                if now - created < 1.2:
                    conn.execute("UPDATE modbus_raw_requests SET state='accepted',sent_at=?,transport='lora',updated=? WHERE id=?", (now, now, identifier))
                    continue
                request = bytes.fromhex(request_hex)
                if scenario() == 'exception':
                    data = bytes([request[0], request[1] | 128, 2])
                    state, bus, error = 'modbus_error', 3, None
                elif request[1] in (3, 4):
                    count = int.from_bytes(request[4:6], 'big')
                    data = bytes([request[0], request[1], 2 * count]) + b''.join((123 + index).to_bytes(2, 'big') for index in range(count))
                    state, bus, error = 'completed', 0, None
                elif request[1] in (1, 2):
                    count = int.from_bytes(request[4:6], 'big')
                    data = bytes([request[0], request[1], (count + 7) // 8]) + bytes((count + 7) // 8)
                    state, bus, error = 'completed', 0, None
                else:
                    data = request[:6] if request[1] in (5, 6, 15, 16) else request[:-2]
                    state, bus, error = 'completed', 0, None
                response = (data + modbus_raw.crc16(data).to_bytes(2, 'little')).hex().upper()
                if scenario() == 'timeout': state, bus, error, response = 'uncertain', 1, 'result_unconfirmed', ''
                conn.execute('UPDATE modbus_raw_requests SET state=?,modbus_status=?,error=?,response_hex=?,duration_ms=24,updated=? WHERE id=?', (state, bus, error, response, now, identifier))

    @app.middleware('http')
    async def conditions(request, call_next):
        if request.url.path.startswith('/api/modbus/raw/'):
            if scenario() == 'error' and request.url.path.endswith('/nodes'):
                return JSONResponse(dict(detail='raw_storage_unavailable'), status_code=503)
            if request.url.path.startswith('/api/modbus/raw/requests/'):
                advance()
        response = await call_next(request)
        if scenario() == 'clipboard_denied':
            response.headers['Permissions-Policy'] = 'clipboard-write=()'
        return response

    app.include_router(modbusrawapi.router)

    @app.get('/api/sistema/notificaciones')
    def notifications(): return dict(events=[], active=[], unread=0, event_count=0, storage_error=False)

    @app.get('/api/red/resumen')
    def overview(): return dict(state=netstatus.network_state(), catalogs=[], latest=dict(nodes=[]))

    @app.get('/api/datos/writes/catalog')
    def write_catalog():
        return []

    @app.get('/api/datos/nodos')
    def visualization_nodes():
        return [dict(node_id=7, name='Sensor del laboratorio', channels=[dict(channel_id=101, read_id='fixture_temperature', name='Temperatura simulada', unit='°C')])]

    @app.get('/api/datos/series')
    def visualization_series(channels: str = ''):
        now = int(time.time())
        points = [[now - 120, 20, 1, 0], [now - 60, 20.5, 1, 0], [now, 21, 1, 0]]
        return dict(series=[dict(channel_id=101, points=points)] if '101' in channels.split(',') else [])

    @app.get('/auth/session')
    def session(): return dict(step='authenticated', csrf_token='local-fixture')

    @app.post('/auth/activity')
    def activity(): return dict(ok=True)

    app.mount('/', StaticFiles(directory=dist, html=True), name='frontend')
    return app


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=58333)
    parser.add_argument('--state', default='/private/tmp/modulinkr-raw-browser-state')
    args = parser.parse_args()
    uvicorn.run(create_app(args.state), host='127.0.0.1', port=args.port, log_level='warning')
