"""Sirve la GUI local con respuestas controladas para comprobar el banco."""
import os
import json
import sqlite3
import tempfile
from pathlib import Path
import sys
import time
from datetime import datetime
import math

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(WEB.parent / 'pi-service'))
os.environ['MODULINKR_GUI_V2_DIST'] = str(WEB / 'frontend' / 'dist')
import web_service
import commandapi
import netstatus
import identity
from buffer import GatewayBuffer
from fastapi import Request
from fastapi.responses import JSONResponse
from gui_v2_icon_scenarios import icon_scenarios

app = web_service.app
icon_review = icon_scenarios()
control_directory = tempfile.TemporaryDirectory(prefix='modulinkr-controls-')
control_buffer = GatewayBuffer(str(Path(control_directory.name) / 'buffer.db'))
netstatus.DB_PATH = control_buffer.path if hasattr(control_buffer, 'path') else str(Path(control_directory.name) / 'buffer.db')
scenario = Path('/private/tmp/modulinkr-bench-scenario')
control_values = {origin: [24.6, 0, 0, 0, False, False, True, False] for origin in (7, 23, 41)}
control_values[7] = [24.6, 48, 0, 0, 0, False]


def fixture_action(entry, name, **updates):
    action = dict(id=entry,name=name,device=0,device_name='Dispositivo',function='write_single_register',count=1,type='int16',scale=1,offset=0,signature=123,read_signature=9,read_channels=[2],ui={})
    action.update(updates)
    return action


def fixture_sample(conn, origin, captured):
    values = [int(value) if isinstance(value,bool) else value for value in control_values[origin]]
    conn.execute('INSERT INTO buffer(origin_id,ts,seq,t_recv,reads_json) VALUES(?,?,?,?,?)',(origin,captured,int(captured*1000),captured,json.dumps(values)))


def prepare_controls():
    now = time.time()
    identity.observe(control_buffer.conn,255,'ffffffffffff',1)
    for origin in (7,23,41):
        uid = f'{origin:012x}'
        identity.observe(control_buffer.conn,origin,uid,1)
        control_buffer.conn.execute('UPDATE identity_bindings SET first_seen=? WHERE origin=?',(now-20,origin))
        if origin==7:
            actions=[fixture_action('adjust','Corrección de temperatura (06)',unit='C',scale=0.1,ui=dict(min=-10,max=10,step=0.1)),fixture_action('adjust-many','Corrección de temperatura (10)',function='write_multiple_registers',unit='C',scale=0.1,ui=dict(min=-10,max=10,step=0.1)),fixture_action('humidity-adjust','Corrección de humedad (06)',unit='%RH',scale=0.1,read_channels=[3],ui=dict(min=-10,max=10,step=0.1)),fixture_action('mode','Modo',read_channels=[4],ui=dict(kind='select',options=[dict(value=0,label='Automático'),dict(value=1,label='Manual')])),fixture_action('relay','Salida digital',function='write_single_coil',type=None,read_channels=[5])]
        elif origin==23:
            actions=[fixture_action('filter','Filtro',read_channels=[3],ui=dict(kind='select',options=[dict(value=index,label=f'{value} Hz') for index,value in enumerate((256,188,98,42,20,10,5))])),fixture_action('save','Guardar configuración',read_channels=[],read_signature=0,ui=dict(kind='action',value=0)),fixture_action('unlock','Desbloquear registros',read_channels=[],read_signature=0,ui=dict(kind='action',value=8,advanced=True,confirm=False))]
        else:
            actions=[fixture_action('outputs','Salidas digitales',function='write_multiple_coils',type=None,count=3,read_channels=[5,6,7],ui=dict(labels=['Luz','Bomba','Ventilación']))]
        initial_mode = scenario.read_text().strip() if scenario.exists() else 'populated'
        if initial_mode in ('uniformity', 'long-units') and origin == 23:
            actions[-1]['ui']['advanced'] = False
            actions.append(fixture_action('orientation', 'Orientación', read_channels=[4], ui=dict(kind='select',options=[dict(value=0,label='Horizontal'),dict(value=1,label='Vertical')])))
        if initial_mode == 'long-units' and origin == 7:
            actions[0]['unit'] = 'microgramos por metro cúbico de aire'
            actions[1]['name'] = 'Corrección de una magnitud con un nombre especialmente extenso'
            control_values[7][2] = -4.5
        reads = [dict(id='temperature',name='Temperatura',unit='C'),dict(id='humidity',name='Humedad',unit='%RH'),dict(id='ctemp',name='Corrección de temperatura',unit='C'),dict(id='chum',name='Corrección de humedad',unit='%RH'),dict(id='mode',name='Modo'),dict(id='relay',name='Salida digital')] if origin==7 else [dict(name=f'Canal {index}') for index in range(8)]
        control_buffer.catalog_upsert(origin,dict(device_uid=uid,catalog_tag='abcd',write_capable=True,writes=actions,reads=reads))
        cfg=dict(node=dict(id=origin,deployment_id='ffffffffffff'),transport=dict(lora=dict(send_interval_ms=2000)))
        control_buffer.conn.execute("INSERT INTO config_read(origin,created_ts,state,config,updated_ts) VALUES(?,?,'done',?,?)",(origin,now-5,json.dumps(cfg),now-4))
        fixture_sample(control_buffer.conn,origin,now-1)
    control_buffer.conn.commit()


