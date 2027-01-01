// Se ejecuta contra gui_v2_workspace_fixture.py --review en el equipo de pruebas.
import assert from 'node:assert/strict'
import {createRequire} from 'node:module'
import {readFile} from 'node:fs/promises'

const require = createRequire(import.meta.url)
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const port = process.argv[2] || '58312'
assert.match(port, /^\d{4,5}$/)
const origin = 'http://127.0.0.1:' + port
const copy = JSON.parse(await readFile(new URL('../frontend/src/review/review-copy.es.json', import.meta.url)))
const usersCopy = JSON.parse(await readFile(new URL('../frontend/src/review/users-copy.es.json', import.meta.url)))
const engine = process.env.PLAYWRIGHT_BROWSER || 'chromium'
assert(['chromium', 'webkit'].includes(engine))
const browser = engine === 'webkit'
  ? await webkit.launch({executablePath:process.env.WEBKIT_PATH})
  : await chromium.launch({executablePath:process.env.CHROMIUM_PATH})
const errors = []

async function openPage(width,hasTouch=false) {
  const page = await browser.newPage({viewport:{width,height:900},locale:'es-ES',hasTouch})
  page.setDefaultTimeout(7500)
  page.on('pageerror',error=>errors.push(error.message))
  await page.route(/.*/,route=>route.request().url().startsWith(origin+'/') ? route.continue() : route.abort())
  return page
}

async function selectRemoteNode() {
  const page = await openPage(390,true)
  await page.goto(origin+'/?screen=settings&section=nodes')
  const panel = page.locator('.network39[data-section39="nodes"]')
  await panel.getByRole('tab').nth(1).tap()
  const source = panel.locator('#admin-f-fuente')
  if ((await source.innerText()).includes('USB')) {
    await source.tap()
    await page.getByRole('option',{name:/Por red/}).tap()
  }
  await panel.locator('.node-open41').tap()
  const input = page.locator('#admin-f-lora-nodo')
  for (const index of [1,0]) {
    await input.tap()
    const option = page.getByRole('option').nth(index)
    const label = await option.innerText()
    await option.tap()
    await option.waitFor({state:'hidden'})
    assert.equal(await input.inputValue(),label)
    assert(await panel.locator('#admin-f-id').isDisabled())
  }
  await page.close()
}

async function moveWhileLoadingPosition() {
  const page = await openPage(1280)
  const preference = '**/api/ai/chat?preference=true'
  let release
  const ready = new Promise(resolve => { release = resolve })
  await page.route(preference,async route => {
    await ready
    await route.fulfill({json:{key:'test-position'}})
  })
  const pending = page.waitForRequest(preference)
  await page.goto(origin+'/')
  await pending
  const tab = page.locator('[data-lirki-toggle]')
  await tab.waitFor()
  const {x,y} = await tab.boundingBox()
  await page.mouse.move(x+20,y+20)
  await page.mouse.down()
  await page.locator('[data-lirki-toggle][data-moving]').waitFor()
  const response = page.waitForResponse(preference)
  release()
  await (await response).finished()
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))
  await page.mouse.move(x+20,y-130,{steps:5})
  await page.mouse.up()
  await page.waitForFunction(()=>localStorage.getItem('modulinkr-lirki:test-position')!==null)
  assert(Math.abs((await tab.boundingBox()).y-y+150)<2)
  await page.reload()
  await page.waitForFunction(y=>Math.abs(document.querySelector('[data-lirki-toggle]')?.getBoundingClientRect().y-y+150)<2,y)
  await page.close()
}

async function tapEdge(page, button, offset) {
  await button.waitFor()
  await page.evaluate(()=>document.fonts.ready)
  await button.evaluate(el=>el.scrollIntoView({block:'center',behavior:'instant'}))
  const point = await button.evaluate((el,offset)=>{
    const {x,y,width,height} = el.getBoundingClientRect()
    const midX = x + width/2
    const midY = y + height/2
    const hit = (x,y)=>el.contains(document.elementFromPoint(x,y))
    return {
      x:midX,y:midY+offset,
      bothEdges:hit(midX,midY-21.5) && hit(midX,midY+21.5),
      overlaps:hit(x-2,midY) || hit(x+width+2,midY)
    }
  },offset)
  assert(point.bothEdges && !point.overlaps,JSON.stringify(point))
  await page.touchscreen.tap(point.x,point.y)
}

