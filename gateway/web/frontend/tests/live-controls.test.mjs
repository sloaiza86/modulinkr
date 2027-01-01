import assert from 'node:assert/strict'
import test from 'node:test'
import { catalogAction, controlFetch, ControlApiError, operationState, parseControlData, validControlValue } from '../src/lib/control-api.ts'
import { LiveControlStore } from '../src/lib/live-control-store.ts'
import { lateReadbackState } from '../src/lib/late-control-feedback.ts'

const epoch = 2000000000
const action = (updates = {}) => ({ id: 'offset', device: 2, name: 'Corrección', unit: '°C', function: 'write_single_register', count: 1, type: 'int16', scale: 0.1, offset: 0, signature: 123, read_signature: 9, read_channels: [0], ui: { min: -10, max: 10, step: 0.1 }, observed: { value: 0, captured: epoch }, ...updates })
const data = (updates = {}) => ({ origin: 7, actions: [action()], operations: [], generated_at: epoch, unavailable: null, reading_period: { interval_ms: 5000, confirmed_at: epoch - 1, source: 'config_read' }, catalog_identity: { device_uid: '010101010101', tag: 'abcd' }, ...updates })
const operation = (updates = {}) => ({ id: 25, device: 2, action: 'offset', value: 1.2, created: epoch - 1, updated: epoch, state: 'confirmed', verification: 'pending', action_info: action(), transport: 'lora', ...updates })
const flush = () => new Promise((resolve) => setImmediate(resolve))

test('el catálogo conserva IDs arbitrarios, unidades, cero y las opciones declaradas', () => {
  const parsed = parseControlData(data({ actions: [action({ id: 'gain', device: 3, observed: { value: 0 }, ui: { kind: 'select', options: [{ value: 0, label: 'A' }, { value: 2, label: 'B' }] } })] }), 7)
  assert.equal(parsed.actions[0].key, '3:gain')
  assert.equal(parsed.actions[0].observed, 0)
  assert.equal(parsed.actions[0].unit, '°C')
  assert.equal(parsed.actions[0].confirm, false)
  assert.equal(catalogAction(action({ display_name: 'Temperatura' })).label, 'Corrección')
  assert.equal(parsed.intervalMs, 5000)
  assert.deepEqual(parsed.actions[0].options, [{ value: 0, label: 'A' }, { value: 2, label: 'B' }])
  assert.throws(() => parseControlData(data(), 23), /invalidResponse/)
})

test('la confirmación sigue el catálogo y una acción no toma su valor del primer elemento', () => {
  assert.equal(catalogAction(action({ ui: { kind: 'action', value: 8 } })).confirm, true)
  assert.equal(catalogAction(action({ ui: { kind: 'action', value: 8, confirm: false } })).confirm, false)
  assert.equal(catalogAction(action({ ui: { confirm: true } })).confirm, true)
  const parsed = parseControlData(data({ actions: [action({ observed: { value: null } })] }), 7)
  assert.equal(parsed.actions[0].observed, null)
  assert.equal(parseControlData(data({ reading_period: null }), 7).intervalMs, null)
})

test('la descripción es texto opcional del catálogo y no altera el valor de escritura', () => {
  const description = 'Selecciona el filtro. <script>no ejecutar</script>'
  const parsed = catalogAction(action({ ui: { description: `  ${description}  `, min: -10, max: 10, step: 0.1 } }))
  assert.equal(parsed.description, description)
  assert.equal(parsed.definition.ui.description, `  ${description}  `)
  assert.equal(validControlValue(parsed, 1.2), true)
  for (const value of [undefined, null, '', '   ']) {
    assert.equal(catalogAction(action({ ui: { description: value } })).description, undefined)
  }
  for (const value of [false, 3, [], {}]) {
    assert.equal(catalogAction(action({ ui: { description: value } })), null)
  }
})

