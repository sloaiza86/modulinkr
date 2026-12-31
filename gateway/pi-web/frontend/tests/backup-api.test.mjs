import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import test from 'node:test'

const aliases = registerHooks({
  resolve(specifier, context, next) {
    const source = specifier === '@/lib/login-api' ? new URL('../src/lib/login-api.ts', import.meta.url).href : specifier
    return next(source, context)
  },
})
const { backupRestore, backupResolveEquipment, backupPost, listDestinationBackups, importDestinationBackup } =
  await import('../src/lib/backup-api.ts')
aliases.deregister()

const receipt = { job_id: 'a'.repeat(32), operation_access: 'B'.repeat(43) }
const path = `/api/server-recovery/restore/${receipt.job_id}`

test('el rechazo de una autorización ya consumida se resuelve con el recibo original', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (options.method === 'POST') return Response.json({ detail: 'setup_ssh_check_required' }, { status: 400 })
    assert.equal(url, path)
    assert.equal(options.headers['X-Modulinkr-Backup-Operation'], receipt.operation_access)
    return Response.json({ job_id: receipt.job_id, state: 'completed' })
  })
  const result = await backupRestore('local', '/restore', {}, receipt)
  assert.deepEqual(result, { ...receipt, state: 'completed' })
  assert.equal(fetch.mock.callCount(), 2)
})

test('la consulta tras rechazar un reenvío de acreditación comprueba el intento', async t => {
  const confirmation = 'c'.repeat(32)
  let queries = 0
  const fetch = t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (options.method === 'POST') {
      assert.equal(url, `${path}/equipment`)
      return Response.json({ detail: 'backup_restore_not_pending' }, { status: 400 })
    }
    assert.equal(url, path)
    return Response.json({ job_id: receipt.job_id, state: 'completed', equipment_attempt_method: 'reenroll',
      equipment_attempt_id: ++queries === 1 ? 'd'.repeat(32) : confirmation })
  })
  const result = await backupResolveEquipment('local', { ...receipt, state: 'equipment_pending',
    equipment_confirmation_id: confirmation }, 'reenroll')
  assert.equal(result.equipment_attempt_id, confirmation)
  assert.equal(fetch.mock.callCount(), 3)
})

test('un rechazo de origen conserva el error de la solicitud', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ detail: 'setup_origin_invalid' }, { status: 403 }))
  await assert.rejects(backupRestore('local', '/restore', {}, receipt), { message: 'setup_origin_invalid' })
  assert.equal(fetch.mock.callCount(), 1)
})

test('el destino guardado reutiliza la sesión de administrador y entrega una carga inspeccionable', async t => {
  const filename = `modulinkr-server-${'a'.repeat(32)}.mlbackup`
  const upload = { upload_id: 'b'.repeat(32), encrypted: true }
  const listing = { backups: [{ filename, size_bytes: 4096, modified_at: null }] }
  const checked = { upload_id: upload.upload_id, component: 'server', created_at: '2026-12-03T08:13:00Z', version: '1' }
  const fetch = t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(options.credentials, 'same-origin')
    if (url === '/auth/session') {
      assert.equal(options.method, 'GET')
      return Response.json({ csrf_token: 'fixture-csrf' })
    }
    assert.equal(options.method, 'POST')
    assert.equal(options.redirect, 'error')
    assert.equal(options.headers.get('X-Modulinkr-CSRF'), 'fixture-csrf')
    assert.equal(options.headers.get('Content-Type'), 'application/json')
    const body = JSON.parse(options.body)
    if (url === '/api/backups/destinations/backups') {
      assert.deepEqual(body, { component: 'server', destination: null })
      return Response.json(listing)
    }
    if (url === '/api/backups/destinations/import') {
      assert.deepEqual(body, { component: 'server', destination: null, filename })
      return Response.json(upload)
    }
    assert.equal(url, '/api/backups/inspect')
    assert.deepEqual(body, { upload_id: upload.upload_id, component: 'server', passphrase: 'fixture-passphrase' })
    return Response.json(checked)
  })
  assert.deepEqual(await listDestinationBackups('session', 'server', null), listing)
  const imported = await importDestinationBackup('session', 'server', null, filename)
  assert.deepEqual(imported, upload)
  assert.deepEqual(await backupPost('session', '/inspect', { upload_id: imported.upload_id, component: 'server',
    passphrase: 'fixture-passphrase' }), checked)
  assert.equal(fetch.mock.callCount(), 6)
})

test('el instalador usa las credenciales de almacenamiento solo en el cuerpo y puede cancelar una importación', async t => {
  const destination = { kind: 'sftp', host: 'backup.example', path: '/archives', username: 'operator',
    credential: 'fixture-credential', host_fingerprint: `SHA256:${'A'.repeat(43)}` }
  const filename = `modulinkr-gateway-${'1'.repeat(32)}.tar.gz`
  const controller = new AbortController()
  const fetch = t.mock.method(globalThis, 'fetch', (url, options) => {
    assert.equal(url, '/api/setup/backups/destinations/import')
    assert.equal(options.credentials, 'same-origin')
    assert.deepEqual([...options.headers.entries()], [['content-type', 'application/json']])
    assert.deepEqual(JSON.parse(options.body), { component: 'gateway', destination, filename })
    return new Promise((_, reject) => {
      options.signal.addEventListener('abort', () => reject(options.signal.reason), { once: true })
    })
  })
  const result = importDestinationBackup('setup', 'gateway', destination, filename, controller.signal)
  controller.abort()
  await assert.rejects(result, { name: 'AbortError' })
  assert.equal(fetch.mock.callCount(), 1)
})

test('la recuperación local conserva el error de sesión sin volver a intentar la descarga', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/server-recovery/destinations/import')
    assert.equal(options.credentials, 'same-origin')
    assert.equal(options.headers.get('X-Modulinkr-CSRF'), null)
    return Response.json({ detail: 'backup_session_expired' }, { status: 401 })
  })
  await assert.rejects(importDestinationBackup('local', 'server', null, `modulinkr-server-${'2'.repeat(32)}.mlbackup`),
    { status: 401, message: 'backup_session_expired' })
  assert.equal(fetch.mock.callCount(), 1)
})
