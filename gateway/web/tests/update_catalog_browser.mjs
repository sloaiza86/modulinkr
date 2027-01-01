// Recorre la pantalla operativa con respuestas locales controladas.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const output = resolve(process.argv[2])
const dist = process.env.MODULINKR_TEST_VIEWER_DIST || fileURLToPath(new URL('../frontend/dist/', import.meta.url))
const origin = 'http://127.0.0.1:58671'
const copies = JSON.parse(await readFile(new URL('../frontend/src/review/updates-copy.es.json', import.meta.url)))
const paths = { '.js': 'application/javascript', '.css': 'text/css', '.woff2': 'font/woff2', '.html': 'text/html',
  '.svg': 'image/svg+xml', '.png': 'image/png', '.webp': 'image/webp' }
const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
})

await mkdir(output, { recursive: true })
const evidence = []
try {
  for (const [width, height, scheme, administrator] of [
    [1440, 900, 'light', true], [390, 844, 'dark', false],
    [1440, 900, 'light', false], [390, 844, 'dark', true],
  ]) {
    const scenario = [width, scheme, administrator ? 'admin' : 'reader'].join('-')
    const context = await browser.newContext({ viewport: { width, height }, colorScheme: scheme, reducedMotion: 'reduce' })
    await context.addInitScript(theme => localStorage.setItem('modulinkr-theme', theme), scheme)
    const page = await context.newPage()
    page.setDefaultTimeout(12000)
    const errors = []
    const calls = []
    const consoleErrors = []
    page.on('pageerror', error => errors.push(error.message))
    page.on('console', message => {
      if (message.type() === 'error') consoleErrors.push(message.text())
    })
    const rows = () => [
      { component: 'gateway', installed: [gatewayInstalled ? '0.42.0' : '0.41.0'], available: '0.42.0',
        newer: !gatewayInstalled, blocked_by: [], sha256: 'a'.repeat(64), downloaded: gatewayDownloaded,
        notes: [width === 390 ? 'Nota de prueba para comprobar que la lista y los botones conservan su ancho al leer un detalle largo. '.repeat(5) : 'Versión de prueba del visor.'] },
      { component: 'server', installed: [serverInstalled ? '0.42.0' : '0.41.0'], available: '0.42.0',
        newer: !serverInstalled, blocked_by: [], sha256: 'b'.repeat(64), notes: [], downloaded: serverSeparate ? serverDownloaded : undefined },
      { component: 'nodes', installed: ['0.0.141+abcdef', '0.0.142+abc123'], available: '0.0.143+aabbcc', newer: true,
        blocked_by: blocked ? ['gateway'] : [], sha256: 'c'.repeat(64), notes: ['Versión de prueba del Atom.'] },
      { component: 'radio', installed: [], available: null, newer: false, blocked_by: [], sha256: null, notes: [] },
    ]
    let automatic = false
    let failed = false
    let blocked = true
    let progress = null
    let gatewayDownloaded = false
    let gatewayInstalled = false
    let gatewayProgress = null
    let serverSeparate = false
    let serverDownloaded = false
    let serverInstalled = false
    let nodesDownloaded = false
    let finishServerDownload
    const serverDownload = new Promise(resolve => { finishServerDownload = resolve })
    const status = () => ({ checked_at: 1795860000, error: failed ? 'update_check_failed' : null,
      checking: false, components: rows(), progress: progress?.phase === 'migrating' ? progress : null,
      operations: { ...(progress ? { server: progress } : {}), ...(gatewayProgress ? { gateway: gatewayProgress } : {}) },
      automatic, server_managed: true, server_busy: !!progress && progress.phase !== 'completed' })
    await context.routeWebSocket('**/*', socket => socket.close())
    await page.route('**/*', async route => {
      const url = new URL(route.request().url())
      if (url.origin !== origin) return route.abort()
      const pathname = url.pathname
      if (pathname === '/api/updates') return route.fulfill({ json: status() })
      if (pathname === '/api/updates/check') {
        calls.push('check')
        return failed ? route.fulfill({ status: 503, json: { detail: 'update_check_failed' } }) : route.fulfill({ json: status() })
      }
      if (pathname === '/api/updates/preferences') {
        automatic = route.request().postDataJSON().automatic
        calls.push('preferences')
        return route.fulfill({ json: { automatic } })
      }
      if (pathname === '/api/updates/prepare/nodes') {
        assert.equal(route.request().postDataJSON().sha256, 'c'.repeat(64))
        calls.push('nodes')
        nodesDownloaded = true
        return route.fulfill({ json: status() })
      }
      if (pathname === '/api/firmware/campaigns') return route.fulfill({ json: { campaigns: [] } })
      if (pathname === '/api/firmware/campaigns/options') {
        return route.fulfill({ json: {
          timezone: 'Europe/Madrid', nodes: [], scheduler_available: true,
          image: { available: nodesDownloaded, version: rows()[2].available, image_id: rows()[2].sha256,
            image_size: 65536, fragment_count: 512, release_notes: [] },
        } })
      }
      if (pathname === '/api/config/firmware') {
        return route.fulfill({ json: { version: '0.0.143+aabbcc', flash_ready: nodesDownloaded } })
      }
      if (pathname === '/api/updates/prepare/gateway') {
        assert.equal(route.request().postDataJSON().sha256, 'a'.repeat(64))
        calls.push('gateway-download')
        gatewayDownloaded = true
        return route.fulfill({ json: status() })
      }
      if (pathname === '/api/updates/install/gateway') {
        assert.equal(gatewayDownloaded, true)
        assert.equal(route.request().postDataJSON().sha256, 'a'.repeat(64))
        calls.push('gateway-install')
        gatewayInstalled = true
        gatewayProgress = { component: 'gateway', action: 'install', phase: 'completed', sha256: 'a'.repeat(64), version: '0.42.0' }
        return route.fulfill({ json: status() })
      }
      if (pathname === '/api/updates/prepare/server') {
        assert.equal(serverSeparate, true)
        assert.equal(route.request().headers()['x-modulinkr-csrf'], 'fixture')
        assert.equal(route.request().postDataJSON().sha256, 'b'.repeat(64))
        calls.push('server-download')
        progress = { component: 'server', action: 'download', sha256: 'b'.repeat(64),
          phase: 'downloading', version: '0.42.0', received: 240, size: 1000 }
        await serverDownload
        progress = null
        serverDownloaded = true
        return route.fulfill({ json: status() })
      }
      if (pathname === '/api/updates/install/server') {
        assert.equal(serverSeparate, true)
        assert.equal(route.request().headers()['x-modulinkr-csrf'], 'fixture')
        assert.equal(serverDownloaded, true)
        assert.equal(route.request().postDataJSON().sha256, 'b'.repeat(64))
        calls.push('server-install')
        progress = { component: 'server', action: 'install', phase: 'migrating', sha256: 'b'.repeat(64) }
        return route.fulfill({ json: status() })
      }
      if (pathname === '/api/identity/me' || pathname === '/api/identity/users') {
        return route.fulfill({ json: { actorId: 'fixture', accounts: [], profiles: [], policy: {},
          permissions: !administrator ? ['readings.view'] : ['readings.view', 'gateway.configure', 'firmware.install'], canManage: administrator } })
      }
      if (pathname.startsWith('/auth/')) return route.fulfill({ json: { step: 'authenticated', csrf_token: 'fixture' } })
      if (pathname.startsWith('/api/')) return route.fulfill({ json: { events: [], active: [], locations: [], nodes: [], lines: [], interfaces: [] } })
      const relative = pathname === '/' ? 'index.html' : pathname.slice(1)
      const type = Object.entries(paths).find(([extension]) => relative.endsWith(extension))?.[1]
      if (type && !relative.split('/').includes('..')) {
        const body = await readFile(resolve(dist, relative)).catch(() => null)
        if (body) return route.fulfill({ status: 200, contentType: type, body })
      }
      return route.fulfill({ status: 404, body: '' })
    })
    await page.goto(origin + '/?screen=settings&section=updates')
    const search = page.getByRole('button', { name: copies.check, exact: true })
    const preference = page.getByRole('switch', { name: copies.automatic })
    await page.getByText(copies.blocked + ' · Gateway', { exact: true }).waitFor().catch(async error => {
      console.error(JSON.stringify({ url: page.url(), errors, consoleErrors, content: await page.locator('body').innerText() }))
      throw error
    })
    await page.getByText(copies.lastCheck, { exact: false }).waitFor().catch(async error => {
      console.error(JSON.stringify({ url: page.url(), errors, consoleErrors, content: await page.locator('body').innerText() }))
      throw error
    })
    await page.screenshot({ animations: 'disabled', path: resolve(output, `settings-${scenario}.png`) })
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width)
    await search.click()
    await page.waitForFunction(label => Array.from(document.querySelectorAll('button')).some(button => button.textContent === label && !button.disabled), copies.check)
    assert.deepEqual(calls, ['check'])
    const action = administrator ? copies.download : copies.details
    const detail = page.getByRole('button', { name: action + ' · ' + copies.targets.gateway, exact: true })
    assert.equal(await detail.textContent(), action)
    if (!administrator) {
      for (const label of [copies.download, copies.install]) {
        assert.equal(await page.getByRole('button', { name: label + ' · ' + copies.targets.gateway, exact: true }).count(), 0)
      }
    }
    await detail.focus()
    await page.keyboard.press('Enter')
    const dialog = page.getByRole('dialog').and(page.locator('[data-slot="dialog-content"]'))
    const close = dialog.locator('[data-slot="dialog-footer"]').getByRole('button', { name: copies.close, exact: true })
    await dialog.getByText(administrator ? copies.downloadImpact : copies.permission, { exact: true }).waitFor()
    await dialog.getByText(rows()[0].notes[0].trim(), { exact: true }).waitFor()
    await page.screenshot({ animations: 'disabled', path: resolve(output, `detail-${scenario}.png`) })
    const bounds = await dialog.boundingBox()
    assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= width && bounds.y >= 0 && bounds.y + bounds.height <= height)
    assert.equal(await dialog.getByRole('button', { name: copies.download, exact: true }).count(), administrator ? 1 : 0)
    await page.keyboard.press('Escape')
    await dialog.waitFor({ state: 'hidden' })
    assert.equal(await detail.evaluate(button => button === document.activeElement), true)
    const serverDetails = page.getByRole('button', { name: copies.details + ' · ' + copies.targets.server, exact: true })
    await serverDetails.click()
    await dialog.getByText(administrator ? copies.serverAction : copies.permission, { exact: true }).waitFor()
    for (const name of [copies.download, copies.install]) {
      assert.equal(await dialog.getByRole('button', { name, exact: true }).count(), 0)
    }
    await close.click()
    assert.deepEqual(calls, ['check'])
    if (administrator) {
      await preference.click()
      await preference.and(page.locator('[aria-checked="true"]')).waitFor()
      assert.equal(automatic, true)
      failed = true
      await search.click()
      await page.locator('.health45-search').getByText(copies.checkFailed, { exact: true }).waitFor()
      await page.getByText(copies.lastCheck, { exact: false }).waitFor()
      await page.screenshot({ animations: 'disabled', path: resolve(output, `unavailable-${scenario}.png`) })
      const nodesDownload = page.getByRole('button', { name: copies.download + ' · ' + copies.targets.nodes, exact: true })
      await nodesDownload.click()
      assert.equal(await dialog.getByRole('button', { name: copies.download, exact: true }).isDisabled(), true)
      await page.keyboard.press('Escape')
      blocked = false
      failed = false
      await search.click()
      await page.getByText(copies.blocked + ' · Gateway', { exact: true }).waitFor({ state: 'hidden' })
      await detail.click()
      await dialog.getByRole('button', { name: copies.download, exact: true }).click()
      await dialog.getByRole('status').filter({ hasText: copies.downloaded }).waitFor()
      await close.click()
      assert.equal(gatewayInstalled, false)
      await page.getByRole('button', { name: copies.install + ' · ' + copies.targets.gateway, exact: true }).click()
      await dialog.getByText(copies.gatewayImpact).waitFor()
      await dialog.getByRole('button', { name: copies.install, exact: true }).click()
      await dialog.getByRole('status').filter({ hasText: copies.phases.completed }).waitFor()
      await close.click()
      assert.deepEqual(calls.filter(call => call.startsWith('gateway-')), ['gateway-download', 'gateway-install'])
      serverSeparate = true
      const downloadServer = page.getByRole('button', { name: copies.download + ' · ' + copies.targets.server, exact: true })
      await downloadServer.click()
      const dimensions = element => ({ width: element.offsetWidth, height: element.offsetHeight })
      const confirmation = await dialog.evaluate(dimensions)
      await dialog.getByRole('button', { name: copies.download, exact: true }).click()
      const percentage = dialog.locator('[role="progressbar"][aria-valuenow="24"]')
      await percentage.waitFor()
      assert.deepEqual(await dialog.evaluate(dimensions), confirmation)
      finishServerDownload()
      await dialog.getByRole('status').filter({ hasText: copies.downloaded }).waitFor()
      await close.click()
      assert.equal(serverInstalled, false)
      await page.getByRole('button', { name: copies.install + ' · ' + copies.targets.server, exact: true }).click()
      await dialog.getByRole('button', { name: copies.install, exact: true }).click()
      await dialog.getByRole('progressbar', { name: copies.phases.migrating }).waitFor()
      await page.reload()
      await dialog.getByRole('progressbar', { name: copies.phases.migrating, exact: true }).waitFor()
      serverInstalled = true
      progress = { ...progress, phase: 'completed', version: '0.42.0' }
      await dialog.getByRole('status').filter({ hasText: copies.phases.completed }).waitFor()
      await close.click()
      assert.deepEqual(calls.filter(call => call.startsWith('server-')), ['server-download', 'server-install'])
      await nodesDownload.click()
      await dialog.getByRole('button', { name: copies.download, exact: true }).click()
      await dialog.getByRole('status').filter({ hasText: copies.downloaded }).waitFor()
      await close.click()
      await page.getByRole('button', { name: copies.viewNodes, exact: true }).click()
      const firmware = page.locator('.firmware39')
      await firmware.getByRole('heading', { name: 'Actualizar nodos', level: 3, exact: true }).waitFor()
      await firmware.getByText('Versión disponible: 0.0.143', { exact: true }).waitFor()
      assert.equal(await firmware.locator('[data-fw41-action=review]').isDisabled(), true)
      assert.equal(new URL(page.url()).searchParams.get('tab'), 'mesh')
      assert.equal(new URL(page.url()).searchParams.get('section'), 'updates')
      assert.equal(calls.at(-1), 'nodes')
    } else {
      assert.equal(await preference.isDisabled(), true)
      assert.deepEqual(calls, ['check'])
    }
    assert.deepEqual(errors, [])
    evidence.push({ width, height, scheme, administrator, calls, errors, dialogWidth: bounds.width })
    await context.close()
  }
} finally {
  await browser.close()
}
await writeFile(resolve(output, 'browser-results.json'), JSON.stringify(evidence, null, 2) + '\n')
console.log(JSON.stringify(evidence))
