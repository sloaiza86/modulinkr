// Se prueba con gui_v2_workspace_fixture.py --review y contratos de administración simulados.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFile } from 'node:fs/promises'

const require = createRequire(import.meta.url)
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const port = process.argv[2] || '58312'
assert.match(port, /^\d{4,5}$/)
const origin = 'http://127.0.0.1:' + port
const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH})
const json = async path => JSON.parse(await readFile(new URL('../frontend/src/' + path + '.json',import.meta.url)))
const languages = ['es','en','ca','ca-valencia','eu','gl','oc-aranes']

async function run(width,lang) {
  const bundle = lang === 'es' ? {} : await json('locales/workspace/' + lang)
  const admin = bundle['admin-copy'] ?? await json('review/admin-copy.es')
  const fields = bundle['admin-fields'] ?? await json('review/admin-fields.es')
  const messages = bundle.messages ?? await json('locales/es')
  const updates = bundle['updates-copy'] ?? await json('review/updates-copy.es')
  const node = (bundle['node-backup'] ?? await json('locales/node-backup.' + lang)).activation
  const page = await browser.newPage({viewport:{width,height:830},timezoneId:'Europe/Madrid'})
  page.setDefaultTimeout(7500)
  const errors = []
  const button = name => page.getByRole('button',{name,exact:true})
  const settings = section => page.goto(origin+'/?screen=settings&section='+section)
  const check = async step => {
    if (step === 'calendar') await page.locator('.schedule-calendar .rdp-button_next').waitFor()
    await page.evaluate(async () => {
      await document.fonts.ready
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
      const panels = document.querySelectorAll('[role="alertdialog"],[role="dialog"],[data-slot="popover-content"]')
      const motions = Array.from(panels).flatMap(panel=>panel.getAnimations({subtree:true}))
      await Promise.allSettled(motions.filter(item=>item.effect?.getTiming().iterations !== Infinity).map(item=>item.finished))
    })
    const overflow = await page.evaluate(()=>[document.documentElement, ...document.querySelectorAll('[role="dialog"],[role="alertdialog"]')]
      .filter(el=>el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 1)
      .map(el=>[el.tagName,el.clientWidth,el.scrollWidth]))
    assert.deepEqual(overflow,[],[lang,width,step,JSON.stringify(overflow)].join(' '))
    if (process.env.GUI_CHECK_DIR) await page.screenshot({path:process.env.GUI_CHECK_DIR+'/'+lang+'-'+width+'-'+step+'.png'})
  }
  page.on('pageerror',err=>errors.push(err.message))
  await page.route(/.*/,async route=>{
    const req = route.request()
    if (!req.url().startsWith(origin+'/')) return route.abort()
    if (!req.isNavigationRequest()) return route.continue()
    const response = await route.fetch()
    const body = (await response.text()).replace(/<html[^>]*>/,'<html lang="'+lang+'">')
    await route.fulfill({response,body})
  })
  const uid = 'aabbccddeeff'
  const label = 'Estación del invernadero'
  let active = true
  const calls = []
  await page.route('**/api/red/resumen',async route=>{
    const response = await route.fetch()
    const data = await response.json()
    data.state.nodes = active ? [{origin:3,name:label,device_uid:uid}] : []
    await route.fulfill({json:data})
  })
  await page.route('**/api/node-backups/inactive',route=>route.fulfill({json:{
    pending:[],inactive:active ? [] : [{node_id:3,device_uid:uid,name:label,can_reactivate:true}]
  }}))
  await page.route('**/api/node-backups/3/activation',route=>{
    const req = route.request()
    if (req.method()==='GET') return route.fulfill({json:{node_id:3,device_uid:active?uid:null,inactive:active?[]:[uid]}})
    const body = req.postDataJSON()
    calls.push([body,req.headers()['x-modulinkr-csrf']])
    active = body.active
    return route.fulfill({json:{...body,node_id:3,changed_at:99}})
  })
  const choose = async (name,value)=>{
    await page.getByRole('combobox',{name}).click()
    await page.getByRole('option',{name:value}).first().click()
  }
  const alert = page.getByRole('alertdialog')
  await settings('nodes')
  await page.getByRole('tab',{name:admin.node.tasks[1]}).click()
  await choose(fields.fields['f-fuente'].label,fields.fields['f-fuente'].options[1].label)
  await choose(admin.node.editTarget,label)
  await button(node.disable).click()
  await alert.getByText(new RegExp(uid)).waitFor()
  await check('retire')
  await page.keyboard.press('Escape')
  await alert.waitFor({state:'hidden'})
  assert.equal(calls.length,0)
  await button(node.disable).click()
  await alert.getByRole('button',{name:node.disable}).click()
  await alert.waitFor({state:'hidden'})
  await choose(admin.node.editTarget,node.inactive)
  await button(node.enable).waitFor()
  assert.equal(await button(admin.node.import).count(),0)
  await check('inactive')
  await button(node.enable).click()
  await alert.getByRole('button',{name:node.enable}).click()
  await alert.waitFor({state:'hidden'})
  assert.deepEqual(calls.map(([body])=>body.active),[false,true])
  for (const [body,csrf] of calls) {
    assert.equal(body.device_uid,uid)
    assert.match(body.operation_id,/^[0-9a-f]{32}$/)
    assert.ok(csrf)
  }

  const seen = []
  let schedule = null
  const service = {service:'gateway',enabled:false,expires_at:null}
  await page.route('**/api/logs/diagnostico/services',route=>{
    if (route.request().method()==='POST') {
      service.enabled = route.request().postDataJSON().enabled
      service.expires_at = service.enabled ? Date.now()/1000+900 : null
    }
    return route.fulfill({json:{services:[service],server_available:false}})
  })
  await page.route(/\/api\/updates(\/schedules)?$/,route=>{
    const req = route.request()
    if (req.method()==='POST') {
      const body = req.postDataJSON()
      seen.push(body)
      schedule = {...body,version:'0.62.0',state:body.action==='reserve'?'scheduled':'cancelled'}
    }
    const components = ['gateway','server'].map((component,i)=>({
      component,available:'0.62.0',installed:['0.61.0'],newer:true,downloaded:true,
      sha256:String(i+1).repeat(64),notes:[],blocked_by:[],
    }))
    return route.fulfill({json:{automatic:true,checking:false,progress:null,checked_at:Date.now()/1000,schedule,components}})
  })
  await settings('system')
  await button(messages.network.editGatewayName).click()
  const name = page.getByRole('textbox',{name:messages.network.gatewayDisplayName})
  const value = 'Planta Sur '+width+' '+lang
  await name.fill(value)
  await check('name')
  await button(admin.actions.save).click()
  await page.getByText(value,{exact:true}).waitFor()
  await settings('diagnostic')
  await button(admin.enableTrace).click()
  await button(admin.stopTrace).waitFor()
  await check('trace')
  await button(admin.stopTrace).click()
  await button(admin.enableTrace).waitFor()

  let logBatch = 0
  await page.route('**/api/logs/diagnostico?*',route=>{
    const batch = ++logBatch
    const lines = Array.from({length:32},(_,i)=>({
      occurred:1700000000-i,source:'gateway',boot:'test',priority:6,message:'MQTT '+batch+' · '+i,
    }))
    return route.fulfill({json:{lines}})
  })
  await settings('logs&tab=diagnostic')
  const follow = page.getByRole('checkbox',{name:admin.diagnostic.autoScroll})
  const log = page.getByLabel(admin.logsViews.console,{exact:true})
  await log.getByText('MQTT 1 · 0',{exact:true}).waitFor()
  assert.equal(await follow.isChecked(),false)
  await follow.check()
  await log.getByText('MQTT 2 · 0',{exact:true}).waitFor()
  await log.evaluate(el=>{el.scrollTop=84})
  await follow.uncheck()
  await check('diagnostic-log')
  assert.equal(logBatch,2)
  assert.equal(await log.evaluate(el=>el.scrollTop),84)
  await page.getByRole('tab',{name:admin.logsViews.network}).click()
  await follow.waitFor({state:'hidden'})

  await settings('updates')
  const target = width === 390 || width === 1280 ? 'server' : 'gateway'
  await button(updates.install+' · '+updates.targets[target]).click()
  await button(updates.schedule).click()
  await check('schedule')
  await page.locator('#schedule-date').click()
  await check('calendar')
  await page.locator('.schedule-calendar .rdp-button_next').click()
  await page.locator('.schedule-calendar button').filter({hasText:/^15$/}).click()
  const time = page.getByRole('textbox',{name:updates.localTime})
  await time.fill('14:35')
  await time.press('Tab')
  await button(updates.confirmSchedule).click()
  await button(updates.cancelSchedule).waitFor()
  await check('scheduled')
  await button(updates.cancelSchedule).click()
  await page.getByRole('dialog').last().getByRole('button',{name:updates.cancelSchedule,exact:true}).click()
  await page.getByText('· '+updates.cancelled).waitFor()
  assert.deepEqual(seen.map(item=>item.action),['reserve','cancel'])
  assert.equal(seen[0].component,target)
  assert.equal(seen[0].operation_id,seen[1].operation_id)
  assert.equal(seen[0].scheduled_at%60,0)
  assert.deepEqual(errors,[])
  await page.unrouteAll({behavior:'wait'})
  await page.close()
  console.log('verified',lang,width,target)
}

try {
  for (const lang of languages) {
    for (const width of lang==='es'?[320,390,768,1280]:[320,1280]) await run(width,lang)
  }
} finally { await browser.close() }