async function longSelectOptions(width) {
  const page = await openPage(width,width < 768)
  for (const [section,selector] of [
    ['quarantine','#quar-reason'],
    ['timezone','#tz-select'],
    ['backups',null],
  ]) {
    await page.goto(origin+'/?screen=settings&section='+section)
    if (section === 'backups') await page.getByRole('tab').nth(1).click()
    const field = selector ? page.locator(selector) : page.getByLabel('Zona horaria',{exact:true})
    await field.waitFor()
    await page.evaluate(()=>document.fonts.ready)
    const previous = await field.innerText()
    const height = (await field.boundingBox()).height
    await field.click()
    const options = page.getByRole('option')
    await options.first().waitFor()
    const clipped = await options.evaluateAll(items=>items.filter(item=>
      item.scrollWidth>item.clientWidth+1 || item.scrollHeight>item.clientHeight+1
    ).map(item=>item.innerText))
    assert.deepEqual(clipped,[],section+' '+width)
    const choice = section === 'quarantine' ? options.last() : options.filter({hasText:'America/North_Dakota/New_Salem'})
    const label = await choice.innerText()
    await choice.click()
    const value = section === 'timezone' ? field.locator('span').first() : field.locator('[data-slot=select-value]')
    assert.equal(await value.innerText(),label)
    assert(await value.evaluate(el=>el.scrollWidth<=el.clientWidth+1 && el.scrollHeight<=el.clientHeight+1))
    assert.equal((await field.boundingBox()).height,height)
    await field.click()
    await page.getByRole('option',{name:previous,exact:true}).click()
    assert.equal(await field.innerText(),previous)
  }
  await page.close()
  console.log('verified long selections',width)
}

async function touchControls(width) {
  const page = await openPage(width,true)
  for (const [screen,selector,attribute,index] of [
    ['modbus','#command-mode47 [aria-pressed]','aria-pressed',1],
    ['visualization','.range34 [data-slot=toggle-group-item]','aria-pressed',2],
    ['overview','.node-sections > section:first-child [data-slot=toggle-group-item]','aria-pressed',2],
    ['detail','[data-reading-history] [data-slot=toggle-group-item]','aria-pressed',2],
  ]) {
    if (screen === 'detail') {
      await page.locator('.node-sections [data-module-kind=reading]').first().tap()
      await page.locator('[data-reading-history]').waitFor()
      await page.evaluate(()=>Promise.all(document.querySelector('[data-reading-history]').getAnimations().map(a=>a.finished)))
    } else {
      await page.goto(origin+'/?screen='+screen)
    }
    const buttons = page.locator(selector)
    for (const [i,offset] of [[index,-21],[index-1,21]]) {
      const button = buttons.nth(i)
      await tapEdge(page,button,offset)
      assert.equal(await button.getAttribute(attribute),'true',screen+' '+width)
    }
  }
  await page.goto(origin+'/?screen=settings&section=users')
  const pencil = page.locator('[data-user-directory] [id^=userEdit46]').first()
  for (const offset of [-21,21]) {
    const account = await pencil.getAttribute('aria-label')
    await tapEdge(page,pencil,offset)
    const name = await page.locator('[role=tablist]:has(#users-section-data)').getAttribute('aria-label')
    assert.equal(account,usersCopy.editAccount.replace('{username}',name))
    await page.getByRole('button',{name:usersCopy.back,exact:true}).tap()
    await pencil.waitFor()
  }
  await page.close()
  console.log('verified touch controls',width)
}

async function previewAlignment() {
  const page = await openPage(320)
  await page.addInitScript(()=>localStorage.setItem('modulinkr-style','geist:titanium:large:comfortable'))
  await page.goto(origin+'/?screen=settings&section=appearance')
  const header = page.locator('.sample46 .value46')
  await header.waitFor()
  await page.evaluate(()=>document.fonts.ready)
  for (const width of [320,390,768,1280]) {
    await page.setViewportSize({width,height:900})
    const delta = await header.evaluate(el=>{
      const center = selector=>{
        const {y,height} = el.querySelector(selector).getBoundingClientRect()
        return y + height/2
      }
      return center('strong') - center('[data-slot=badge]')
    })
    assert(Math.abs(delta)<=1,'preview '+width+' '+delta)
  }
  await page.close()
  console.log('verified preview alignment')
}