def advance_controls():
    now=time.time()
    with sqlite3.connect(netstatus.DB_PATH) as conn:
        rows=conn.execute('SELECT id,origin,state,created,action_json,value_json FROM modbus_commands').fetchall()
        for command,origin,state,created,definition,value_json in rows:
            if state=='confirmed' and mode() in ('command-late','command-very-late'):
                delay=4 if mode()=='command-late' else 13
                if now-created>=delay and not conn.execute('SELECT 1 FROM buffer WHERE origin_id=? AND ts>?',(origin,created+0.6)).fetchone():
                    action=json.loads(definition);value=json.loads(value_json)
                    for index,channel in enumerate(action.get('read_channels',[])):
                        control_values[origin][channel]=(value if isinstance(value,list) else [value])[index]
                    fixture_sample(conn,origin,now-0.001)
            if state not in ('queued','sent','accepted'):
                continue
            elapsed=now-created
            if elapsed<0.2: continue
            if elapsed<0.6:
                conn.execute("UPDATE modbus_commands SET state='accepted',updated=?,transport='lora' WHERE id=?",(now,command));continue
            result='rejected' if mode()=='command-rejected' else 'confirmed'
            conn.execute('UPDATE modbus_commands SET state=?,updated=?,transport=? WHERE id=?',(result,created+0.6,'lora',command))
            if result=='confirmed' and mode() not in ('command-unverified','command-late','command-very-late'):
                action=json.loads(definition);value=json.loads(value_json)
                channels=action.get('read_channels',[])
                values=value if isinstance(value,list) else [value]
                for index,channel in enumerate(channels): control_values[origin][channel]=values[index]
                if channels: fixture_sample(conn,origin,now+0.001)


prepare_controls()
request_log = Path('/private/tmp/modulinkr-bench-requests.log')
paths = {'/api/datos/gateway/recursos', '/api/datos/gateway/disponibilidad', '/api/red/resumen', '/api/sistema/estado', '/api/datos/nodos', '/api/datos/series'}
app.router.routes[:] = [route for route in app.router.routes if getattr(route, 'path', '') not in paths]


def mode():
    return scenario.read_text().strip() if scenario.exists() else 'populated'


@app.middleware('http')
async def record(request: Request, call_next):
    with request_log.open('a') as output:
        output.write(f'{request.method} {request.url.path}\n')
    if request.url.path == '/api/test/icon-states':
        return JSONResponse(icon_review)
    if request.url.path.startswith('/api/comandos/'):
        if mode()=='control-error':
            return JSONResponse({'detail':'Consulta de control no disponible en la prueba.'},status_code=503)
        advance_controls()
        return await call_next(request)
    if request.url.path == '/api/red/resumen':
        response = summary()
    elif request.url.path == '/api/sistema/estado':
        response = system()
    elif request.url.path == '/api/datos/gateway/recursos':
        response = await resource_history_fixture(request)
    elif request.url.path == '/api/datos/gateway/disponibilidad':
        response = await node_availability_fixture(request)
    elif request.url.path == '/api/datos/nodos':
        response = catalog()
    elif request.url.path == '/api/datos/series':
        response = series(request.query_params['channels'])
    else:
        return await call_next(request)
    return response if isinstance(response, JSONResponse) else JSONResponse(response)


