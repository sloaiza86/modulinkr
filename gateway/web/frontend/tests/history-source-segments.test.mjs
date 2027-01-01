import test from 'node:test'
import assert from 'node:assert/strict'
import { visualizationSamples } from '../src/lib/workspace-api.ts'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { Curve } from 'recharts'
import { historySegmentCurve, historySegments, historyUnitAxis, historyUnitLabel, splitIndependentSources } from '../src/review/history-model.ts'
const p = (timestamp, value, source) => ({timestamp,value,source})
test('el cambio de origen continúa desde la muestra anterior sin divisor vertical', () => {
  const result = splitIndependentSources([p(1,20,'LoRa'),p(1,null,'NB-IoT'),p(2,null,'LoRa'),p(2,21,'NB-IoT')])
  assert.deepEqual(result[1].points, [p(1,20,'LoRa'),p(2,21,'NB-IoT')])
})
test('dos medias coincidentes se dibujan separadas y conservan sus valores', () => {
  const result = splitIndependentSources([p(1,20,'LoRa'),p(1,30,'NB-IoT'),p(2,21,'LoRa'),p(2,31,'NB-IoT')])
  assert.deepEqual(result[0].points.map(p=>p.value),[20,21]); assert.deepEqual(result[1].points.map(p=>p.value),[30,31])
})
test('un intervalo sin valores de ningún origen corta la continuidad', () => {
  const result = splitIndependentSources([p(1,20,'LoRa'),p(1,null,'NB-IoT'),p(2,null,'LoRa'),p(2,null,'NB-IoT'),p(3,null,'LoRa'),p(3,21,'NB-IoT')])
  assert.equal(result[1].points.length,1)
})

test('una columna vacía de LoRa no fragmenta la curva de NB-IoT de un nodo dado de baja', () => {
  const sources = { lora: [[1, null], [2, null], [3, null]], nbiot: [[1, 21], [2, 23], [3, 22]] }
  const points = visualizationSamples({ series: [{ channel_id: 1, points: [], source_points: sources }] })['1']
  assert.deepEqual(historySegments(points), [{
    source: 'NB-IoT',
    points: [p(1000, 21, 'NB-IoT'), p(2000, 23, 'NB-IoT'), p(3000, 22, 'NB-IoT')],
  }])
})

test('la serie sucesiva conserva los cambios de transporte y los huecos sin mediciones', () => {
  const a = p(1000, 21, 'LoRa')
  const b = p(2000, 23, 'NB-IoT')
  const c = p(4000, 25, 'LoRa')
  assert.deepEqual(historySegments([a, b, p(3000, null, 'LoRa'), c]).map(group => group.points), [[a], [a, b], [c]])
})

function paths(channel, samples, times, area = false, millisecondsPerPixel = 0) {
  return historySegments(samples).map(segment => {
    const values = new Map(segment.points.map(point => [point.timestamp, point.value]))
    const points = times.map(x => ({ x, y: values.get(x) ?? null }))
    const shape = historySegmentCurve(channel, segment.points, millisecondsPerPixel)
    const curve = createElement(Curve, { ...shape, points, baseLine: area ? 0 : undefined })
    return renderToStaticMarkup(curve).match(/ d="([^"]+)"/)[1]
  })
}

test('en una curva densa se unen las muestras sin curvas de Bézier entre puntos del mismo píxel', () => {
  const samples = [p(1, 21, 'Gateway'), p(1.1, 98, 'Gateway'), p(1.2, 20, 'Gateway'),
    p(2, null, 'Gateway'), p(3, 12, 'Gateway'), p(5, 28, 'Gateway'), p(7, 23, 'Gateway')]
  const times = samples.map(point => point.timestamp)
  for (const area of [false, true]) {
    const [dense, sparse] = paths(-5, samples, times, area, 1)
    assert.ok(dense.startsWith('M1,21L1.1,98L1.2,20'))
    assert.match(sparse, /^M3,12C/)
    assert.match(paths(-5, samples, times, area, 0.01)[0], /^M1,21C/)
    assert.match(paths(-4, samples, times, area, 1)[0], /^M1,21L1\.1,21L1\.1,98/)
  }
})

test('el recuento cambia en la hora de la muestra tanto en el contorno como en el relleno', () => {
  const samples = [p(3, 2, 'Gateway'), p(9, 1, 'Gateway'), p(21, 2, 'Gateway')]
  const expected = 'M3,2L9,2L9,1L21,1L21,2'
  for (const channel of [-2, -3, -4]) {
    assert.deepEqual(paths(channel, samples, [3, 6, 9, 21]), [expected])
    assert.ok(paths(channel, samples, [3, 6, 9, 21], true)[0].startsWith(expected))
  }
  for (const channel of [-1, -5, 11]) {
    assert.match(paths(channel, [p(3, 2.25, 'Gateway'), ...samples.slice(1)], [3, 9, 21])[0], /^M3,2\.25C/)
  }
})

test('las horas ajenas conservan el trazo y el relleno de cada vía sin cerrar un hueco real', () => {
  const samples = [p(1, 21, 'LoRa'), p(3, 22, 'LoRa'), p(7, 23, 'LoRa'), p(9, null, 'LoRa'),
    p(11, 0, 'NB-IoT'), p(15, 20, 'NB-IoT')]
  const own = samples.map(point => point.timestamp)
  const shared = [1, 2, 3, 5, 7, 9, 11, 13, 15]
  for (const area of [false, true]) {
    const result = paths(11, samples, shared, area)
    assert.deepEqual(result, paths(11, samples, own, area))
    assert.equal(result.length, 2)
    assert.match(result[0], /^M1,21C[^M]+,7,23/)
    assert.match(result[1], /^M11,0L15,20/)
  }
})

test('solo los ejes exclusivos de recuentos limitan las marcas a enteros', () => {
  const counts = [-2, -3, -4].map(channel => ({ channel, unit: '' }))
  const temperature = { channel: 11, unit: '°C' }
  const axis = historyUnitAxis([...counts, temperature], '')
  assert.equal(axis.allowDecimals, false)
  for (const [low, high] of [[0, 0], [1, 1], [2, 2], [1, 2], [0, 254]]) {
    const [start, end] = axis.domain([low, high])
    assert.ok(start >= 0 && start <= low && end >= high && start < end)
    assert.ok(Number.isInteger(start) && Number.isInteger(end))
  }
  assert.deepEqual(historyUnitAxis([...counts, temperature], '°C'), { domain: ['auto', 'auto'] })
  assert.deepEqual(historyUnitAxis([...counts, { channel: 12, unit: '' }], ''), { domain: ['auto', 'auto'] })
})

test('solo la unidad de los contadores del sistema cambia según el número de nodos', () => {
  const labels = { single: 'node', many: 'nodes' }
  for (const channel of [-2, -3, -4]) {
    const measure = { channel, unit: 'nodos' }
    assert.equal(historyUnitLabel(measure, labels), labels.many)
    assert.equal(historyUnitLabel(measure, labels, 0), labels.many)
    assert.equal(historyUnitLabel(measure, labels, 1), labels.single)
    assert.equal(historyUnitLabel(measure, labels, 2), labels.many)
    assert.equal(measure.unit, 'nodos')
  }
  for (const channel of [undefined, 11, -1, -5]) {
    assert.equal(historyUnitLabel({ channel, unit: 'nodos' }, labels, 1), 'nodos')
  }
  assert.equal(historyUnitLabel({ channel: -4, unit: '' }, labels, 1), '')
})
