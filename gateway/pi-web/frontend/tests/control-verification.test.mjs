import assert from 'node:assert/strict'
import test from 'node:test'
import { operationState, parseControlData } from '../src/lib/control-api.ts'

const receipt = 1_800_000_000_000
const command = { state: 'confirmed', verification: 'pending', updated: receipt, action: { kind: 'value' } }

function interval(interval_ms, source = 'config_read') {
  const reading_period = { interval_ms, confirmed_at: receipt / 1000, source }
  return parseControlData({ origin: 1, actions: [], operations: [], reading_period }, 1).intervalMs
}

test('la ventana de comprobación se limita aunque el intervalo de muestreo sea muy largo o corto', () => {
  for (const [ms,wait] of [[100,5000], [5000,5000], [10000,10000], [4294967295,30000]]) {
    const delay = interval(ms)
    assert.equal(delay, ms)
    assert.equal(operationState(command, delay, receipt + wait - 1), 'awaitingReading')
    assert.equal(operationState(command, delay, receipt + wait), 'unverified')
  }
})

test('sin intervalo confirmado se espera la lectura solicitada durante un plazo acotado', () => {
  for (const ms of [null, 0, -1, 99, 100.5, '2000', 4294967296]) {
    assert.equal(interval(ms), null)
    assert.equal(operationState(command, interval(ms), receipt), 'awaitingReading')
    assert.equal(operationState(command, interval(ms), receipt + 30000), 'unverified')
  }
  assert.equal(interval(5000, 'unknown'), null)
})

test('el rechazo y las acciones sin lectura de retorno tienen un estado propio', () => {
  const action = { ...command, action: { kind: 'action' } }
  assert.equal(operationState(action, null, receipt), 'executed')
  assert.equal(operationState({ ...action, state: 'rejected' }, null, receipt), 'rejected')
  assert.equal(operationState({ ...command, state: 'unconfirmed' }, 1000, receipt), 'uncertain')
})

test('la verificación no se deduce del tiempo transcurrido ni de un catálogo sustituido', () => {
  for (const [verification, expected] of [
    ['verified', 'verified'],
    ['different', 'different'],
    ['superseded', 'superseded'],
    ['catalog_changed', 'catalogChanged'],
    ['sample_conflict', 'unverified'],
    ['unavailable', 'unverified'],
  ]) {
    const actual = { ...command, verification }
    assert.equal(operationState(actual, 5000, receipt), expected)
    assert.equal(operationState(actual, 5000, receipt + 10000), expected)
  }
})
