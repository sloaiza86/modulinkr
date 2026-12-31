import test from 'node:test'
import assert from 'node:assert/strict'
import { operationUuid } from '../src/lib/operation-uuid.ts'
import { historyGroups } from '../src/lib/history-selection.ts'
import { collectWrites, groupWriteMarkers, writeCells, writeOutcome, writeColumns, writeCsv, writePath, splitSelection, writeOptions } from '../src/lib/write-history.ts'
import { catalogMeasures, visualizationSamples } from '../src/lib/workspace-api.ts'

const range = { start: 1000, end: 100000 }
const entry = { event_id: 'a'.repeat(32), origin: 7, requested_at: new Date(5000).toISOString(),
  node_name: 'Zona 1', device: 0, device_name: 'Sensor', name: 'Consigna', value: 0,
  kind: 'number', unit: '°C', state: 'confirmed' }

test('la LAN sin randomUUID sigue generando identificadores v4 sin degradar la aleatoriedad', t => {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'crypto')
  t.after(() => Object.defineProperty(globalThis, 'crypto', descriptor))
  const webCrypto = globalThis.crypto
  const native = operationUuid()
  Object.defineProperty(globalThis, 'crypto', { configurable: true, value: {
    getRandomValues: webCrypto.getRandomValues.bind(webCrypto),
  } })
  const values = [native, ...Array.from({ length: 64 }, operationUuid)]
  assert.equal(new Set(values).size, values.length)
  for (const id of values) assert.match(id, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
})

test('Gateway, Servidor y nodo 254 tienen series y etiquetas independientes', () => {
  const list = catalogMeasures([{ node_id: 0, name: 'extra', channels: [{ channel_id: -9, read_id: 'cpu', unit: '%' }] },
    { node_id: 255, name: 'Gateway', channels: [{ channel_id: -5, read_id: 'cpu', unit: '%' }] },
    { node_id: 254, name: 'Estación', channels: [{ channel_id: 55, read_id: 'cpu', name: 'Temperatura', unit: '°C' }] }])
  assert.deepEqual(list.map(m => [m.node, m.name]), [['Servidor', 'CPU'], ['Gateway', 'CPU'], ['Estación', 'Temperatura']])
  const data = visualizationSamples({ series: [{ channel_id: -9, node_id: 0, source_points: { server: [[2, 0], [3, null]] } }] })
  assert.deepEqual(data['-9'].map(p => [p.source, p.value]), [['Servidor', 0], ['Servidor', null]])
})

test('la escritura distingue el valor solicitado, el resultado y las órdenes sin valor', () => {
  assert.deepEqual(writeColumns, ['Fecha', 'Nodo', 'Dispositivo', 'Orden', 'Valor solicitado', 'Resultado'])
  const row = writeCells(entry)
  assert.deepEqual(row.slice(1, 4), ['Zona 1 · Nodo 7', 'Sensor', 'Consigna'])
  assert.match(row[4], /^0\s*°C$/)
  assert.equal(row[5], 'Confirmada por el nodo')
  assert.equal(writeCells({ ...entry, kind: 'action' })[4], 'No aplica')
  assert.equal(writeCells({ ...entry, unit: '', value: false })[4], 'No')
  assert.equal(writeCells({ ...entry, unit: '', value: [1, 2] })[4], '1 · 2')
  assert.equal(writeCells({ ...entry, node_name: null })[1], 'Nodo 7')
})

