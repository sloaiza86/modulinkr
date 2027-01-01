import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { Script } from 'node:vm'
import test from 'node:test'
import { saveStylePreference, originalStyle, validStyleOption } from '../src/lib/appearance.ts'

const palettes = JSON.parse(readFileSync(new URL('../src/review/palette-ramps.json', import.meta.url), 'utf8'))
const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8')
const startup = new Script(html.match(/<script id="startup-theme">([\s\S]*?)<\/script>/)[1])

function browser(t, storage) {
  const values = { localStorage: storage, window: new EventTarget() }
  for (const [name, value] of Object.entries(values)) {
    const original = Object.getOwnPropertyDescriptor(globalThis, name)
    Object.defineProperty(globalThis, name, { value, configurable: true })
    t.after(() => {
      if (original) Object.defineProperty(globalThis, name, original)
      else Reflect.deleteProperty(globalThis, name)
    })
  }
}

function boot(storage) {
  const root = { dataset: {}, style: {}, classList: { toggle() {} } }
  startup.runInNewContext({ document: { documentElement: root }, localStorage: storage, matchMedia: () => ({ matches: false }) })
  return root.dataset
}

test('El arranque retira solo la variante anterior y conserva las demás preferencias', t => {
  const data = new Map([['modulinkr-theme', 'dark'], ['modulinkr-language', 'eu']])
  const storage = { getItem: key => data.get(key) ?? null, setItem: (key, value) => data.set(key, value), removeItem: key => data.delete(key) }
  browser(t, storage)
  let changed = 0
  window.addEventListener('modulinkr:appearance', () => changed++)
  assert.equal(saveStylePreference({ ...originalStyle, accent: 'titanium', density: 'compact' }), true)
  for (const variant of [undefined, 'previous', 'current']) {
    if (variant) data.set('modulinkr-interface', variant)
    assert.deepEqual(boot(storage), { theme: 'dark' })
    assert.equal(data.has('modulinkr-interface'), false)
    assert.equal(data.get('modulinkr-style'), 'geist:titanium:standard:compact')
    assert.equal(data.get('modulinkr-language'), 'eu')
  }
  assert.equal(changed, 1)
})

test('Sin almacenamiento se abre el visor y se informa del fallo al guardar', t => {
  const fail = () => { throw new Error('storage_unavailable') }
  const storage = { getItem: fail, setItem: fail, removeItem: fail }
  browser(t, storage)
  assert.deepEqual(boot(storage), { theme: 'light' })
  assert.equal(saveStylePreference(originalStyle), false)
})

test('Las cinco paletas tienen muestras válidas y las traducciones comparten las mismas claves', () => {
  assert.deepEqual(Object.keys(palettes), ['default', 'graphite', 'steel', 'coal', 'titanium'])
  for (const [key, shades] of Object.entries(palettes)) {
    assert.equal(validStyleOption('accent', key), true)
    assert.equal(new Set(shades).size, 5)
    for (const shade of shades) assert.match(shade, /^#[0-9A-F]{6}$/i)
  }
  const catalog = locale => JSON.parse(readFileSync(new URL('../src/locales/interface.' + locale + '.json', import.meta.url), 'utf8'))
  const spanish = catalog('es')
  function compare(source, target, key) {
    if (typeof source === 'string') {
      assert.equal(typeof target, 'string', key)
      assert.ok(target.trim(), key)
      assert.deepEqual((target.match(/\{[\w]+\}/g) ?? []).sort(), (source.match(/\{[\w]+\}/g) ?? []).sort(), key)
      return
    }
    assert.ok(source && target && typeof target === 'object', key)
    assert.equal(Array.isArray(target), Array.isArray(source), key)
    assert.deepEqual(Object.keys(target).sort(), Object.keys(source).sort(), key)
    for (const name of Object.keys(source)) compare(source[name], target[name], key + '.' + name)
  }
  for (const locale of ['en', 'ca', 'eu', 'gl', 'ca-valencia', 'oc-aranes']) {
    compare(spanish, catalog(locale), locale)
  }
})
