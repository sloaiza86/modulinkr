import test from 'node:test'
import assert from 'node:assert/strict'
import { notificationNodeTarget } from '../src/lib/notification-target.ts'
test('el aviso de datos abre Resumen del nodo identificado y no Gateway', () => {
  assert.deepEqual(notificationNodeTarget('node.7.data',[{node_id:7,name:'Sensor ambiental'}],'Nodo {id}'),{origin:7,name:'Sensor ambiental',tab:'summary'})
})
test('desconexión y Modbus abren Diagnóstico; sin catálogo se conserva el identificador', () => {
  for (const key of ['node.7.offline','node.7.modbus']) assert.deepEqual(notificationNodeTarget(key,[],'Nodo {id}'),{origin:7,name:'Nodo 7',tab:'diagnostics'})
  for (const key of ['cloud.database','node.0.data','node.255.data','node.x.data']) assert.equal(notificationNodeTarget(key,[],'Nodo {id}'),null)
})
