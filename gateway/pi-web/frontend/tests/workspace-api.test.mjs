import assert from 'node:assert/strict'
import test from 'node:test'
import { catalogMeasures, visualizationSamples, seriesQuery, notificationDestination, gatewayPost } from '../src/lib/workspace-api.ts'
import { settingsValues, settingsBody, pollJob } from '../src/lib/settings-api.ts'

test('el catálogo real mantiene identificadores, unidades y canales vacíos sin medidas sintéticas', () => {
  assert.deepEqual(catalogMeasures([]), [])
  assert.deepEqual(catalogMeasures([{ node_id: 7, name: 'Sensor', channels: [{ channel_id: 81, read_id: 'temp', name: 'Temperatura', unit: 'C' }] }])[0], { id: '81', channel: 81, origin: 7, deviceIndex: undefined, device: '', name: 'Temperatura', node: 'Sensor', unit: '°C', base: 0 })
})
test('las series anteriores se distinguen sin perder su identificador ni cambiar el nombre actual', () => {
  const temperature = { read_id: 'temp', name: 'Temperatura', unit: 'C' }
  const measures = catalogMeasures([{ node_id: 7, name: 'Sensor', channels: [
    { ...temperature, channel_id: 82 },
    { ...temperature, channel_id: 81, previous: true, active_to: '2026-11-25T10:00:00Z' },
  ] }])
  assert.deepEqual(measures.map(m => m.id), ['82', '81'])
  assert.equal(measures[0].name, 'Temperatura')
  assert.match(measures[1].name, /Temperatura · hasta .*2026/)
})
test('el histórico omite solo los canales anteriores sin ningún valor registrado', () => {
  const axis = { read_id: 'ax', name: 'Eje X', unit: 'g' }
  const channels = [
    { ...axis, channel_id: 4, channel_ids: [4, 1], has_values: false },
    { ...axis, channel_id: 3, previous: true, has_values: false },
    { ...axis, channel_id: 2, previous: true, has_values: true },
  ]
  const items = catalogMeasures([{ node_id: 2, name: 'Acelerómetro', channels }])
  assert.deepEqual(items.map(item => item.id), ['4', '2'])
  assert.deepEqual(channels[0].channel_ids, [4, 1])
})
test('dos orígenes en el mismo intervalo conservan sus medias y sus huecos', () => {
  const payload = { series: [{ channel_id: 81, points: [[10, 999]], source_points: { lora: [[10, 20], [11, null]], nbiot: [[10, 30], [11, 0]] } }] }
  const original = structuredClone(payload)
  assert.deepEqual(visualizationSamples(payload)['81'], [{ timestamp: 10000, value: 20, source: 'LoRa' }, { timestamp: 10000, value: 30, source: 'NB-IoT' }, { timestamp: 11000, value: null, source: 'LoRa' }, { timestamp: 11000, value: 0, source: 'NB-IoT' }])
  assert.deepEqual(payload, original)
})
test('la consulta CSV y el histórico conservan selección y límites UTC', () => {
  const query = seriesQuery(['81', '82'], { start: 10000, end: 20000, preset: 'custom' })
  assert.equal(query.get('channels'), '81,82'); assert.equal(query.get('desde'), '1970-01-01T00:00:10.000Z'); assert.equal(query.get('unificar'), 'true')
})
test('la configuración del histórico solo transmite la URL pública de la API', () => {
  assert.deepEqual(settingsValues('database', { config: { url: 'https://api.example.test/api/v1' }, identity: { state: 'valid' } }), { 'api-url': 'https://api.example.test/api/v1' })
  assert.deepEqual(settingsBody('database', { 'api-url': 'https://api.example.test/api/v1', 'bd-pass': 'ignored' }), { url: 'https://api.example.test/api/v1' })
})
test('las notificaciones conservan sus destinos reales de V1', () => {
  assert.equal(notificationDestination('#/configuracion/bd'), 'database'); assert.equal(notificationDestination('#/configuracion/nodo/firmware'), 'firmware'); assert.equal(notificationDestination('#/red'), 'network')
})
test('una mutación exige respuesta correcta y conserva sesión y cabecera de confirmación', async () => {
  const original = globalThis.fetch
  globalThis.fetch = async (path, options) => { assert.equal(path, '/api/operation'); assert.equal(options.credentials, 'same-origin'); assert.equal(options.headers['X-Modulinkr-Maintenance'], '1'); return new Response(JSON.stringify({ detail: 'No disponible' }), { status: 409 }) }
  try { await assert.rejects(gatewayPost('/api/operation', {}, { 'X-Modulinkr-Maintenance': '1' }), /No disponible/) } finally { globalThis.fetch = original }
})
test('el sondeo no declara completada una operación fallida', async () => {
  const original = globalThis.fetch
  globalThis.fetch = async () => new Response(JSON.stringify({ state: 'failed', detail: 'El nodo no respondió' }))
  try { await assert.rejects(pollJob('/api/config/lora/estado', 7, new AbortController().signal, () => {}), /No se pudo confirmar el cambio/) } finally { globalThis.fetch = original }
})

