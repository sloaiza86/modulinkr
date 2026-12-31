import assert from 'node:assert/strict'
import test from 'node:test'
import { availabilitySegments, connectionHistoryInPeriod, connectionOutline, exclusiveConnectionCounts } from '../src/lib/gateway-history.ts'
import { demoGatewayConnectionHistory, demoGatewayResourceHistory } from '../src/lib/demo-gateway-history.ts'
import { getDemoGatewayMetrics } from '../src/lib/demo-metrics.ts'
import { availabilityPercentage } from '../src/lib/availability.ts'
import { periodFromPreset } from '../src/lib/history-period.ts'

const node = (id, lora, nbiot, online = true) => ({ id, online, loraAvailable: lora, nbiotAvailable: nbiot })

test('LoRa tiene prioridad y cada nodo en línea se cuenta una sola vez', () => {
  const nodes = [node('1', true, false), node('2', true, true), node('3', false, true), node('4', false, false, false)]
  const original = structuredClone(nodes)
  assert.deepEqual(exclusiveConnectionCounts(nodes), { lora: 2, nbiot: 1, total: 3 })
  assert.deepEqual(nodes, original)
  nodes[1].loraAvailable = false
  assert.deepEqual(exclusiveConnectionCounts(nodes), { lora: 1, nbiot: 2, total: 3 })
  nodes[1].loraAvailable = true
  assert.deepEqual(exclusiveConnectionCounts(nodes), { lora: 2, nbiot: 1, total: 3 })
})

test('los datos ausentes o contradictorios no se presentan como cero ni duplican nodos', () => {
  for (const nodes of [[node('1', null, true)], [node('1', false, false)], [node('1', true, true, null)], [node('1', true, false), node('1', false, true)]]) {
    assert.deepEqual(exclusiveConnectionCounts(nodes), { lora: null, nbiot: null, total: null })
  }
  assert.deepEqual(exclusiveConnectionCounts([node('1', null, null, false)]), { lora: 0, nbiot: 0, total: 0 })
  assert.deepEqual(exclusiveConnectionCounts([]), { lora: 0, nbiot: 0, total: 0 })
})

test('el recorte temporal mantiene escalones enteros y no extiende la cobertura observada', () => {
  const points = [{ timestamp: 100, lora: 2, nbiot: 0, total: 2 }, { timestamp: 200, lora: 1, nbiot: 1, total: 2 }, { timestamp: 300, lora: 1, nbiot: 0, total: 1 }]
  assert.deepEqual(connectionHistoryInPeriod(points, 350, { start: 150, end: 250 }), [{ ...points[0], timestamp: 150 }, points[1], { ...points[1], timestamp: 250 }])
  const extended = connectionHistoryInPeriod(points, 350, { start: 0, end: 400 })
  assert.equal(extended[0].total, null)
  assert.equal(extended.at(-1).total, null)
  assert.ok(extended.every(({ lora, nbiot, total }) => total === null || Number.isInteger(total) && total === lora + nbiot))
  const outsideCoverage = connectionHistoryInPeriod([...points, { timestamp: 400, lora: 9, nbiot: 0, total: 9 }], 350, { start: 0, end: 500 })
  assert.ok(outsideCoverage.every(({ total }) => total !== 9))
  assert.deepEqual(connectionHistoryInPeriod(points, 350, { start: 0, end: Infinity }), [])
})

test('la banda de disponibilidad recorta, une estados contiguos y representa huecos y solapamientos como desconocidos', () => {
  const intervals = [{ startMs: -10, endMs: 20, available: true }, { startMs: 20, endMs: 40, available: true }, { startMs: 50, endMs: 70, available: false }, { startMs: 65, endMs: 90, available: true }]
  const original = structuredClone(intervals)
  const segments = availabilitySegments(intervals, { start: 0, end: 100 })
  assert.deepEqual(segments.map(({ range, state }) => [range, state]), [[[0, 40], 'available'], [[40, 65], 'unavailable'], [[65, 70], 'unknown'], [[70, 90], 'available'], [[90, 100], 'unavailable']])
  assert.deepEqual(intervals, original)
  assert.deepEqual(availabilitySegments([], { start: 0, end: 100 }).map(({ state }) => state), ['unavailable'])
})

