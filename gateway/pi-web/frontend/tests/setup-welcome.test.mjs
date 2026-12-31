import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { Script } from 'node:vm'
import { themePreference, resolvedTheme } from '../src/lib/appearance.ts'
import { languages } from '../src/lib/locale.ts'
import { frameBounds, logoPoint, orientation } from '../src/setup/welcome-geometry.ts'

const json = file => JSON.parse(readFileSync(new URL('../src/' + file, import.meta.url), 'utf8'))
const timeline = json('assets/welcome/sevilla-v4-timeline.json')

test('el primer arranque sigue el sistema y conserva las preferencias expresas del navegador', t => {
  const storage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  const media = Object.getOwnPropertyDescriptor(globalThis, 'matchMedia')
  t.after(() => {
    if (storage) Object.defineProperty(globalThis, 'localStorage', storage)
    else delete globalThis.localStorage
    if (media) Object.defineProperty(globalThis, 'matchMedia', media)
    else delete globalThis.matchMedia
  })
  const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8')
  const boot = new Script(html.match(/<script id="startup-theme">([\s\S]*?)<\/script>/)[1])
  let dark = true, saved = null
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: {
    getItem(key) {
      if (saved === false) throw new Error('storage_unavailable')
      return key === 'modulinkr-theme' ? saved : null
    },
  } })
  globalThis.matchMedia = query => ({ matches: dark && query === '(prefers-color-scheme: dark)' })
  for (const value of [null, 'system', 'unknown', false, 'light', 'dark']) {
    saved = value
    const expected = value === 'light' || value === 'dark' ? value : 'system'
    assert.equal(themePreference(), expected)
    for (dark of [true, false]) {
      const mode = expected === 'system' ? (dark ? 'dark' : 'light') : expected
      assert.equal(resolvedTheme(), mode)
      const root = { style: {}, dataset: {}, classList: { toggle(name, on) { root[name] = on } } }
      boot.runInNewContext({ document: { documentElement: root }, localStorage, matchMedia })
      assert.equal(root.dark, mode === 'dark')
      assert.equal(root.style.colorScheme, mode)
      assert.equal(root.dataset.theme, mode)
    }
  }
})

test('la proyección coincide con el centro del isotipo en una cabecera estrecha y en el acceso', () => {
  const header = logoPoint({ x: 16, y: 4, width: 147.1, height: 56 })
  const access = logoPoint({ x: 300, y: 60, width: 294.2, height: 51.2 })
  assert.ok(Math.abs(header.x - 28.8) < 0.001)
  assert.ok(Math.abs(header.y - 32) < 0.001)
  assert.ok(Math.abs(access.x - 325.6) < 0.001)
  assert.ok(Math.abs(access.y - 85.6) < 0.001)
})

test('la presentación mantiene la proporción y usa las coordenadas del encuadre activo', () => {
  for (const [width, height] of [[320, 568], [390, 844], [844, 390], [918, 744], [1420, 900], [2560, 1440]]) {
    const selected = orientation(width, height)
    const track = timeline.layouts[selected]
    const frame = frameBounds(width, height, track)
    assert.equal(frame.vertical, width < height)
    assert.ok(Math.abs(frame.width / frame.height - track.width / track.height) < 1e-6)
    assert.ok(Math.abs(frame.x * 2 + frame.width - width) < 1e-6)
    assert.ok(Math.abs(frame.y * 2 + frame.height - height) < 1e-6)
    assert.equal(track.readings.length, timeline.measurements.length)
    for (const [i, cue] of timeline.measurements.entries()) {
      assert.ok(track.readings[i].length >= cue.until - cue.from)
      assert.ok(cue.until / timeline.fps < timeline.release)
      assert.ok(track.readings[i].every(point => point.length >= 2 && point.every(Number.isFinite)))
    }
  }
})

test('el instalador y Acerca de disponen de la licencia, los créditos y las guías en cada idioma', () => {
  const source = file => readFileSync(new URL('../../../../' + file, import.meta.url), 'utf8')
  const identity = json('locales/project.json')
  const keys = Object.keys(json('locales/setup.es.json').license).sort()
  const labels = Object.keys(json('review/admin-copy.es.json').about).sort()
  assert.match(source('LICENSE'), /GNU AFFERO GENERAL PUBLIC LICENSE/)
  for (const name of ['firmware', 'frontend', 'python', 'platform', 'keycloak']) {
    assert.ok(source('licensing/' + name + '-notices.txt').trim().length > 0)
    assert.ok(keys.includes(name))
  }
  for (const locale of languages) {
    const setup = json('locales/setup.' + locale + '.json')
    const admin = locale === 'es' ? json('review/admin-copy.es.json') : json('locales/workspace/' + locale + '.json')['admin-copy']
    assert.deepEqual(Object.keys(setup.license).sort(), keys, locale)
    assert.deepEqual(Object.keys(admin.about).sort(), labels, locale)
    assert.equal(admin.pages.at(-1).id, 'about')
    assert.equal(admin.about.made.split('{heart}').length, 2)
    for (const [id, person] of Object.entries(identity.supervisors)) {
      assert.equal(admin.about.thanks.split('{' + id + '}').length, 2, locale)
      assert.equal(new URL(person.profile).origin, 'https://investigacion.us.es')
    }
    const prefix = locale === 'en' ? '' : 'licensing/translations/' + locale + '/'
    for (const file of ['LICENSING.md', 'THIRD_PARTY_NOTICES.md']) {
      const document = source(prefix + file)
      assert.match(document, /^## /m)
      if (prefix) assert.notEqual(document, source(file))
    }
  }
})

test('cada idioma identifica el producto, las cinco lecturas y los mismos controles al llegar al acceso', () => {
  for (const locale of languages) {
    const setup = json('locales/setup.' + locale + '.json')
    const ui = locale === 'es' ? json('locales/es.json') : json('locales/workspace/' + locale + '.json').messages
    assert.match(setup.license.title, /ModuLinkr/)
    assert.match(setup.flowReview.modulinkrReady, /ModuLinkr/)
    assert.ok(ui.network.firstNode.trim())
    assert.ok(setup.help.trim(), locale)
    assert.equal(setup.help, ui.network.help, locale)
    assert.ok(setup.welcome.skip.trim())
    assert.deepEqual(Object.keys(setup.welcome.readings).sort(), timeline.measurements.map(m => m.id).sort())
    for (const key of ['title','username','password','submit','certificate','certificateHelp']) {
      assert.equal(setup.flowReview.login[key], ui.login[key], locale + '.' + key)
    }
  }
})
