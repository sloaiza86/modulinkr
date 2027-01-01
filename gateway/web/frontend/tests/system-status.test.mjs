import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { liveNetwork, unobservedNetwork } from '../src/lib/network-api.ts'
import { languages } from '../src/lib/locale.ts'
import { gatewayStatus } from '../src/lib/system-status.ts'
import { serverStatus, serviceGroups } from '../src/lib/server-status.ts'
import {
  availabilityReading, coverageReading, databaseFacts, noData, onlineReading, percent,
  periodFacts, resourceReading, serviceName, serviceSummary,
} from '../src/lib/system-readings.ts'

const now = 2000000000
const disk = { used: 15e9, total: 40e9, checked_at: now }
const resources = { measured_at: now, cpu_pct: 45.18, cpu_cores: 4, memory_used: 54.02e7, memory_total: 1e9 }
const local = {
  current: true, checked_at: now, measured_at: now, resources, disk,
  services: { web: true, communications: true }, buffer: { pending: 0 },
}
const availability = { measured_at: now, percentage: 99.99, coverage: 91.5, unknown_seconds: 7344,
  available_seconds: 79048, unavailable_seconds: 8, window_seconds: 86400 }
const cloud = {
  connected: true, checked_at: now, measured_at: now, current: true, resources, disk,
  size: 45200000, consumer_current: true, consumer: { checked_at: now, last_saved: now - 7 },
  services: { api: 'up', database: 'up', mqtt: 'up', consumer: 'up', external_mqtt: 'disabled' },
  server_availability: availability,
  node_availability: { percentage: 75, coveredSeconds: 43200, periodSeconds: 86400 },
}
const snapshot = { now, local, cloud }
const network = { state: { deployment_id: 'test', generated_at: now, service_online: true,
  gateway_duty_1h: 0.02, nodes: [{ origin: 1, delivery_online: true }] } }

test('las dos vistas comparten lectura, unidad, precisión y observación por equipo', () => {
  const overview = liveNetwork(network, snapshot, [], null, noData)
  const gateway = gatewayStatus(snapshot), server = serverStatus(snapshot)
  assert.deepEqual(overview.server,server)
  assert.deepEqual(overview.gateway, { ...gateway, metrics: { ...gateway.metrics, dutyCycle: 2 } })
  for (const host of [gateway,server]) {
    assert.equal(resourceReading('cpu',host.metrics).display,percent(45.18))
    assert.equal(resourceReading('memory',host.metrics).display,percent(54.02))
    assert.equal(resourceReading('storage',host.metrics).display,percent(37.5))
    assert.equal(coverageReading(host).display,periodFacts(host)[0].value)
    assert.equal(coverageReading(host).level,periodFacts(host)[0].level)
  }
  assert.equal(databaseFacts(server)[0].value.replace(/\s/g,' '),'45,2 MB')
  assert.equal(databaseFacts(server)[1].value,'hace 7 s')
  assert.match(availabilityReading('gateway',gateway.metrics).label,/nodos/)
  assert.doesNotMatch(availabilityReading('server',server.metrics).label,/nodos/)
})

test('la cobertura del Gateway se refiere a los nodos y la del Servidor al tiempo observado', () => {
  const gateway = gatewayStatus(snapshot), server = serverStatus(snapshot)
  assert.equal(gateway.metrics.availability,75)
  assert.equal(gateway.coverage,50)
  assert.equal(gateway.unobserved,43200)
  assert.equal(server.metrics.availability,99.99)
  assert.equal(server.coverage,91.5)
  assert.equal(server.available + server.unavailable + server.unobserved,86400)
  assert.equal(coverageReading(server).details,'2 h 2 min sin datos')
  assert.equal(coverageReading(server).level,'critical')
  assert.equal(availabilityReading('server',server.metrics).level,'normal')
  const absent = gatewayStatus({ now, cloud: { ...cloud, node_availability: { percentage:null, coveredSeconds:0, periodSeconds:86400 } } })
  assert.equal(absent.coverage,null)
  assert.equal(absent.metrics.availability,null)
  assert.equal(onlineReading([],true).value,null)
  assert.equal(onlineReading([{online:null}],true).level,'unknown')
})

test('un hueco breve no se redondea a una cobertura completa y un fallo de lectura no vale cero', () => {
  const observe = coveredSeconds => gatewayStatus({ now, cloud: { ...cloud,
    node_availability: { percentage:80, periodSeconds:86400, coveredSeconds } } })
  assert.equal(coverageReading(observe(86400 + 1e-8)).level,'normal')
  assert.equal(coverageReading(observe(86401)).level,'unknown')
  assert.equal(coverageReading(observe(-1)).display,noData)
  assert.equal(coverageReading(observe(86399)).display,'< ' + percent(100))
  assert.equal(coverageReading({coverage:100, unobserved:2}).level,'warning')
  assert.equal(coverageReading(observe(86400 * 0.99)).level,'warning')
  assert.equal(coverageReading(observe(86400 * 0.98999)).display,'< ' + percent(99))
  assert.equal(coverageReading(observe(0)).display,percent(0))
  assert.equal(coverageReading(observe(0)).level,'critical')
  assert.equal(coverageReading(observe(null)).level,'unknown')
})