test('se rechazan límites, pasos, opciones y conversiones que el registro no representa', () => {
  const numeric = catalogAction(action())
  for (const value of [-11, 11, 0.05, Infinity, NaN, '', true]) assert.equal(validControlValue(numeric, value), false)
  for (const value of [-10, 0, 1.2, 10]) assert.equal(validControlValue(numeric, value), true)
  const select = catalogAction(action({ ui: { kind: 'select', options: [{ value: 0, label: 'Cero' }, { value: 2, label: 'Dos' }] } }))
  assert.equal(validControlValue(select, 1), false)
  assert.equal(validControlValue(select, 0), true)
  const fixed = catalogAction(action({ ui: { kind: 'action', value: 8 } }))
  assert.equal(validControlValue(fixed, 7), false)
  assert.equal(validControlValue(fixed, 8), true)
  assert.equal(validControlValue(catalogAction(action({ type: 'uint16', scale: 1, ui: {} })), -1), false)
})

test('un grupo de bobinas exige todos sus estados, sin fabricar los desconocidos', () => {
  const grouped = catalogAction(action({ type: null, function: 'write_multiple_coils', count: 3, ui: { labels: ['A', 'B', 'C'] }, observed: { value: [false, true, false] } }))
  assert.equal(validControlValue(grouped, [true, true, false]), true)
  for (const invalid of [null, false, [true], [true, null, false], [1, 0, 1]]) assert.equal(validControlValue(grouped, invalid), false)
})

test('los estados de escritura no se convierten en lectura verificada', () => {
  const parsed = (updates) => parseControlData(data({ operations: [operation(updates)] }), 7).operations[0]
  assert.equal(operationState(parsed({ state: 'queued' }), 5000, epoch * 1000), 'queued')
  assert.equal(operationState(parsed({ state: 'accepted' }), 5000, epoch * 1000), 'accepted')
  assert.equal(operationState(parsed(), 5000, epoch * 1000 + 4999), 'awaitingReading')
  assert.equal(operationState(parsed(), 5000, epoch * 1000 + 5000), 'unverified')
  assert.equal(operationState(parsed(), null, epoch * 1000), 'awaitingReading')
  assert.equal(operationState(parsed({ verification: 'verified' }), 5000, epoch * 1000), 'verified')
  assert.equal(operationState(parsed({ verification: 'catalog_changed' }), 5000, epoch * 1000), 'catalogChanged')
  assert.equal(operationState(parsed({ verification: 'superseded' }), 5000, epoch * 1000), 'superseded')
  for (const state of ['uncertain', 'unconfirmed']) assert.equal(operationState(parsed({ state }), 5000, epoch * 1000), 'uncertain')
  assert.equal(operationState(parsed({ state: 'error' }), 5000, epoch * 1000), 'error')
})

test('una respuesta malformada no oculta una orden pendiente ni habilita controles', () => {
  assert.throws(() => parseControlData(data({ operations: [operation({ value: null })] }), 7), /invalidResponse/)
  assert.throws(() => parseControlData(data({ actions: [action(), action()] }), 7), /invalidCatalog/)
  assert.throws(() => parseControlData(data({ actions: [action({ ui: { kind: 'select', options: [] } })] }), 7), /invalidCatalog/)
  const oldCatalog = parseControlData(data({ unavailable: 'Firmware sin capacidad de escritura', actions: [{ id: 'xx', name: 'Anterior' }] }), 7)
  assert.equal(oldCatalog.unavailable, 'Firmware sin capacidad de escritura')
  assert.deepEqual(oldCatalog.actions, [])
})

function harness(t) {
  let now = epoch * 1000, response = data(), posts = 0
  const calls = []
  let post = async () => ({ id: 25, state: 'queued' })
  const client = async (origin, signal, body, headers) => {
    assert.equal(origin, 7); assert.equal(signal.aborted, false)
    calls.push({ body, headers })
    if (body) { posts++; return post(body) }
    if (response instanceof Error) throw response
    return structuredClone({ ...response, generated_at: now / 1000 })
  }
  const store = new LiveControlStore(7, client, () => now)
  t.after(() => store.stop())
  return { store, calls, get posts() { return posts }, set response(value) { response = value }, set now(value) { now = value }, set post(value) { post = value } }
}

test('los borradores son compartidos y el sondeo no elimina una edición pendiente', async (t) => {
  const h = harness(t); await h.store.refresh()
  h.store.setDraft('2:offset', '1.2')
  h.response = data({ actions: [action({ observed: { value: 2 } })] })
  await h.store.refresh()
  assert.equal(h.store.getSnapshot().drafts['2:offset'], '1.2')
  assert.equal(h.store.getSnapshot().data.actions[0].observed, 2)
  h.response = data({ actions: [action({ signature: 999, observed: { value: 3 } })] })
  await h.store.refresh()
  assert.equal(h.store.getSnapshot().drafts['2:offset'], '3')
})

