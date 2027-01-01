import assert from 'node:assert/strict'
import test from 'node:test'
import { availabilitySegments, availabilityUptimeBars } from '../src/lib/gateway-history.ts'
import { availabilityPercentage } from '../src/lib/availability.ts'
import { getDemoGatewayMetrics } from '../src/lib/demo-metrics.ts'
import { periodFromPreset } from '../src/lib/history-period.ts'

const minute = 60000
const hour = 60 * minute
const interval = (startMs, endMs, available) => ({ startMs, endMs, available })

test('una caída breve marca su intervalo y conserva su duración exacta', () => {
  const period = { start: 0, end: 24 * hour }
  const data = [interval(0, 21 * hour, true), interval(21 * hour, 21 * hour + 3 * minute, false), interval(21 * hour + 3 * minute, period.end, true)]
  const original = structuredClone(data)
  const bars = availabilityUptimeBars(data, period)
  const interruptions = bars.filter(({ state }) => state === 'interrupted')
  assert.equal(interruptions.length, 1)
  assert.equal(interruptions[0].percentage, 80)
  assert.equal(availabilityPercentage(data, period.start, period.end), (24 * hour - 3 * minute) / (24 * hour) * 100)
  assert.deepEqual(data, original)
})

test('los huecos y solapamientos no producen barras de servicio confirmado', () => {
  const period = { start: 0, end: 3 * minute }
  for (const data of [
    [interval(0, minute, true), interval(2 * minute, 3 * minute, true)],
    [interval(0, 3 * minute, true), interval(minute, 2 * minute, true)],
    [interval(0, minute, true), interval(minute, 2 * minute, null), interval(2 * minute, 3 * minute, true)],
  ]) {
    const bars = availabilityUptimeBars(availabilitySegments(data, period), period)
    assert.deepEqual(bars.map(({ state }) => state), ['available', 'unavailable', 'available'])
    assert.equal(bars[1].percentage, 0)
    assert.equal(availabilityPercentage(availabilitySegments(data, period), period.start, period.end), 2 / 3 * 100)
  }
  assert.ok(availabilityUptimeBars([], period).every(({ state }) => state === 'unavailable'))
})

test('la última barra parcial pesa según su tiempo y no como una barra completa', () => {
  const period = { start: 0, end: 90 * 1000 }
  const data = [interval(0, minute, true), interval(minute, period.end, false)]
  const bars = availabilityUptimeBars(data, period)
  assert.equal(bars.at(-1).endMs, period.end)
  assert.deepEqual(bars.map(({ state }) => state), ['available', 'unavailable'])
  const weighted = bars.reduce((sum, bar) => sum + bar.percentage * (bar.endMs - bar.startMs), 0) / (period.end - period.start)
  assert.ok(Math.abs(weighted - availabilityPercentage(data, period.start, period.end)) < 1e-10)
  assert.notEqual(weighted, 50)
})

test('todos los periodos conservan límites y datos reales, con un número acotado de barras', () => {
  const { availability } = getDemoGatewayMetrics()
  for (const preset of ['now-1h', 'now-12h', 'now-24h', 'now-7d', 'now-30d', 'today', 'yesterday', 'this-week', 'this-month', 'this-quarter', 'this-year']) {
    const period = periodFromPreset(preset, availability.endMs)
    const segments = availabilitySegments(availability.intervals, period)
    const bars = availabilityUptimeBars(segments, period)
    assert.equal(bars[0].startMs, period.start)
    assert.equal(bars.at(-1).endMs, period.end)
    assert.ok(bars.length <= 96)
    assert.ok(bars.every((bar, i) => i === 0 || bars[i - 1].endMs === bar.startMs))
    for (const bar of bars) assert.equal(bar.percentage, availabilityPercentage(segments, bar.startMs, bar.endMs))
  }
  assert.deepEqual(availabilityUptimeBars([], { start: 1, end: 0 }), [])
  assert.deepEqual(availabilityUptimeBars([], { start: 0, end: Infinity }), [])
})