test('el histórico y la banda conservan los valores actuales de las muestras del Gateway', () => {
  for (const varied of [false, true]) {
    const { resources, availability } = getDemoGatewayMetrics(varied)
    const reference = availability.endMs
    const period = periodFromPreset('now-24h', reference)
    for (const metric of resources) {
      const history = demoGatewayResourceHistory(metric.id, metric.value, reference, period)
      assert.equal(history.at(-1).value, metric.value)
      if (metric.value === null) assert.ok(history.every(({ value }) => value === null))
    }
    const segments = availabilitySegments(availability.intervals, period)
    assert.equal(availabilityPercentage(segments, period.start, period.end), availability.percentage)
    const history = demoGatewayConnectionHistory([node('1', true, false), node('2', true, true)], reference, period)
    assert.deepEqual(history.at(-1), { timestamp: reference, lora: 2, nbiot: 0, total: 2 })
    assert.ok(history.some(({ nbiot }) => nbiot === 1))
    assert.ok(history.every(({ total, lora, nbiot }) => total === lora + nbiot))
  }
})

test('el duty cycle conserva observaciones por encima del límite de referencia', () => {
  const endMs = Date.now()
  const history = demoGatewayResourceHistory('dutyCycle', 12, endMs, periodFromPreset('now-24h', endMs))
  assert.equal(history.at(-1).value, 12)
  assert.ok(history.some(({ value }) => value > 12))
})

test('un transporte sin nodos no dibuja contorno sobre el otro transporte', () => {
  for (const [lora, nbiot] of [[2, 0], [1, 1], [0, 2], [0, 0]]) {
    const data = [0, 100].map((timestamp) => ({ timestamp, lora, nbiot, total: lora + nbiot }))
    const original = structuredClone(data)
    for (const transport of ['lora', 'nbiot']) {
      const outline = connectionOutline(data, transport)
      const count = transport === 'lora' ? lora : nbiot
      assert.equal(outline.some(({ value }) => value !== null), count > 0)
      assert.ok(outline.every(({ value }) => value === null || value === (transport === 'lora' ? lora : lora + nbiot)))
    }
    assert.deepEqual(data, original)
  }
})

test('un solo intervalo activo conserva su duración y el contorno se interrumpe al desaparecer o faltar datos', () => {
  const data = [
    { timestamp: 0, lora: 2, nbiot: 0, total: 2 },
    { timestamp: 100, lora: 1, nbiot: 1, total: 2 },
    { timestamp: 200, lora: 2, nbiot: 0, total: 2 },
    { timestamp: 300, lora: null, nbiot: null, total: null },
    { timestamp: 400, lora: 0, nbiot: 2, total: 2 },
    { timestamp: 500, lora: 0, nbiot: 2, total: 2 },
  ]
  const nbiot = connectionOutline(data, 'nbiot')
  const intervals = (outline) => outline.slice(1).flatMap((point, index) => {
    const previous = outline[index]
    return previous.value !== null && point.value !== null && point.timestamp > previous.timestamp ? [[previous.timestamp, point.timestamp]] : []
  })
  assert.deepEqual(intervals(nbiot), [[100, 200], [400, 500]])
  assert.ok(nbiot.some(({ timestamp, value }) => timestamp === 200 && value === null))
  assert.ok(nbiot.some(({ timestamp, value }) => timestamp === 300 && value === null))
  const lora = connectionOutline(data, 'lora')
  assert.deepEqual(intervals(lora), [[0, 100], [100, 200], [200, 300]])
  assert.ok(lora.some(({ timestamp, value }) => timestamp === 300 && value === null))
  assert.ok(lora.filter(({ timestamp }) => timestamp >= 400).every(({ value }) => value === null))
})

test('la disponibilidad del histórico usa el periodo elegido y el gauge conserva su ventana de 24 horas', () => {
  const { availability } = getDemoGatewayMetrics()
  const original = structuredClone(availability)
  const expected = { 'now-1h': 100, 'now-12h': (12 * 3600 - 180) / (12 * 3600) * 100, 'now-24h': availability.percentage, 'now-7d': (47 * 3600000 - 180000) / (periodFromPreset('now-7d', availability.endMs).end - periodFromPreset('now-7d', availability.endMs).start) * 100 }
  for (const [preset, percentage] of Object.entries(expected)) {
    const period = periodFromPreset(preset, availability.endMs)
    assert.equal(availabilityPercentage(availability.intervals, period.start, period.end), percentage)
    assert.equal(availabilityPercentage(availabilitySegments(availability.intervals, period), period.start, period.end), percentage)
  }
  assert.deepEqual(availability, original)
})
