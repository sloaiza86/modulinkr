import test from 'node:test'
import assert from 'node:assert/strict'
import { syncErrorToasts } from '../src/lib/modbus-notices.ts'

function fixture() {
  const current = new Map(), added = [], closed = []
  const manager = { add(options) { const id = String(added.length + 1); added.push({ id, ...options }); return id }, close(id) { closed.push(id) } }
  return { current, added, closed, manager }
}
test('repeated typing and polling of the same error produce only one toast', () => {
  const f = fixture()
  for (let i = 0; i < 10; i++) syncErrorToasts(f.current, { validation: 'Invalid quantity' }, f.manager)
  assert.deepEqual(f.added, [{ id: '1', type: 'error', title: 'Invalid quantity' }])
  assert.deepEqual(f.closed, [])
})
test('correcting an error closes its toast and a later recurrence may notify again', () => {
  const f = fixture()
  syncErrorToasts(f.current, { validation: 'Invalid quantity' }, f.manager)
  syncErrorToasts(f.current, { validation: null }, f.manager)
  assert.deepEqual(f.closed, ['1'])
  assert.equal(f.current.size, 0)
  syncErrorToasts(f.current, { validation: 'Invalid quantity' }, f.manager)
  assert.equal(f.added.length, 2)
})
test('replacing one condition and leaving the screen close only owned notices', () => {
  const f = fixture()
  syncErrorToasts(f.current, { validation: 'Invalid quantity', availability: 'Unavailable' }, f.manager)
  syncErrorToasts(f.current, { validation: 'Invalid value', availability: 'Unavailable' }, f.manager)
  assert.deepEqual(f.closed, ['1'])
  assert.equal(f.added.length, 3)
  syncErrorToasts(f.current, {}, f.manager)
  assert.deepEqual(f.closed, ['1', '3', '2'])
  assert.equal(f.current.size, 0)
})
