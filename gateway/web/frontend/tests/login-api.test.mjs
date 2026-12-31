import assert from 'node:assert/strict'
import test from 'node:test'
import { accessSession, accessSubmit, accessRestart, signOut, recoverySession, recoveryRequest, AccessError } from '../src/lib/login-api.ts'

test('el acceso conserva la cookie opaca y envía CSRF en pasos sin redirecciones', async () => {
  const previous = globalThis.fetch
  const calls = []
  globalThis.fetch = async (path, options) => {
    calls.push([path, options])
    return { ok: true, json: async () => path === '/auth/logout' ? { provider_logout_confirmed: true } : { step: 'credentials', csrf_token: 'synthetic-csrf' } }
  }
  try {
    await accessSession()
    await accessSubmit({ username: 'synthetic', password: 'synthetic' }, true)
    await accessSubmit({ otp: 'synthetic' })
    await accessRestart()
    assert.equal(await signOut(), true)
    assert.equal(calls[1][0], '/auth/start')
    assert.equal(calls[1][1].headers['X-Modulinkr-CSRF'], 'synthetic-csrf')
    assert.deepEqual(JSON.parse(calls[1][1].body).fields, { username: 'synthetic', password: 'synthetic' })
    assert.equal(calls[2][0], '/auth/step')
    assert.equal(calls[3][0], '/auth/reset')
    for (const [, options] of calls) {
      assert.equal(options.redirect, 'error')
      assert.equal(options.credentials, 'same-origin')
      assert.equal(options.cache, 'no-store')
    }
    globalThis.fetch = async () => ({ ok: false, json: async () => ({ detail: 'identity_access_denied' }) })
    await assert.rejects(accessSubmit({}), value => value instanceof AccessError && value.code === 'identity_access_denied')
  } finally { globalThis.fetch = previous }
})

test('el propósito del enlace procede de la respuesta y se mantiene hasta el resultado', async () => {
  const previous = globalThis.fetch
  const replies = [
    {emailDelivery: 'available', csrf_token: 'fixture-mail-csrf'},
    {step: 'confirm_action', purpose: 'verify_email'},
    {step: 'recovery_complete', purpose: 'verify_email'},
    {step: 'confirm_action', purpose: 'invitation'},
    {step: 'recovery_complete', purpose: 'invitation'},
    {step: 'confirm_action', purpose: 'password_reset'},
    {step: 'recovery_complete', purpose: 'password_reset'},
    {step: 'recovery_complete'},
    {step: 'recovery_complete', purpose: 'unrecognized'},
  ]
  const calls = []
  globalThis.fetch = async (path, options) => {
    calls.push([path, options])
    return {ok: true, json: async () => replies.shift()}
  }
  try {
    await recoverySession()
    for (const purpose of ['verify_email', 'invitation', 'password_reset']) {
      const confirmation = await recoveryRequest('step', {token: 'fixture.action'})
      assert.deepEqual(confirmation, {step: 'confirm_action', purpose})
      const completion = await recoveryRequest('step', {fields: {confirm: true}})
      assert.deepEqual(completion, {step: 'recovery_complete', purpose})
    }
    assert.deepEqual(await recoveryRequest('step', {fields: {confirm: true}}), {step: 'recovery_complete'})
    await assert.rejects(recoveryRequest('step', {fields: {confirm: true}}), error =>
      error instanceof AccessError && error.code === 'identity_recovery_purpose_invalid')
    assert.equal(calls[0][0], '/auth/recovery/session')
    for (const [path, options] of calls.slice(1)) {
      assert.equal(path, '/auth/recovery/step')
      assert.equal(options.headers['X-Modulinkr-CSRF'], 'fixture-mail-csrf')
      assert.equal(options.credentials, 'same-origin')
      assert.equal(options.redirect, 'error')
      assert.equal(options.cache, 'no-store')
      assert.equal('purpose' in JSON.parse(options.body), false)
    }
  } finally { globalThis.fetch = previous }
})