async function appearance(width, mode) {
  const page = await openPage(width)
  await page.addInitScript(mode=>{
    if (mode === 'blocked') {
      Object.defineProperty(window,'localStorage',{get(){throw new DOMException('Storage disabled','SecurityError')}})
      return
    }
    if (mode) localStorage.setItem('modulinkr-interface',mode)
    localStorage.setItem('modulinkr-style','geist:titanium:standard:compact')
    localStorage.setItem('modulinkr-theme','dark')
  },mode)
  await page.goto(origin+'/?screen=settings&section=appearance')
  await page.locator('#appearance-palette').waitFor()
  assert.equal(await page.locator('#appearance-palette button').count(),5)
  assert.equal(await page.locator('#interface-choice').count(),0)
  assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth))
  if (mode !== 'blocked') {
    const saved = await page.evaluate(()=>{
      const {demoAccent,demoDensity,theme}=document.documentElement.dataset
      return [localStorage.getItem('modulinkr-interface'),demoAccent,demoDensity,theme]
    })
    assert.deepEqual(saved,[null,'titanium','compact','dark'])
  }
  await page.close()
  console.log('verified appearance',width,mode)
}

async function metrics(language) {
  const page = await openPage(320)
  await page.route(origin+'/?screen=overview',async route=>{
    const response = await route.fetch()
    const body = (await response.text()).replace(/<html[^>]*>/,'<html lang="'+language+'">')
    await route.fulfill({response,body})
  })
  await page.goto(origin+'/?screen=overview')
  const groups = page.locator('.metricsPane .readkeys')
  await groups.nth(1).waitFor()
  await page.evaluate(()=>document.fonts.ready)
  for (const width of [320,360,390,1280,1420,2560,320]) {
    await page.setViewportSize({width,height:900})
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))
    const result = await groups.evaluateAll(grids=>grids.map(grid=>{
      const split = []
      const orientations = new Set()
      for (const button of grid.querySelectorAll('[data-kpi]')) {
        const label = button.querySelector('.ktext > span').firstChild
        for (const match of label.data.matchAll(/[\p{L}\p{M}]+/gu)) {
          const range = document.createRange()
          range.setStart(label,match.index)
          range.setEnd(label,match.index+match[0].length)
          if (range.getClientRects().length > 1) split.push(match[0])
        }
        const gauge = button.querySelector('.dial').getBoundingClientRect()
        const caption = button.querySelector('.ktext').getBoundingClientRect()
        const value = button.querySelector('.amount').getBoundingClientRect()
        if (caption.top >= Math.max(gauge.bottom,value.bottom) - 0.5) orientations.add('column')
        else if (caption.left >= gauge.right - 0.5 && caption.right <= value.left + 0.5) orientations.add('row')
        else orientations.add('overlap')
      }
      return {split,orientations:[...orientations],selected:grid.querySelectorAll('[aria-pressed=true]').length}
    }))
    assert.equal(result.length,2)
    for (const {split,orientations,selected} of result) {
      assert.deepEqual(split,[],language+' '+width+' '+split.join(', '))
      assert.equal(orientations.length,1)
      assert(!orientations.includes('overlap'),language+' '+width)
      if (width === 2560 || (width === 1420 && language === 'es')) assert.deepEqual(orientations,['row'],language+' '+width)
      if (width <= 390 || (width === 1280 && language === 'es')) assert.deepEqual(orientations,['column'],language+' '+width)
      assert.equal(selected,1)
    }
  }
  await page.close()
  console.log('verified metrics',language)
}

