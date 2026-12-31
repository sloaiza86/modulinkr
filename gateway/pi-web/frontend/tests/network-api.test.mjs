import assert from 'node:assert/strict'
import test from 'node:test'
import { apiGet, getHistoryBatch, historySeries, liveNetwork, readingValue, SessionExpired, unobservedNetwork } from '../src/lib/network-api.ts'
import { primeNetworkSummary, requestNetworkSummary } from '../src/lib/initial-network-summary.ts'

const now = 2000000000

test('el resumen inicia una sola consulta y la comparte entre los montajes iniciales', async t => {
  const previous = globalThis.fetch
  t.after(() => { globalThis.fetch = previous })
  let calls = 0
  globalThis.fetch = async (url, options) => {
    assert.equal(url, '/api/red/resumen?include_series=false')
    assert.equal(options.credentials, 'same-origin')
    assert.equal(options.cache, 'no-store')
    return new Response(JSON.stringify({ request: ++calls }))
  }
  primeNetworkSummary('?screen=topology')
  primeNetworkSummary('?scenario=icon-states')
  assert.equal(calls, 0)
  primeNetworkSummary('?screen=overview')
  primeNetworkSummary('?screen=overview')
  assert.equal(calls, 1)
  const old = new AbortController()
  const first = requestNetworkSummary(old.signal)
  old.abort()
  const current = new AbortController()
  assert.deepEqual(await requestNetworkSummary(current.signal), { request: 1 })
  assert.deepEqual(await first, { request: 1 })
  assert.deepEqual(await requestNetworkSummary(current.signal), { request: 2 })
})

test('una consulta inicial denegada conserva el error de sesión y no se reutiliza', async t => {
  const previous = globalThis.fetch
  t.after(() => { globalThis.fetch = previous })
  let calls = 0
  globalThis.fetch = async () => ++calls === 1 ? new Response('', { status: 401 }) : new Response('{}')
  primeNetworkSummary()
  const controller = new AbortController()
  await assert.rejects(requestNetworkSummary(controller.signal), SessionExpired)
  assert.deepEqual(await requestNetworkSummary(controller.signal), {})
  assert.equal(calls, 2)
})
const summary = { state: { generated_at: now, deployment_id: 'test', service_online: true, gateway_duty_1h: 0, lora_link: true, mqtt_connected: false, nodes: [{ origin: 7, role: 'supernode', name: 'Estación', fw_version: '1.2.3', delivery_online: true, last_activity_at: now - 2, lora_route_online: true, nbiot_state: 'unknown', mqtt_state: 'down', duty_1h: 0.002, nbiot_csq: 99, observed_routes: [{ source: 'nbiot', path: [7], at: now - 4 }] }] }, catalogs: [{ origin: 7, reads: [{ id: 'flow', name: 'Caudal', unit: 'm³/h' }, { id: 'energy', name: 'Energía', unit: 'kWh' }] }], latest: { nodes: [{ origin: 7, captured_ts: now - 4, channels: [{ read_id: 'flow', value: 0 }, { read_id: 'energy', value: 900, st_code: 1, value_ago_s: 60 }] }] } }

test('las miniaturas conservan el histórico con y sin la serie local de la última hora', () => {
  const full = structuredClone(summary)
  full.latest.nodes[0].channels[0].serie = [[now - 3, 99]]
  const compact = structuredClone(full)
  compact.latest.nodes[0].channels[0].serie = []
  const catalog = [{ node_id: 7, channels: [{ channel_id: 12, read_id: 'flow' }] }]
  const history = { series: [{ channel_id: 12, points: [[now - 3600, 3], [now, null]] }] }
  const parse = (payload, data) => liveNetwork(payload, null, catalog, data, '').equipment[1].readings[0]
  assert.deepEqual(parse(compact, history), parse(full, history))
  assert.deepEqual(parse(compact, history).points, [{ hour: -1, value: 3 }, { hour: 0, value: null }])
  assert.deepEqual(parse(compact, null).points, [])
  assert.deepEqual(parse(full, null).points, [])
})

