import assert from 'node:assert/strict'
import test from 'node:test'
import { displayUnit, displayActionName } from '../src/lib/catalog-presentation.ts'
import { catalogAction, parseControlData } from '../src/lib/control-api.ts'
import { historySeries, liveNetwork } from '../src/lib/network-api.ts'
import { transportHistory } from '../src/lib/history-transport.ts'

const point = (timestamp, value) => ({ timestamp, value })
const definition = (id, name, fn, unit = 'C') => ({ id, name, function: fn, unit, device: 0, count: 1, signature: 103, read_signature: 22, read_channels: [1], ui: {} })

test('las unidades se presentan sin modificar metadatos, valores ni unidades desconocidas', () => {
  for (const [raw, visible] of [['C', '°C'], ['%RH', '% HR'], ['°C', '°C'], ['m³/h', 'm³/h'], ['', ''], ['__proto__', '__proto__']]) assert.equal(displayUnit(raw), visible)
  const original = definition('offset', 'Corrección (06)', 'write_single_register')
  const parsed = catalogAction(original)
  assert.equal(parsed.label, 'Corrección'); assert.equal(parsed.unit, '°C')
  assert.deepEqual(parsed.definition, original)
  assert.equal(parsed.fingerprint, JSON.stringify(original))
  assert.equal(parsed.definition.signature, 103)
})

test('lecturas y operaciones persistidas comparten las unidades visibles y conservan sus identificadores', () => {
  const network = liveNetwork({ state: { generated_at: 1000, nodes: [{ origin: 17 }] }, catalogs: [{ origin: 17, reads: [{ id: 't', unit: 'C' }, { id: 'h', unit: '%RH' }] }], latest: { nodes: [{ origin: 17, channels: [{ read_id: 't', value: 31.3 }, { read_id: 'h', value: 0 }] }] } }, null, [], null, 'Sin datos')
  assert.deepEqual(network.equipment[1].readings.map(({ unit, value }) => [unit, value]), [['°C', 31.3], ['% HR', 0]])
  const action = definition('h', 'Corrección humedad (10)', 'write_multiple_registers', '%RH')
  const data = parseControlData({ origin: 17, actions: [action], operations: [{ id: 1, action: 'h', device: 0, value: 0, created: 900, updated: 901, action_info: action }] }, 17)
  assert.equal(data.operations[0].label, 'Corrección humedad')
  assert.equal(data.operations[0].action.unit, '% HR')
  assert.equal(data.operations[0].key, '0:h')
})

test('la limpieza de nombres no elimina acciones ni reagrupa controles ni cambia confirmaciones', () => {
  const entries = [definition('one', 'Corrección (06)', 'write_single_register'), definition('many', 'Corrección (10)', 'write_multiple_registers'), definition('custom', 'Sensor (06)', 'write_multiple_registers')]
  const parsed = parseControlData({ origin: 19, actions: entries, operations: [] }, 19)
  assert.deepEqual(parsed.actions.map(({ id, label, advanced }) => [id, label, advanced]), [['one', 'Corrección', false], ['many', 'Corrección', false], ['custom', 'Sensor (06)', false]])
  assert.equal(displayActionName('Muestra 10', 'write_multiple_registers'), 'Muestra 10')
  assert.equal(displayActionName('Muestra (06)', 'write_single_coil'), 'Muestra (06)')
  assert.equal(catalogAction({ ...entries[0], ui: { kind: 'action', value: 8, confirm: false } }).confirm, false)
  assert.equal(catalogAction({ ...entries[0], ui: { kind: 'action', value: 0 } }).confirm, true)
})

test('el adaptador conserva ambas medias de un intervalo mixto y la respuesta original de V1', () => {
  const payload = { series: [{ channel_id: 91, bucket_s: 4, points: [[1, 20], [5, 0]], source_points: { lora: [[1, 18], [5, 0]], nbiot: [[1, 22]] } }] }
  const snapshot = JSON.stringify(payload), parsed = historySeries(payload, 91)
  assert.deepEqual(parsed.sources, { lora: [point(1000, 18), point(5000, 0)], nbiot: [point(1000, 22)] })
  assert.deepEqual(parsed.points, [point(1000, 20), point(5000, 0)])
  assert.equal(JSON.stringify(payload), snapshot)
  assert.equal(historySeries({ series: [{ channel_id: 92, points: [[1, 2]] }] }, 92).sources, undefined)
})

test('el enlace visual entre vías no inventa otra muestra ni altera los valores del tooltip', () => {
  const data = [point(1000, 2), point(2000, 4), point(3000, 3)]
  const sources = { lora: [data[0], data[2]], nbiot: [data[1]] }
  const original = JSON.stringify(sources)
  const rows = transportHistory(data, sources, 800, 1).points
  assert.equal(rows[0].nbiot, 2)
  assert.equal(rows[0].observedNbiot, null)
  assert.equal(rows[1].observedNbiot, 4)
  assert.equal(rows[1].lora, 4)
  assert.equal(rows[1].observedLora, null)
  assert.equal(JSON.stringify(sources), original)
})

test('los intervalos mixtos, ausencias y huecos extensos conservan su incertidumbre', () => {
  const data = [point(1000, 20), point(2000, null), point(10000, 3)]
  const sources = { lora: [point(1000, 18)], nbiot: [point(1000, 22), point(10000, 3)] }
  const rows = transportHistory(data, sources, 800, 1).points
  assert.equal(rows[0].lora, 18); assert.equal(rows[0].nbiot, 22)
  assert.ok(rows.some((row) => row.timestamp > 1000 && row.timestamp < 10000 && row.lora === null && row.nbiot === null))
  assert.equal(rows.at(-1).lora, null)
  assert.equal(rows.at(-1).observedNbiot, 3)
})

test('la reducción conserva extremos de cada vía, límites de origen y muestras originales', () => {
  const data = Array.from({ length: 2000 }, (_, index) => point(index * 1000, index === 123 ? 100 : index === 1123 ? -100 : 10))
  const sources = { lora: data.slice(0, 1000), nbiot: data.slice(1000) }
  const result = transportHistory(data, sources, 80, 1)
  assert.ok(result.reduced)
  const at = new Map(result.points.map((row) => [row.timestamp, row]))
  assert.equal(at.get(123000).observedLora, 100)
  assert.equal(at.get(1123000).observedNbiot, -100)
  assert.equal(at.get(999000).observedLora, 10)
  assert.equal(at.get(1000000).observedNbiot, 10)
})