test('el envío y la confirmación conservan el valor observado y esperan el periodo real', async (t) => {
  const h = harness(t); await h.store.refresh()
  h.response = data({ operations: [operation()] })
  const result = h.store.execute('2:offset', 1.2)
  await flush()
  assert.equal(h.posts, 1)
  assert.equal(h.store.getSnapshot().data.actions[0].observed, 0)
  assert.equal(h.store.isBusy(), true)
  h.now = epoch * 1000 + 5000; await h.store.refresh()
  assert.equal((await result).state, 'unverified')
  assert.equal(h.store.actionIssue(h.store.getSnapshot().data.actions[0]), 'unverified')
  h.response = data({ actions: [action({ observed: { value: 1.2 } })], operations: [operation({ verification: 'verified' })] })
  await h.store.refresh()
  assert.equal(h.store.actionIssue(h.store.getSnapshot().data.actions[0]), null)
  assert.equal(h.store.getSnapshot().data.actions[0].observed, 1.2)
  assert.equal(h.posts, 1)
})

test('el aviso tardío sigue la operación enviada y solo confirma una lectura verificada por el backend', async (t) => {
  const h = harness(t); await h.store.refresh()
  const before = h.store.getSnapshot().data
  const pending = { id: 25, key: before.actions[0].key, fingerprint: before.actions[0].fingerprint, identity: before.identity }
  h.response = data({ operations: [operation()] })
  const completion = h.store.execute('2:offset', 1.2)
  await flush()
  h.now = epoch * 1000 + 5000; await h.store.refresh()
  assert.equal((await completion).state, 'unverified')
  assert.equal(lateReadbackState(pending, h.store.getSnapshot().data), 'waiting')
  h.response = data({ actions: [action({ observed: { value: 1.2 } })], operations: [operation({ verification: 'different' })] })
  await h.store.refresh()
  assert.equal(lateReadbackState(pending, h.store.getSnapshot().data), 'different')
  h.response = data({ actions: [action({ observed: { value: 1.2 } })], operations: [operation({ verification: 'verified' })] })
  await h.store.refresh()
  assert.equal(lateReadbackState(pending, h.store.getSnapshot().data), 'verified')
  assert.equal(h.posts, 1)
})

test('el aviso tardío descarta otra identidad, catálogo, operación, rechazo o escritura sustituida', () => {
  const parsed = parseControlData(data({ operations: [operation()] }), 7)
  const pending = { id: 25, key: '2:offset', fingerprint: parsed.actions[0].fingerprint, identity: parsed.identity }
  for (const changed of [
    { ...parsed, identity: 'another-device' },
    { ...parsed, actions: [catalogAction(action({ signature: 999 }))] },
    { ...parsed, operations: [] },
    { ...parsed, operations: [{ ...parsed.operations[0], state: 'rejected' }] },
    { ...parsed, operations: [{ ...parsed.operations[0], verification: 'superseded' }] },
    { ...parsed, operations: [{ ...parsed.operations[0], action: catalogAction(action({ signature: 999 })) }] },
  ]) assert.equal(lateReadbackState(pending, changed), 'discard')
})

test('dos accesos al mismo proveedor no pueden enviar dos órdenes a la vez', async (t) => {
  const h = harness(t); await h.store.refresh()
  let release
  h.post = () => new Promise((resolve) => { release = resolve })
  const first = h.store.execute('2:offset', 1.2)
  await assert.rejects(h.store.execute('2:offset', 2), /blocked/)
  h.response = data({ actions: [action({ observed: { value: 1.2 } })], operations: [operation({ verification: 'verified' })] })
  release({ id: 25 }); assert.equal((await first).state, 'verified')
  assert.equal(h.posts, 1)
  assert.equal(h.calls.find((call) => call.body).headers['X-Modulinkr-Action-Signature'], 123)
})

