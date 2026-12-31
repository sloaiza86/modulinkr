// Se ejecuta contra gui_v2_workspace_fixture.py --usb --review. Solo se usan los puertos simulados.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const port = process.argv[2]
assert.match(port, /^\d{4,5}$/)
const origin = 'http://127.0.0.1:' + port
const engines = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright')
const engine = process.env.PORTAL_BROWSER || 'chromium'
const browser = await engines[engine].launch({ executablePath: engine === 'webkit' ? process.env.WEBKIT_PATH : process.env.CHROMIUM_PATH })

async function densities(page, check) {
  for (const density of ['compact', 'standard', 'comfortable']) {
    await page.evaluate(async value => {
      document.documentElement.dataset.demoDensity = value
      await document.fonts.ready
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
    }, density)
    await check()
  }
}

async function pair(first, second) {
  const [a, b] = await Promise.all([first.boundingBox(), second.boundingBox()])
  assert.ok(a && b)
  if (b.y >= a.y + a.height) {
    assert.ok(Math.abs(a.x - b.x) < 1 && b.y - a.y - a.height >= 6, JSON.stringify({a,b}))
  } else {
    assert.ok(Math.abs(a.y - b.y) < 1 && Math.abs(a.height - b.height) < 1, JSON.stringify({a,b}))
    assert.ok(b.x - a.x - a.width >= 6)
  }
}

async function node(page, chat) {
  if (chat) {
    await page.route('**/api/ai/chat?node=*', route => route.fulfill({ json: {
      provider: { available: true, provider: 'openai' }, suggestions: { pair: [] }, history: [],
    } }))
    await page.route('**/api/ai/chat/ask', route => route.fulfill({ json: {
      id: 'local', revision: 1, form: { origin: 23, identity: '000000000017', radio: false },
      turn: { revision: 1, question: 'Modifica el nodo 23', answer: { kind: 'editor', action: 'node_edit', facts: [] } },
    } }))
  }
  const preference = chat && page.waitForResponse('**/api/ai/chat?preference=true')
  await page.goto(origin + (chat ? '/' : '/?screen=settings&section=nodes'))
  assert.ok(await page.evaluate(() => Boolean(window.__modulinkrTestUsb)))
  if (page.viewportSize().width === 980) {
    await page.evaluate(() => { document.documentElement.dataset.demoSize = 'extraLarge' })
  }
  if (chat) {
    const response = await preference
    await response.finished()
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    const tab = page.locator('[data-lirki-toggle]')
    await tab.click()
    assert.equal(await tab.count(), 0)
    const field = page.locator('[data-lirki-chat] form input').first()
    await field.fill('Modifica el nodo 23')
    await field.press('Enter')
  }
  const editor = page.locator('.nodes39')
  const picker = page.locator('[data-atom-usb-picker]')
  const read = editor.locator('.node-open41')
  await read.click()
  if (chat) {
    await picker.getByRole('button', { name: 'Cancelar', exact: true }).click()
    await picker.waitFor({ state: 'hidden' })
    await read.click()
  }
  await picker.getByRole('button', { name: /000000000017/ }).click()
  if (!chat) await page.getByRole('button', { name: 'Editar configuración', exact: true }).click()
  await page.waitForFunction(() => document.querySelector('#admin-f-name')?.value === 'Supernodo acelerómetro')
  await editor.getByText('Comunicaciones', { exact: true }).click()
  await editor.locator('#admin-f-apnpass').waitFor()
  await densities(page, async () => {
    await pair(editor.locator('#admin-f-apnuser'), editor.locator('#admin-f-apnpass'))
    await pair(editor.locator('#admin-f-minrssi'), editor.locator('#admin-f-hyst'))
  })
  await editor.getByText('Modbus', { exact: true }).click()
  const add = editor.getByRole('button', { name: 'Añadir dispositivo', exact: true })
  const device = editor.locator('[data-slot=item-group] > [role=listitem]').first()
  await device.waitFor()
  const row = await device.boundingBox()
  const button = await add.boundingBox()
  assert.ok(row.y - button.y - button.height >= 12)
  const content = await device.locator('[data-slot=item-content]').boundingBox()
  const actions = await device.locator('[data-slot=item-actions]').boundingBox()
  assert.ok(content.x - row.x >= 10 && row.x + row.width - actions.x - actions.width >= 10)
  await device.getByRole('button', {name: /Editar/}).click()
  const detail = page.locator('[data-modbus-device-view]')
  await detail.waitFor()
  await densities(page, () => pair(detail.locator('input[id$="-device-name"]'), detail.locator('[data-slot=number-input]').first()))
  assert.ok(await detail.evaluate(el => el.scrollWidth <= el.clientWidth + 1))
  const commands = await page.evaluate(() => window.__modulinkrTestUsb.trace.filter(item => item.event === 'cfg'))
  assert.deepEqual(commands.filter(item => item.command === 'CFG.GET').map(item => item.port), [23])
  assert.ok(commands.every(item => ['CFG.HELLO', 'CFG.CONFIG.STATUS', 'CFG.GET'].includes(item.command)))
}

