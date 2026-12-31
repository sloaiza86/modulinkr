import test from 'node:test'
import assert from 'node:assert/strict'
import { commitSignedNodeReplacement, nodeBackupCopy, nodeReplacementMqttAck, nodeReplacementMqttCommit, nodeReplacementMqttIdentity, nodeReplacementMqttPrepare, nodeReplacementPermit, nodeReplacementPost, recordUsbNodeBackup, reserveNodeReplacement, restoreNodeBackup } from '../src/lib/node-backup.ts'

test('la reserva reanuda el mismo intento para los dos UID físicos', async () => {
  const operation = 'a'.repeat(32), previous = 'b'.repeat(12), uid = 'c'.repeat(12)
  const requests = []
  const originalFetch = globalThis.fetch
  globalThis.fetch = async (path, options) => {
    if (path === '/auth/session') return Response.json({ csrf_token: 'synthetic' })
    assert.equal(options.headers['X-Modulinkr-CSRF'], 'synthetic')
    requests.push([path, JSON.parse(options.body)])
    assert.equal(path, '/api/node-backups/7/replacements')
    return Response.json({ state: 'reserved', operation_id: operation, write_requested: true })
  }
  try {
    assert.equal((await reserveNodeReplacement(7, uid, previous)).write_requested, true)
    assert.equal((await reserveNodeReplacement(7, uid, previous)).operation_id, operation)
    assert.deepEqual(requests.map(([, body]) => body), Array.from({ length: 2 }, () => ({ device_uid: uid, previous_device_uid: previous })))
  } finally { globalThis.fetch = originalFetch }
})

test('aplicar una copia conserva la identidad de la revisión comparada o reservada', async () => {
  const operation = 'a'.repeat(32)
  const uid = 'c'.repeat(12)
  const reference = { revision: 3, device_uid: 'b'.repeat(12), operation_id: 'd'.repeat(32), configuration_hash: 'e'.repeat(64) }
  const revision = { ...reference, credentials_complete: true, created_at: '2026-12-03T10:00:00Z' }
  const replacement = { nodeId: 7, deviceUid: uid, operationId: operation, writeRequested: false, revision }
  const requests = []
  const originalFetch = globalThis.fetch
  globalThis.fetch = async (path, options) => {
    if (path === '/auth/session') return Response.json({ csrf_token: 'synthetic' })
    requests.push([path, JSON.parse(options.body)])
    if (path.endsWith('/restore')) {
      return Response.json({ detail: 'node_configuration_revision_conflict' }, { status: 409 })
    }
    return Response.json({ operation_id: operation })
  }
  try {
    const changed = { message: nodeBackupCopy.conflict }
    await assert.rejects(restoreNodeBackup(7, uid, revision), changed)
    await assert.rejects(nodeReplacementPost(replacement, 'restore', {}), changed)
    await nodeReplacementPost(replacement, 'prepare', { configuration: '{}' })
    await nodeReplacementPost({ ...replacement, revision: null }, 'prepare', { configuration: '{}' })
    const base = `/api/node-backups/7/replacements/${operation}`
    const body = { device_uid: uid, expected_backup: reference }
    assert.deepEqual(requests, [
      ['/api/node-backups/7/revisions/3/restore', body],
      [`${base}/restore`, body],
      [`${base}/prepare`, { ...body, configuration: '{}' }],
      [`${base}/prepare`, { ...body, configuration: '{}', expected_backup: null }],
    ])
  } finally { globalThis.fetch = originalFetch }
})

test('guardar desde el nodo envía la copia elegida, la ausencia de copia o una lectura automática', async () => {
  const receipt = { origin: 7, device_uid: 'a'.repeat(12), operation_id: 'b'.repeat(32) }
  const reference = { revision: 3, device_uid: receipt.device_uid, operation_id: 'c'.repeat(32), configuration_hash: 'd'.repeat(64) }
  const requests = []
  const originalFetch = globalThis.fetch
  globalThis.fetch = async (path, options) => {
    if (path === '/auth/session') return Response.json({ csrf_token: 'synthetic' })
    requests.push([path.split('/').at(-1), JSON.parse(options.body)])
    if (requests.length === 1) {
      return Response.json({ detail: 'node_configuration_revision_conflict' }, { status: 409 })
    }
    return Response.json({ state: 'queued', operation_id: receipt.operation_id })
  }
  try {
    await assert.rejects(recordUsbNodeBackup(receipt, '{}', { ...reference, credentials_complete: true }),
      { message: nodeBackupCopy.conflict })
    await recordUsbNodeBackup(receipt, '{}', null)
    await recordUsbNodeBackup(receipt, '{}')
    const body = { device_uid: receipt.device_uid, operation_id: receipt.operation_id, configuration: '{}' }
    assert.deepEqual(requests, [
      ['adopt', { ...body, expected_backup: reference }],
      ['adopt', { ...body, expected_backup: null }],
      ['usb-confirmations', body],
    ])
  } finally { globalThis.fetch = originalFetch }
})