test('la descarga agota las páginas, conserva ceros y protege las etiquetas de la hoja de cálculo', async () => {
  const calls = []
  const cursor = entry.requested_at + ',' + entry.event_id
  const rows = await collectWrites(writePath(range, null, 500), async path => {
    calls.push(path)
    return calls.length === 1 ? { writes: [entry], next_cursor: cursor }
      : { writes: [{ ...entry, device_name: '=x', name: 'Prueba "1", medida', value: -2 }], next_cursor: null }
  })
  const csv = writeCsv(rows)
  assert.deepEqual(calls, [writePath(range, null, 500), writePath(range, cursor, 500)])
  assert.equal(csv.trim().split('\r\n').length, 3)
  assert.match(csv, /"0\s*°C"/)
  assert.ok(csv.includes('"\'=x","Prueba ""1"", medida"'))
  assert.match(csv, /"-2\s*°C"/)
  await assert.rejects(collectWrites(writePath(range, null, 500), async () => ({ writes: [entry], next_cursor: cursor })), /write_history_invalid_cursor/)
})

test('una vista mixta usa el mismo selector y separa las peticiones de muestras y órdenes', async () => {
  const keys = ['write:7/0/12:0/adjust', 'write:7/1//flow & scale']
  const mixed = splitSelection(['-9', keys[1], '2', keys[0]])
  assert.deepEqual(mixed.readings, ['-9', '2'])
  assert.deepEqual(mixed.writes, [keys[1], keys[0]])
  const [option] = writeOptions([{ ...entry, id: keys[0] }], [{ node_id: 7, name: 'Sala' }])
  assert.equal(option.node, 'Sala')
  assert.equal(option.device, 'Sensor')
  assert.equal(option.name, entry.name)
  const pages = []
  const cursor = entry.requested_at + ',' + entry.event_id
  await collectWrites(writePath(range, null, 500, mixed.writes), async path => {
    const params = new URL(path, 'https://example.test/').searchParams
    pages.push(params.getAll('series'))
    return { writes: [entry], next_cursor: pages.length === 1 ? cursor : null }
  })
  assert.deepEqual(pages, [mixed.writes, mixed.writes])
})

test('la medida y la escritura se reúnen por nodo y dispositivo sin confundir equipos homónimos', () => {
  const sensors = [7, 23].map(node_id => ({ node_id, name: 'Sala', channels: [
    { channel_id: node_id, name: 'Consigna', unit: 'C', device: 0, device_name: 'Sensor' },
    { channel_id: 100 + node_id, name: 'Temperatura', unit: 'C', device: 1, device_name: 'Sensor' },
  ] }))
  const options = [...catalogMeasures(sensors), ...writeOptions([{ ...entry, id: 'write:7/0//set' }], sensors)]
  const byNode = historyGroups(options)
  assert.equal(byNode.length, 2)
  assert.notEqual(byNode[0].title, byNode[1].title)
  const [first, second] = byNode[0].devices
  assert.notEqual(first.device, second.device)
  assert.deepEqual(first.entries.map(item => item.id), ['7', 'write:7/0//set'])
  assert.deepEqual(historyGroups(options, true).map(group => group.devices.length), [2, 2])
})

test('las marcas se agrupan según el ancho, conservan las horas y destacan cualquier fallo', () => {
  const rows = [0, 0, 1, 23, 55, 60, 99].map((s, i) => ({ ...entry, event_id: String(i),
    requested_at: new Date(range.start + s * 1000).toISOString(),
    state: ['pending', 'failed', 'confirmed', 'confirmed', 'confirmed', 'uncertain', 'confirmed'][i] }))
  const groups = groupWriteMarkers(rows, range, 198)
  assert.deepEqual(groups.map(group => [group.records.length, group.outcome]),
    [[3, 'failed'], [1, 'confirmed'], [2, 'unconfirmed'], [1, 'confirmed']])
  assert.deepEqual(groups.flatMap(group => group.records).map(row => row.event_id).sort(), rows.map(row => row.event_id))
  assert.equal(groupWriteMarkers(rows, range, 38).length, 1)
  assert.equal(groupWriteMarkers(rows, range, 4500).length, 6)
  assert.equal(groupWriteMarkers(rows, range, 0).length, 0)
  assert.equal(writeOutcome('rejected'), 'failed')
  assert.equal(writeOutcome('sent'), 'unconfirmed')
  assert.equal(writeOutcome('unknown'), 'unconfirmed')
  for (let i = 1; i < groups.length; i++) assert.ok((groups[i].timestamp - groups[i - 1].timestamp) * 2 / 1000 >= 44)
})