async function contact(page) {
  await page.goto(origin + '/?screen=settings&section=account')
  const form = page.locator('.contact46')
  const phone = form.locator('[data-slot=phone-input]')
  await phone.waitFor()
  await densities(page, async () => {
    const email = await form.locator('#users-email').boundingBox()
    const mobile = await phone.boundingBox()
    assert.ok(email && mobile && Math.abs(email.height - mobile.height) < 1)
    const gap = await form.locator('legend').evaluate(legend => {
      const fields = legend.nextElementSibling.getBoundingClientRect()
      return fields.y - legend.getBoundingClientRect().bottom + parseFloat(getComputedStyle(legend).paddingBottom)
    })
    assert.ok(gap >= 12)
  })
}

async function userSecurity(page) {
  await page.goto(origin + '/?screen=settings&section=users')
  await page.locator('[id^=userEdit46]:visible').nth(1).click()
  await page.locator('#users-section-security').click()
  const actions = page.locator('.securityAction46')
  await actions.last().waitFor()
  await densities(page, async () => {
    const gaps = await actions.locator('legend').evaluateAll(titles => titles.map(title => {
      const text = document.createRange()
      text.selectNodeContents(title)
      return text.getBoundingClientRect().top - title.parentElement.getBoundingClientRect().top
    }))
    assert.ok(gaps.length >= 3 && gaps.every(gap => gap >= 8), 'Separación de los títulos de seguridad: ' + gaps)
  })
  await actions.first().getByRole('button').click()
  const dialog = page.getByRole('dialog')
  await dialog.locator('#users-reset-confirmation').waitFor()
  const footer = dialog.locator('[data-slot=dialog-footer]')
  await densities(page, async () => {
    const margins = await footer.evaluate(row => {
      const bounds = row.getBoundingClientRect()
      const style = getComputedStyle(row)
      return Array.from(row.querySelectorAll('button'), button => {
        const rect = button.getBoundingClientRect()
        return Math.min(rect.left - bounds.left - parseFloat(style.paddingLeft),
          bounds.right - rect.right - parseFloat(style.paddingRight))
      })
    })
    assert.ok(margins.length === 2 && margins.every(margin => margin >= -1), 'Márgenes de las acciones: ' + margins)
  })
  await footer.getByRole('button').first().click()
  await dialog.waitFor({state: 'hidden'})
}

