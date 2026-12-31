// Se prueba la compilación local con respuestas sintéticas y sin acceso a la red.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { extname } from 'node:path'

const engines = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright')
const engine = process.env.PORTAL_BROWSER || 'chromium'
const browser = await engines[engine].launch(engine === 'chromium' ? { executablePath: process.env.CHROMIUM_PATH } : {})
const origin = 'https://gui.invalid'
const asset = path => readFile(new URL('../frontend/dist' + path, import.meta.url))
const types = { '.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.woff2': 'font/woff2', '.webp': 'image/webp' }

async function run(width, colorScheme, reducedMotion, lang) {
  const page = await browser.newPage({ viewport: { width, height: 800 }, colorScheme, reducedMotion, hasTouch: width < 680 })
  page.setDefaultTimeout(7500)
  const errors = [], sent = []
  page.on('pageerror', e => errors.push(e.message))
  const identity = Promise.withResolvers()
  const preference = Promise.withResolvers(), answer = Promise.withResolvers()
  const runtime = Promise.withResolvers(), logout = Promise.withResolvers()
  let unavailable = true, attempts = 0
  await page.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname
    if (url.origin !== origin) return route.abort()
    if (req.isNavigationRequest()) {
      const html = (await asset('/index.html')).toString().replace('lang="es"', 'lang="' + lang + '"')
      return route.fulfill({ contentType: 'text/html', body: html })
    }
    if (path.startsWith('/assets/')) {
      if (/^\/assets\/runtime-.*\.js$/.test(path)) await runtime.promise
      return route.fulfill({ body: await asset(path), contentType: types[extname(path)] || 'application/octet-stream' })
    }
    if (path === '/auth/session') {
      const session = width !== 320 && page.url() === origin + '/logout'
      return route.fulfill({ json: { step: session ? 'authenticated' : 'credentials' } })
    }
    if (path === '/auth/start' && !unavailable) return route.fulfill({ json: { step: 'authenticated' } })
    if (path === '/auth/logout') {
      await logout.promise
      if (++attempts > 1) {
        return route.fulfill({ json: { provider_logout_confirmed: true } })
      }
    }
    if (path === '/api/identity/me') {
      if (width === 320) await identity.promise
      return route.fulfill({ json: { actorId: 'local', permissions: [] } })
    }
    if (path === '/api/ai/chat') {
      if (url.searchParams.has('preference')) {
        await preference.promise
        return route.fulfill({ json: { key: 'local' } })
      }
      return route.fulfill({ json: { provider: { available: true, provider: 'openai' }, suggestions: { pair: [] }, history: [] } })
    }
    if (path === '/api/ai/chat/ask') {
      sent.push(req.postDataJSON().question)
      if (sent.length === 2) {
        return route.fulfill({ json: {
          id: 'local', revision: 2,
          turn: { revision: 2, question: sent[1], answer: { kind: 'proposal', action: 'node_edit', facts: [] } },
          form: { fields: [{ key: 'device_uid', type: 'select', initial: '',
            options: [{ label: '1 · Nodo Sensor Ambiental', value: '000000000001' }] }] },
        } })
      }
      await answer.promise
      return route.fulfill({ json: { id: 'local', revision: 1, turn: { revision: 1, question: sent[0], answer: { kind: 'missing' } } } })
    }
    return route.fulfill({ status: 503, json: { detail: 'identity_provider_unavailable' } })
  })
  await page.addInitScript(() => {
    window.framesSeen = []
    function sample() {
      const root = document.querySelector('#root > .workspace-loading')
      if (root) {
        const icons = root.querySelectorAll('svg')
        const { x, y, width, height } = icons[0].getBoundingClientRect()
        const animations = icons[0].getAnimations({ subtree: true })
        window.framesSeen.push([icons.length, getComputedStyle(root, '::before').content, getComputedStyle(root).opacity,
          x, y, width, height, animations.length, animations[0]?.startTime])
      }
      requestAnimationFrame(sample)
    }
    requestAnimationFrame(sample)
  })
  async function checkLoading() {
    await page.waitForFunction(() => window.framesSeen?.length >= 5)
    const frames = await page.evaluate(() => window.framesSeen)
    const size = Math.min(136, Math.max(78, Math.min(800, width) * .13))
    for (const [count, before, opacity, x, y, w, h, animations] of frames) {
      assert.deepEqual([count, before, opacity, animations], [1, 'none', '1', reducedMotion === 'reduce' ? 0 : 4])
      assert.ok(Math.abs(w - size) < 1 && Math.abs(h - size) < 1)
      assert.ok(Math.abs(x + w / 2 - width / 2) < 1 && Math.abs(y + h / 2 - 380) < 1)
    }
    const starts = frames.map(row => row[8]).filter(start => start != null)
    assert.ok(new Set(starts).size <= 1, 'animation restarted')
    return frames.length
  }
  await page.goto(origin + '/login')
  const submit = page.locator('.login47 button[type=submit]')
  await page.locator('#user').fill('local')
  assert.equal(await page.evaluate(() => document.documentElement.lang), lang)
  await page.locator('#pass').fill('test')
  await submit.click()
  const link = page.locator('.issue52 a[href="/recover-server"]')
  await link.waitFor()
  if (width <= 850) {
    await page.evaluate(() => { document.documentElement.style.fontSize = '125%' })
    await page.locator('.form47').evaluate(el => Promise.all(el.getAnimations().map(a => a.finished)))
    const form = await page.locator('.form47').boundingBox()
    const alert = await page.locator('.issue52 [role=alert]').boundingBox()
    const box = await link.boundingBox()
    assert.ok(box.y >= alert.y + alert.height && Math.abs(box.x + box.width / 2 - form.x - form.width / 2) < 1)
  }
  unavailable = false
  await submit.click()
  await page.waitForURL(origin + '/', { waitUntil: 'commit' })
  await checkLoading()
  runtime.resolve()
  const tab = page.locator('[data-lirki-toggle]')
  await tab.waitFor()
  const entry = await checkLoading()
  const visible = () => tab.evaluate(button => {
    const view = visualViewport
    return [button, button.querySelector('svg'), button.querySelector('span')].every(node => {
      const r = node.getBoundingClientRect()
      return r.left >= view.offsetLeft - 1 && r.right <= view.offsetLeft + view.width + 1 &&
        r.top >= view.offsetTop - 1 && r.bottom <= view.offsetTop + view.height + 1
    })
  })
  assert.ok(await visible())
  await page.evaluate(() => { document.documentElement.style.overflowY = 'scroll' })
  await tab.focus()
  assert.ok(await visible())
  await tab.blur()
  await page.mouse.move(20, 20)
  await tab.hover()
  if (width > 900) {
    const tooltip = page.locator('[data-slot=tooltip-content]').first()
    await tooltip.waitFor()
    const help = await tooltip.boundingBox()
    assert.ok(help.x >= 0 && help.x + help.width <= width)
  }
  assert.ok(await visible())
  if (engine === 'chromium' && width > 900) {
    const cdp = await page.context().newCDPSession(page)
    await cdp.send('Emulation.setPageScaleFactor', { pageScaleFactor: 1.25 })
    await page.waitForFunction(() => visualViewport.scale > 1 && document.querySelector('[data-lirki-toggle]').getBoundingClientRect().right <= visualViewport.width + 1)
    assert.ok(await visible())
    await cdp.send('Emulation.setPageScaleFactor', { pageScaleFactor: 1 })
    await page.waitForFunction(() => visualViewport.scale === 1 && document.querySelector('[data-lirki-toggle]').getBoundingClientRect().right >= innerWidth - 2)
    await cdp.detach()
  }
  const before = await tab.boundingBox()
  await page.mouse.move(before.x + 14, before.y + 16)
  await page.mouse.down()
  if (width > 760) await page.waitForTimeout(380)
  await page.mouse.move(before.x + 14, before.y - 100, { steps: 6 })
  assert.ok(await visible())
  await page.mouse.up()
  assert.ok((await tab.boundingBox()).y < before.y - 60)
  assert.equal(await page.locator('[data-lirki-chat]').count(), 0)
  await tab.click()
  const field = page.locator('[data-lirki-chat] form input')
  await field.fill('Dame las')
  const original = await field.elementHandle()
  await page.locator('[data-lirki-chat] [data-slot=card-footer] p').waitFor()
  const loaded = page.waitForResponse(r => r.url().endsWith('chat?preference=true'))
  identity.resolve()
  preference.resolve()
  await loaded
  await page.evaluate(() => window.dispatchEvent(new Event('modulinkr:ai-changed')))
  await page.setViewportSize({ width, height: 520 })
  await field.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  const draft = () => original.evaluate(el => [el.isConnected, document.activeElement === el, el.value, el.readOnly])
  assert.deepEqual(await draft(), [true, true, 'Dame las', false])
  await field.dispatchEvent('compositionstart')
  await field.press('Enter')
  await field.dispatchEvent('compositionend')
  await field.fill('Dame las medidas')
  assert.deepEqual(sent, [])
  const posted = page.waitForRequest('**/api/ai/chat/ask')
  if (width < 680) await page.locator('[data-lirki-chat] button[type=submit]').tap()
  else await field.press('Enter')
  await posted
  await page.locator('[data-lirki-chat] [role=status]').first().waitFor()
  assert.deepEqual(await draft(), [true, true, '', false])
  await field.fill('Otra pregunta')
  answer.resolve()
  await page.locator('[data-lirki-chat] .botMessage47').waitFor()
  assert.deepEqual(sent, ['Dame las medidas'])
  assert.deepEqual(await draft(), [true, true, 'Otra pregunta', false])
  await field.blur()
  await page.setViewportSize({ width: width < 680 ? 844 : 390, height: 390 })
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  assert.deepEqual(await draft(), [true, false, 'Otra pregunta', false])
  await page.setViewportSize({ width, height: 800 })
  await field.fill('Quiero editar un nodo')
  await field.press('Enter')
  const step = page.locator('form[data-lirki-step]')
  await step.locator('select').selectOption({ index: 1 })
  const actions = step.locator('[data-slot=card-footer] button')
  const boxes = await actions.evaluateAll(buttons => buttons.map(button => {
    const { left, right, top, bottom, width } = button.getBoundingClientRect()
    const label = document.createRange()
    label.selectNodeContents(button)
    const text = label.getBoundingClientRect()
    return { left, right, top, bottom, width, fits: text.left >= left && text.right <= right && text.bottom <= bottom }
  }))
  assert.equal(boxes.length, 2)
  const [cancel, next] = boxes
  assert.ok(boxes.every(box => box.fits && box.width > 44))
  assert.ok(next.left >= cancel.right + 5 || next.top >= cancel.bottom + 5)
  assert.ok(await step.evaluate(n => n.scrollWidth <= n.clientWidth + 1))
  await Promise.all([page.waitForRequest('**/auth/logout'), page.goto(origin + '/logout')])
  await page.waitForFunction(() => window.framesSeen.length > 10)
  assert.equal(await page.locator('#root > .workspace-loading').count(), 1)
  const exit = await checkLoading()
  logout.resolve()
  await page.locator('.failed52 button').click()
  await page.waitForURL(origin + '/login')
  await page.locator('#user:enabled').waitFor()
  assert.equal(attempts, 2)
  assert.deepEqual(errors, [])
  console.log({ width, lang, colorScheme, reducedMotion, entry, exit })
  await page.close()
}

try {
  await run(1260, 'dark', 'no-preference', 'es')
  for (const locale of ['en', 'ca', 'ca-valencia', 'gl', 'oc-aranes'])
    await run(390, 'light', 'no-preference', locale)
  await run(320, 'dark', 'reduce', 'eu')
} finally { await browser.close() }
