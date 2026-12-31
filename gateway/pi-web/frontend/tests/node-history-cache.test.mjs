import assert from 'node:assert/strict'
import test from 'node:test'
import { NodeHistoryCache } from '../src/lib/node-history-cache.ts'
const reference = 1793203200000
const series = channel_id => ({ channel_id, points: [[100, 1], [110, null], [120, 2]] })
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no }); return { promise, resolve, reject } }

test('la consulta agrupada se comparte con tarjeta y detalle del mismo canal', async () => {
  const cache = new NodeHistoryCache(), query = deferred(), calls = []
  const loader = async ids => { calls.push(ids); return query.promise }
  const grouped = cache.load([2, 1, 2], 'now-24h', reference, loader)
  const detail = cache.load([1], 'now-24h', reference, loader)
  await Promise.resolve(); assert.deepEqual(calls, [[2, 1]])
  query.resolve({ series: [series(1), series(2)] }); await Promise.all([grouped, detail])
  assert.deepEqual(cache.read([1], 'now-24h', reference).data.series, [series(1)])
  await cache.load([1], 'now-24h', reference, loader); assert.equal(calls.length, 1)
})
test('la vista previa agrupa nodos y conserva el detalle por separado', async () => {
  const cache = new NodeHistoryCache(), previewCalls = [], detailCalls = []
  const preview = async ids => {
    previewCalls.push(ids)
    return { series: ids.map(series) }
  }
  const full = { ...series(1), source_points: { lora: [[100, 1]] } }
  const detail = async ids => {
    detailCalls.push(ids)
    return { series: [full] }
  }
  await Promise.all([
    cache.load([1, 2], 'now-24h', reference, preview, false, 'preview'),
    cache.load([3, 4], 'now-24h', reference, preview, false, 'preview'),
    cache.load([1], 'now-24h', reference, detail),
  ])
  assert.deepEqual(previewCalls, [[1, 2, 3, 4]])
  assert.deepEqual(detailCalls, [[1]])
  assert.deepEqual(cache.read([1], 'now-24h', reference, 'preview').data.series, [series(1)])
  assert.deepEqual(cache.read([1], 'now-24h', reference).data.series, [full])
})
test('la actualización conserva datos visibles y huecos reales aunque falle', async () => {
  const cache = new NodeHistoryCache()
  await cache.load([1], 'now-1h', reference, async () => ({ series: [series(1)] }))
  const query = deferred(), loader = () => query.promise
  const update = cache.load([1], 'now-1h', reference + 60000, loader)
  assert.equal(cache.read([1], 'now-1h', reference + 60000).loading, false)
  assert.equal(cache.read([1], 'now-1h', reference + 60000).data.series[0].points[1][1], null)
  query.reject(new Error('sin conexión')); await assert.rejects(update)
  const retained = cache.read([1], 'now-1h', reference + 60000)
  assert.equal(retained.failed, true); assert.deepEqual(retained.data.series[0], series(1))
  await assert.rejects(cache.load([1], 'now-1h', reference + 60000, loader), /sin conexión/)
})
test('una respuesta tardía no sustituye el periodo más reciente', async () => {
  const cache = new NodeHistoryCache(), old = deferred()
  const first = cache.load([1], 'now-7d', reference, () => old.promise)
  await cache.load([1], 'now-7d', reference + 60000, async () => ({ series: [{channel_id:1, points:[[200,3]]}] }))
  old.resolve({ series: [series(1)] })
  assert.deepEqual(await first, { series: [series(1)] })
  assert.deepEqual(cache.read([1], 'now-7d', reference + 60000).data.series[0].points, [[200,3]])
})
test('cerrar sesión aborta solicitudes y descarta respuestas tardías', async () => {
  const cache = new NodeHistoryCache(), query = deferred(); let signal
  const first = cache.load([1], 'now-30d', reference, async (_ids, _period, value) => { signal = value; return query.promise })
  await Promise.resolve(); cache.clear(); assert.equal(signal.aborted, true)
  query.resolve({ series:[series(1)] }); await first
  assert.deepEqual(cache.read([1], 'now-30d', reference).data.series, [])
})
test('un periodo sin muestras se almacena sin consultas repetidas por clic', async () => {
  const cache = new NodeHistoryCache(); let calls = 0
  const loader = async () => { calls++; return { series:[] } }
  await cache.load([1], 'now-24h', reference, loader); await cache.load([1], 'now-24h', reference, loader)
  assert.equal(cache.read([1], 'now-24h', reference).loading, false); assert.equal(calls, 1)
})
test('se retiran los canales ausentes del catálogo', async () => {
  const cache = new NodeHistoryCache()
  await cache.load([1,2], 'now-24h', reference, async () => ({ series:[series(1),series(2)] }))
  cache.retain([2]); assert.deepEqual(cache.read([1,2], 'now-24h', reference).data.series, [series(2)])
})

