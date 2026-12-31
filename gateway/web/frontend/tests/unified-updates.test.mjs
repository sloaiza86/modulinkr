import assert from 'node:assert/strict'
import test from 'node:test'
import { updateDestination, campaignProgress } from '../src/lib/update-view.ts'
import { settingsAccess } from '../src/review/settings-access.ts'
import { settingsDestinationPath } from '../src/lib/workspace-api.ts'
import { readFileSync } from 'node:fs'

const full = { read: true, nodes: true, radio: true }
const id = 'a'.repeat(32)
const legacy = page => new URL(settingsDestinationPath(page), 'https://example.test').search
test('los avisos antiguos y los enlaces de Actualizaciones abren la vía y el registro originales', () => {
  assert.deepEqual(updateDestination(legacy('firmware:' + id), full), { tab: 'history', campaign: id })
  assert.deepEqual(updateDestination(legacy('firmware:campaign:' + id), full), { tab: 'history', attempt: id })
  assert.deepEqual(updateDestination(legacy('firmware:usb:' + id), full), { tab: 'usb', attempt: id })
  assert.deepEqual(updateDestination(legacy('firmware'), full), { tab: 'history' })
  for (const tab of ['mesh', 'usb', 'radio', 'history']) {
    assert.deepEqual(updateDestination('?section=updates&tab=' + tab, full), { tab })
  }
  assert.equal(updateDestination('?section=updates&campaign=invalid', full), null)
})

test('la instalación de nodos sin acceso al Servidor mantiene USB y respeta los permisos de lectura y radio', () => {
  const profile = (...permissions) => settingsAccess({canManage:false, permissions})
  assert.equal(profile('firmware.install').canOpen('updates'), true)
  assert.equal(profile().canOpen('updates'), false)
  assert.equal(profile('readings.view').canOpen('updates'), true)
  assert.equal(updateDestination(legacy('firmware:' + id), { ...full, nodes: false }), null)
  assert.deepEqual(updateDestination(legacy('firmware:' + id), { ...full, read: false }), { tab: 'usb' })
  assert.equal(updateDestination('?section=updates&tab=radio', { ...full, radio: false }), null)
})

test('solo el arranque confirmado cuenta para el progreso por red', () => {
  const targets = ['confirmed', 'waiting_connection', 'installing', 'verified'].map(state => ({state}))
  const item = { state:'scheduled', targets, schedule:{active_window:{}} }
  assert.deepEqual(campaignProgress(item), {done:1, total:4, waiting:1, percent:25, active:true, running:true})
  assert.equal(campaignProgress({...item, state:'paused'}).running, false)
  assert.equal(campaignProgress({...item, schedule:{}}).running, false)
  assert.equal(campaignProgress({...item, state:'expired'}).active, false)
  assert.equal(campaignProgress({...item, targets:[]}).percent, 0)
})

test('los avisos USB y el recuento están presentes en los siete idiomas', () => {
  for (const locale of ['es','ca','ca-valencia','eu','en','gl','oc-aranes']) {
    const es = locale === 'es'
    const path = es ? 'review/updates-copy.es.json' : 'locales/workspace/' + locale + '.json'
    const catalog = JSON.parse(readFileSync(new URL('../src/' + path, import.meta.url), 'utf8'))
    const text = es ? catalog : catalog['updates-copy']
    assert.ok(text.beforeUsb.includes('USB') && text.duringUsb.includes('USB'))
    assert.notEqual(text.beforeUsb, text.duringUsb)
    assert.deepEqual(text.confirmedCount.match(/\{\w+\}/g).sort(), ['{done}', '{total}'])
    assert.match(text.useNetwork, /\{network\}/)
  }
})
