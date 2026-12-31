// Se utilizan dos simuladores sin credenciales, uno de administración y otro con --reader.
import assert from 'node:assert/strict'
import { mkdir, readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright')
const [dir, adminPort, readerPort] = process.argv.slice(2)
if (!dir || ![adminPort, readerPort].every(port => /^\d{4,5}$/.test(port)) || adminPort === readerPort)
  throw Error('usage: lirki_access_browser.mjs output-directory admin-port reader-port')
const copy = async path => JSON.parse(await readFile(new URL('../frontend/src/' + path + '.es.json', import.meta.url)))
const [t, settings, integrations, updates] = await Promise.all(['review/lirki', 'review/admin-copy', 'locales/integrations', 'review/updates-copy'].map(copy))
await mkdir(dir, {recursive:true})
const browser = await chromium.launch({...(process.env.CHROMIUM_PATH && {executablePath:process.env.CHROMIUM_PATH})})
const errors = []
const button = (parent, name) => parent.getByRole('button', {name, exact:true})

async function run(port, width, test) {
  const base = 'http://127.0.0.1:' + port
  const page = await browser.newPage({viewport:{width, height:880}, reducedMotion:'reduce'})
  page.setDefaultTimeout(7500)
  page.on('pageerror', e => errors.push(e.message))
  await page.route(/https?:.*/, route => route.request().url().startsWith(base + '/') ? route.continue() : route.abort())
  const panel = page.locator('[data-lirki-chat]')
  const field = panel.getByPlaceholder(t.placeholder)
  const open = async () => {
    await page.locator('[data-lirki-toggle]').click()
    await panel.getByText(t.suggestions, {exact:true}).waitFor()
  }
  async function shot(name) {
    await page.mouse.move(2, 2)
    await page.evaluate(() => document.fonts.ready)
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1))
    if (await panel.isVisible()) assert(await panel.evaluate(el => el.scrollWidth <= el.clientWidth + 1))
    await page.screenshot({path:dir + '/' + name + '-' + width + '.png'})
  }
  const settingsPage = id => page.goto(base + '/?screen=settings&section=' + id)
  try {
    await test({base, page, panel, field, open, shot, settingsPage, width})
    console.log('verified', test.name, width)
  } catch (error) {
    await page.screenshot({path:dir + '/error-' + test.name + '-' + width + '.png'})
    throw error
  } finally { await page.close() }
}

async function chat({base, page, panel, field, open, shot, settingsPage}) {
  await page.goto(base + '/')
  await open()
  const form = panel.locator('form[data-lirki-step]')
  const confirm = panel.locator('[data-lirki-confirm]')
  const path = '/api/integrations/mqtt'
  const enabled = async () => (await (await page.request.get(base + path)).json()).enabled
  const original = await enabled()
  const query = original ? 'desactiva el MQTT externo' : 'activa el MQTT externo'
  async function submit(action, trigger) {
    const reply = page.waitForResponse(r => r.url().endsWith('/chat/' + action))
    await trigger()
    const result = await reply
    assert.equal(result.status(), 200)
    return (await result.json()).turn.answer
  }
  const ask = async text => {
    await field.fill(text)
    return submit('ask', () => field.press('Enter'))
  }
  const next = () => submit('prepare', () => form.locator('button[type=submit]').click())
  assert.equal((await ask(query)).action, 'integration_settings')
  assert.equal((await next()).kind, 'form')
  const checkbox = form.getByRole('checkbox')
  await checkbox.waitFor()
  assert.equal(await checkbox.isChecked(), !original)
  await shot('mqtt-options')
  await checkbox.click()
  assert.equal(await checkbox.isChecked(), original)
  assert.equal((await submit('prepare', () => form.locator('button[type=button]').last().click())).kind, 'cancelled')
  assert.equal(await enabled(), original)
  const pending = 'hay actualizaciones pendientes?'
  const answer = await ask(pending)
  assert.equal(answer.action, 'updates')
  assert.equal(answer.groups.length, 4)
  await panel.getByText(pending, {exact:true}).waitFor()
  await panel.getByText(updates.targets.gateway, {exact:true}).first().waitFor()
  assert.equal(await field.inputValue(), '')
  assert.equal(await panel.getByRole('alert').count(), 0)
  await shot('updates')
  await ask(query)
  await next()
  assert.equal(await checkbox.isChecked(), !original)
  assert.equal((await next()).kind, 'review')
  await confirm.waitFor()
  assert.equal(await enabled(), original)
  await shot('mqtt-review')
  assert.equal((await submit('execute', () => button(confirm, settings.actions.confirm).click())).kind, 'completed')
  assert.equal(await enabled(), !original)
  await settingsPage('external-mqtt')
  const toggle = page.getByRole('switch', {name:integrations.enable, exact:true})
  await toggle.waitFor()
  assert.equal(await toggle.isChecked(), !original)
  await shot('mqtt-settings')
}