test('el relevo firmado envía la prueba de red junto con el JSON exacto leído por USB', async () => {
  const operation = 'a'.repeat(32)
  const uid = 'c'.repeat(12)
  const replacement = { nodeId: 7, deviceUid: uid, operationId: operation, writeRequested: true, revision: null }
  const configuration = '{\r\n  "node": { "id": 7 }\r\n}\n'
  const network = { catalog_tag: 'f'.repeat(16), nonce: 'b'.repeat(32) }
  const received = []
  const originalFetch = globalThis.fetch
  let canCommit = false
  globalThis.fetch = async (path, options) => {
    if (path === '/auth/session') return Response.json({ csrf_token: 'synthetic' })
    received.push([path.split('/').at(-1), JSON.parse(options.body)])
    if (path.endsWith('/network-permit')) return Response.json({ operation_id: operation, public_key: 'key', ticket: 'permit' })
    if (!canCommit) {
      return Response.json({ detail: 'node_configuration_replacement_network_confirmation_required' }, { status: 409 })
    }
    return Response.json({ state: 'transfer_recorded', operation_id: operation })
  }
  try {
    assert.equal((await nodeReplacementPermit(replacement, 10, configuration)).ticket, 'permit')
    assert.equal(await commitSignedNodeReplacement(replacement, 10, configuration, network), false)
    canCommit = true
    assert.equal(await commitSignedNodeReplacement(replacement, 10, configuration, network), true)
    const body = { boot_id: 10, configuration, device_uid: uid }
    assert.deepEqual(received, [['network-permit', body], ['commit-network', { ...body, ...network }],
      ['commit-network', { ...body, ...network }]])
  } finally { globalThis.fetch = originalFetch }
})

test('el relevo MQTT distingue el acuse observado y la activación del broker', async () => {
  const operation = 'a'.repeat(32)
  const uid = 'c'.repeat(12)
  const replacement = { nodeId: 7, deviceUid: uid, operationId: operation, writeRequested: true, revision: null }
  const scope = { boot_id: 17, request_id: 'b'.repeat(32), configuration: '{\n "node": { "id": 7 }\n}\n' }
  const requests = []
  const previous = globalThis.fetch
  let observed = false, applied = false
  globalThis.fetch = async (path, options) => {
    if (path === '/auth/session') return Response.json({ csrf_token: 'synthetic' })
    const action = path.split('/').at(-1)
    requests.push([action, JSON.parse(options.body)])
    let response
    if (action === 'mqtt-identity') response = { replacement_state: 'pending_probe', probe_policy_applied: false }
    if (action === 'mqtt-ack' && !observed) return Response.json({
      detail: 'node_configuration_replacement_network_confirmation_required',
    }, { status: 409 })
    if (action === 'mqtt-ack') response = { state: 'probe_acknowledged' }
    if (action === 'mqtt-cutover-ack') response = { state: 'cutover_acknowledged' }
    if (action === 'mqtt-prepare-cutover') response = { state: 'cutover_prepared', ticket: 'prepare', cutover_challenge: 'challenge' }
    if (action === 'mqtt-commit') response = applied ? { state: 'transfer_recorded', ticket: 'commit' } : { state: 'waiting_for_policy' }
    return Response.json({ operation_id: operation, ...response })
  }
  try {
    const request = { csr: 'pem', catalog_tag: 'e'.repeat(16) }
    assert.equal((await nodeReplacementMqttIdentity(replacement, scope, request)).probe_policy_applied, false)
    assert.equal(await nodeReplacementMqttAck(replacement, scope, 'probe', 'first'), false)
    observed = true
    assert.equal(await nodeReplacementMqttAck(replacement, scope, 'probe', 'first'), true)
    assert.equal((await nodeReplacementMqttPrepare(replacement, scope)).ticket, 'prepare')
    assert.equal(await nodeReplacementMqttAck(replacement, scope, 'cutover', 'second'), true)
    assert.equal((await nodeReplacementMqttCommit(replacement, scope)).ticket, undefined)
    applied = true
    assert.equal((await nodeReplacementMqttCommit(replacement, scope)).ticket, 'commit')
    const body = { ...scope, device_uid: uid }
    assert.deepEqual(requests, [['mqtt-identity', { ...body, ...request }],
      ['mqtt-ack', { ...body, signature: 'first' }], ['mqtt-ack', { ...body, signature: 'first' }],
      ['mqtt-prepare-cutover', body], ['mqtt-cutover-ack', { ...body, signature: 'second' }],
      ['mqtt-commit', body], ['mqtt-commit', body]])
  } finally { globalThis.fetch = previous }
})
