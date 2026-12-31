import assert from 'node:assert/strict'
import test from 'node:test'
import { fetchHistoryCsv } from '../src/lib/history-csv.ts'

const streamType = 'application/vnd.modulinkr.csv-stream'
const query = new URLSearchParams({ channels: '11,12', unificar: 'true' })
const csv = Buffer.from('\uFEFFhora,medida\r\n01:00,21 °C\r\n02:00,23 µg/m³\r\n')
const footer = size => Buffer.from('\0MLCSV1:' + size.toString(16).padStart(16, '0') + '\0')
const complete = Buffer.concat([csv, footer(csv.length)])
const reply = (body, status = 200, type = streamType) => new Response(body, {
  status, headers: { 'Content-Type': type },
})

test('una consulta conserva cada byte del CSV y solo decodifica el terminador', async t => {
  const request = t.mock.method(globalThis, 'fetch', async () => reply(complete))
  const text = t.mock.method(Blob.prototype, 'text')
  const result = await fetchHistoryCsv(query)
  assert.equal(request.mock.callCount(), 1)
  const [url, options] = request.mock.calls[0].arguments
  assert.equal(url, '/api/datos/csv?channels=11%2C12&unificar=true')
  assert.equal(options.headers.Accept, streamType)
  assert.equal(options.cache, 'no-store')
  assert.equal(options.credentials, 'same-origin')
  assert.deepEqual(text.mock.calls.map(call => call.this.size), [25])
  assert.equal(result.type, 'text/csv')
  assert.deepEqual(Buffer.from(await result.arrayBuffer()), csv)
})

test('se rechaza cualquier corte, incluso tras el salto de fila o dentro del terminador', async t => {
  let end = 0
  t.mock.method(globalThis, 'fetch', async () => reply(complete.subarray(0, end)))
  for (; end < complete.length; end++) {
    await assert.rejects(fetchHistoryCsv(query), /history_download_failed/, String(end))
  }
})

test('se exige la marca completa en minúsculas y el tamaño en bytes, incluido el BOM', async t => {
  let body
  t.mock.method(globalThis, 'fetch', async () => reply(body))
  for (const suffix of [footer(csv.toString().length), footer(csv.length - 3), footer(csv.length + 1),
    Buffer.from(footer(csv.length).toString().replace('MLCSV1', 'MLCSV2')),
    Buffer.from(footer(csv.length).toString().replace('MLCSV1:', 'MLCSV1!')),
    Buffer.concat([footer(csv.length), Buffer.from('\n')])]) {
    body = Buffer.concat([csv, suffix])
    await assert.rejects(fetchHistoryCsv(query), /history_download_failed/)
  }
  body = Buffer.from('0123456789\0MLCSV1:000000000000000A\0')
  await assert.rejects(fetchHistoryCsv(query), /history_download_failed/)
})

test('no se entrega un cuerpo completo con tipo incorrecto, estado parcial o fallo del servicio', async t => {
  let response
  t.mock.method(globalThis, 'fetch', async () => response)
  for (response of [reply(complete, 200, 'text/csv'), reply(complete, 200, streamType + '-other'),
    reply(complete, 206), reply(complete, 503), new Response(complete)]) {
    await assert.rejects(fetchHistoryCsv(query), /history_download_failed/)
  }
})
