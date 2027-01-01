// Se ejecuta con el servidor local de pruebas y un estado de avisos nuevo.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir, readFile } from 'node:fs/promises'
import { join } from 'node:path'

const [port,,output] = process.argv.slice(2)
assert.match(port,/^\d{4,5}$/)
const origin = 'http://127.0.0.1:' + port
const path = '/api/sistema/notificaciones'
const t = JSON.parse(await readFile(new URL('../frontend/src/review/admin-copy.es.json',import.meta.url))).notification
const {chromium} = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright')
const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:['--mute-audio']})
await mkdir(output,{recursive:true})
const failures = []
const writes = []
let simulateFailure = false

async function workspace(width,allowed,notifications) {
  const page = await browser.newPage({viewport:{width,height:800},hasTouch:width<768,locale:'es-ES',
    reducedMotion:width===320?'reduce':'no-preference',serviceWorkers:'block'})
  page.on('pageerror',error=>failures.push(error.message))
  page.setDefaultTimeout(25000)
  await page.route('**/*',async route=>{
    const req=route.request()
    const url=new URL(req.url())
    if (url.origin!==origin) return route.abort()
    if (url.pathname==='/api/identity/me' && !allowed) {
      const response=await route.fetch()
      return route.fulfill({response,json:{...await response.json(),permissions:['readings.view'],canManage:false}})
    }
    if (url.pathname.startsWith(path) && req.method()!=='GET') {
      writes.push({action:url.pathname.slice(path.length),data:req.postDataJSON(),header:req.headers()['x-modulinkr-notifications']})
      if (simulateFailure) return route.fulfill({status:503,json:{detail:'unavailable'}})
    }
    return route.continue()
  })
  const tray=page.locator('.inboxSheet37')
  const rows=tray.locator('.ntRow36')
  const tab=tray.locator('[role=tab]')
  const search=tray.locator('input')
  const trigger=page.locator(width<768?'.mobile-menu37:visible':'[data-slot=sidebar] button:has(.arrival-bell):visible').first()
  async function open(){
    await trigger.click()
    if(width<768) await page.locator('.menuSheet37 button:has(.arrival-bell)').tap()
    await tray.waitFor()
    await tab.first().waitFor()
    assert.equal(await tray.getAttribute('data-side'),width<768?'bottom':'right')
    assert.equal((await tray.boundingBox()).width,Math.min(width,600))
  }
  async function close(){
    await page.keyboard.press('Escape')
    await tray.waitFor({state:'detached'})
    await trigger.evaluate(el=>new Promise((resolve,reject)=>{
      const start=performance.now()
      const check=()=>el===document.activeElement ? resolve(true) :
        performance.now()-start>3000 ? reject(Error('Focus did not return to the opener')) : requestAnimationFrame(check)
      check()
    }))
  }
  if (notifications) await page.route(origin+path+'**',notifications)
  await page.goto(origin+'/?screen=overview')
  await open()
  return {page,tray,rows,tab,search,open,close}
}

try {
  for (const width of [320,390,1420]) {
    const {page,tray,rows,tab,search,close}=await workspace(width,false)
    await rows.first().waitFor()
    await tray.screenshot({path:join(output,width+'-observer.png')})
    assert.equal(await tray.locator('.ntBulk36').count(),0)
    await rows.first().click()
    await tray.locator('.ntDetail36').first().waitFor()
    assert.equal(await tray.locator('.ntAck36').count(),0)
    await tray.screenshot({path:join(output,width+'-details.png')})
    assert(await tray.evaluate(el=>[el,...el.querySelectorAll('.ntTool36,.ntDetail36,.ntList36,.ntContent36')].every(e=>e.scrollWidth<=e.clientWidth+1)))
    await rows.first().click()
    await tab.last().click()
    await search.fill('no-matches-747')
    await tray.getByText(t.emptySearch,{exact:true}).waitFor()
    await tray.getByText(t.resetFilters,{exact:true}).click()
    await rows.first().waitFor()
    await close()
    assert.deepEqual(writes,[])
    console.log('verified read-only access, details, filter, search and focus',width)
    await page.close()
  }
  // Se separan las dos partes de la misma incidencia entre dos páginas.
  const now=Math.floor(Date.now()/1000)
  const events=Array.from({length:51},(_,index)=>({
    id:String(index),key:'gateway',episode:index===50?'episode-0':'episode-'+index,
    title:index===0?'Conexión recuperada':index===50?'Sin conexión · Gateway':'Incidencia '+index,
    detail:'Estado de la conexión',severity:'warning',kind:index===0?'recovered':'opened',
    at:now-index*60,read:false,href:'#/red'
  }))
  const requests=[]
  const history=await workspace(1420,true,async route=>{
    const request=route.request()
    const url=new URL(request.url())
    const offset=Number(url.searchParams.get('offset'))
    if (request.method()!=='GET') {
      requests.push([request.method(),url.pathname,request.postDataJSON(),request.headers()['x-modulinkr-notifications']])
      for (const event of events) event.read=true
    }
    return route.fulfill({json:{active:[],event_count:events.length,inbox_revision:'same',
      events:events.slice(offset,offset+50),unread:events.filter(e=>!e.read).length}})
  })
  await history.tray.locator('.ntMore36 button').click()
  await history.rows.nth(50).waitFor()
  await history.rows.first().click()
  const entries=history.tray.locator('.ntDetail36 ol li span')
  await entries.nth(1).waitFor()
  assert.deepEqual(await entries.allTextContents(),['Sin conexión · Gateway','Conexión recuperada'])
  await history.tray.screenshot({path:join(output,'1420-timeline.png')})
  assert.deepEqual(requests,[])
  await history.tray.getByText(t.ackAll,{exact:true}).click()
  await history.tray.locator('.ntRow36[data-read=true]').nth(50).waitFor()
  assert.deepEqual(requests,[['POST',path+'/leidas',{},'1']])
  await history.page.close()
  console.log('verified pagination, chronological timeline and bulk acknowledgement with prepared responses')
  const {page,tray,rows,open,close}=await workspace(390,true)
  const ack=tray.locator('.ntAck36')
  await rows.first().click()
  await ack.waitFor()
  simulateFailure=true
  await ack.click()
  await page.getByText(t.ackError,{exact:true}).first().waitFor()
  assert.equal(await rows.first().getAttribute('data-read'),'false')
  simulateFailure=false
  await ack.click()
  await tray.locator('.ntRow36[data-read=true]').waitFor()
  assert.deepEqual(writes.map(r=>r.action),['/leidas','/leidas'])
  assert.deepEqual(writes[1].data,{ids:['test-event']})
  await close()
  await page.reload()
  await open()
  await tray.locator('.ntRow36[data-read=true]').waitFor()
  console.log('verified failed attempt, acknowledgement and reload')
  const clear=tray.getByText(t.clearRead,{exact:true})
  await clear.click()
  const dialog=page.getByRole('alertdialog')
  await dialog.waitFor()
  await page.keyboard.press('Escape')
  await dialog.waitFor({state:'detached'})
  assert(await tray.isVisible())
  assert.equal(writes.length,2)
  await clear.click()
  await dialog.getByText(t.clearConfirm,{exact:true}).click()
  await tray.getByText(t.empty,{exact:true}).waitFor()
  assert.deepEqual(writes[2],{action:'/clear-read',data:{confirm:true},header:'1'})
  assert(writes.every(r=>r.header==='1'))
  await page.reload()
  await open()
  await tray.getByText(t.empty,{exact:true}).waitFor()
  assert.deepEqual(failures,[])
  console.log('verified cancel, removal, empty inbox and reload')
} finally {
  await browser.close()
}