test('la navegación conserva el despliegue y otro despliegue invalida su caché', async () => {
  const cache = new NodeHistoryCache()
  cache.selectDeployment('bank-a')
  await cache.load([1], 'now-24h', reference, async () => ({ series: [series(1)] }))
  cache.selectDeployment('bank-a')
  assert.equal(cache.read([1], 'now-24h', reference).data.series.length, 1)
  cache.selectDeployment('bank-b')
  assert.equal(cache.read([1], 'now-24h', reference).data.series.length, 0)
})

test('las tarjetas juntan los canales del mismo periodo y reciben sus propias series en orden', async () => {
  const cache = new NodeHistoryCache()
  const calls = []
  const loader = async (ids, period) => {
    calls.push({ ids, period })
    return { series: [...ids].reverse().map(series) }
  }
  const north = cache.load([2, 1, 2], 'now-24h', reference, loader)
  const south = cache.load([3, 2], 'now-24h', reference, loader)
  const detail = cache.load([1, 3], 'now-24h', reference, loader)
  assert.deepEqual(await Promise.all([north, south, detail]), [
    { series: [series(2), series(1)] },
    { series: [series(3), series(2)] },
    { series: [series(1), series(3)] },
  ])
  assert.deepEqual(calls, [{
    ids: [2, 1, 3],
    period: { preset: 'now-24h', start: reference - 86400000, end: reference },
  }])
})

test('el lote depende del preset, la referencia exacta y el cargador', async () => {
  const cache = new NodeHistoryCache()
  const calls = []
  const loader = label => async (ids, period) => {
    calls.push([label, ids, period.preset, period.end])
    return { series: ids.map(series) }
  }
  const a = loader('a')
  const b = loader('b')
  await Promise.all([
    cache.load([1], 'now-24h', reference, a),
    cache.load([2], 'now-24h', reference, b),
    cache.load([3], 'now-1h', reference, a),
    cache.load([4], 'now-24h', reference + 1, a),
    cache.load([5], 'now-24h', reference, a),
  ])
  assert.deepEqual(calls, [
    ['a', [1, 5], 'now-24h', reference],
    ['b', [2], 'now-24h', reference],
    ['a', [3], 'now-1h', reference],
    ['a', [4], 'now-24h', reference + 1],
  ])
})

test('un diálogo solicita un periodo anterior mientras la tarjeta carga el actual', async () => {
  const cache = new NodeHistoryCache()
  const preview = { channel_id: 1, points: [[100, 0]] }
  const frozen = { channel_id: 1, points: [[110, 1]] }
  const latest = { channel_id: 1, points: [[120, 2]] }
  const nextReference = reference + 60000
  await cache.load([1], 'now-1h', reference - 60000, async () => ({ series: [preview] }))
  const pending = deferred()
  const next = cache.load([1], 'now-1h', nextReference, () => pending.promise)
  const detail = await cache.load([1], 'now-1h', reference, async (ids, period) => {
    assert.deepEqual(ids, [1])
    assert.equal(period.end, reference)
    return { series: [frozen] }
  })
  assert.deepEqual(detail.series, [frozen])
  assert.deepEqual(cache.read([1], 'now-1h', nextReference).data.series, [preview])
  pending.resolve({ series: [latest] })
  assert.deepEqual((await next).series, [latest])
  assert.deepEqual(cache.read([1], 'now-1h', nextReference).data.series, [latest])
})