test('los recursos del Gateway conservan su propio origen y cero real', () => {
  assert.deepEqual(visualizationSamples({ series: [{ channel_id: -1, points: [], source_points: { gateway: [[10, 0]] } }] })['-1'], [{ timestamp: 10000, value: 0, source: 'Gateway' }])
})

test('una sesión caducada vuelve al acceso permitido de V2, sin repetir la mutación', async () => {
  const originalFetch = globalThis.fetch, originalWindow = globalThis.window
  let destination = '', calls = 0
  globalThis.window = { location: { assign: value => { destination = value } } }
  globalThis.fetch = async () => { calls++; return new Response('{}', { status: 401 }) }
  try { await assert.rejects(gatewayPost('/api/operation')); assert.equal(destination, '/login'); assert.equal(calls, 1) }
  finally { globalThis.fetch = originalFetch; if (originalWindow === undefined) delete globalThis.window; else globalThis.window = originalWindow }
})
test('cancelar el sondeo impide realizar otra consulta', async () => {
  const original = globalThis.fetch, controller = new AbortController()
  let calls = 0
  globalThis.fetch = async () => { calls++; return new Response(JSON.stringify({ state: 'pending' })) }
  try { await assert.rejects(pollJob('/api/config/lora/estado', 7, controller.signal, () => controller.abort(new Error('Vista cerrada'))), /Vista cerrada/); assert.equal(calls, 1) }
  finally { globalThis.fetch = original }
})

test('la red importada se compara sin sobrescribir valores y sin incluir secretos en las diferencias', async () => {
  const { nodeNetworkValues, nodeNetworkDifferences } = await import('../src/lib/settings-api.ts')
  const profile = {source:'gateway',region:'EU868',frequency_hz:869525000,network_id:1,sf:7,bw_khz:125,max_ttl:4,security:{enabled:false},mqtt:{host:'mqtt.example.test',port:8883,user:'viewer',tls:true}}
  const imported = {...nodeNetworkValues(profile),'f-type':'super_node','f-freq':'868000000','f-mbroker':'other.example.test'}
  const original = structuredClone(imported)
  assert.deepEqual(nodeNetworkDifferences(imported,profile),['f-freq','f-mbroker'])
  assert.deepEqual(imported,original)
  assert.deepEqual(nodeNetworkDifferences({...imported,...nodeNetworkValues(profile)},profile),[])
  const secureProfile = {...profile, security: {enabled:true, key:'synthetic'}}
  const projected = {...nodeNetworkValues(secureProfile), 'f-seckey':''}
  assert.deepEqual(nodeNetworkDifferences({...projected, 'f-fuente':'lora'},secureProfile),[])
  assert.deepEqual(nodeNetworkDifferences({...projected, 'f-fuente':'local'},secureProfile),['f-seckey'])
})

test('el color de una medida no depende del orden ni del resto del catálogo', async () => {
  const { measureColorSlot } = await import('../src/lib/workspace-api.ts')
  assert.equal(measureColorSlot('81'),0); assert.equal(measureColorSlot('82'),1)
  assert.equal(['90','81','100'].map(measureColorSlot)[1],measureColorSlot('81'))
  assert.ok(measureColorSlot('-1')>=0 && measureColorSlot('-1')<5)
})

test('la cancelación aceptada termina el sondeo de lectura sin confirmar una escritura', async t => {
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json({ id: 8, state: 'cancelled' }))
  const signal = new AbortController().signal
  const report = t.mock.fn()
  const read = await pollJob('/api/config/lora/leer/estado', 8, signal, report, true)
  assert.equal(read.state, 'cancelled')
  assert.equal(request.mock.callCount(), 1)
  await assert.rejects(pollJob('/api/config/lora/estado', 8, signal, report))
})