test('el fallo de la segunda página se refleja en la marca y en el CSV de las 501 órdenes', async () => {
  const events = Array.from({ length: 501 }, (_, i) => ({ ...entry, event_id: i.toString(16).padStart(32, '0'),
    requested_at: new Date(range.end - i).toISOString(), state: i === 500 ? 'failed' : 'confirmed' }))
  const cursor = events[499].requested_at + ',' + events[499].event_id
  const path = writePath(range, null, 500, ['write:7/0//set'])
  const records = await collectWrites(path, async url => {
    const params = new URL(url, 'https://example.test/').searchParams
    assert.deepEqual(params.getAll('series'), ['write:7/0//set'])
    if (!params.has('before')) return { writes: events.slice(0, 500), next_cursor: cursor }
    assert.equal(params.get('before'), cursor)
    return { writes: events.slice(500), next_cursor: null }
  })
  for (const width of [156, 237, 515, 930]) {
    const marks = groupWriteMarkers(records, range, width)
    assert.equal(marks.length, 1)
    assert.equal(marks[0].outcome, 'failed')
    assert.deepEqual(marks[0].records, events)
  }
  const csv = writeCsv(records).trim().split('\r\n')
  assert.equal(csv.length, 502)
  assert.ok(csv.at(-1).includes(events[500].requested_at))
  assert.ok(csv.at(-1).includes(writeCells(events[500])[5]))
})

test('si se reutiliza el número, el selector y la leyenda separan las filas del catálogo', () => {
  const temperature = { name: 'Temperatura', unit: 'C', device: 0, device_name: 'Modbus 1' }
  const nodes = [
    { node_id: 1, name: 'Otro', channels: [{ ...temperature, channel_id: 5 }] },
    { node_id: 1, name: 'Sensor', previous: true, channels: [
      { ...temperature, channel_id: 3, channel_ids: [3, 1] },
      { ...temperature, channel_id: 4, name: 'Humedad', unit: '%' },
    ] },
  ]
  const items = catalogMeasures(nodes)
  const writes = writeOptions([{ ...entry, origin: 1, node_name: 'Otro', id: 'write:1/0//set', device_name: 'Modbus 1' }], nodes)
  const groups = historyGroups([...items, ...writes])
  assert.deepEqual(groups.map(group => group.title), ['Otro', 'Sensor'])
  assert.deepEqual(groups.map(group => group.devices[0].entries.map(item => item.id)), [['5', 'write:1/0//set'], ['3', '4']])
  const temperatures = items.filter(item => item.name === 'Temperatura')
  assert.deepEqual(historyGroups(temperatures).map(group => group.title), ['Otro', 'Sensor'])
  const byName = historyGroups(temperatures, true)[0]
  assert.deepEqual(byName.devices.map(device => device.entries[0].node), ['Otro', 'Sensor'])
  assert.deepEqual(byName.devices.map(device => device.device), ['Modbus 1', 'Modbus 1'])
  const homonyms = catalogMeasures(nodes.map(node => ({ ...node, name: 'Sala' })))
  assert.equal(new Set(historyGroups(homonyms).map(group => group.title)).size, 2)
  assert.equal(new Set(homonyms.map(item => item.node)).size, 2)
})

test('la misma identidad renumerada conserva una sola medida por canal unificado', () => {
  const channel = { name: 'Temperatura', unit: 'C', channel_id: 3, channel_ids: [3, 1] }
  const items = catalogMeasures([{ node_id: 8, name: 'Sensor', channels: [channel] }])
  assert.deepEqual(historyGroups(items)[0].devices[0].entries.map(item => item.id), ['3'])
  assert.deepEqual(splitSelection(items.map(item => item.id)).readings, ['3'])
})
