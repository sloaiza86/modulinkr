"""Construye escenarios de revisión con SQLite y el clasificador real de red."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB.parent / 'pi-service'))
from buffer import GatewayBuffer

spec = importlib.util.spec_from_file_location('icon_review_netstatus', WEB / 'netstatus.py')
net = importlib.util.module_from_spec(spec)
spec.loader.exec_module(net)

READS = [dict(id='temperature', name='Temperatura', unit='C'), dict(id='humidity', name='Humedad', unit='%RH')]
MODEM = [(0, 'Sin registro celular'), (1, 'Registrado, MQTT desconectado'),
         (3, 'NB-IoT y MQTT preparados'), (5, 'Registro confirmado, MQTT sin comprobar'),
         (8, 'Registro y MQTT sin comprobar')]


def icon_scenarios():
    captured = time.time()
    clock = [captured - 1]
    scenarios = []

    def build(key, label, group, radio=True, mqtt=True, enabled=True, flags=3,
              route='hops', publication='none', expire=False, stale=False,
              diagnose_after=None, no_catalog=False, no_report=False, codes=None, values=None,
              heartbeat=True, refresh_lora=False):
        clock[0] = captured - (601 if expire or stale else 2 if diagnose_after is not None else 1)
        with tempfile.TemporaryDirectory(prefix='modulinkr-icon-review-') as directory:
            database = str(Path(directory) / 'buffer.db')
            with patch.object(net, 'DB_PATH', database), patch.object(net.time, 'time', lambda: clock[0]):
                buf = GatewayBuffer(database)
                try:
                    if heartbeat:
                        buf.status_heartbeat(radio, enabled, mqtt)
                    origins = [1, 2, 3] if route in ('intermediate', 'supernode-outgoing', 'both-directions') else [1, 2]
                    clock[0] -= 1000
                    for origin in origins:
                        buf.status_update(origin, 'BEACON', parent_id=255, hop_count=1)
                    clock[0] += 1000
                    buf.nbiot_update(1, flags, 20)
                    for origin in origins:
                        if not no_catalog:
                            buf.catalog_upsert(origin, dict(node_name='Nodo de prueba' if origin == 2 else 'Supernodo de prueba' if origin == 1 else 'Supernodo publicador', reads=READS))
                        if not no_report:
                            buf.conn.execute('INSERT INTO buffer(origin_id,ts,seq,t_recv,reads_json) VALUES(?,?,?,?,?)',
                                             (origin, clock[0], 1, clock[0], json.dumps(dict(v=values if values is not None else [24.6, 48], st=codes or [0, 0]))))
                    buf.conn.commit()
                    if route in ('hops', 'direct', 'dual'):
                        buf.status_update(1, 'BEACON', parent_id=255, hop_count=1)
                        buf.status_update(2, 'BEACON', parent_id=255 if route == 'direct' else 1, hop_count=1 if route == 'direct' else 2)
                        for origin, path in [(1, [1, 255]), (2, [2, 255] if route == 'direct' else [2, 1, 255])]:
                            buf.observe_route(origin, clock[0], 1, 'lora', 255, path, clock[0])
                    if route in ('intermediate', 'supernode-outgoing', 'both-directions'):
                        buf.nbiot_update(3, 3, 20)

                    def publish(origin, publisher, path):
                        buf.nbiot_last_update(origin, clock[0], json.dumps(dict(v=[24.6, 48], st=[0, 0])), publisher)
                        buf.mqtt_seen(publisher)
                        buf.observe_route(origin, clock[0], 1, 'nbiot', publisher, path, clock[0])

                    if publication in ('own', 'both'):
                        publish(1, 1, [1])
                    if publication in ('relay', 'both'):
                        publish(2, 1, [2, 1])
                    if route == 'intermediate':
                        publish(2, 3, [2, 1, 3])
                    if route in ('supernode-outgoing', 'both-directions'):
                        publish(1, 3, [1, 3])
                    if route == 'both-directions':
                        publish(2, 1, [2, 1])
                    if diagnose_after is not None:
                        clock[0] += 1
                        buf.nbiot_update(1, diagnose_after, 20)
                    if expire:
                        clock[0] += 600
                        buf.status_heartbeat(radio, enabled, mqtt)
                        if refresh_lora:
                            buf.status_update(1, 'BEACON', parent_id=255, hop_count=1)
                            buf.status_update(2, 'BEACON', parent_id=1, hop_count=2)
                    if stale:
                        clock[0] += 600
                    payload = net.snapshot()
                    scenarios.append(dict(id=key, label=label, group=group, payload=payload))
                finally:
                    buf.close()

    for radio in (True, False):
        for enabled, mqtt, name in [(True, True, 'conectado'), (True, False, 'desconectado'), (False, False, 'desactivado')]:
            build(f'gateway-{int(radio)}-{name}', f'Gateway: LoRa {"disponible" if radio else "no disponible"}, MQTT {name}', 'Gateway',
                  radio=radio, mqtt=mqtt, enabled=enabled, route='hops' if radio else 'none', publication='none' if radio or not mqtt else 'both')
    build('direct', 'Nodo y supernodo directos por LoRa; respaldo preparado', 'Recorridos', route='direct')
    build('relay', 'Nodo por LoRa al supernodo; entrega por NB-IoT', 'Recorridos', radio=False, route='none', publication='both')
    build('relay-only', 'Supernodo reenvía muestras ajenas, sin entrega propia reciente', 'Recorridos', radio=False, route='none', publication='relay')
    build('own-only', 'Supernodo entrega solo sus muestras por NB-IoT', 'Recorridos', radio=False, route='none', publication='own')
    build('dual', 'Una muestra recibida por ambas vías', 'Recorridos', route='dual', publication='both')
    build('intermediate', 'LoRa con supernodo intermedio y otro publicador NB-IoT', 'Recorridos', radio=False, route='intermediate')
    build('supernode-outgoing', 'Un supernodo usa la salida NB-IoT de otro', 'Recorridos', radio=False, route='supernode-outgoing')
    build('both-directions', 'Supernodo recibe de un nodo y entrega mediante otro supernodo', 'Recorridos', radio=False, route='both-directions')
    for flags, label in MODEM:
        build(f'modem-{flags}', label, 'Diagnóstico celular', flags=flags)
    for flags, label in MODEM:
        if flags != 3:
            build(f'publication-then-{flags}', f'Publicación recibida, después: {label[0].lower() + label[1:]}', 'Cambio tras publicación', radio=False, route='none', publication='both', diagnose_after=flags)
    build('no-route', 'Sin recorrido de entrega observado', 'Información ausente o caducada', route='none')
    build('expired', 'Recorridos, lecturas y diagnóstico caducados', 'Información ausente o caducada', expire=True, radio=False, route='none', publication='both')
    build('expired-diagnostic', 'LoRa vigente, diagnóstico celular y lecturas caducados', 'Información ausente o caducada', expire=True, refresh_lora=True)
    build('no-report', 'Catálogo disponible, sin lecturas recibidas', 'Información ausente o caducada', no_report=True)
    build('no-catalog', 'Equipo observado, sin catálogo ni lecturas', 'Información ausente o caducada', no_catalog=True, no_report=True)
    build('service-stale', 'Sin informe reciente del servicio del gateway', 'Observación', stale=True, publication='both')
    build('no-heartbeat', 'Sin informe inicial del servicio del gateway', 'Observación', heartbeat=False)
    build('query-error', 'Consulta HTTP fallida, conservando los últimos equipos', 'Observación', publication='both')
    scenarios[-1]['queryFailure'] = True
    reports = []
    modes = [('valid', 'Lecturas válidas', {}), ('partial', 'Una lectura válida y un timeout', dict(codes=[0, 1], values=[24.6, None])),
             ('incomplete', 'Valores ausentes sin error explícito', dict(values=[None, None])),
             ('no-report', 'Sin lecturas recibidas', dict(no_report=True)),
             ('no-catalog', 'Sin catálogo ni lecturas', dict(no_catalog=True, no_report=True)),
             ('expired', 'Última lectura válida caducada', dict(expire=True)),
             ('expired-error', 'Último error CRC caducado', dict(expire=True, codes=[2, 2], values=[None, None]))]
    names = {1: 'Tiempo de espera agotado', 2: 'Error CRC', 3: 'Excepción Modbus', 4: 'Respuesta no válida', 5: 'Respuesta incompleta', 6: 'Bus no inicializado'}
    modes.extend((f'code-{code}', names.get(code, f'Código no reconocido ({code})'), dict(codes=[code, code], values=[None, None])) for code in range(1, 16))
    for key, label, options in modes:
        build(key, label, 'Modbus', **options)
        report = scenarios.pop()
        reports.append(dict(id=key, label=label, payload=report['payload']))
    result = dict(scenarios=scenarios, reports=reports)
    return result


if __name__ == '__main__':
    print(json.dumps(icon_scenarios(), ensure_ascii=False))