test('el primer nodo requiere una red observable y dos catálogos sin nodos de campo', () => {
  const local = { state: { generated_at: now, service_online: true, lora_link: true, nodes: [],
    identity: { bindings: [{ origin: 255 }] } }, catalogs: [], latest: { nodes: [] } }
  const system = [{ node_id: 0 }, { node_id: 255 }]
  const parse = (payload = local, catalog = system, status = 'ready') =>
    liveNetwork(payload, null, catalog, null, 'Sin datos', status)
  assert.equal(parse().confirmedEmpty, true)
  assert.equal(unobservedNetwork(parse()).confirmedEmpty, false)
  assert.equal(parse(local, system, 'loading').confirmedEmpty, false)
  assert.equal(parse(local, system, 'error').confirmedEmpty, false)
  assert.equal(parse(local, [...system, { node_id: 7 }]).confirmedEmpty, false)
  assert.equal(parse(local, null).confirmedEmpty, false)
  assert.equal(parse(local, [{}]).confirmedEmpty, false)
  for (const fields of [
    { generated_at: null }, { service_online: false }, { observation_lost: true },
    { nodes: null }, { nodes: [{ origin: 8, delivery_online: false }] },
    { identity: undefined }, { identity: { bindings: [{ origin: 8 }] } },
  ]) assert.equal(parse({ ...local, state: { ...local.state, ...fields } }).confirmedEmpty, false)
  assert.equal(parse({ ...local, catalogs: null }).confirmedEmpty, false)
  assert.equal(parse({ ...local, catalogs: [{ origin: 8 }] }).confirmedEmpty, false)
  assert.equal(parse({ ...local, latest: null }).confirmedEmpty, false)
  assert.equal(parse({ ...local, latest: { nodes: [{ origin: 8 }] } }).confirmedEmpty, false)
})

test('el banco utiliza identificadores y medidas del catálogo, conserva cero y descarta un valor rescatado tras un fallo', () => {
  const data = liveNetwork(summary, { local: { current: true, disk: { percent: 42, current: true } } }, [], null, 'Sin datos')
  assert.deepEqual(data.equipment.map((item) => item.id), ['gateway', 'node-7'])
  const node = data.equipment[1]
  assert.equal(node.name, 'Estación'); assert.equal(node.kind, 'supernode')
  assert.equal(node.readings[0].label, 'Caudal'); assert.equal(readingValue(node.readings[0]), 0)
  assert.equal(readingValue(node.readings[1]), null)
  assert.deepEqual(node.readings[0].points, [])
  assert.equal(node.lastReadingSeconds, 4); assert.equal(node.lastSeenSeconds, 2)
  assert.equal(node.diagnostics.health, null)
  assert.equal(node.technologies.find((link) => link.technology === 'nbiot').state, 'unknown')
  assert.equal(node.diagnostics.dutyCycle, 0.2)
  assert.deepEqual(data.metrics, { storage: 42, dutyCycle: 0 })
})

test('una fuente ausente o caducada no se transforma en cero, conexión ni métricas de demostración', () => {
  const blank = liveNetwork(null, null, null, null, 'Sin datos')
  assert.equal(blank.known, false); assert.equal(blank.equipment.length, 1)
  assert.deepEqual(blank.metrics, { storage: null, dutyCycle: null })
  assert.ok(blank.equipment[0].technologies.every((link) => link.state === 'unknown'))
  const data = liveNetwork({ ...summary, state: { ...summary.state, service_online: false } }, { local: { current: false, disk: { percent: 42 } } }, [], null, 'Sin datos')
  assert.deepEqual(data.metrics, { storage: null, dutyCycle: null })
})

test('el diagnóstico distingue los intentos de la radio, los reinicios observados y la recuperación del enlace', () => {
  const input = structuredClone(summary)
  input.state.nodes[0].health = {
    resets: 5, reboots: 1, radio_boots_observed: 0, radio_boots_since: now - 60,
    radio_link_recovered_at: now - 6,
    radio_recovery: { attempted_at: now - 20, verified_at: now - 10, cause: 'rx_rearm_failed', reset: 'not_sent' },
  }
  const health = liveNetwork(input, null, null, null, 'Sin datos').equipment[1].diagnostics.health
  assert.equal(health.resets, 5)
  assert.equal(health.reboots, 1)
  assert.equal(health.radioBootsObserved, 0)
  assert.equal(health.radioBootsSinceSeconds, now - 60)
  assert.equal(health.radioLinkRecoveredAtSeconds, now - 6)
  assert.deepEqual(health.radioRecovery, { attemptedAtSeconds: now - 20, cause: 'rx_rearm_failed', outcome: 'not_sent' })
})