test('un fallo del resumen o una lectura caducada retira las confirmaciones de los dos equipos', () => {
  const stale = unobservedNetwork(liveNetwork(network, snapshot, [], null, noData), now*1000 + 5000)
  for (const equipment of [stale.gateway, stale.server]) {
    assert.equal(serviceSummary(equipment.services)[0].state,'unknown')
    assert.equal(availabilityReading('gateway',equipment.metrics).display,noData)
    assert.equal(coverageReading(equipment).display,noData)
  }
  assert.equal(stale.metrics,stale.gateway.metrics)
  for (const time of [now-1,now+91]) {
    const gateway = gatewayStatus({ ...snapshot, now:time })
    assert.deepEqual(gateway.buffer,{})
    assert.equal(gateway.metrics.storage,null)
    assert.equal(gateway.coverage,null)
    assert.equal(serviceSummary(gateway.services)[0].state,'unknown')
  }
  const offline = gatewayStatus({ ...snapshot, local: { ...local, current:false } })
  assert.equal(offline.metrics.cpu,45.18)
  assert.deepEqual(offline.buffer,{})
})

test('solo se confirma el conjunto si se conocen los estados de todos los servicios habilitados', () => {
  const healthy = serverStatus(snapshot)
  assert.equal(serviceSummary(healthy.services)[0].value,'Todos los servicios operativos')
  assert.equal(serviceSummary(gatewayStatus(snapshot).services)[0].value,'Todos los servicios operativos')
  assert.equal(serviceSummary([['external_mqtt','disabled']])[0].state,'unknown')
  assert.equal(serviceSummary([['database','disabled']])[0].state,'disabled')
  assert.equal(serviceSummary([['web','up'],['communications','unknown']])[0].state,'unknown')
  const keys = Object.values(serviceGroups).flat()
  assert.equal(new Set(keys).size,keys.length)
})

test('el diagnóstico y el resumen incluyen una vez cada integración en el equipo que la ejecuta', () => {
  const gateway = (bacnet, at = now) => gatewayStatus({ now, local: { ...local, measured_at: at, services: { ...local.services, bacnet } } })
  const server = (external_mqtt, external_mcp, at = now) => serverStatus({ now, cloud: {
    ...cloud, server_availability: { ...availability, measured_at: at },
    services: { ...cloud.services, external_mqtt, external_mcp, external_database: 'disabled' },
  } })
  assert.equal(serviceName('bacnet'), 'BACnet/IP')
  assert.equal(serviceName('external_mcp'), 'MCP')
  assert.equal(serviceName('external_mqtt'), 'MQTT externo')
  assert.deepEqual(gateway('down').services, [['web', 'up'], ['communications', 'up'], ['bacnet', 'down']])
  assert.deepEqual(serviceSummary(gateway('down').services), [{ state: 'down', value: '1 servicio con fallos' }])
  assert.deepEqual(serviceSummary(server('down', 'down').services), [{ state: 'down', value: '2 servicios con fallos' }])
  assert.deepEqual(serviceSummary(server('down', 'unknown').services), [
    { state: 'down', value: '1 servicio con fallos' }, { state: 'unknown', value: '1 servicio sin datos' },
  ])
  for (const state of ['up', 'disabled']) {
    assert.equal(serviceSummary(gateway(state).services)[0].state, 'up')
    assert.equal(serviceSummary(server(state, state).services)[0].state, 'up')
    assert.deepEqual(server(state, state).services.filter(([key]) => key === 'external_mcp'), [['external_mcp', state]])
  }
  assert.equal(gateway('up', now - 91).services.at(-1)[1], 'unknown')
  assert.ok(server('up', 'up', now - 91).services.every(([, state]) => state === 'unknown'))
})

test('el resumen cuenta los servicios de ambos equipos por estado y reserva sus nombres para el detalle', () => {
  const oneFailure = {state:'down',value:'1 servicio con fallos'}
  const oneUnknown = {state:'unknown',value:'1 servicio sin datos'}
  assert.deepEqual(serviceSummary([['database','down']]),[oneFailure])
  assert.deepEqual(serviceSummary([['web','unknown'],['communications','down']]),[oneFailure,oneUnknown])
  assert.deepEqual(serviceSummary([['web','unknown'],['communications','unknown']]),
    [{state:'unknown',value:'2 servicios sin datos'}])
  assert.deepEqual(serviceSummary([['proxy','unknown'],['mqtt','down'],['consumer','down'],['external_mqtt','disabled']]),
    [{state:'down',value:'2 servicios con fallos'},oneUnknown])
  assert.deepEqual(serviceSummary([['database','disabled'],['mqtt','down'],['consumer','unknown']]),
    [oneFailure,{state:'disabled',value:'1 servicio desactivado'},oneUnknown])
  assert.deepEqual(serviceSummary([['database','disabled'],['mqtt','disabled']]),
    [{state:'disabled',value:'2 servicios desactivados'}])
  assert.deepEqual(serviceSummary([]),[{state:'unknown',value:'Sin datos'}])
})

test('los textos del resumen y del detalle conservan claves y variables en los siete idiomas', () => {
  const read = lang => JSON.parse(readFileSync(new URL('../src/locales/server-status.'+lang+'.json',import.meta.url)))
  const base = read('es')
  for (const lang of languages) {
    const actual = read(lang)
    assert.deepEqual(Object.keys(actual).sort(), Object.keys(base).sort())
    for (const [k,v] of Object.entries(actual)) {
      assert.ok(v.trim(),lang+' '+k)
      const vars = text => (text.match(/\{\w+\}/g) ?? []).sort()
      assert.deepEqual(vars(v),vars(base[k]),lang+' '+k)
    }
  }
})
