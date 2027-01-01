import assert from 'node:assert/strict'
import test from 'node:test'
import { SessionExpired } from '../src/lib/api-session.ts'
import { gatewayRequest, GatewayRequestError, redirectExpiredSession } from '../src/lib/workspace-api.ts'

test('la actualización de Configuración y el resumen comparten la vuelta al acceso', async t => {
  const original = globalThis.window
  const requests = []
  const destinations = []
  const browser = Object.assign(new EventTarget(), {
    navigation: new EventTarget(),
    location: { assign: path => destinations.push(path) },
  })
  globalThis.window = browser
  t.after(() => {
    if (original === undefined) delete globalThis.window
    else globalThis.window = original
  })
  let status = 401
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    requests.push([options.method ?? 'GET', path])
    return new Response('{}', { status })
  })
  const refresh = () => gatewayRequest('/api/bacnet')

  // El resumen detecta la caducidad mientras la consulta de Configuración está en curso.
  const first = refresh()
  redirectExpiredSession()
  await assert.rejects(first, SessionExpired)
  browser.dispatchEvent(Object.assign(new Event('pageshow'), { persisted: false }))
  await assert.rejects(refresh(), SessionExpired)
  assert.deepEqual(destinations, ['/login'])
  assert.deepEqual(requests, [['GET', '/api/bacnet'], ['GET', '/api/bacnet']])

  // Si se cancela la navegación, el siguiente 401 permite volver a intentarlo en orden inverso.
  browser.navigation.dispatchEvent(new Event('navigateerror'))
  await assert.rejects(refresh(), SessionExpired)
  redirectExpiredSession()
  assert.deepEqual(destinations, ['/login', '/login'])

  browser.dispatchEvent(Object.assign(new Event('pageshow'), { persisted: true }))
  status = 403
  await assert.rejects(refresh(), error => error instanceof GatewayRequestError && error.status === 403)
  assert.equal(destinations.length, 2)
  status = 401
  await assert.rejects(refresh(), SessionExpired)
  assert.equal(destinations.length, 3)
})