async function userDeletion(page) {
  const editors = page.locator('[id^=userEdit46]:visible')
  const remove = page.locator('[aria-describedby=users-delete-help]')
  const dialog = page.getByRole('alertdialog')
  const confirm = dialog.locator('#users-delete-confirm')
  const buttons = dialog.getByRole('button')
  let state, selected
  const sent = []
  const directory = '**/api/identity/users'
  const operation = '**/api/identity/operations/delete'
  await page.route(directory, async route => {
    if (!state) {
      state = await (await route.fetch()).json()
      for (const account of state.accounts) account.deletionProtection = account.id === state.actorId ? 'self' : null
      state.pendingAccountCleanup = 0
    }
    await route.fulfill({ json: state })
  })
  await page.route(operation, async route => {
    sent.push(route.request().postDataJSON())
    if (sent.length === 1) return route.fulfill({ status: 409, json: { detail: 'user_revision_conflict' } })
    state.accounts = state.accounts.filter(a => a.id !== selected.id)
    state.revision++
    state.pendingAccountCleanup = 1
    await route.fulfill({ json: state })
  })
  try {
    await page.goto(origin + '/?screen=settings&section=users')
    const row = editors.nth(1)
    const id = (await row.getAttribute('id')).slice('userEdit46-'.length)
    selected = state.accounts.find(a => a.id === id)
    await row.click()
    await page.locator('#users-section-security').click()
    await remove.click()
    await confirm.fill(selected.username + ' ')
    assert.ok(await buttons.last().isDisabled())
    await confirm.fill(selected.username)
    assert.ok(await buttons.last().isEnabled())
    await buttons.first().click()
    await dialog.waitFor({state: 'hidden'})
    assert.equal(sent.length, 0)
    await remove.click()
    assert.equal(await confirm.inputValue(), '')
    await confirm.fill(selected.username)
    await buttons.last().click()
    await dialog.getByRole('alert').waitFor()
    assert.equal(sent.length, 1)
    const initial = sent[0]
    assert.equal(initial.subject, selected.id)
    assert.deepEqual(initial.data, { username: selected.username })
    assert.equal(initial.revision, state.revision)
    assert.ok(initial.requestId)
    await buttons.last().click()
    await dialog.waitFor({state: 'hidden'})
    await page.getByText('Hay datos personales pendientes de eliminar').waitFor()
    assert.equal(sent.length, 2)
    assert.deepEqual(sent[1], initial)
    assert.equal(await page.locator('[id="userEdit46-' + id + '"]').count(), 0)
    state.pendingAccountCleanup = 0
    for (const account of state.accounts) account.deletionProtection = 'initial'
    await page.getByRole('button', {name: 'Actualizar estado', exact: true}).click()
    await page.getByText('Hay datos personales pendientes de eliminar').waitFor({state:'hidden'})
    await editors.nth(1).click()
    await page.locator('#users-section-security').click()
    assert.ok(await remove.isDisabled())
  } finally {
    await page.unroute(directory)
    await page.unroute(operation)
  }
}

async function backups(page) {
  await page.goto(origin + '/?screen=settings&section=backups')
  await page.getByRole('tab', {name: 'Copias automáticas'}).click()
  const time = page.locator('.bk45-pair:visible').last()
  for (const name of ['Diaria', 'Semanal']) {
    await page.getByText(name, { exact: true }).click()
    await time.waitFor()
    await densities(page, () => pair(time.locator('input[placeholder="03:00"]'), time.locator('[data-slot=number-input]')))
  }
  await page.getByRole('tab', {name: 'Restaurar Servidor'}).click()
  const buttons = page.locator('.bk45-import button')
  await buttons.first().waitFor()
  await densities(page, () => pair(buttons.first(), buttons.last()))
  assert.ok(await buttons.last().isDisabled())
}

try {
  for (const width of [1440, 980, 390, 320]) {
    const page = await browser.newPage({ viewport: { width, height: 850 }, hasTouch: width < 600, reducedMotion: 'reduce' })
    const errors = []
    page.on('pageerror', e => errors.push(e.message))
    await page.route('**/*', route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort())
    page.setDefaultTimeout(15000)
    try {
      await contact(page)
      await userSecurity(page)
      await userDeletion(page)
      await backups(page)
      await node(page, false)
      await node(page, true)
      assert.deepEqual(errors, [])
      console.log('verified forms', engine, width)
    } finally { await page.close() }
  }
} finally { await browser.close() }
