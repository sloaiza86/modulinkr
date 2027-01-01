import test from 'node:test'
import assert from 'node:assert/strict'
import { serverStatus } from '../src/lib/server-status.ts'
import { newPasswordIssue } from '../src/lib/account-password.ts'
import { estimateStrength } from '../src/lib/password-estimator.ts'

const now = 2000000000
const snapshot = {
  checked_at: now, measured_at: now, connected: true, current: true, size: 1024,
  consumer_current: true, consumer: { last_saved: now - 7 },
  resources: { cpu_pct: 0, cpu_cores: 4, memory_used: 32, memory_total: 128, measured_at: now },
  disk: { checked_at: now, used: 100, total: 200 },
  services: { api: 'up', database: 'up', mqtt: 'up', consumer: 'up', monitor: 'up', unknown_key: 'up',
    identity: 'other', external_mqtt: 'disabled', external_database: 'up' },
  server_availability: { measured_at: now, percentage: 98, coverage: 50, unknown_seconds: 43200 },
}
const read = changes => serverStatus({ now, cloud: { ...snapshot, ...changes } })

test('el Servidor usa los datos centrales y respeta los servicios instalados', () => {
  const view = read({})
  assert.deepEqual(view.services.slice(-3), [['identity', 'unknown'], ['external_mqtt', 'disabled'], ['external_database', 'up']])
  assert.equal(view.services.length, 8)
  assert.equal(view.coverage, 50)
  assert.equal(view.unobserved, 43200)
  assert.equal(view.metrics.availability, 98)
  assert.equal(view.metrics.cpu, 0)
  assert.equal(view.metrics.memory, 25)
  assert.equal(view.metrics.storage, 50)
  assert.equal(view.savedSeconds, 7)
})

test('una caída de PostgreSQL admite el estado reciente del supervisor local', () => {
  const view = read({ current: false, services: { database: 'down' } })
  assert.equal(view.connected, true)
  assert.equal(view.services[1][1], 'down')
  assert.equal(view.metrics.availability, 98)
  assert.equal(view.metrics.cpu, null)
  assert.equal(view.size, null)
  assert.equal(view.savedSeconds, undefined)
})

test('un corte de red, la falta de cobertura y los datos caducados no confirman una caída', () => {
  for (const changes of [{ connected: false }, { checked_at: now - 91 }, { checked_at: now + 1 },
    { server_availability: { ...snapshot.server_availability, measured_at: now - 91 } }]) {
    const view = read(changes)
    assert.equal(view.metrics.availability, null)
    assert.equal(view.coverage, null)
    assert.ok(view.services.every(([, state]) => state === 'unknown'))
  }
  assert.equal(read({ server_availability: { ...snapshot.server_availability, coverage: 0 } }).metrics.availability, null)
  assert.equal(read({ resources: { measured_at: now, memory_used: 2, memory_total: 1 } }).metrics.memory, null)
  assert.equal(read({ disk: { checked_at: now - 99, used: 1, total: 2 } }).metrics.storage, null)
})

test('la estimación local no introduce requisitos de composición', () => {
  const repeated = 'a'.repeat(12)
  assert.equal(estimateStrength(repeated), 1)
  assert.equal(newPasswordIssue(repeated, repeated), null)
  assert.equal(newPasswordIssue(repeated, ''), 'mismatch')
  assert.equal(newPasswordIssue('😀'.repeat(11), ''), 'passwordTooShort')
  assert.equal(newPasswordIssue('😀'.repeat(257), ''), 'passwordTooLong')
  assert.equal(newPasswordIssue(repeated + '\u0001', ''), 'passwordCharacters')
})
