import test from 'node:test'
import assert from 'node:assert/strict'
import { changeAddress, readAddress, secureOrigin } from '../src/lib/viewer-address.ts'

const endpoint = '/api/viewer-address'
const origin = 'https://nuevo.example.test:8443'
const proof = 'ad'.repeat(32)
const current = 'https://visor.example.test'
const status = { current_origin: current, configured_origin: current, pending_origin: null, can_change: true, can_confirm: false }

function fixture(t, options = {}) {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (path, init) => {
    if (path === '/auth/session') return Response.json({ csrf_token: 'synthetic', step: 'authenticated' })
    calls.push({ path, init })
    if (path === endpoint) return Response.json(status)
    if (path === endpoint + '/prepare') return Response.json({ origin: options.origin ?? origin })
    if (path === origin + endpoint + '/check') {
      if (options.offline) throw new TypeError('fetch failed')
      return Response.json({ proof: options.proof ?? proof }, { status: options.status ?? 200 })
    }
    if (path === endpoint + '/verify') return Response.json({ ...status, pending_origin: options.pending ?? origin })
    if (path === endpoint + '/cancel' || path === endpoint + '/confirm') return Response.json(status)
    throw new Error('unexpected_request')
  })
  return calls
}

test('la dirección normalizada solo recibe una consulta sin sesión y la prueba vuelve al Gateway de origen', async t => {
  const calls = fixture(t)
  const { signal } = new AbortController()
  assert.deepEqual(await readAddress(signal), status)
  assert.equal((await changeAddress('prepare', origin + '/', signal)).pending_origin, origin)
  const [, prepare, check, verify] = calls
  assert.deepEqual(calls.map(c => c.path), [endpoint, endpoint + '/prepare', origin + endpoint + '/check', endpoint + '/verify'])
  assert.deepEqual(JSON.parse(prepare.init.body), { origin: origin + '/' })
  assert.deepEqual(JSON.parse(verify.init.body), { proof })
  for (const { init } of [prepare, verify]) {
    assert.equal(init.method, 'POST')
    assert.equal(init.credentials, 'same-origin')
    assert.equal(init.headers['X-Modulinkr-CSRF'], 'synthetic')
  }
  assert.ok(check.init.signal instanceof AbortSignal)
  assert.deepEqual(check.init, {
    method: 'GET', mode: 'cors', credentials: 'omit', cache: 'no-store', redirect: 'error',
    referrerPolicy: 'no-referrer', signal: check.init.signal,
  })
})

test('solo se admiten orígenes HTTPS normalizados sin rutas, parámetros ni credenciales', async t => {
  for (const value of ['http://example.test', origin + '/a', origin + '#a', origin + '?a', 'https://user@example.test', null]) {
    assert.equal(secureOrigin(value), false)
  }
  const calls = fixture(t, { origin: 'http://example.test' })
  await assert.rejects(changeAddress('prepare', origin, new AbortController().signal), /viewer_address_invalid/)
  assert.equal(calls.length, 1)
})

for (const options of [{ proof: 'a'.repeat(63) }, { proof: 'g'.repeat(64) }, { status: 503 }, { offline: true }]) {
  test('un fallo del destino impide enviar la prueba al Gateway ' + JSON.stringify(options), async t => {
    const calls = fixture(t, options)
    await assert.rejects(changeAddress('prepare', origin, new AbortController().signal), options.proof ? /viewer_address_mismatch/ : /checkFailed/)
    assert.equal(calls.length, 2)
  })
}

test('la dirección comprobada debe coincidir con la que queda pendiente', async t => {
  fixture(t, { pending: current })
  await assert.rejects(changeAddress('prepare', origin, new AbortController().signal), /viewer_address_mismatch/)
})

test('cancelar y confirmar solo envían la orden local con protección de sesión', async t => {
  const calls = fixture(t)
  for (const action of ['cancel', 'confirm']) {
    await changeAddress(action, '', new AbortController().signal)
    const { path, init } = calls.at(-1)
    assert.equal(path, endpoint + '/' + action)
    assert.equal(init.body, '{}')
    assert.equal(init.headers['X-Modulinkr-CSRF'], 'synthetic')
  }
  assert.equal(calls.length, 2)
})
