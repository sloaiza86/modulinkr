// Recorridos de Lirki con el simulador local, su catálogo y su proveedor ficticio.
import assert from 'node:assert/strict'
import { mkdir, readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const [dir, port='58644'] = process.argv.slice(2)
if (!dir || !/^\d{4,5}$/.test(port)) throw Error('usage: lirki_browser.mjs directory [port]')
const t = JSON.parse(await readFile(new URL('../frontend/src/review/lirki.es.json', import.meta.url)))
const messages = JSON.parse(await readFile(new URL('../frontend/src/locales/es.json', import.meta.url)))
const base = 'http://127.0.0.1:' + port
await mkdir(dir, {recursive:true})
const browser = await chromium.launch({...(process.env.CHROMIUM_PATH && {executablePath:process.env.CHROMIUM_PATH})})
const errors = []
const sleep = n => new Promise(resolve=>setTimeout(resolve,n))

async function checkNodeFacts(panel, health, copy) {
  assert.equal(health.kind, 'health')
  assert.deepEqual([health.total, health.online_count, health.offline_count, health.missing_reports], [7, 7, 0, 0])
  assert.deepEqual(health.rows.map(row => [row.origin, row.online, row.report.radio_boots_observed, row.report.fault]),
    [[9, true, 3, 2]])
  const {radio_boots_since: start, attempted_at: attempt, radio_link_recovered_at: recovered, reported_at: received} = health.rows[0].report
  assert(start < attempt && attempt < recovered && recovered <= received)
  await panel.getByText(copy.allOnline.replace('{total}', '7')).waitFor()
  const text = await panel.innerText()
  assert(text.includes(copy.radioMany.replace('{count}', '3')))
  assert(text.includes(copy.rxFault))
  assert(text.includes(copy.recovered.split('{date}')[0].trim()))
  assert(!text.includes(copy.unconfirmed))
  assert(!text.includes('{date}'))
}

async function openWorkspace(page) {
  // Para medir la posición inicial se espera a la preferencia de la cuenta.
  const preference = page.waitForResponse('**/api/ai/chat?preference=true')
  await page.goto(base+'/')
  const response = await preference
  assert.equal(response.status(), 200)
  await response.finished()
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))))
  const tab = page.locator('[data-lirki-toggle]')
  await tab.waitFor()
  return tab
}

