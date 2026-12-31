// Se ejecuta sobre la compilación local con gui_v2_workspace_fixture.py --review.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFile } from 'node:fs/promises'
import { join } from 'node:path'

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright')
const port = process.argv[2]
assert.match(port, /^\d{4,5}$/)
const origin = 'http://127.0.0.1:' + port
const admin = JSON.parse(await readFile(new URL('../frontend/src/review/admin-copy.es.json', import.meta.url)))
const updates = JSON.parse(await readFile(new URL('../frontend/src/review/updates-copy.es.json', import.meta.url)))
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH, args: ['--disable-background-networking'] })

async function run(width, scenario) {
  const page = await browser.newPage({ viewport: { width, height: 900 }, locale: 'es-ES', reducedMotion: 'reduce', hasTouch: width < 760 })
  page.setDefaultTimeout(11000)
  const errors = [], commands = [], requests = []
  const settings = name => page.goto(origin + '/?screen=settings&section=' + name)
  const button = name => page.getByRole('button', { name, exact: true })
  const version = '0.5.6+fixture', sha256 = 'a'.repeat(64), id = '1'.repeat(32)
  const uid = '010203040506'
  let number = 7, installed = 0, polls = 0, rescued = 0, outcome = 'running'
  const radio = scenario.startsWith('radio') || scenario.startsWith('updates')
  page.on('pageerror', error => errors.push(error.message))
  await page.context().routeWebSocket('**/*', ws => ws.close())
  await page.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname
    if (url.origin !== origin) return route.abort()
    const reply = (json, status = 200) => route.fulfill({ json, status })
    requests.push(path)
    if (['permission', 'combined'].includes(scenario) && path === '/api/identity/me')
      return reply({ actorId: 'technician', canManage: false, permissions: scenario === 'permission' ? ['firmware.install'] : ['firmware.install', 'readings.view'] })
    if (scenario === 'rescue') {
      if (path === '/api/net/migracion') return reply({ activa: true, id: 1, state: 'saltada', rezagados: [],
        rescate_s: rescued ? 30 : 0, reparto: [{ origin: 1, state: 'done' }, { origin: 2, state: 'failed' }],
        nodos: [{ node_id: 1, estado: 'migrado' }] })
      if (path === '/api/net/migracion/rescatar' && req.method() === 'POST') {
        rescued++
        return reply({ id: 1, rescate_hasta: Date.now() / 1000 + 30 })
      }
    }
    if (scenario === 'renumber') {
      if (path === '/api/red/resumen') return reply({ state: { generated_at: Date.now() / 1000, deployment_id: '0'.repeat(12),
        service_online: true, nodes: [{ origin: number, device_uid: uid, name: 'Equipo ' + number, delivery_online: true }] },
        catalogs: [{ origin: number, device_uid: uid, reads: [], writes: [] }], latest: { nodes: [] } })
      if (path.startsWith('/api/comandos/nodos/')) {
        const target = Number(path.split('/').pop())
        if (req.method() === 'POST') {
          commands.push([target, req.headers()['x-modulinkr-device-uid'], req.postDataJSON().value])
          return reply({ id: 33 })
        }
        return reply({ origin: target, operations: [], catalog_identity: { device_uid: uid, tag: 1 },
          actions: [{ name: 'Salida ' + target, id: 'output', device: 0, count: 1, function: 'write_single_coil',
            ui: { kind: 'switch' }, observed: { value: false }, signature: 1 }] })
      }
    }
    if (radio) {
      if (path === '/api/updates') return reply({ automatic: false, checked_at: Date.now() / 1000, progress: null,
        components: [{ component: 'radio', available: version, installed: ['0.5.5'], newer: true, downloaded: true, notes: [], blocked_by: [], sha256 }] })
      if (path === '/api/radio/estado') return reply({ port: 'fixture', ports: ['fixture'], connected: true, port_present: true,
        available_version: version, installed_version: '0.5.5', comparison: 'different', available_image_id: sha256,
        update_available: true, updating: installed > 0 && outcome === 'running' })
      if (path === '/api/radio/firmware/update' && req.method() === 'POST') {
        installed++
        return reply({ id, version, phase: 'preparing', state: 'running' }, 202)
      }
      if (path === '/api/radio/firmware/status') {
        if (url.searchParams.get('recent') === 'true') return reply({ jobs: installed && outcome !== 'missing' ?
          [{ id, version, phase: 'writing', state: outcome, started_at: 1700000000, code: outcome === 'failed' ? 'radio_update_failed' : null }] : [] })
        polls++
        if (url.searchParams.get('id') !== id || outcome === 'missing') return reply({}, 404)
        return reply({ id, version, state: outcome, phase: 'writing', code: outcome === 'failed' ? 'radio_update_failed' : null })
      }
    }
    return route.continue()
  })
  async function evidence(name) {
    await page.evaluate(async () => {
      await document.fonts.ready
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
    })
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false)
    if (process.env.RADIO_EVIDENCE) await page.screenshot({ path: join(process.env.RADIO_EVIDENCE, scenario + '-' + width + '-' + name + '.png') })
  }
  try {
    if (scenario === 'rescue') {
      await settings('mesh')
      const rescue = page.locator('[data-mesh41="rescue"]:visible')
      const response = page.waitForResponse(r => r.url().endsWith('/api/net/migracion/rescatar') && r.request().method() === 'POST')
      await rescue.click()
      await response
      await page.waitForFunction(() => document.querySelector('[data-mesh41="rescue"]')?.disabled)
      await evidence('active')
      assert.equal(rescued, 1)
    } else if (scenario === 'renumber') {
      await page.goto(origin + '/?screen=overview')
      await page.getByText('Salida 7', { exact: true }).first().waitFor()
      number = 8
      await page.getByText('Salida 8', { exact: true }).first().waitFor()
      const sent = page.waitForResponse(r => r.url().endsWith('/api/comandos/nodos/8') && r.request().method() === 'POST')
      await page.locator('.node-controls [role=switch]:visible').first().click()
      await sent
      assert.deepEqual(commands, [[8, uid, true]])
      await evidence('changed')
    } else if (scenario === 'permission' || scenario === 'combined') {
      await settings('firmware')
      await page.getByRole('tab', { name: admin.firmware.usbTab }).waitFor()
      if (scenario === 'permission') {
        await page.locator('.fw39-usb button:enabled').first().waitFor()
        assert.equal(await page.locator('#firmware-new-update').count(), 0)
        assert.deepEqual(requests.filter(path => path.startsWith('/api/firmware/')), [])
      } else {
        await page.locator('#firmware-new-update:enabled').waitFor()
        assert(requests.includes('/api/firmware/campaigns/options'))
      }
      await evidence('access')
    } else {
      const catalog = scenario.startsWith('updates')
      await settings(catalog ? 'updates' : 'updates&tab=radio')
      if (catalog) await button(updates.install + ' · ' + updates.targets.radio).click()
      else await button(admin.radio.update).click()
      const dialog = page.getByRole(catalog ? 'dialog' : 'alertdialog')
      await dialog.getByRole('button', { name: 'Instalar', exact: true }).click()
      await dialog.getByText(admin.radio.phases.writing, { exact: true }).waitFor()
      const previous = polls
      await page.reload()
      await dialog.getByText(admin.radio.phases.writing, { exact: true }).waitFor()
      assert(polls > previous)
      await evidence('resumed')
      outcome = scenario.split('-')[1]
      const label = outcome === 'done' ? admin.radio.phases.completed :
        outcome === 'missing' ? updates.resultUnconfirmed : admin.radio.errors.radio_update_failed
      await dialog.getByText(label, { exact: true }).waitFor()
      await evidence('result')
      await dialog.getByRole('button', { name: 'Cerrar', exact: true }).and(page.locator('[data-slot=button]')).click()
      await dialog.waitFor({ state: 'hidden' })
      assert.equal(await page.evaluate(() => Object.keys(sessionStorage).filter(key => key.startsWith('modulinkr.radio.')).length), 0)
      await settings('updates')
      if (outcome !== 'missing') await page.locator('.updateRecord').filter({ hasText: updates.targets.radio }).getByText(label, { exact: true }).waitFor()
      assert.equal(installed, 1)
    }
    assert.deepEqual(errors, [])
    console.log(JSON.stringify({ width, scenario, installed, polls, rescued, commands, errors }))
  } catch (error) {
    console.error(width, scenario, errors, (await page.locator('body').innerText()).slice(-390))
    throw error
  } finally { await page.close() }
}

try {
  const selected = process.argv.slice(3)
  for (const scenario of selected.length ? selected : ['rescue', 'renumber', 'permission', 'combined', 'radio-done', 'radio-failed', 'radio-missing', 'updates-done', 'updates-failed']) {
    await Promise.all([1420, 390].map(width => run(width, scenario)))
  }
} finally { await browser.close() }