test('un POST ambiguo solo provoca consulta y nunca reenvío automático', async (t) => {
  const h = harness(t); await h.store.refresh()
  h.post = async () => { throw new ControlApiError('ambiguous') }
  await assert.rejects(h.store.execute('2:offset', 1.2), /ambiguous/)
  await flush()
  assert.equal(h.posts, 1)
  assert.ok(h.calls.filter((call) => !call.body).length >= 2)
  assert.equal(h.store.getSnapshot().data.actions[0].observed, 0)
})

test('reabrir o recargar recupera actividad y operaciones externas sin estado ficticio', async (t) => {
  const h = harness(t)
  h.response = data({ operations: [operation({ state: 'accepted' })] })
  await h.store.refresh()
  assert.equal(h.store.isBusy(), true)
  assert.equal(h.store.getSnapshot().data.operations[0].id, 25)
  h.response = new ControlApiError('connection')
  await h.store.refresh()
  assert.equal(h.store.getSnapshot().phase, 'error')
  await assert.rejects(h.store.execute('2:offset', 2), /blocked/)
  assert.equal(h.posts, 0)
  assert.equal(h.store.getSnapshot().data.operations[0].id, 25)
})

test('un catálogo sustituido rechaza el editor anterior antes de emitir el POST', async (t) => {
  const h = harness(t); await h.store.refresh()
  const old = h.store.getSnapshot().data.actions[0]
  h.response = data({ actions: [action({ signature: 987 })] }); await h.store.refresh()
  await assert.rejects(h.store.execute(old.key, 1.2, old.fingerprint), /catalogChanged/)
  assert.equal(h.posts, 0)
})

test('la petición usa la sesión existente, el encabezado de confirmación y solo los campos del contrato', async (t) => {
  const original = globalThis.fetch; t.after(() => { globalThis.fetch = original })
  let request
  globalThis.fetch = async (url, options) => { request = { url, ...options }; return new Response(JSON.stringify({ id: 42 }), { status: 200 }) }
  await controlFetch(23, new AbortController().signal, { device: 2, action: 'offset', value: 0 }, { 'X-Modulinkr-Action-Signature': 123 })
  assert.equal(request.url, '/api/comandos/nodos/23')
  assert.equal(request.credentials, 'same-origin')
  assert.equal(request.headers['X-Modulinkr-Command'], '1')
  assert.deepEqual(JSON.parse(request.body), { device: 2, action: 'offset', value: 0 })
  globalThis.fetch = async () => new Response(JSON.stringify({ detail: 'Sesión requerida' }), { status: 401 })
  await assert.rejects(controlFetch(23, new AbortController().signal), (error) => error.status === 401)
})


test('la causa de bloqueo es un código del backend y no se deduce traduciendo su mensaje', () => {
  for (const reason of ['identity', 'catalog', 'service', 'delivery']) {
    const parsed = parseControlData(data({ unavailable: 'Mensaje arbitrario', unavailable_reason: reason }), 7)
    assert.equal(parsed.unavailable, 'Mensaje arbitrario')
    assert.equal(parsed.unavailableReason, reason)
  }
  assert.equal(parseControlData(data({ unavailable_reason: 'future' }), 7).unavailableReason, null)
  assert.equal(parseControlData(data(), 7).unavailableReason, null)
})

test('el resumen oculto omite consultas en reposo y actualiza antes de volver a escribir', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  let requests = 0
  const store = new LiveControlStore(7, async () => { requests++; return data() })
  t.after(() => store.stop())
  store.start()
  await flush()
  store.setVisible(false)
  t.mock.timers.tick(5000)
  await flush()
  assert.equal(requests, 1)
  store.setVisible(true)
  assert.equal(store.getSnapshot().phase, 'loading')
  await flush()
  assert.equal(requests, 2)
  assert.equal(store.getSnapshot().phase, 'ready')
})

test('una orden en curso se sigue comprobando aunque el resumen quede oculto', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  let requests = 0
  const store = new LiveControlStore(7, async () => {
    requests++
    return data({ operations: [operation({ state: 'sent' })] })
  }, () => epoch * 1000)
  t.after(() => store.stop())
  store.start()
  await flush()
  assert(store.isBusy())
  store.setVisible(false)
  t.mock.timers.tick(1000)
  await flush()
  assert.equal(requests, 2)
})
