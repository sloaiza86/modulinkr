import test from 'node:test'
import assert from 'node:assert/strict'
import { apiPort, apiWithPort, changeServerAddress, readServerAddress } from '../src/lib/server-address.ts'

const path = '/api/server-address'
const initial = { host: 'server.example.test', pending: null, can_change: true }
const candidate = 'new.example.test'
const pending = { request_id: 'test-1', host: candidate, nodes: [7], clients: ['MQTT'], incomplete: true }
const prepared = { ...initial, pending }
const changed = { ...initial, host: candidate }
const signal = new AbortController().signal

function fixture(t, replies) {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (url === '/auth/session') return Response.json({ step: 'authenticated', csrf_token: 'fixture' })
    calls.push([url, options.method ?? 'GET', options.body && JSON.parse(options.body), options.headers?.['X-Modulinkr-CSRF']])
    const reply = replies.shift()
    if (reply instanceof Error) throw reply
    return reply instanceof Response ? reply : Response.json(reply)
  })
  return calls
}

test('la dirección se comprueba en el Gateway y solo se confirma o cancela la solicitud preparada', async t => {
  const calls = fixture(t, [prepared, initial, prepared, changed])
  for (const action of ['cancel', 'confirm']) {
    const result = await changeServerAddress('prepare', initial, candidate, signal)
    assert.deepEqual(result, { data: prepared, error: '' })
    const applied = await changeServerAddress(action, result.data, 'ignored.example.test', signal)
    assert.deepEqual(applied, { data: action === 'cancel' ? initial : changed, error: '' })
  }
  assert.deepEqual(calls, ['cancel', 'confirm'].flatMap(action => [
    [path + '/prepare', 'POST', { host: candidate }, 'fixture'],
    [path + '/' + action, 'POST', { request_id: pending.request_id }, 'fixture'],
  ]))
})

test('no se envía una orden sin permiso o sin una comprobación pendiente', async t => {
  const calls = fixture(t, [])
  for (const action of ['confirm', 'cancel']) assert.ok((await changeServerAddress(action, initial, '', signal)).error)
  assert.ok((await changeServerAddress('prepare', { ...initial, can_change: false }, candidate, signal)).error)
  assert.deepEqual(calls, [])
})

test('la pérdida de la respuesta provoca una consulta de estado y ninguna repetición de la orden', async t => {
  const calls = fixture(t, [new TypeError(), changed, new TypeError(), new TypeError()])
  assert.deepEqual(await changeServerAddress('confirm', prepared, '', signal), { data: changed, error: '' })
  assert.deepEqual(await changeServerAddress('confirm', prepared, '', signal), { data: null, error: 'server_address_unavailable' })
  assert.deepEqual(calls.map(call => call[1]), ['POST', 'GET', 'POST', 'GET'])
})

test('un contrato ausente se distingue de una caída, una denegación y una respuesta incompleta', async t => {
  fixture(t, [new Response(null, { status: 404 }), new Response(null, { status: 503 }),
    new Response(null, { status: 403 }), { ...initial, pending: { host: candidate } }])
  for (const result of ['unsupported', 'unavailable', 'forbidden', 'unavailable']) {
    assert.deepEqual(await readServerAddress(signal), { data: null, error: 'server_address_' + result })
  }
})

test('se vuelve a leer el estado tras un rechazo y se conserva la operación al recuperar', async t => {
  const cases = ['expired', 'rolled_back', 'recovery_required', 'certificate_invalid', 'mismatch']
  fixture(t, cases.flatMap(reason => [
    Response.json({ error: { code: 'server_address_' + reason } }, { status: 409 }),
    reason === 'recovery_required' ? prepared : initial,
  ]))
  for (const reason of cases) {
    const result = await changeServerAddress('confirm', prepared, '', signal)
    assert.equal(result.error, 'server_address_' + reason)
    assert.deepEqual(result.data, reason === 'recovery_required' ? prepared : initial)
  }
})

test('editar el puerto de la API mantiene el nombre y la ruta del histórico', () => {
  const url = 'https://server.example.test/api/v1'
  assert.equal(apiPort(url), '443')
  const custom = apiWithPort(url, '8443')
  assert.equal(custom, 'https://server.example.test:8443/api/v1')
  assert.equal(apiPort(custom), '8443')
  assert.equal(apiWithPort(custom, '443'), url)
})

test('perder el permiso durante la preparación no abre la confirmación ni indica éxito', async t => {
  const denied = { ...initial, can_change: false }
  const calls = fixture(t, [new Response(null, { status: 403 }), denied])
  const result = await changeServerAddress('prepare', initial, candidate, signal)
  assert.deepEqual(result, { data: denied, error: 'server_address_forbidden' })
  assert.deepEqual(calls.map(call => call[1]), ['POST', 'GET'])
})

test('se comprueba la IPv4 completa en el Gateway igual que el dominio, sin puertos ni rutas', async t => {
  const host = '192.0.2.17'
  const ready = { ...prepared, pending: { ...pending, host } }
  const calls = fixture(t, [ready, prepared])
  for (const invalid of ['', '  ', '192.0.2.999', '192.0.2.017', '192.0.2', '0.0.0.0', '255.255.255.255',
    '224.0.0.1', '192.0.2.17:443', 'https://192.0.2.17', '192.0.2.17/api/v1', 'https://server.example.test',
    'host.example:8883', 'host.example/', 'host.example?x', 'host.example#x', 'user@host.example',
    'srv..example', 'host_.example', '::1']) {
    const result = await changeServerAddress('prepare', initial, invalid, signal)
    assert.equal(result.error, 'server_address_invalid', invalid)
  }
  assert.deepEqual(calls, [])
  assert.deepEqual(await changeServerAddress('prepare', initial, '  ' + host + ' ', signal), { data: ready, error: '' })
  assert.deepEqual(await changeServerAddress('prepare', initial, candidate.toUpperCase(), signal), { data: prepared, error: '' })
  assert.deepEqual(calls.map(call => call[2]), [{ host }, { host: candidate }])
})