async function reader({base, page, panel, field, open, shot, settingsPage}) {
  for (const path of ['/api/identity/users', '/api/alarms', '/api/integrations/mqtt', '/api/wifi/estado'])
    assert.equal((await page.request.get(base + path)).status(), 403, path)
  const requests = []
  page.on('request', r => {
    const path = new URL(r.url()).pathname
    if (/^\/api\/(alarms|smtp|identity\/users|integrations|backups|conexiones|wifi|radio|ajustes|certificates|config|mqtt|net)(\/|$)/.test(path))
      requests.push(path)
  })
  const link = name => page.locator('[data-destination="' + name + '"] button')
  const search = page.getByRole('search').getByRole('textbox')
  const { es } = JSON.parse(await readFile(new URL('../frontend/src/locales/operations.json', import.meta.url)))
  for (const id of ['alarms', 'external-mqtt', 'wifi']) {
    await settingsPage(id)
    await page.getByText(es.permissionTitle, {exact:true}).waitFor()
    assert.equal(await page.locator('main form').count(), 0)
  }
  await settingsPage('home&group=integrations')
  await link('updates').waitFor()
  assert.equal(await page.getByRole('heading', { name: settings.groupTabs.integrations, exact:true }).count(),0)
  for (const name of ['nodes', 'alarms', 'external-mqtt', 'users', 'backups', 'wifi', 'firmware', 'maintenance'])
    assert.equal(await link(name).count(), 0, name)
  await shot('reader')
  await search.fill('MQTT')
  await page.getByText(settings.emptySearch, {exact:true}).waitFor()
  await search.fill('')
  await open()
  assert.equal(await panel.getByText(t.addDevice, {exact:true}).count(), 0)
  assert.equal(await panel.getByText(t.alarmQuestion, {exact:true}).count(), 0)
  await shot('reader-chat')
  const pending = page.waitForResponse(r => r.url().endsWith('/chat/ask'))
  await button(panel, t.checkGateway).click()
  assert.equal((await (await pending).json()).turn.answer.kind, 'resources')
  assert.equal(await field.inputValue(), '')
  await settingsPage('quarantine')
  await page.getByRole('button', {name:new RegExp('^' + settings.notification.details)}).first().waitFor()
  assert.equal(await page.locator('#quarantine-all').count(), 0)
  assert.equal(await button(page, settings.quarantine.deleteAll).count(), 0)
  await settingsPage('updates')
  await page.getByText(updates.targets.gateway, {exact:true}).first().waitFor()
  assert.equal(await page.locator('#auto45').isDisabled(), true)
  assert(await button(page, updates.check).isEnabled())
  assert.equal(await page.getByRole('button', {name: new RegExp('^' + updates.install)}).count(), 0)
  await shot('reader-updates')
  assert.deepEqual(requests, [])
}

async function operator({page, settingsPage, shot}) {
  const copy = settings.maintenance
  let grant = 'nodes.restart'
  await page.route('**/api/identity/me', async route => {
    const response = await route.fetch()
    const user = await response.json()
    await route.fulfill({response, json:{...user, permissions:[...user.permissions, grant]}})
  })
  for (const [permission, allowed] of [['nodes.restart', copy.restartNode], ['data.manage', copy.counters],
      ['gateway.restart', copy.restartWeb]]) {
    grant = permission
    await settingsPage('maintenance')
    await button(page, allowed).waitFor()
    for (const label of [copy.restartWeb, copy.restartNode, copy.counters])
      assert.equal(await button(page, label).count(), Number(label === allowed), label)
    assert.equal(await page.getByRole('tab').count(), 1)
    await shot('maintenance-' + grant)
  }
}

try {
  for (const width of [1280, 390]) {
    await run(adminPort, width, chat)
    await run(readerPort, width, reader)
    await run(readerPort, width, operator)
  }
  assert.deepEqual(errors, [])
} finally { await browser.close() }