async function accessRoutes(width) {
  const page = await openPage(width,width<768)
  const {access} = JSON.parse(await readFile(new URL('../frontend/src/locales/es.json',import.meta.url)))
  // La prueba abre el mismo cliente con datos locales y sin iniciar ninguna instalación.
  const index = await (await page.request.get(origin+'/login')).text()
  const respond = (path,json) => page.route(origin+path,route=>route.fulfill({json}))
  await respond('/auth/session',{step:'select_factor',csrf_token:'fixture',factors:[
    {id:'otp',label:'otp'},{id:'recovery',label:'recovery'}
  ]})
  await page.goto(origin+'/login')
  for (const name of [access.otpOption,access.recoveryOption]) {
    await page.getByRole('button',{name,exact:true}).waitFor()
  }
  await page.route(origin+'/setup',route=>route.fulfill({contentType:'text/html',body:index}))
  await respond('/api/setup',{locale:null,platform:'native'})
  await respond('/api/setup/unlock',{locale:'es',platform:'native'})
  await respond('/api/setup/radio',{ok:true})
  await respond('/api/setup/radio-hardware',{ok:true})
  await respond('/api/setup/ssh-key',{key:'fixture'})
  const radioRequests = []
  page.on('request', request => {
    if (request.url().startsWith(origin+'/api/setup/radio')) {
      radioRequests.push([new URL(request.url()).pathname,request.method(),request.postDataJSON()])
    }
  })
  for (const mode of ['new','restore']) {
    await page.goto(origin+'/setup')
    await page.locator('#setup-entry-language').click()
    await page.getByRole('option',{name:'Español'}).click()
    await page.locator('#setup-entry-'+mode).click()
    await page.locator('#setup-license-title').waitFor()
    assert.equal(await page.locator('.setup-photo').count(),0)
    await page.locator('[aria-labelledby=setup-license-title] [data-slot=card-footer] button').last().click()
    const code = page.locator('#review-code')
    await code.fill('12345678')
    await code.press('Enter')
    if (mode === 'new') {
      await page.locator('#setup-radio-region').click()
      await page.getByRole('option',{name:'EU868',exact:true}).click()
      await page.locator('#setup-radio-band').click()
      await page.getByRole('option',{name:'LF',exact:true}).click()
      await page.locator('#setup-radio-mismatch').waitFor()
      assert.equal(await page.locator('#setup-radio-band').getAttribute('aria-describedby'),'setup-radio-mismatch')
      assert.ok(await page.locator('#setup-radio-confirmed').isDisabled())
      assert.ok(await page.locator('form button[type=submit]').last().isDisabled())
      assert.equal(radioRequests.length,0)
      const controls = await page.locator('.setup-radio-grid :is([data-slot=select-trigger],[data-slot=number-input])')
        .evaluateAll(items=>items.map(el=>el.getBoundingClientRect().height))
      assert.equal(controls.length,8)
      assert.ok(controls.every(h=>h===controls[0] && h>=(width<768?44:40)),JSON.stringify(controls))
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    } else {
      assert.equal(await page.locator('#setup-radio-region').count(),0)
      assert.equal(await page.locator('#setup-radio-frequency_hz').count(),0)
    }
    await page.locator('#setup-radio-band').click()
    await page.getByRole('option',{name:'HF',exact:true}).click()
    assert.equal(await page.locator('#setup-radio-mismatch').count(),0)
    await page.locator('label[for="setup-radio-confirmed"]').click()
    await page.locator('form button[type=submit]').last().click()
    await page.locator(mode==='new' ? '#review-address' : '#setup-backup-title').waitFor()
    assert.deepEqual(radioRequests.splice(0),mode==='new'
      ? [['/api/setup/radio','POST',{
        region:'EU868',frequency_hz:869525000,bw_khz:125,sf:7,tx_power_dbm:10,
        network_id:1,max_ttl:4,band:'HF',confirmed:true,
      }]]
      : [['/api/setup/radio-hardware','POST',{band:'HF',confirmed:true}]])
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  }
  await page.close()
  console.log('verified access and installation entry',width)
}

async function overviewAlignment() {
  const page = await openPage(320,true)
  await page.goto(origin+'/?screen=overview')
  await page.locator('.node-sections [data-apply34]').first().waitFor()
  await page.evaluate(()=>document.fonts.ready)
  const widths = [320,360,390,767,768,918,1024,1280,1420,1920,2560]
  for (const width of widths) {
    await page.setViewportSize({width,height:900})
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))
    const result = await page.evaluate(()=>{
      const visible = el => el?.clientWidth > 0
      const center = el => {
        const rect = el.getBoundingClientRect()
        return rect.top+rect.height/2
      }
      const offsets = []
      const check = (elements,label) => {
        const centers = elements.map(center)
        if (Math.max(...centers)-Math.min(...centers)>1) offsets.push({label,centers})
      }
      for (const link of document.querySelectorAll('.metricsPane .hist')) {
        check([link,link.querySelector('svg'),link.querySelector('button')],'metric-history')
      }
      const icons = Array.from(document.querySelectorAll('.topline .technology-slot')).filter(visible)
      const rows = new Set(icons.map(icon=>icon.parentElement))
      const counts = []
      for (const row of rows) {
        const group = icons.filter(icon=>icon.parentElement===row)
        counts.push(group.length)
        check(group,'protocols')
      }
      let actions = 0
      for (const form of document.querySelectorAll('.node-sections form')) {
        const apply = form.querySelector('[data-apply34]')
        if (!visible(apply)) continue
        const editor = form.querySelector('[data-control-slot=editor]')
        const history = form.querySelector('[data-control-history]')
        if (!visible(editor) || !visible(history)) {
          offsets.push({label:'missing editor or history'})
          continue
        }
        check([apply,history],'history')
        if (editor.getBoundingClientRect().right<=apply.getBoundingClientRect().left) check([editor,apply],'editor')
        actions++
      }
      return {counts,actions,offsets,overflow:document.documentElement.scrollWidth-innerWidth}
    })
    assert.deepEqual(result.offsets,[],String(width)+' '+JSON.stringify(result))
    assert.ok(result.counts.includes(2),JSON.stringify(result))
    assert.ok(result.actions>=4)
    const links = page.locator('.metricsPane .hist button')
    assert.equal(await links.count(),2)
    for (let i=0;i<2;i++) {
      if (width<768) await tapEdge(page,links.nth(i),i ? 21 : -21)
      else await links.nth(i).click()
      await page.locator('[data-reading-history]').waitFor()
      await page.keyboard.press('Escape')
      await page.locator('[data-reading-history]').waitFor({state:'hidden'})
    }
    assert.ok(result.overflow<=0)
  }
  // El supernodo aparece en la segunda página del banco de pruebas local.
  await page.locator('.endPages .stepper button').last().click()
  const technologies = page.locator('.station .marks[data-count="4"] .technology-slot')
  await technologies.last().waitFor()
  for (const width of widths) {
    await page.setViewportSize({width,height:900})
    const centers = await technologies.evaluateAll(items=>items.filter(item=>item.clientWidth).map(item=>{
      const {top,height} = item.getBoundingClientRect()
      return top+height/2
    }))
    assert.equal(centers.length,4)
    assert.ok(Math.max(...centers)-Math.min(...centers)<=1,width+' '+centers.join(', '))
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  }
  await page.close()
  console.log('verified control and protocol alignment',widths.length)
}

