import assert from 'node:assert/strict'
import test from 'node:test'
import { availabilityLevel, onlineLevel, resourceLevel } from '../src/lib/metric-levels.ts'
import { getDemoGatewayMetrics, gatewayMetrics } from '../src/lib/demo-metrics.ts'

test('los recursos cambian en los límites aceptados, incluido duty cycle sobre 10 %', () => {
  for (const [metric, warning, critical] of [['cpu', 80, 95], ['memory', 80, 90], ['storage', 80, 95], ['dutyCycle', 8, 9.5]]) {
    assert.equal(resourceLevel(metric, 0), 'normal')
    assert.equal(resourceLevel(metric, warning - 0.01), 'normal')
    assert.equal(resourceLevel(metric, warning), 'warning')
    assert.equal(resourceLevel(metric, critical - 0.01), 'warning')
    assert.equal(resourceLevel(metric, critical), 'critical')
  }
  assert.equal(resourceLevel('dutyCycle', 10.1), 'critical')
})

test('los nodos y la disponibilidad invierten el sentido de los recursos', () => {
  assert.equal(onlineLevel(2, 2), 'normal')
  assert.equal(onlineLevel(1, 2), 'warning')
  assert.equal(onlineLevel(0, 2), 'critical')
  assert.equal(availabilityLevel(100), 'normal')
  assert.equal(availabilityLevel(99.9), 'normal')
  assert.equal(availabilityLevel(99.8999), 'warning')
  assert.equal(availabilityLevel(99.5), 'warning')
  assert.equal(availabilityLevel(99.4999), 'critical')
  assert.equal(availabilityLevel(99.41), 'critical')
})

test('la ausencia o invalidez de un dato no equivale a cero ni a un nivel normal', () => {
  for (const value of [null, undefined, NaN, Infinity, -1, 101]) {
    assert.equal(resourceLevel('cpu', value), 'unknown')
    assert.equal(availabilityLevel(value), 'unknown')
  }
  for (const [online, total] of [[0, 0], [null, 2], [1, null], [3, 2], [-1, 2], [1.5, 2], [1, Infinity]]) {
    assert.equal(onlineLevel(online, total), 'unknown')
  }
})

test('la muestra contiene los cuatro niveles sin modificar los valores iniciales', () => {
  const original = structuredClone(gatewayMetrics)
  const trial = getDemoGatewayMetrics(true)
  assert.deepEqual(new Set(trial.resources.map(({ id, value }) => resourceLevel(id, value))), new Set(['normal', 'warning', 'critical', 'unknown']))
  assert.deepEqual(getDemoGatewayMetrics(false).resources, original)
  assert.deepEqual(gatewayMetrics, original)
})
