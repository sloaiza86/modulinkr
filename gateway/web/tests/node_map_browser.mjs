// Se mide el encuadre con dos referencias geográficas fijas y una base cartográfica simulada.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFile } from 'node:fs/promises'
import { extname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const dist = process.env.MODULINKR_TEST_VIEWER_DIST || fileURLToPath(new URL('../frontend/dist/', import.meta.url))
const asset = path => readFile(join(dist, path))
const engines = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright')
const engine = process.env.PORTAL_BROWSER || 'chromium'
const browser = await engines[engine].launch({ executablePath: engine === 'chromium' ? process.env.CHROMIUM_PATH : process.env.WEBKIT_PATH })
const origin = 'https://gui.invalid'
const types = { '.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.woff2': 'font/woff2', '.webp': 'image/webp' }

async function check(width, height, colorScheme) {
  const page = await browser.newPage({ viewport: { width, height }, hasTouch: width < 600, colorScheme,
    reducedMotion: width < 600 ? 'reduce' : 'no-preference', serviceWorkers: 'block' })
  page.setDefaultTimeout(10500)
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  let refresh = 0
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), path = url.pathname
    if (url.href === 'https://tiles.openfreemap.org/styles/liberty') {
      return route.fulfill({ headers: { 'Access-Control-Allow-Origin': origin }, json: {
        version: 8, sources: {}, layers: [{ id: 'plain', type: 'background', paint: { 'background-color': '#cde4e4' } }],
      } })
    }
    if (url.origin !== origin) return route.abort()
    if (path === '/') return route.fulfill({ contentType: 'text/html', body: await asset('/index.html') })
    if (path.startsWith('/assets/')) return route.fulfill({ contentType: types[extname(path)] || 'application/octet-stream', body: await asset(path) })
    if (path.startsWith('/auth/')) return route.fulfill({ json: { step: 'authenticated' } })
    if (path === '/api/identity/me') return route.fulfill({ json: { actorId: 'local', permissions: ['readings.view'] } })
    if (path === '/api/locations') {
      refresh++
      const nodes = [[-3.75,40.50], [-3.65,40.35]].map(([longitude, latitude], i) => ({
        node_id: i + 1, device_uid: 'local-' + i, status: 'fixed', longitude, latitude, name: i ? 'Sur' : 'Norte ' + refresh,
      }))
      return route.fulfill({ json: { nodes } })
    }
    if (path.startsWith('/api/')) return route.fulfill({ json: { nodes: [], edges: [], events: [], active: [], lines: [], interfaces: [] } })
    return route.fulfill({ status: 404 })
  })
  try {
    await page.goto(origin + '/?screen=locations')
    const map = page.locator('.scene32')
    const pin = id => map.locator('button[data-unitid="' + id + '"]')
    const click = control => width < 600 ? control.tap() : control.click()
    const button = name => map.getByRole('button', { name, exact: true })
    const card = map.locator('.anchored36[data-ready=true] .info32')
    const capture = async step => {
      if (process.argv[2]) await page.screenshot({ path: join(process.argv[2], engine + '-' + width + '-' + step + '.png') })
    }
    const nextUpdate = () => pin(1).and(page.locator('[aria-label^="Norte ' + (refresh + 1) + ' "]')).waitFor()
    async function positions() {
      // Se espera a que el observador de tamaño y MapLibre hayan actualizado los marcadores.
      return map.evaluate(async area => {
        for (let i = 0; i < 3; i++) await new Promise(requestAnimationFrame)
        const box = area.querySelector('canvas').getBoundingClientRect()
        return [1, 2].map(id => {
          const marker = area.querySelector('[data-unitid="' + id + '"]').closest('.maplibregl-marker')
          const rect = marker.getBoundingClientRect()
          return [Math.round(rect.x - box.x), Math.round(rect.y - box.y)]
        })
      })
    }
    await pin(1).waitFor()
    await pin(2).waitFor()
    await page.evaluate(() => document.fonts.ready)
    const initial = await positions()
    await click(button('Alejar mapa'))
    const chosen = await positions()
    const span = points => points[1][1] - points[0][1]
    assert.ok(span(initial) > 100 && Math.abs(2 * span(chosen) - span(initial)) <= 2)
    await nextUpdate()
    const after = await positions()
    console.log({ engine, width, initial, chosen, after })
    await capture('zoom')
    assert.deepEqual(after, chosen)

    const canvas = await map.locator('canvas').boundingBox()
    const x = canvas.x + canvas.width * 0.3, y = canvas.y + canvas.height * 0.5
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x + 32, y + 18, { steps: 6 })
    await page.waitForTimeout(200)
    await page.mouse.up()
    const moved = await positions()
    assert.ok(moved[0][0] > chosen[0][0] + 20)
    await nextUpdate()
    assert.deepEqual(await positions(), moved)

    await click(pin(1))
    await card.waitFor()
    await nextUpdate()
    assert.equal(await card.getAttribute('aria-label'), 'Norte ' + refresh)
    assert.deepEqual(await positions(), moved)
    await capture('card')
    await page.keyboard.press('Escape')
    await card.waitFor({ state: 'hidden' })
    assert.deepEqual(await positions(), moved)

    await click(map.locator('[data-slot=combobox-trigger]'))
    const search = page.locator('[data-slot=combobox-content] input')
    const south = page.getByRole('option').filter({ hasText: 'Sur' })
    if (width < 600) {
      await south.tap()
    } else {
      await search.fill('Sur')
      await south.waitFor()
      await search.press('Enter')
    }
    await search.waitFor({ state: 'hidden' })
    await card.waitFor()
    assert.equal(await card.getAttribute('aria-label'), 'Sur')
    await page.waitForFunction(() => {
      const area = document.querySelector('.scene32 canvas').getBoundingClientRect()
      const pin = document.querySelector('[data-unitid="2"]').closest('.maplibregl-marker').getBoundingClientRect()
      return Math.abs(pin.y + pin.height / 2 - area.y - area.height / 2) < 100
    })
    assert.ok(span(await positions()) > span(initial))
    await click(button('Mostrar todos'))
    await card.waitFor({ state: 'hidden' })
    await page.waitForFunction(expected => {
      const box = document.querySelector('.scene32 canvas').getBoundingClientRect()
      const pin = document.querySelector('[data-unitid="1"]').closest('.maplibregl-marker').getBoundingClientRect()
      return Math.round(pin.y - box.y) === expected
    }, initial[0][1])
    assert.deepEqual(await positions(), initial)
    assert.deepEqual(errors, [])
    console.log({ engine, width, moved, refresh })
  } finally { await page.close() }
}

try {
  await Promise.all([check(1280, 800, 'light'), check(390, 844, 'dark')])
} finally { await browser.close() }
