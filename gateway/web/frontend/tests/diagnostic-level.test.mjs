import test from 'node:test'
import assert from 'node:assert/strict'
import { diagnosticLevel, diagnosticParts, journalDiagnosticLevel } from '../src/lib/diagnostic-level.ts'

test('reconoce niveles explícitos del journal y las muestras del visor', () => {
  assert.equal(diagnosticLevel('2026-10-28 15:20:10,123 ERROR radio disconnected'), 'error')
  assert.equal(diagnosticLevel('15:20:10  WARNING  mqtt  disconnected'), 'warning')
  assert.equal(diagnosticLevel('INFO:gateway: event=connected'), 'info')
  assert.equal(diagnosticLevel('[DEBUG] register=20'), 'debug')
})

test('reconoce prefijos ESP-IDF y Arduino sin inferir palabras del cuerpo', () => {
  assert.equal(diagnosticLevel('E (1234) LoRa: failed'), 'error')
  assert.equal(diagnosticLevel('[ 1234][W][radio.cpp:20] waiting'), 'warning')
  assert.equal(diagnosticLevel('value=10 message=ERROR flag=1'), null)
  assert.equal(diagnosticLevel('El registro contiene la palabra INFO'), null)
  assert.equal(diagnosticLevel(''), null)
})

test('el registro físico del nodo conserva el nivel antes y después de sincronizar la hora', () => {
  assert.equal(diagnosticLevel('up=0000000012.345s   ERROR    node.modbus              event=modbus.failed reason=timeout'),'error')
  assert.equal(diagnosticLevel('2026-10-29T08:00:00Z WARN     node.radio               event=radio.reconnect'),'warning')
  assert.equal(diagnosticLevel('up=0000000012.345s   INFO     node.init                event=init.firmware'),'info')
})

test('colors only the explicit severity marker and keeps the full message', () => {
  for (const line of ['INFO:gateway: event=connected', 'E (1234) LoRa: failed', '[ 1234][W][radio.cpp:20] waiting']) {
    const parts=diagnosticParts(line)
    assert.ok(parts.level)
    assert.equal(parts.prefix+parts.marker+parts.message,line)
  }
  assert.equal(diagnosticParts('value=10 message=ERROR flag=1').marker,'')
})
test('stdout priority does not hide the severity explicitly logged by the service', () => {
  assert.equal(journalDiagnosticLevel(6,'2026-10-28 15:20:10,123 ERROR radio disconnected'),'error')
  assert.equal(journalDiagnosticLevel(6,'[DEBUG] register=20'),'debug')
  assert.equal(journalDiagnosticLevel(4,'Link lost'),'warning')
  assert.equal(journalDiagnosticLevel(6,'message contains ERROR but has no level prefix'),'info')
  assert.equal(journalDiagnosticLevel(-1,'unclassified'),null)
})
