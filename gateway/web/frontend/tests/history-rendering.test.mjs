import assert from 'node:assert/strict'
import test from 'node:test'
import { minMaxHistory } from '../src/lib/history-downsampling.ts'
import { historyTicks, horizontalGrid } from '../src/lib/history-ticks.ts'

process.env.TZ = 'Europe/Madrid'

test('la cuadrícula horizontal no mide posiciones de columnas que no se dibujan', () => {
  assert.equal(horizontalGrid.vertical, false)
  assert.deepEqual(horizontalGrid.verticalCoordinatesGenerator(), [])
})

test('MinMax conserva picos estrechos y valles con sus fechas, sin cambiar muestras', () => {
  const input = Array.from({ length: 10000 }, (_, timestamp) => ({ timestamp, value: 10 }))
  input[1234].value = 1000
  input[7891].value = -500
  const snapshot = structuredClone(input)
  for (const width of [200, 800]) {
    const output = minMaxHistory(input, width)
    assert.ok(output.includes(input[1234]))
    assert.ok(output.includes(input[7891]))
    assert.equal(output[0], input[0])
    assert.equal(output.at(-1), input.at(-1))
    assert.ok(output.length <= Math.floor(width / 4) * 2 + 2)
    assert.ok(output.every((point, index) => input.includes(point) && (!index || point.timestamp > output[index - 1].timestamp)))
  }
  assert.deepEqual(input, snapshot)
})

test('MinMax conserva los extremos de cada ventana, no solo los del periodo completo', () => {
  const input = Array.from({ length: 1000 }, (_, timestamp) => ({ timestamp, value: timestamp % 50 }))
  const output = minMaxHistory(input, 80)
  for (let bucket = 0; bucket < 20; bucket++) {
    const points = input.filter(({ timestamp }) => Math.min(19, Math.floor(timestamp / 999 * 20)) === bucket)
    const values = points.map(({ value }) => value)
    assert.ok(output.some((point) => points.includes(point) && point.value === Math.min(...values)))
    assert.ok(output.some((point) => points.includes(point) && point.value === Math.max(...values)))
  }
})

test('MinMax conserva huecos y muestras a ambos lados, incluso dentro de una ventana', () => {
  const input = Array.from({ length: 1000 }, (_, timestamp) => ({ timestamp, value: timestamp >= 400 && timestamp <= 450 || timestamp === 800 ? null : timestamp % 10 }))
  const output = minMaxHistory(input, 20)
  for (const index of [399, 400, 450, 451, 799, 800, 801]) assert.ok(output.includes(input[index]))
  assert.ok(output.findIndex((point) => point.timestamp === 400) < output.findIndex((point) => point.timestamp === 451))
})

test('las consultas con pocos puntos se conservan completas; el ancho modifica solo la resolución visual', () => {
  const short = Array.from({ length: 25 }, (_, timestamp) => ({ timestamp, value: timestamp }))
  assert.deepEqual(minMaxHistory(short, 240), short)
  assert.deepEqual(minMaxHistory([], 240), [])
  const dense = Array.from({ length: 10000 }, (_, timestamp) => ({ timestamp, value: Math.sin(timestamp) }))
  assert.ok(minMaxHistory(dense, 200).length < minMaxHistory(dense, 800).length)
})

test('los valores no finitos se dibujan como huecos sin modificar el origen ni perder el cero válido', () => {
  const input = [{ timestamp: 1, value: 0 }, { timestamp: 2, value: NaN }, { timestamp: 3, value: Infinity }, { timestamp: 4, value: 10 }]
  const snapshot = structuredClone(input)
  assert.deepEqual(minMaxHistory(input, 240), [{ timestamp: 1, value: 0 }, { timestamp: 2, value: null }, { timestamp: 3, value: null }, { timestamp: 4, value: 10 }])
  assert.deepEqual(input, snapshot)
})

test('las marcas horarias son redondas, crecientes y permanecen dentro del periodo', () => {
  const start = +new Date(2026, 9, 18, 20, 15)
  const period = { start, end: start + 86400000 }
  for (const width of [220, 800]) {
    const ticks = historyTicks(period, width)
    assert.ok(ticks.length >= 2)
    assert.ok(ticks.every((tick, index) => tick >= period.start && tick <= period.end && new Date(tick).getMinutes() === 0 && (!index || tick > ticks[index - 1])))
  }
})

test('las marcas de calendario respetan medianoche y los meses, también con cambio estacional', () => {
  const week = { start: +new Date(2026, 9, 23, 10), end: +new Date(2026, 9, 28, 10) }
  const ticks = historyTicks(week, 800)
  assert.ok(ticks.length >= 2)
  assert.ok(ticks.every((tick) => new Date(tick).getHours() === 0))
  const year = { start: +new Date(2026, 0, 1), end: +new Date(2026, 9, 19) }
  assert.ok(historyTicks(year, 800).every((tick) => new Date(tick).getDate() === 1))
  assert.deepEqual(historyTicks({ start: 2, end: 1 }, 800), [])
})

test('los periodos de varios días conservan al menos dos referencias en móvil, incluido el cambio horario', () => {
  for (const length of [3, 5, 7, 12, 30]) {
    const end = +new Date(2026, 9, 28, 20, 15)
    const period = { start: end - length * 86400000, end }
    const original = { ...period }
    for (const width of [220, 256, 326, 400]) {
      const ticks = historyTicks(period, width)
      assert.ok(ticks.length >= 2, `${length} días en ${width} px`)
      assert.ok(ticks.every((tick, index) => tick >= period.start && tick <= period.end && new Date(tick).getHours() === 0 && (!index || tick > ticks[index - 1])))
    }
    assert.deepEqual(period, original)
  }
})

test('las distribuciones que ya ofrecían varias fechas permanecen iguales', () => {
  const end = +new Date(2026, 9, 19, 20, 15)
  assert.deepEqual(historyTicks({ start: end - 7 * 86400000, end }, 848), Array.from({ length: 7 }, (_, index) => +new Date(2026, 9, 13 + index)))
  assert.deepEqual(historyTicks({ start: end - 30 * 86400000, end }, 326), [new Date(2026, 8, 20), new Date(2026, 9, 4), new Date(2026, 9, 18)].map(Number))
})
