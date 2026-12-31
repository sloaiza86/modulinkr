import assert from 'node:assert/strict'
import test from 'node:test'
import { cellularSignalDbm, modemRegistrationState } from '../src/lib/demo-node-detail.ts'

test('el registro distingue ausencia, caducidad y desconocido sin convertirlos en desconexión', () => {
  assert.equal(modemRegistrationState({ modemFlags: null, diagnosticSeconds: 3 }), 'missing')
  assert.equal(modemRegistrationState({ modemFlags: 3 }), 'missing')
  assert.equal(modemRegistrationState({ modemFlags: 3, diagnosticSeconds: 134.9 }), 'registered')
  assert.equal(modemRegistrationState({ modemFlags: 3, diagnosticSeconds: 135 }), 'stale')
  assert.equal(modemRegistrationState({ modemFlags: 12, diagnosticSeconds: 3 }), 'unknown')
  assert.equal(modemRegistrationState({ modemFlags: 4, diagnosticSeconds: 3 }), 'unregistered')
  assert.equal(modemRegistrationState({ modemFlags: 0, diagnosticSeconds: 3 }), 'unregistered')
  assert.equal(modemRegistrationState({ modemFlags: 255, diagnosticSeconds: 3 }), 'unknown')
  assert.equal(modemRegistrationState({ modemFlags: 3, diagnosticSeconds: -1 }), 'missing')
})

test('CSQ conserva sus extremos válidos y no transforma un valor desconocido en señal', () => {
  assert.equal(cellularSignalDbm(0), -113)
  assert.equal(cellularSignalDbm(16), -81)
  assert.equal(cellularSignalDbm(31), -51)
  for (const csq of [null, -1, 32, 99, 255, 2.5, NaN]) assert.equal(cellularSignalDbm(csq), null)
})