test('un informe de salud sin evidencia nueva conserva valores desconocidos y el resultado del intento', () => {
  const input = structuredClone(summary)
  input.state.nodes[0].health = {
    resets: 5,
    radio_recovery: { attempted_at: 0, verified_at: now - 10, cause: 'unspecified', reset: 'sent' },
  }
  const health = liveNetwork(input, null, null, null, 'Sin datos').equipment[1].diagnostics.health
  assert.equal(health.resets, 5)
  assert.equal(health.radioBootsObserved, undefined)
  assert.equal(health.radioBootsSinceSeconds, undefined)
  assert.equal(health.radioLinkRecoveredAtSeconds, undefined)
  assert.deepEqual(health.radioRecovery, { attemptedAtSeconds: undefined, cause: 'unspecified', outcome: 'sent' })

  Object.assign(input.state.nodes[0].health, { radio_boots_observed: -1, radio_boots_since: 0, radio_link_recovered_at: 0, radio_recovery: {} })
  const invalid = liveNetwork(input, null, null, null, 'Sin datos').equipment[1].diagnostics.health
  assert.equal(invalid.radioBootsObserved, undefined)
  assert.equal(invalid.radioBootsSinceSeconds, undefined)
  assert.equal(invalid.radioLinkRecoveredAtSeconds, undefined)
  assert.equal(invalid.radioRecovery, undefined)
})

test('los canales de retorno de controles se retiran solo de Lecturas, conservando el catálogo y sus fallos Modbus', () => {
  const input = structuredClone(summary)
  input.catalogs[0].writes = [
    { id: 'a', read_channels: [1] }, { id: 'b', read_channels: [1] },
    { id: 'c', read_channels: [-1, 99, '0', null] },
  ]
  input.state.nodes[0].datos_s = 30
  const original = structuredClone(input)
  const node = liveNetwork(input, null, null, null, 'Sin datos').equipment[1]
  assert.deepEqual(node.readings.map((reading) => reading.id), ['flow'])
  assert.equal(node.readings[0].value, 0)
  assert.equal(node.technologies.find((link) => link.technology === 'modbus').state, 'warning')
  assert.deepEqual(input, original)
})

test('el vínculo de retorno sigue los índices originales del catálogo y no el nombre ni el orden de la muestra', () => {
  const input = structuredClone(summary)
  input.catalogs[0].reads[0].name = 'Corrección de temperatura'
  input.catalogs[0].writes = [{ id: 'arbitrary', read_channels: [1] }]
  input.latest.nodes[0].channels.reverse()
  const readings = liveNetwork(input, null, null, null, 'Sin datos').equipment[1].readings
  assert.equal(readings.length, 1)
  assert.equal(readings[0].id, 'flow')
  assert.equal(readings[0].value, 0)
})

test('sin definiciones de lectura no se deducen canales de control por la posición de la muestra', () => {
  const input = structuredClone(summary)
  input.catalogs[0].reads = []
  input.catalogs[0].writes = [{ id: 'arbitrary', read_channels: [0] }]
  assert.equal(liveNetwork(input, null, null, null, 'Sin datos').equipment[1].readings.length, 2)
})

test('el histórico conserva fechas, huecos y agregación recibidos, sin repetir muestras para rellenar el periodo', () => {
  const history = { series: [{ channel_id: 88, bucket_s: 4, points: [[now - 30, 12], [now - 20, null], [now - 10, 0]] }] }
  const cloud = [{ node_id: 7, channels: [{ channel_id: 88, read_id: 'flow' }] }]
  const data = liveNetwork(summary, null, cloud, history, 'Sin datos')
  const reading = data.equipment[1].readings[0]
  assert.equal(reading.channelId, 88); assert.equal(reading.points.length, 3)
  assert.equal(reading.points[1].value, null); assert.equal(reading.points[2].value, 0)
  assert.equal(readingValue(reading), 0)
  assert.equal(reading.bucketSeconds, 4)
  assert.deepEqual(historySeries(history, 99), { points: [], bucketSeconds: 0 })
})