async function about() {
  const page = await openPage(320)
  await page.goto(origin+'/?screen=settings&section=about')
  const about = page.locator('[data-about]')
  await about.waitFor()
  const symbol = about.locator('[data-academic-marks] img').first()
  await symbol.evaluate(image=>image.decode())
  const master = await readFile(new URL('../frontend/src/assets/welcome/Q0.svg', import.meta.url),'utf8')
  const [type,data] = (await symbol.getAttribute('src')).split(',')
  assert.equal(type,'data:image/svg+xml;base64')
  assert.equal(Buffer.from(data,'base64').toString('utf8'),master.replaceAll('#FAF9F5','#0A171D'))
  assert.deepEqual(await about.evaluate(async panel=>{
    await document.fonts.ready
    return [document.documentElement,...panel.querySelectorAll('a')]
      .filter(el=>el.scrollWidth>el.clientWidth+1 || el.getBoundingClientRect().right>innerWidth+1)
      .map(el=>el.tagName)
  }),[])
  await page.close()
  console.log('verified about',320)
}

async function topology() {
  const page = await openPage(1380)
  const viewport = page.locator('.topoViewport31')
  const rail = page.locator('aside.rail')
  const leave = async () => {
    await rail.getByRole('button',{name:'Resumen de red',exact:true}).click()
    await viewport.waitFor({state:'detached'})
  }
  const enter = async () => {
    await rail.getByRole('button',{name:copy.topology.title,exact:true}).click()
    await viewport.waitFor()
  }
  let attempts = 0
  let release
  const pending = new Promise(resolve=>{ release = resolve })
  const asset = /\/assets\/vis-network\.min-[\w-]+\.js$/
  await page.route(asset,async route=>{
    assert.equal(new URL(route.request().url()).origin,origin)
    if (++attempts === 1) return route.abort()
    await pending
    return route.continue()
  })
  try {
    await page.goto(origin+'/?screen=topology')
    await viewport.getByText(copy.topology.loadError,{exact:true}).waitFor()
    await page.evaluate(()=>window.initialDocument=document)
    await page.setViewportSize({width:1280,height:900})
    await leave()
    assert.equal(attempts,1)
    const retry = page.waitForRequest(asset)
    await enter()
    await retry
    await leave()
    await enter()
    release()
    const canvas = viewport.locator('canvas')
    await canvas.waitFor()
    await leave()
    await enter()
    await canvas.waitFor()
    assert.equal(await canvas.count(),1)
    assert.equal(attempts,2)
    assert(await page.evaluate(()=>window.initialDocument===document))
  } finally {
    release()
    await page.close()
  }
  console.log('verified topology retry')
}

try {
  await selectRemoteNode()
  await moveWhileLoadingPosition()
  for (const width of [320,1420]) await accessRoutes(width)
  for (const width of [320,390,1420]) await longSelectOptions(width)
  for (const width of [320,390,768]) await touchControls(width)
  await previewAlignment()
  for (const [width,mode] of [[320,'previous'],[390,null],[768,'blocked'],[1280,'current'],[1440,'previous']]) {
    await appearance(width,mode)
  }
  for (const language of ['es','ca','ca-valencia','eu','gl','oc-aranes','en']) await metrics(language)
  await overviewAlignment()
  await about()
  await topology()
  assert.deepEqual(errors,[])
} finally {
  await browser.close()
}
