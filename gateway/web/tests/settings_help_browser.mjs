// Pruebas contra gui_v2_workspace_fixture.py --review con datos ficticios.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const port = process.argv[2] || '58496'
assert.match(port, /^\d{4,5}$/)
const origin = 'http://127.0.0.1:' + port
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH })

async function exercise(width, locale) {
  const page = await browser.newPage({ viewport: { width, height: width < 768 ? 844 : 960 }, reducedMotion: 'reduce' })
  page.setDefaultTimeout(8000)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const workspace = locale === 'es' ? {} : require('../frontend/src/locales/workspace/' + locale + '.json')
  const labels = workspace['admin-copy'] ?? require('../frontend/src/review/admin-copy.es.json')
  const fields = workspace['admin-fields'] ?? require('../frontend/src/review/admin-fields.es.json')
  const backup = workspace['node-backup'] ?? require('../frontend/src/locales/node-backup.' + locale + '.json')
  const read = { id: 7, origin: 7, transport: 'nbiot', state: 'done', outcome: 'received', viva: false, hace_s: 8 }
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url())
    if (url.origin !== origin) return route.abort()
    if (request.resourceType() === 'document') {
      const response = await route.fetch()
      return route.fulfill({ response, body: (await response.text()).replace(/<html[^>]*>/, '<html lang="' + locale + '">') })
    }
    if (url.pathname === '/api/config/lora/ultima') return route.fulfill({ json: { origin: 7, lectura: read } })
    if (url.pathname === '/api/config/lora/leer/estado') {
      const config = JSON.parse((await (await route.fetch()).json()).config)
      config.node.type = 'super_node'
      config.transport.lora.security = { enabled: true }
      config.transport.nbiot = { apn: 'apn.example.test' }
      return route.fulfill({ json: { ...read, config: JSON.stringify(config) } })
    }
    if (['/api/mqtt/probar', '/api/cloud/connection/test'].includes(url.pathname)) {
      await new Promise(resolve => setTimeout(resolve, 750))
      return route.fulfill({ json: { ok: true } })
    }
    return route.continue()
  })
  const settings = section => page.goto(origin + '/?screen=settings&section=' + section)
  const title = page.locator('.book47 h2')
  const index = page.locator('.book47 nav button')
  const search = page.locator('#manual-help-search')
  const mobile = width < 768
  async function home() {
    if (mobile) await page.locator('.mobile-menu37:visible').first().click()
    await page.locator(mobile ? '.menuSheet37 nav button' : 'aside.rail nav button').nth(7).click()
    await page.waitForURL(url => url.searchParams.get('screen') === 'help' && !url.searchParams.has('topic') && !url.hash)
    await index.first().waitFor()
    assert.equal(await search.inputValue(), '')
    assert.equal(await title.count(), mobile ? 0 : 1)
    if (!mobile) assert.equal(await title.innerText(), await index.first().innerText())
  }
  try {
    await settings('mesh')
    const summary = page.locator('.networkProfile')
    await summary.filter({ hasText: /MHz.*7/ }).waitFor()
    const profile = await summary.innerText()
    assert.match(profile, /EU868.*869[.,]525 MHz.*7/)
    assert.equal(await page.locator('.compactFlow').count(), 0)
    const frequency = page.locator('input#admin-r-freq')
    await frequency.fill('869500000')
    await frequency.blur()
    await page.locator('.key-r-freq.modified').waitFor()
    assert.ok((await summary.innerText()).endsWith(profile))
    assert.ok(await page.locator('.mesh39 .formWarn').isVisible())
    for (const section of ['mqtt', 'database']) {
      await settings('server')
      await page.locator('.svcDestination43').first().waitFor()
      assert.equal(await page.locator('.svcDestination43 [data-slot=badge]').count(), 2)
      assert.equal(await page.locator('.compactFlow').count(), 0)
      await page.locator('.svcDestination43[data-destination="' + section + '"]').click()
      const action = page.locator('button.probe')
      await action.click()
      await page.locator('button.probe[aria-busy=true]').waitFor()
      assert.equal(await page.locator('.compactFlow').count(), 0)
      assert.ok(await page.locator('.services43 button.save').isDisabled())
      await page.locator('button.probe .lucide-check').waitFor()
    }
    await settings('nodes&tab=edit&readNode=7&readId=7')
    await page.locator('.nodes39 button.review-process-step').nth(1).click()
    const key = page.locator('#admin-f-seckey')
    await key.waitFor()
    assert.equal(await key.inputValue(), '')
    assert.equal(await key.getAttribute('placeholder'), fields.fields['r-seckey'].placeholder)
    assert.ok(await key.isDisabled())
    assert.ok((await page.locator('.node-form39').innerText()).includes(labels.mesh.schedule))
    assert.equal(await page.locator('.node-alerts41').getByText(/USB/).count(), 0)
    assert.equal(await page.locator('#apn-credentials-help').innerText(), backup.apnCredentials)
    for (const id of ['user', 'pass']) {
      const input = page.locator('#admin-f-apn' + id)
      assert.equal(await input.inputValue(), '')
      assert.equal(await input.getAttribute('aria-describedby'), 'apn-credentials-help')
    }
    await settings('server')
    await page.locator('.svcDestination43').first().waitFor()
    await home()
    const chapter = await index.nth(4).innerText()
    await search.fill(chapter)
    await index.first().click()
    await title.waitFor()
    assert.equal(await title.innerText(), chapter)
    await home()
    await page.goto(origin + '/?screen=overview')
    await home()
    await page.goto(origin + '/?screen=help&topic=5.0')
    assert.equal(await title.innerText(), chapter)
    await home()
    if (mobile) await index.first().click()
    const first = await title.innerText()
    await page.locator('.book47 a[href^="#chapter-"]').first().click()
    await page.waitForURL(/#chapter-/)
    assert.notEqual(await title.innerText(), first)
    await page.goBack()
    await page.getByRole('heading', { name: first, exact: true }).waitFor()
    assert.deepEqual(errors, [])
    console.log(locale, width, 'ok')
  } finally {
    await page.close()
  }
}

try {
  for (const locale of process.argv.slice(3).length ? process.argv.slice(3) : ['es', 'en', 'ca', 'ca-valencia', 'eu', 'gl', 'oc-aranes']) {
    await Promise.all([390, 1420].map(width => exercise(width, locale)))
  }
} finally {
  await browser.close()
}