test('el cliente realiza solo consultas y propaga sesión caducada y errores sin sustituirlos por datos falsos', async () => {
  const previous = globalThis.fetch
  try {
    globalThis.fetch = async (url, options) => { assert.equal(url, '/api/red/resumen'); assert.equal(options.credentials, 'same-origin'); assert.equal(options.method, undefined); return new Response('{}') }
    assert.deepEqual(await apiGet('/api/red/resumen'), {})
    globalThis.fetch = async () => new Response('', { status: 401 })
    await assert.rejects(apiGet('/api/red/resumen'), SessionExpired)
    globalThis.fetch = async () => new Response('', { status: 503 })
    await assert.rejects(apiGet('/api/red/resumen'), /503/)
  } finally { globalThis.fetch = previous }
})


test('el histórico se consulta en lotes de 50 y un fallo parcial no elimina los otros canales', async () => {
  const previous = globalThis.fetch
  const requested = []
  try {
    globalThis.fetch = async (url) => {
      const query = new URL(url, 'http://localhost').searchParams
      const channels = query.get('channels').split(',').map(Number)
      requested.push(channels)
      assert.ok(channels.length <= 50)
      assert.equal(query.get('max_puntos'), '2000')
      if (channels[0] === 51) return new Response('', { status: 503 })
      return new Response(JSON.stringify({ series: channels.map(channel_id => ({ channel_id, points: [], bucket_s: 43 })) }))
    }
    const result = await getHistoryBatch(Array.from({ length: 101 }, (_, i) => i + 1), { start: 0, end: 86400000 })
    assert.equal(requested.length, 3)
    assert.equal(result.series.length, 51)
    globalThis.fetch = async () => new Response('', { status: 401 })
    await assert.rejects(getHistoryBatch([1, 2], { start: 0, end: 86400000 }), SessionExpired)
  } finally { globalThis.fetch = previous }
})



test('los recursos del Gateway proceden del Gateway y la disponibilidad conserva el dato cloud vigente', () => {
  const now=summary.state.generated_at
  const input={local:{current:true,disk:{percent:22,used:220,total:1000},resources:{measured_at:now,cpu_pct:12,cpu_cores:4,load_avg_1m:0.71,memory_total:1000,memory_used:380}},cloud:{current:true,measured_at:now,resources:{cpu_pct:99,memory_total:1000,memory_used:990},node_availability:{percentage:66.5}}}
  const actual=liveNetwork(summary,input,[],null,'Sin datos')
  assert.equal(actual.metrics.cpu,12)
  assert.equal(actual.metrics.cpuCores, 4)
  assert.equal(actual.metrics.loadAverage, 0.71)
  assert.equal(actual.metrics.memory,38)
  assert.deepEqual(actual.metrics.memoryUsage, {used: 380, total: 1000})
  assert.deepEqual(actual.metrics.storageUsage, {used: 220, total: 1000})
  assert.equal(actual.metrics.availability,66.5)
  input.local.resources.measured_at=now-91
  const stale=liveNetwork(summary,input,[],null,'Sin datos')
  assert.equal(stale.metrics.cpu,undefined)
  assert.equal(stale.metrics.memory,undefined)
})

test('CPU y memoria vigentes no desaparecen por un fallo de consulta del buffer', () => {
  const now = summary.state.generated_at
  const actual = liveNetwork(summary, { now, local: { current: false, resources: { measured_at: now, cpu_pct: 0, memory_total: 1000, memory_used: 400 } } }, [], null, 'Sin datos')
  assert.equal(actual.metrics.cpu, 0)
  assert.equal(actual.metrics.memory, 40)
  assert.equal(actual.metrics.storage, null)
})
test('una consulta de periodo estricta conserva el error de un lote fallido', async () => {
  const previous = globalThis.fetch
  globalThis.fetch = async () => new Response('', { status: 503 })
  try { await assert.rejects(getHistoryBatch([81], { start: 0, end: 86400000 }, undefined, true), /503/) }
  finally { globalThis.fetch = previous }
})