async function run(width) {
  const page = await browser.newPage({viewport:{width,height:width===320 ? 620 : 900}, timezoneId:'Europe/Madrid',
    reducedMotion:width===320 ? 'reduce' : 'no-preference',colorScheme:width===1280?'dark':'light'})
  page.setDefaultTimeout(7500)
  page.on('pageerror',e=>errors.push(e.message))
  await page.route(/https?:.*/, route=>route.request().url().startsWith(base+'/') ? route.continue() : route.abort())
  const panel = page.locator('[data-lirki-chat]')
  const field = panel.getByPlaceholder(t.placeholder)
  const by = (parent, name) => parent.getByRole('button',{name,exact:true})
  const shot = async name=> {
    if (name !== 'drag') await page.mouse.move(2, 2)
    await sleep(220)
    assert(await page.evaluate(()=>document.documentElement.scrollWidth <= window.innerWidth+1), 'horizontal overflow')
    if (await panel.isVisible()) assert(await panel.evaluate(el=>el.scrollWidth <= el.clientWidth+1), 'chat overflow')
    await page.screenshot({path:dir+'/'+width+'-'+name+'.png'})
  }
  async function send(text) {
    await field.fill(text)
    const result = page.waitForResponse(r=>r.url().endsWith('/chat/ask'))
    await field.press('Enter')
    const response = await result
    assert.equal(response.status(),200)
    const value = await response.json()
    await panel.getByText(text,{exact:true}).last().waitFor()
    if (!value.form && !value.confirmation) await field.evaluate(input=>input.blur())
    return value.turn.answer
  }
  const tab = await openWorkspace(page)
  await page.evaluate(()=>document.fonts.ready)
  await sleep(350)
  const rect = await tab.boundingBox()
  const mobile = width <= 760
  assert.deepEqual([rect.width, Math.round(rect.height)], mobile ? [46, 51] : [49, 65])
  assert.equal(rect.x + rect.width, width - (mobile ? 6 : 0))
  const bottom = page.viewportSize().height - (mobile ? 58 : 80)
  assert.equal(rect.y, bottom)
  assert.ok(await tab.evaluate(el => {
    const {x, y, width, height} = el.getBoundingClientRect()
    return el.contains(document.elementFromPoint(x + width / 2, y + height / 2))
  }), 'launcher hit target')
  await shot('closed')
  if(width===1440){
    const {x,y}=rect
    await tab.hover()
    await page.getByText(t.ask, {exact:true}).waitFor()
    await page.mouse.move(x+22,y+21)
    await page.mouse.down()
    await sleep(390)
    await page.mouse.move(x-100,y-98)
    await shot('drag')
    await page.mouse.up()
    await sleep(180)
    assert(!await panel.isVisible())
    const moved = (await tab.boundingBox()).y
    assert(Math.abs(moved - y + 119)<1)
    await page.reload()
    await tab.waitFor()
    await sleep(430)
    assert(Math.abs((await tab.boundingBox()).y-moved)<1)
    await tab.focus()
    await page.keyboard.press('Shift+F10')
    await page.getByRole('menuitem',{name:t.center}).click()
    await sleep(200)
    // LauncherPosition reserva 88 px de cabecera y 16 px de margen superior.
    const center = (88 + 16 + bottom) / 2
    assert(Math.abs((await tab.boundingBox()).y - center) < 1)
    await tab.click({button:'right'})
    await page.getByRole('menuitem',{name:t.down}).waitFor()
    await page.keyboard.press('Escape')
  }
  await tab.click()
  await panel.getByText(t.suggestions).waitFor()
  await panel.evaluate(el => Promise.allSettled((el.closest('[role=dialog]') ?? el).getAnimations().map(a => a.finished)))
  const box=await panel.boundingBox()
  const modal = await page.getByRole('dialog').boundingBox()
  const inset = width < 680 ? 0 : 16
  const border = width < 680 ? 0 : 1
  assert.equal(modal.width, width < 680 ? width : 410)
  assert.equal(modal.x + modal.width, width - inset)
  assert.equal(modal.y, inset)
  assert.equal(modal.height, page.viewportSize().height - 2 * inset)
  assert.deepEqual(box, { x: modal.x + border, y: modal.y + border,
    width: modal.width - 2 * border, height: modal.height - 2 * border })
  const first=panel.locator('section button').first()
  await shot('suggestions')
  const draft = width === 390 ? 'Consulta sin terminar' : ''
  if (draft) await field.fill(draft)
  let submissions = 0
  const count = request => { if (request.url().endsWith('/chat/ask')) submissions++ }
  page.on('request', count)
  const submitted = page.waitForResponse(r=>r.url().endsWith('/chat/ask'))
  if (width === 1280) await first.press('Enter')
  else if (width === 390) await first.dblclick()
  else await first.click()
  const response = await submitted
  assert.equal(response.status(),200)
  const sent = response.request().postDataJSON().question
  assert(sent.includes('Sensor del laboratorio'))
  assert.equal((await response.json()).turn.answer.kind,'latest')
  await panel.getByText(sent,{exact:true}).waitFor()
  assert.equal(await field.inputValue(),draft)
  assert.equal(submissions,1)
  page.off('request', count)
  await by(panel,t.newChat).click()
  if(width===1440 || width===320){
    // Se mantiene visible la espera hasta medir la animación, incluso con una respuesta inmediata.
    const gate = Promise.withResolvers()
    await page.route('**/api/ai/chat/ask', async route => {
      await gate.promise
      await route.continue()
    }, {times:1})
    const waiting = send('¿Cuál es la temperatura del laboratorio?')
    const spinner = panel.locator('[data-lirki="chat"][data-active]')
    try {
      await spinner.waitFor()
      assert.equal(await spinner.evaluate(el=>el.getAnimations({subtree:true}).length>0),width!==320)
    } finally { gate.resolve() }
    assert.equal((await waiting).kind,'latest')
    const stats = await send('¿Y la máxima de hoy?')
    assert.deepEqual(stats.channels,[81])
    await panel.getByText(t.chart,{exact:true}).last().waitFor()
    await shot('statistics')
    await by(panel,messages.common.close).click()
    await tab.click()
    await panel.getByText(t.chart,{exact:true}).last().waitFor()
    await by(panel,t.history).click()
    await panel.getByPlaceholder(t.search).fill('laboratorio')
    await shot('history')
    await panel.locator('section button').first().click()
    await panel.getByText(t.chart,{exact:true}).last().waitFor()
    await by(panel,t.newChat).click()
  }
  if(width===1440 || width===390){
    assert.equal((await send('¿Cuál es la temperatura?')).kind,'choice')
    await panel.getByText(t.both).waitFor()
    const options = panel.locator('[role=log] > div').last().locator('button[data-slot=item]')
    const gaps = await options.evaluateAll(items => items.slice(1).map((el, i) =>
      el.getBoundingClientRect().top - items[i].getBoundingClientRect().bottom))
    assert.ok(gaps.length === 2 && gaps.every(gap => gap >= 6.5), 'choice spacing')
    await shot('choice')
    const graph = page.waitForRequest(request => {
      const url = new URL(request.url())
      return url.pathname === '/api/datos/series' && url.searchParams.get('max_puntos') === '2000'
        && url.searchParams.get('channels')?.includes(',')
    })
    await panel.getByText(t.both).click()
    const request = new URL((await graph).url())
    assert.deepEqual(request.searchParams.get('channels').split(',').sort(),['81','93'])
    await sleep(850)
    await shot('graph')
    await panel.waitFor({state:'hidden'})
    await tab.click()
    await by(panel,t.newChat).click()
    assert.equal((await send('¿Cómo añado un dispositivo Modbus?')).kind,'manual')
    await panel.getByText(t.chapter.replace('{chapter}', '8')).click()
    await page.waitForURL(/screen=help.*#chapter-8/)
    await sleep(650)
    await shot('manual')
    await panel.waitFor({state:'hidden'})
    await tab.click()
    await by(panel,t.newChat).click()
  }
  if(width===1440 || width===390 || width===1280){
    const change='Cambia la consigna del laboratorio a 26 °C'
    for(const apply of [false,true]){
      assert.equal((await send(change)).kind,'preview')
      const confirm = panel.locator('[data-lirki-confirm]')
      await confirm.waitFor()
      assert.equal(await page.getByRole('alertdialog').count(),0)
      assert.equal(await confirm.getByRole('button',{name:messages.common.cancel}).evaluate(el=>el===document.activeElement),true)
      await shot(apply?'confirm':'cancel')
      const decision = page.waitForResponse(r=>r.url().endsWith('/chat/decision'))
      await by(confirm,apply?messages.network.apply:messages.common.cancel).click()
      assert.equal((await decision).status(),200)
      if(!apply) await panel.getByText(t.cancelled).waitFor()
      else {
        await panel.getByText(messages.network.nodeDetail.activityStates.awaitingReading).waitFor()
        await shot('waiting')
        await panel.getByText(messages.network.verified).waitFor()
        await shot('verified')
      }
    }
    await by(panel,t.newChat).click()
    await send('Dame una receta de pollo')
    await panel.getByText(t.scope).waitFor()
    await shot('scope')
  }
  await by(panel,t.newChat).click()
  const health = await send('hay algun nodo con salud degradada?')
  await checkNodeFacts(panel, health, t.health)
  assert.equal(await panel.getByText('Sensor del laboratorio', {exact:true}).count(), 0)
  await shot('health')
  if (width === 1440 || width === 390) {
    await by(panel,t.node).click()
    const detail = page.getByRole('dialog').filter({hasText:'Depósito de agua'})
    await detail.getByRole('tab', {name:messages.network.nodeDetail.diagnostics}).click()
    const counter = detail.getByText(messages.network.nodeDetail.radioBootsObserved, {exact:true})
    await counter.waitFor()
    assert.match(await counter.locator('xpath=ancestor::*[@data-slot="item"][1]').innerText(), /\b3\b/)
    await shot('health-diagnostics')
  }
  console.log('verified',width)
  await page.close()
}
async function checkLocale(locale) {
  const {lirki} = JSON.parse(await readFile(new URL('../frontend/src/locales/workspace/'+locale+'.json',import.meta.url)))
  const page = await browser.newPage({viewport:{width:320,height:680}})
  page.on('pageerror',e=>errors.push(e.message))
  page.setDefaultTimeout(7500)
  await page.route(/https?:.*/, async route=>{
    const request = route.request()
    if (!request.url().startsWith(base+'/')) return route.abort()
    if (request.resourceType() !== 'document') return route.continue()
    const response = await route.fetch()
    const body = (await response.text()).replace(/<html[^>]*>/,'<html lang="'+locale+'">')
    return route.fulfill({response,body})
  })
  const tab = await openWorkspace(page)
  await tab.and(page.getByRole('button',{name:lirki.ask,exact:true})).click()
  const panel = page.locator('[data-lirki-chat]')
  await panel.getByText(lirki.suggestions,{exact:true}).waitFor()
  // Las capturas deben mostrar el diálogo y la respuesta una vez terminada la animación de entrada.
  async function waitForEntry(locator) {
    await locator.evaluate(el => Promise.allSettled(el.getAnimations().map(animation => animation.finished)))
    assert.equal(await locator.evaluate(el => getComputedStyle(el).opacity), '1')
  }
  await waitForEntry(page.getByRole('dialog'))
  const field = panel.getByPlaceholder(lirki.placeholder)
  assert(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth+1))
  await page.screenshot({path:dir+'/'+locale+'-mobile.png'})
  const result = page.waitForResponse(r=>r.url().endsWith('/chat/ask'))
  await panel.locator('section').first().getByText(lirki.addDevice,{exact:true}).click()
  const response = await result
  assert.equal(await field.inputValue(),'')
  assert.equal(response.request().postDataJSON().question,lirki.addDevice)
  assert.equal(response.request().postDataJSON().locale,locale)
  const {answer} = (await response.json()).turn
  assert.equal(answer.chapter,8)
  await panel.getByText(lirki.chapter.replace('{chapter}', '8')).waitFor()
  assert(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth+1))
  await panel.getByRole('button',{name:lirki.newChat,exact:true}).click()
  const health = page.waitForResponse(r=>r.url().endsWith('/chat/ask'))
  await field.fill('¿Hay algún nodo con salud degradada?')
  await field.press('Enter')
  await checkNodeFacts(panel, (await (await health).json()).turn.answer, lirki.health)
  await waitForEntry(panel.locator('[role=log] > div').last())
  assert(await panel.evaluate(el => [...el.querySelectorAll('[data-slot="item-description"]')].every(
    item => item.scrollWidth <= item.clientWidth + 1 && item.scrollHeight <= item.clientHeight + 1)))
  await page.screenshot({path:dir+'/'+locale+'-health.png'})
  await page.close()
  console.log('verified',locale)
}

try {
  for(const width of [1440,390,1280,768,320]) await run(width)
  for(const locale of ['en','ca','ca-valencia','eu','gl','oc-aranes']) await checkLocale(locale)
  assert.deepEqual(errors,[])
} finally { await browser.close() }
