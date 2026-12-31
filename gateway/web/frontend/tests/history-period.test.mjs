import assert from 'node:assert/strict'
import test from 'node:test'
import { calendarPresets, recentPresets, periodFromPreset } from '../src/lib/history-period.ts'
import { demoReadingHistory } from '../src/lib/demo-reading-history.ts'
import { getDemoNodeReadings } from '../src/lib/demo-metrics.ts'

process.env.TZ = 'Europe/Madrid'
const reference = new Date(2026, 9, 19, 15, 42, 30).getTime()

test('los once periodos conservan los límites de V1', () => {
  assert.equal(recentPresets.length + calendarPresets.length, 11)
  for (const hours of [1, 12, 24]) {
    const period = periodFromPreset(`now-${hours}h`, reference)
    assert.equal(period.end - period.start, hours * 3600000)
  }
  const expected = {
    today: new Date(2026, 9, 19), yesterday: new Date(2026, 9, 18),
    'this-week': new Date(2026, 9, 19), 'this-month': new Date(2026, 9, 1),
    'this-quarter': new Date(2026, 9, 1), 'this-year': new Date(2026, 0, 1),
    'now-7d': new Date(2026, 9, 13), 'now-30d': new Date(2026, 8, 20),
  }
  for (const [preset, start] of Object.entries(expected)) assert.equal(periodFromPreset(preset, reference).start, +start)
  assert.equal(periodFromPreset('yesterday', reference).end, +new Date(2026, 9, 19) - 1)
  assert.equal(periodFromPreset('this-week', +new Date(2026, 9, 25)).start, +new Date(2026, 9, 19))
})

test('los días de calendario respetan los cambios de hora', () => {
  const spring = periodFromPreset('yesterday', +new Date(2026, 2, 30, 12))
  const autumn = periodFromPreset('yesterday', +new Date(2026, 9, 26, 12))
  assert.equal(spring.end - spring.start + 1, 23 * 3600000)
  assert.equal(autumn.end - autumn.start + 1, 25 * 3600000)
})

test('las muestras históricas tienen fechas reales y preservan valores y huecos recientes', () => {
  const points = getDemoNodeReadings('node', true).find((reading) => reading.id === 'humidity').points
  const endMs = reference - 3000
  const period = periodFromPreset('this-year', reference)
  const data = demoReadingHistory(points, endMs, period)
  assert.ok(data.length > 1000)
  assert.equal(data[0].timestamp, period.start)
  assert.equal(data.at(-1).timestamp, period.end)
  assert.equal(data.find((point) => point.timestamp === endMs).value, null)
  for (const point of points) assert.equal(data.find(({ timestamp }) => timestamp === endMs + point.hour * 3600000).value, point.value)
  assert.ok(data.every((point, index) => index === 0 || point.timestamp > data[index - 1].timestamp))
  const yesterday = demoReadingHistory(points, endMs, periodFromPreset('yesterday', reference))
  assert.ok(yesterday.every(({ timestamp }) => timestamp >= +new Date(2026, 9, 18) && timestamp < +new Date(2026, 9, 19)))
  assert.deepEqual(demoReadingHistory(points, endMs, { start: reference + 3600000, end: reference + 7200000 }), [])
  assert.deepEqual(demoReadingHistory([], endMs, period), [])
})


test('un periodo corto conserva sus límites y no queda vacío entre dos muestras', () => {
  const points = getDemoNodeReadings('node').find((reading) => reading.id === 'temperature').points
  const endMs = reference - 3000
  const period = periodFromPreset('now-1h', reference)
  const data = demoReadingHistory(points, endMs, period)
  assert.equal(data[0].timestamp, period.start)
  assert.ok(Number.isFinite(data[0].value))
  assert.ok(data.some((point) => point.timestamp === endMs && point.value === 24.6))
  assert.equal(data.at(-1).value, null)
  const narrow = demoReadingHistory(points, endMs, { start: endMs - 1800000, end: endMs - 900000 })
  assert.equal(narrow.length, 2)
  assert.ok(narrow.every((point) => Number.isFinite(point.value)))
})


test('el cambio de año no recorta las muestras recientes ya existentes', () => {
  const capturedAt = +new Date(2026, 0, 1, 0, 15)
  const points = getDemoNodeReadings('node')[0].points
  const data = demoReadingHistory(points, capturedAt, periodFromPreset('now-24h', capturedAt))
  for (const point of points) assert.equal(data.find(({ timestamp }) => timestamp === capturedAt + point.hour * 3600000).value, point.value)
})
