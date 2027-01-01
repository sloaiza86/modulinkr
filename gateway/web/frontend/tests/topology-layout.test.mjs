import assert from 'node:assert/strict'
import test from 'node:test'
import { topologyPositions } from '../src/lib/topology-layout.ts'

test('la distribución inicial es estable ante reordenaciones y separa las ramas de Gateway y nube', () => {
  const nodes = [{id:255,role:'gateway'}, {id:'cellular',role:'cellular'}, {id:7,role:'node'}, {id:23,role:'supernode'}, {id:41,role:'node'}]
  const edges = [{from:7,to:255,online:true}, {from:23,to:'cellular',online:true}, {from:41,to:23,online:true}]
  const positions = topologyPositions({nodes,edges})
  assert.deepEqual(topologyPositions({nodes:[...nodes].reverse(),edges}), positions)
  assert.ok(positions['7'].x < 0)
  assert.ok(positions['23'].x > 0)
  assert.ok(positions['41'].x > 0)
  assert.equal(new Set(Object.values(positions).map(p => `${p.x}:${p.y}`)).size, nodes.length)
})
test('una ruta circular o un nodo aislado conserva una posición finita sin bloquear el mapa', () => {
  const positions = topologyPositions({nodes:[{id:7,role:'node'},{id:8,role:'node'},{id:9,role:'node'}],edges:[{from:7,to:8,online:true},{from:8,to:7,online:true}]})
  assert.equal(Object.keys(positions).length,3)
  assert.ok(Object.values(positions).every(p => Number.isFinite(p.x) && Number.isFinite(p.y)))
})