test('un cambio de despliegue aísla un lote activo y otro aún en cola', async () => {
  const cache = new NodeHistoryCache()
  cache.selectDeployment('bank-a')
  const pending = deferred()
  const calls = []
  const loader = async (ids, _period, signal) => {
    calls.push({ ids, signal })
    if (ids[0] === 1 && calls.length === 1) return pending.promise
    return { series: ids.map(series) }
  }
  const active = cache.load([1], 'now-24h', reference, loader)
  await Promise.resolve()
  const queued = cache.load([2], 'now-24h', reference, loader)
  cache.selectDeployment('bank-b')
  await cache.load([1, 3], 'now-24h', reference, loader)
  assert.deepEqual(calls.map(call => call.ids), [[1], [1, 3]])
  assert.deepEqual(calls.map(call => call.signal.aborted), [true, false])
  pending.resolve({ series: [series(1)] })
  assert.deepEqual(await Promise.all([active, queued]), [{ series: [] }, { series: [] }])
  assert.deepEqual(cache.read([1, 2, 3], 'now-24h', reference).data.series, [series(1), series(3)])
})

test('el reintento explícito recupera solo el canal fallido y se comparte con la tarjeta', async () => {
  const cache = new NodeHistoryCache()
  const retry = deferred()
  const calls = []
  const loader = async ids => {
    calls.push(ids)
    if (calls.length === 1) throw new Error('timeout')
    if (calls.length === 2) return { series: [series(2)] }
    return retry.promise
  }
  await assert.rejects(cache.load([1], 'now-24h', reference, loader), /timeout/)
  await cache.load([2], 'now-24h', reference, loader)
  await assert.rejects(cache.load([1], 'now-24h', reference, loader), /timeout/)
  const dialog = cache.load([1, 2], 'now-24h', reference, loader, true)
  const card = cache.load([1], 'now-24h', reference, loader)
  const secondDialog = cache.load([1], 'now-24h', reference, loader, true)
  await Promise.resolve()
  assert.deepEqual(calls, [[1], [2], [1]])
  retry.resolve({ series: [series(1)] })
  assert.deepEqual((await dialog).series, [series(1), series(2)])
  assert.deepEqual(await Promise.all([card, secondDialog]), [{ series: [series(1)] }, { series: [series(1)] }])
  assert.equal(cache.read([1], 'now-24h', reference).failed, false)
  await cache.load([1], 'now-24h', reference, loader, true)
  assert.equal(calls.length, 3)
})

test('dos lectores comparten un intervalo pendiente aunque la tarjeta haya avanzado un minuto', async () => {
  const cache = new NodeHistoryCache()
  const original = deferred(), current = deferred()
  const calls = []
  const loader = async (_ids, period) => {
    calls.push(period.end)
    if (calls.length === 1) return original.promise
    if (calls.length === 2) return current.promise
    return { series: [series(1)] }
  }
  const next = reference + 60000
  const first = cache.load([1], 'now-24h', reference, loader)
  await Promise.resolve()
  const card = cache.load([1], 'now-24h', next, loader)
  await Promise.resolve()
  const dialog = cache.load([1], 'now-24h', reference, loader)
  await Promise.resolve()
  assert.deepEqual(calls, [reference, next])
  const newest = { channel_id: 1, points: [[200, 3]] }
  current.resolve({ series: [newest] })
  await card
  original.resolve({ series: [series(1)] })
  assert.deepEqual(await Promise.all([first, dialog]), [{ series: [series(1)] }, { series: [series(1)] }])
  assert.deepEqual(cache.read([1], 'now-24h', next).data.series, [newest])
  await cache.load([1], 'now-24h', reference, loader)
  assert.deepEqual(calls, [reference, next, reference])
})

test('retirar y reintroducir un canal en el mismo turno aísla ambas consultas', async () => {
  const cache = new NodeHistoryCache()
  const old = deferred(), restored = deferred()
  let calls = 0
  const loader = () => ++calls === 1 ? old.promise : restored.promise
  const first = cache.load([1], 'now-1h', reference, loader)
  cache.retain([])
  const second = cache.load([1], 'now-1h', reference, loader)
  await Promise.resolve()
  assert.equal(calls, 2)
  old.resolve({ series: [series(1)] })
  await first
  assert.deepEqual(cache.read([1], 'now-1h', reference).data.series, [])
  const newer = await cache.load([1], 'now-1h', reference + 60000, async () => ({ series: [] }))
  const third = cache.load([1], 'now-1h', reference, loader)
  const newSeries = { channel_id: 1, points: [[300, 4]] }
  restored.resolve({ series: [newSeries] })
  assert.deepEqual(await Promise.all([second, third]), [{ series: [newSeries] }, { series: [newSeries] }])
  assert.equal(calls, 2)
  assert.deepEqual(cache.read([1], 'now-1h', reference + 60000).data, newer)
})
