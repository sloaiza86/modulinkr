// Se ejecuta contra gui_v2_workspace_fixture.py. El catálogo y las dos series son sintéticos.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const port = process.argv[2]
assert.match(port, /^\d{4,5}$/)
const origin = 'http://127.0.0.1:' + port
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH })
const owners = ['Otro', 'Sensor']
const catalog = owners.map((name, index) => ({
  node_id: 1, name, previous: index === 1,
  channels: [{
    channel_id: index ? 3 : 5, channel_ids: index ? [3, 1] : [5], read_id: 'temp',
    name: 'Temperatura', unit: 'C', device: 0, device_name: 'Modbus 1', previous: index === 1,
  }],
}))

async function run(width) {
  const page = await browser.newPage({ viewport: { width, height: 900 }, locale: 'es-ES', reducedMotion: 'reduce' })
  const failures = []
  page.on('pageerror', error => failures.push(error.message))
  page.setDefaultTimeout(7500)
  await page.routeWebSocket('**/*', socket => socket.close())
  await page.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) return route.abort()
    if (url.pathname === '/api/datos/nodos' && url.searchParams.get('incluir_anteriores') === 'true') {
      if (url.searchParams.get('unificar') !== 'true') failures.push('unificar')
      return route.fulfill({ json: catalog })
    }
    if (url.pathname === '/api/datos/series') {
      const channels = url.searchParams.get('channels').split(',').map(Number)
      const series = channels.map(channel_id => ({
        channel_id, node_id: 1, points: channel_id === 5 ? [[1030, 80]] : [[1010, 21], [1020, 22]],
      }))
      return route.fulfill({ json: { series } })
    }
    return route.continue()
  })
  try {
    await page.goto(origin + '/?screen=visualization&start=600000&end=4200000')
    const picker = page.locator('.filters34:visible,.sheet34:visible')
    if (width === 320) await page.locator('.tools34 .open34').click()
    for (const owner of owners) {
      const group = picker.getByRole('button', { name: owner, exact: true })
      await group.waitFor()
      assert.equal((await group.innerText()).trim(), owner)
      if (await group.getAttribute('aria-expanded') !== 'true') await group.click()
      const box = picker.getByRole('checkbox', { name: owner + ' · Modbus 1 · Medidas Temperatura °C', exact: true })
      await box.press('Space')
      assert.ok(await box.isChecked())
    }
    await picker.getByRole('button', { name: 'Por nombre' }).click()
    for (const owner of owners) {
      const box = picker.getByRole('checkbox', { name: 'Temperatura · Modbus 1 · Medidas ' + owner + ' °C', exact: true })
      await box.waitFor()
      assert.ok(await box.isChecked())
    }
    if (width === 320) await picker.getByRole('button', { name: 'Listo' }).click()
    const rows = page.locator('[data-legend-device]')
    await rows.nth(1).waitFor()
    assert.deepEqual((await rows.allInnerTexts()).map(text => text.split('\n')[0]), owners)
    const buttons = owners.map(owner => rows.getByRole('button', { name: owner + ' · Modbus 1 · Temperatura', exact: true }))
    await buttons[1].press('Space')
    assert.deepEqual(await Promise.all(buttons.map(button => button.getAttribute('aria-pressed'))), ['true', 'false'])
    const [request] = await Promise.all([
      page.waitForRequest(origin + '/api/datos/csv?*'),
      page.locator('.download34').click(),
    ])
    assert.equal(new URL(request.url()).searchParams.get('channels'), '5,3')
    // El enlace por número abre el equipo actual. El canal explícito permite consultar el anterior.
    for (const [destination, channel, owner] of [['node=1', '5', 'Otro'], ['channel=3', '3', 'Sensor']]) {
      const [series] = await Promise.all([
        page.waitForRequest(origin + '/api/datos/series?*'),
        page.goto(origin + '/?screen=visualization&start=600000&end=4200000&' + destination),
      ])
      assert.equal(new URL(series.url()).searchParams.get('channels'), channel)
      await rows.getByRole('button', { name: owner + ' · Modbus 1 · Temperatura', exact: true }).waitFor()
      assert.equal(await rows.count(), 1)
    }
    assert.deepEqual(failures, [])
    console.log('verified history checkboxes, legend, visibility, export and links', width)
  } finally { await page.close() }
}

try {
  for (const width of [1420, 320]) await run(width)
} finally { await browser.close() }
