import test from 'node:test'
import assert from 'node:assert/strict'
import { notificationText } from '../src/lib/notification-copy.ts'
import { mergeNotificationEvents, notificationPagePath, notificationTimelines, updateNotificationArchive } from '../src/lib/notification-pages.ts'

test('la evolución ordena los avisos del mismo episodio sin modificar el orden de la bandeja', () => {
  const events = [
    {episode:'a',at:10,title:'Resuelta · sin pérdida'},
    {episode:'b',at:9,title:'Otra incidencia'},
    {episode:'a',at:5,title:'Abierta'},
    {episode:'',at:4,title:'Sin episodio'},
  ]
  const timelines = notificationTimelines(events, event => event.title)
  assert.deepEqual(timelines.get('a'), [{at:5,message:'Abierta'},{at:10,message:'Resuelta · sin pérdida'}])
  assert.equal(timelines.get('b').length,1)
  assert.equal(timelines.has(''),false)
  assert.deepEqual(events.map(item=>item.at),[10,9,5,4])
})

test('una retirada en otra sesión invalida las páginas anteriores aunque lleguen nuevos avisos', () => {
  const first = [{ id: 'a', at: 1 }, { id: 'b', at: 2 }]
  const fresh = [{ id: 'c', at: 3 }]
  const page = { events: fresh, event_count: 3, inbox_revision: '2' }
  assert.deepEqual(updateNotificationArchive(first, '1', page), fresh)
  assert.deepEqual(updateNotificationArchive(first, '2', { ...page, event_count: 1 }), fresh)
  assert.deepEqual(updateNotificationArchive(first, '2', page).map(event => event.id), ['c', 'b', 'a'])
})

test('el texto del registro se conserva si faltan el mensaje o los datos para traducirlo', () => {
  for (const message of [undefined, {code: 'unknown', values: {}}, {code: 'queueDetail', values: {pending: 2}}]) {
    assert.equal(notificationText(message, 'Registro'), 'Registro')
  }
  assert.equal(notificationText({code: 'stale', values: {name: 'Sala {name}'}}, ''), 'Sala {name} tiene datos desactualizados')
})

test('tres páginas mantienen el límite que admite la API', () => {
  for (const offset of [0, 50, 100, 150]) {
    const params = new URL(notificationPagePath(offset), 'https://example.test').searchParams
    assert.equal(params.get('limit'), '50')
    assert.equal(Number(params.get('offset')), offset)
  }
})

test('una nueva primera página no pierde los eventos desplazados ni duplica ids', () => {
  const initial = Array.from({ length: 100 }, (_, index) => ({ id: String(100 - index), at: 100 - index, read: false }))
  const fresh = [{ id: '101', at: 101, read: false }, ...initial.slice(0, 49)]
  const merged = mergeNotificationEvents(initial, fresh)
  assert.equal(merged.length, 101)
  assert.deepEqual(merged.map(event => event.at), Array.from({ length: 101 }, (_, index) => 101 - index))
  assert.equal(new URL(notificationPagePath(merged.length), 'https://example.test').searchParams.get('offset'), '101')
})

test('una revisión recibida del servidor sustituye el estado anterior del mismo evento', () => {
  assert.deepEqual(mergeNotificationEvents([{ id: 'a', at: 1, read: false }], [{ id: 'a', at: 1, read: true }]), [{ id: 'a', at: 1, read: true }])
})
