import assert from 'node:assert/strict'
import test from 'node:test'
import { destinationRows, serverAddress, serverDestination } from '../src/interface/access/server-address.ts'

const labels = { serverHost: 'Server', sshAddress: 'SSH' }
const host = 'service.example.test'
const address = '192.0.2.17'

test('a single server address supplies both connections without a second field', () => {
  for (const value of [host, address]) {
    const saved = { host: value, address: value }
    const fields = serverAddress(saved)
    assert.deepEqual(fields, { host: value, ssh: null })
    assert.deepEqual(serverDestination(fields), saved)
    assert.deepEqual(destinationRows(labels, saved), [['Server', value]])
  }
})

test('an explicit management address does not replace the server name', () => {
  const saved = { host, address }
  const fields = serverAddress(saved)
  assert.deepEqual(fields, { host, ssh: address })
  assert.deepEqual(serverDestination(fields), saved)
  assert.deepEqual(destinationRows(labels, saved), [['Server', host], ['SSH', address]])
  assert.deepEqual(serverDestination({ ...fields, ssh: null }), { host, address: host })
})

test('clearing an explicit address cannot silently select another destination', () => {
  assert.deepEqual(serverAddress(null), { host: '', ssh: null })
  assert.deepEqual(serverDestination({ host, ssh: ' ' }), { host, address: '' })
  assert.deepEqual(serverDestination({ host: '', ssh: address }), { host: '', address })
  assert.deepEqual(serverDestination({ host: ' ' + host, ssh: address + ' ' }), { host, address })
  assert.deepEqual(destinationRows(labels, null), [])
})