@app.get('/api/red/resumen')
def summary():
    if mode() == 'error':
        return JSONResponse({'error': 'Prueba de fallo de consulta'}, status_code=503)
    now = time.time()
    nodes = []
    catalogs = []
    latest = []
    if mode() != 'empty':
        for origin, name in ((7, 'Nodo de prueba API'), (23, 'Supernodo de prueba API'), (41, 'Nodo adicional')):
            nodes.append(dict(origin=origin, name=name, role='supernode' if origin == 23 else 'node', fw_version='0.0.90', datos_s=300, delivery_online=True, transport='lora', last_activity_at=now - 2, lora_route_online=True, route_options=[dict(transport='lora', until=now + 135)], lora_until=now + 135, lora_route_until=now + 135, modem_options={'nbiot': [], 'mqtt': []}, observed_until=now + 135, cellular_observable=True, observer_until=now + 135, historical_transport='lora', nbiot_state='down', mqtt_state='down', rssi=-72, snr=8, hop_count=1, duty_1h=0.004, nbiot_flags=0 if origin == 23 else None, nbiot_csq=99, nbiot_ago_s=3, mqtt_ago_s=None, observed_routes=[dict(source='lora', path=[origin, 255], at=now - 3)], health=dict(fault=0, reset_reason=1, boots=2, probes=0, reinits=0, resets=0, reboots=0, counters_since=now - 86400, ago_s=180)))
            nodes[-1]['fw_version'] = '0.0.90+bb631abc'
            catalogs.append(dict(origin=origin, reads=[dict(id='temperature', name='Temperatura', unit='C'), dict(id='flow', name='Caudal', unit='m³/h'), dict(id='humidity', name='Humedad', unit='%RH')]))
            latest.append(dict(origin=origin, captured_ts=now - 3, channels=[dict(read_id='temperature', value=24.6, unit='C'), dict(read_id='flow', value=0, unit='m³/h'), dict(read_id='humidity', value=48, unit='%RH')]))
            if origin==7:
                with sqlite3.connect(netstatus.DB_PATH) as conn:
                    actual=json.loads(conn.execute('SELECT catalog_json FROM node_catalog WHERE origin_id=?',(origin,)).fetchone()[0])
                catalogs[-1]=dict(origin=origin,**actual)
                latest[-1]['channels']=[dict(read_id=reading['id'],value=int(control_values[origin][index]) if isinstance(control_values[origin][index],bool) else control_values[origin][index],unit=reading.get('unit','')) for index,reading in enumerate(actual['reads'])]
    if mode() == 'relay':
        nodes[0].update(lora_route_online=False, lora_route_until=0, route_options=[dict(transport='relay',publisher=23,until=now+135)], transport='relay', via_publisher=23, observed_routes=[dict(source='nbiot',path=[7,23],at=now-3,until=now+135)])
        nodes[1].update(lora_route_online=False, lora_route_until=0, route_options=[dict(transport='nbiot',until=now+135)], relay_active=True, transport='nbiot', nbiot_state='up', mqtt_state='up', observed_routes=[dict(source='nbiot',path=[23],at=now-3,until=now+135)])
        nodes[2].update(lora_route_online=False, lora_route_until=0, lora_until=0, route_options=[], delivery_online=False)
    if mode() in ('backup', 'nbiot-mqtt-down', 'nbiot-mqtt-unknown'):
        nodes[1].update(nbiot_state='up',mqtt_state='up' if mode() == 'backup' else 'down' if mode() == 'nbiot-mqtt-down' else 'unknown')
    if mode() == 'status-unknown':
        nodes[1].update(nbiot_state='unknown', mqtt_state='unknown', nbiot_flags=8)
    if mode() == 'status-errors':
        latest[1]['channels'][0].update(value=None, st_code=2)
    for node in nodes:
        for route in node['observed_routes']:
            route.setdefault('until', now+135)
    state = dict(generated_at=now, deployment_id='browser-fixture', service_until=now+10, service_online=mode() != 'observer-lost', gateway_duty_1h=0.008, lora_link=mode() not in ('relay', 'observer-lost'), mqtt_enabled=mode() != 'mqtt-disabled', mqtt_connected=mode() not in ('mqtt-disabled', 'observer-lost'), nodes=nodes)
    return dict(state=state, catalogs=catalogs, latest=dict(nodes=latest))


