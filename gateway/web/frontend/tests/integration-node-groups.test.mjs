import assert from 'node:assert/strict'
import test from 'node:test'
import { mqttGroups, pointGrant, pointGroup, pointLabel } from '../src/review/integration-model.ts'
import { mcpGrant, newMcpDraft } from '../src/review/mcp-model.ts'

const points = ['read', 'write'].flatMap(direction => [1, 2, 1, 3].map((origin, i) => ({
  key: direction + i, direction, origin, node_name: origin === 3 ? '  ' : 'Planta Norte',
  name: (direction === 'read' ? 'Temp.' : 'SP') + (i + 1), device_name: 'PT-100', unit: '°C', entry_id: 'T' + (100 + i),
})))

test('los nodos se distinguen por número y conservan el orden del catálogo en cada lista', () => {
  for (const direction of ['read', 'write']) {
    const { nodes } = pointGroup(points, direction, ['read0', 'write1', 'read2'], '')
    assert.deepEqual(nodes.map(n => n.title), ['Planta Norte · Nodo 1', 'Planta Norte · Nodo 2', 'Nodo 3'])
    assert.deepEqual(nodes.map(n => n.total), [2, 1, 1])
    assert.deepEqual(nodes.map(n => n.selected), direction === 'read' ? [2, 0, 0] : [0, 1, 0])
    assert.deepEqual(nodes.map(n => n.rows.map(p => p.key)), [[direction + 0, direction + 2], [direction + 1], [direction + 3]])
  }
  assert.equal(pointLabel(points[0]), 'Nodo 1 · Planta Norte · PT-100 · Temp.1 · °C · T100')
})

test('la búsqueda acota las filas y conserva el recuento completo de cada nodo', () => {
  const prior = ['read0', 'write1']
  const result = pointGroup(points, 'read', prior, ' t102 ')
  assert.deepEqual(result.nodes, [{origin: 1, title: 'Planta Norte · Nodo 1', selected: 1, total: 2, rows: [points[2]]}])
  assert.equal(result.count, 1)
  assert.equal(result.partial, false)
  const selected = result.toggle(true)
  assert.deepEqual(pointGroup(points, 'read', selected, 'T102').toggle(false), prior)
  assert.deepEqual(pointGroup(points, 'read', selected, 'T999').nodes, [])
  assert.deepEqual(pointGroup(points, 'read', selected, '').nodes.map(n => n.selected), [2, 0, 0])
  assert.deepEqual(pointGroup(points, 'write', selected, 'Nodo 2').nodes.map(n => n.selected), [1])
  assert.deepEqual(pointGroup([], 'write', [], '').nodes, [])
})

test('la selección por nodo conserva los temas de MQTT y respeta las aplicaciones MCP de solo lectura', () => {
  const reads = pointGroup(points, 'read', [], 'Nodo 1').toggle(true)
  const both = pointGroup(points, 'write', reads, 'Nodo 2').toggle(true)
  const client = pointGrant('Planta Norte', both, points)
  assert.deepEqual(client, {name: 'Planta Norte', read_points: ['read0', 'read2'], write_points: ['write1']})
  const topics = {read0: {data: '1/T100'}, read2: {data: '1/T102'}, write1: {set: '2/T101/set', result: '2/T101/result'}}
  assert.deepEqual(mqttGroups(points, {...client, topics}), {nodes: [[points[0], points[2]]], writes: [points[5]], missing: false})
  const directory = {accounts: [{subject: 'demo'}], applications: [{oauth_client_id: 'sample', subject: null, allow_writes: false}]}
  const draft = {...newMcpDraft('user', 'Planta Norte'), application: 'sample', account: 'demo'}
  assert.equal(mcpGrant({...draft, selection: both}, directory, points), null)
  assert.deepEqual(mcpGrant({...draft, selection: reads}, directory, points).read_points, reads)
})
