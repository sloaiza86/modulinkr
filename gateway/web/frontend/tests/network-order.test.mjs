import assert from 'node:assert/strict'
import test from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { useNetworkOrder } from '../src/hooks/use-network-order.ts'

function initialOrder(fleet, saved, deployment = 'factory') {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  const keys = []
  const storage = {
    getItem(key) {
      keys.push(key)
      if (saved instanceof Error) throw saved
      return saved
    },
  }
  function ReadLayout() {
    const { positions, order, editing } = useNetworkOrder(deployment, fleet)
    return JSON.stringify([positions, order, editing])
  }
  try {
    Object.defineProperty(globalThis, 'localStorage', { value: storage, configurable: true })
    const [positions, order, editing] = JSON.parse(renderToStaticMarkup(createElement(ReadLayout)))
    assert.deepEqual(keys, ['modulinkr.network-order.' + deployment])
    return { positions, order, editing }
  } finally {
    if (descriptor) Object.defineProperty(globalThis, 'localStorage', descriptor)
    else delete globalThis.localStorage
  }
}

const nodes = ['node-7', 'node-23', 'node-241'].map(id => ({ id }))

test('el resumen recupera el orden de cada instalación sin duplicar ni ocultar nodos', () => {
  const saved = ['node-23', 'node-23', 'node-2', 'server', null, 'gateway']
  const view = initialOrder(nodes, JSON.stringify(saved), 'laboratory')
  assert.deepEqual(view.positions, [1, 0])
  assert.deepEqual(view.order, [1, 0, 2])
  assert.equal(view.editing, false)
})

test('la posición sigue a la identidad del nodo cuando cambia de número', () => {
  const saved = JSON.stringify(['uid-river', 'uid-garden', 'node-7'])
  const fleet = [
    { id: 'node-7', deviceUid: 'garden' },
    { id: 'node-13', deviceUid: 'river' },
    { id: 'node-21', deviceUid: 'north' },
  ]
  assert.deepEqual(initialOrder(fleet, saved).order, [1, 0, 2])
})

test('un nodo nuevo con el mismo número no hereda la posición del anterior', () => {
  const saved = JSON.stringify(['uid-previous', 'uid-north'])
  const fleet = [{ id: 'node-7', deviceUid: 'garden' }, { id: 'node-12', deviceUid: 'north' }]
  assert.deepEqual(initialOrder(fleet, saved).order, [1, 0])
})

test('una instalación vacía conserva el Gateway y el Servidor', () => {
  const view = initialOrder([], JSON.stringify(['node-7', 'server']))
  assert.deepEqual(view.positions, [1, 0])
  assert.deepEqual(view.order, [])
})

test('sin preferencias válidas se mantiene el orden de la red', () => {
  for (const saved of [null, '[]', '{}', 'invalid', '[null,5,false]', new Error('storage')]) {
    const view = initialOrder(nodes, saved)
    assert.deepEqual(view.positions, [0, 1])
    assert.deepEqual(view.order, [0, 1, 2])
  }
})
