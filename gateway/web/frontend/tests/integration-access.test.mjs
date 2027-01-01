import assert from 'node:assert/strict'
import test from 'node:test'
import { accessIntegration, pointGrant, pointGroup, mqttGroups } from '../src/review/integration-model.ts'
import { mcpApplications, mcpGrant, newMcpDraft } from '../src/review/mcp-model.ts'

const points = ['read', 'write'].flatMap(direction => ['Sala', 'Taller', 'Taller'].map((node_name, index) => ({
  key: direction + index, direction, node_name, origin: index + 1, entry_id: 'temp', name: 'Temperatura',
  device_name: 'Sensor', unit: '°C',
})))
const directory = {
  accounts: [{ subject: 'person', username: 'operator', name: 'Ada' }],
  applications: [
    { oauth_client_id: 'interactive', subject: null, allow_writes: true },
    { oauth_client_id: 'reader', subject: null, allow_writes: false },
    { oauth_client_id: 'agent', subject: 'service', allow_writes: true },
  ],
}
const draft = { ...newMcpDraft('user', ' Laboratorio '), application: 'interactive', account: 'person' }

test('solo las integraciones externas de MQTT y MCP tienen página de accesos', () => {
  for (const service of ['mqtt', 'mcp']) assert.equal(accessIntegration('external-' + service)?.service, service)
  for (const page of [null, 'mqtt', 'bacnet', 'external-database', 'other']) assert.equal(accessIntegration(page), undefined)
})

test('la selección por lista conserva el otro sentido y los puntos fuera de la búsqueda', () => {
  for (const direction of ['read', 'write']) {
    const other = direction === 'read' ? 'write' : 'read'
    const selected = [other + '2', direction + '0', direction + '1']
    const visible = pointGroup(points, direction, selected, '  TALLER ')
    assert.equal(visible.count, 2)
    assert.equal(visible.partial, true)
    assert.equal(visible.all, false)
    const full = visible.toggle(true)
    assert.deepEqual(full, [...selected, direction + '2'])
    const group = pointGroup(points, direction, full, 'Taller')
    assert.ok(group.all && !group.partial)
    assert.deepEqual(group.toggle(true), full)
    assert.deepEqual(group.toggle(false), [other + '2', direction + '0'])
    assert.deepEqual(pointGroup(points, direction, full, '').toggle(false), [other + '2'])
    const empty = pointGroup(points, direction, full, 'sin resultados')
    assert.ok(!empty.all && !empty.partial)
    assert.deepEqual(empty.toggle(true), full)
    assert.deepEqual(empty.toggle(false), full)
  }
})

test('el límite de cada lista incluye selecciones ocultas y nunca se concede un subconjunto arbitrario', () => {
  const catalog = ['read', 'write'].flatMap(direction => Array.from({ length: 257 }, (_, i) =>
    ({ ...points[0], direction, key: direction + i, node_name: i === 0 ? 'Sala' : 'Taller' })))
  const all = pointGroup(catalog, 'read', [], '')
  assert.ok(all.tooMany)
  assert.deepEqual(all.toggle(true), [])
  assert.ok(pointGroup(catalog, 'read', ['read0'], 'Taller').tooMany)
  const reads = pointGroup(catalog, 'read', [], 'Taller').toggle(true)
  const both = pointGroup(catalog, 'write', reads, 'Taller').toggle(true)
  assert.equal(both.length, 512)
  const grant = pointGrant('Test', both, catalog)
  assert.equal(grant.read_points.length, 256)
  assert.equal(grant.write_points.length, 256)
  assert.equal(pointGrant('Test', [...both, 'read0'], catalog), null)
  assert.equal(pointGrant('Test', [...both, 'write0'], catalog), null)
})

test('el alta solo incluye claves únicas del catálogo, asignadas al sentido real', () => {
  for (const selected of [[], ['missing'], ['read0', 'read0'], ['read0', 'missing']]) {
    assert.equal(pointGrant('Test', selected, points), null)
    assert.equal(mcpGrant({ ...draft, selection: selected }, directory, points), null)
  }
  assert.equal(pointGrant(' ', ['write1'], points), null)
  assert.equal(pointGrant('a'.repeat(65), ['read0'], points), null)
  assert.deepEqual(pointGrant(' Solo escritura ', ['write1'], points), { name: 'Solo escritura', read_points: [], write_points: ['write1'] })
  assert.deepEqual(pointGrant(' Ambos ', ['write1', 'read0'], points), { name: 'Ambos', read_points: ['read0'], write_points: ['write1'] })
})

test('MQTT agrupa por nodo, conserva las rutas del Servidor y omite los puntos retirados', () => {
  const grant = { read_points: ['read0', 'read1', 'read2'], write_points: ['write0'],
    topics: {read0: {data: 'scada/data/sala/temp'}, read1: {data: 'scada/data/taller/temp'},
      read2: {data: 'scada/data/taller-3/temp'}, write0: {set: 'scada/set/sala/temp', result: 'scada/result/sala/temp'}} }
  const visible = mqttGroups(points, grant)
  assert.deepEqual(visible.nodes.map(group => group[0].origin), [1, 2, 3])
  assert.deepEqual(visible.writes, [points[3]])
  assert.equal(visible.missing, false)
  const removed = mqttGroups(points.slice(0, 3), grant)
  assert.deepEqual(removed.writes, [])
  assert.equal(removed.missing, true)
  const legacy = mqttGroups(points, { read_points: ['read0'], write_points: [],
    topics: {read0: {data: 'modulinkr/v1/ext_123/measurements/a'}} })
  assert.deepEqual(legacy.nodes, [[points[0]]])
  assert.equal(legacy.missing, false)
})

test('MCP exige una identidad vigente, separa al agente del usuario y no eleva los permisos de la aplicación', () => {
  const grant = changes => mcpGrant({ ...draft, selection: ['read1', 'write0'], ...changes }, directory, points)
  assert.deepEqual(mcpApplications(directory, 'agent').map(a => a.oauth_client_id), ['agent'])
  assert.deepEqual(grant({ history: true }), { name: 'Laboratorio', oauth_client_id: 'interactive', subject: 'person',
    read_points: ['read1'], write_points: ['write0'], allow_history: true })
  assert.equal(grant({ mode: 'agent', application: 'agent', account: 'person' }).subject, 'service')
  for (const changes of [{ mode: 'agent' }, { application: 'agent' }, { application: 'reader' },
    { application: 'unknown' }, { account: 'unknown' }, { history: true, selection: ['write1'] }]) {
    assert.equal(grant(changes), null)
  }
  assert.ok(grant({ selection: ['write0'] }))
  assert.ok(grant({ application: 'reader', selection: ['read2'], history: true }))
  assert.deepEqual(newMcpDraft('agent', 'A'), { mode: 'agent', name: 'A', application: '', account: '', history: false, selection: [] })
})