def control_network_state():
    payload=summary()
    return payload['state'] if isinstance(payload,dict) else dict(service_online=False,nodes=[])


commandapi.netstatus.network_state=control_network_state


@app.get('/api/sistema/estado')
def system():
    now=time.time()
    return dict(now=now,local=dict(current=True, disk=dict(current=True, percent=28), resources=dict(measured_at=now,cpu_pct=12,memory_total=1000,memory_used=380)),cloud=dict(current=True,measured_at=now,node_availability=dict(percentage=200/3)))


@app.get('/api/datos/writes/catalog')
def write_catalog():
    return []


@app.get('/api/datos/nodos')
def catalog():
    if mode() == 'cloud-error':
        return JSONResponse({'error': 'Prueba sin histórico'}, status_code=503)
    return [dict(node_id=origin, channels=[dict(channel_id=origin * 10 + index, read_id=name) for index, name in enumerate(('temperature', 'flow', 'humidity'))]) for origin in (7, 23, 41)]


@app.get('/api/datos/series')
def series(channels: str):
    now = time.time()
    response = []
    for channel in map(int, channels.split(',')):
        dense = mode() == 'dense'
        length, cadence = (2000, 43.2) if dense else (25, 3600)
        base = 48 if channel % 10 == 2 else 0 if channel % 10 == 1 else 24
        if mode() == 'negative' and channel % 10 == 0:
            base = -4.5
        points = [[now - (length - 1 - index) * cadence, base + (index % 37) / 40] for index in range(length)] if channel > 0 else [[now - (24 - index) * 3600, 0.8] for index in range(25)]
        item = dict(channel_id=channel, bucket_s=43.2 if dense else 5 if channel > 0 else 0, points=points)
        if channel > 0:
            lora, nbiot = [], []
            for index, point in enumerate(points):
                phase = index / (length - 1)
                (lora if phase < 0.34 or phase >= 0.7 else nbiot).append(point[:])
                if index == length // 2:
                    lora.append([point[0], point[1] - 0.15])
                    nbiot[-1][1] += 0.15
            if mode() != 'unknown-source':
                item['source_points'] = dict(lora=points if mode() == 'lora-only' else lora, nbiot=[] if mode() == 'lora-only' else nbiot)
        response.append(item)
    return dict(series=response)


@app.get('/api/datos/gateway/recursos')
async def resource_history_fixture(request: Request):
    start=datetime.fromisoformat(request.query_params['desde'].replace('Z','+00:00')).timestamp()
    end=datetime.fromisoformat(request.query_params['hasta'].replace('Z','+00:00')).timestamp()
    base=12 if request.query_params.get('metrica')=='cpu' else 38
    return dict(points=[dict(timestamp=(start+(end-start)*i/96)*1000,value=base+math.sin(i/8)*3) for i in range(97)],source='gateway',unit='%')


@app.get('/api/datos/gateway/disponibilidad')
async def node_availability_fixture(request: Request):
    start=datetime.fromisoformat(request.query_params['desde'].replace('Z','+00:00')).timestamp()
    end=datetime.fromisoformat(request.query_params['hasta'].replace('Z','+00:00')).timestamp()
    return dict(percentage=200/3,bars=[dict(startMs=(start+(end-start)*i/96)*1000,endMs=(start+(end-start)*(i+1)/96)*1000,percentage=200/3,state='interrupted') for i in range(96)])


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=58300, lifespan='off')


