// Se ejecuta con el servidor local de pruebas. Ninguna acción llega al banco.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'

const [port,,output] = process.argv.slice(2)
assert.match(port,/^\d{4,5}$/)
const origin = 'http://127.0.0.1:' + port
const {chromium} = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright')
const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:['--mute-audio']})
await mkdir(output,{recursive:true})
const failures = []
try {
  for (const width of [320,390]) {
    const page = await browser.newPage({viewport:{width,height:720},hasTouch:true,locale:'es-ES',
      reducedMotion:width===320?'reduce':'no-preference',serviceWorkers:'block'})
    page.on('pageerror',error=>failures.push(error.message))
    const writes=[]
    const actions=[]
    page.setDefaultTimeout(45000)
    let unread=0
    // Se observan la reproducción real y los movimientos sin alterar su ejecución.
    await page.addInitScript(()=>{
      window.bellEffects=[]
      window.audioPlays=[]
      const animate=Element.prototype.animate
      Element.prototype.animate=function(...args){
        const effect=animate.apply(this,args)
        if (this.closest('.menuSheet37 .arrival-bell') && !this.closest('.place47')) {
          window.bellEffects.push(effect.effect.getTiming().duration)
        }
        return effect
      }
      const play=HTMLMediaElement.prototype.play
      HTMLMediaElement.prototype.play=function(...args){
        const audio={src:this.src,started:false}
        window.audioPlays.push(audio)
        this.addEventListener('playing',()=>{audio.started=true},{once:true})
        return play.apply(this,args)
      }
    })
    await page.route('**/*',async route=>{
      const req=route.request()
      const url=new URL(req.url())
      if (url.origin!==origin) return route.abort()
      if (url.pathname==='/logout') {
        actions.push(url.pathname)
        return route.fulfill({contentType:'text/html',body:'<p>Logout</p>'})
      }
      if (url.pathname.includes('notificaciones') && req.method()!=='GET') writes.push(url.pathname)
      if (url.pathname==='/api/sistema/notificaciones' && req.method()==='GET') {
        const response=await route.fetch()
        const data=await response.json()
        const events=Array.from({length:unread},(_,i)=>({...data.events[0],id:String(i+1),read:false}))
        return route.fulfill({response,json:{...data,events,unread,event_count:unread}})
      }
      return route.continue()
    })
    const first=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/sistema/notificaciones')
    await page.goto(origin+'/?screen=overview')
    await first
    const open=page.locator('.mobile-menu37:visible')
    const menu=page.locator('.menuSheet37')
    const inbox=page.locator('.inboxSheet37')
    const show = async () => {
      await open.tap()
      await menu.waitFor()
      assert.equal(await menu.locator('nav button').count(),9)
      assert.equal(await menu.locator('nav button[aria-current=page]').count(),1)
      assert(await menu.locator('nav').evaluate(el=>el.scrollWidth===el.clientWidth))
    }
    await show()
    await page.keyboard.press('Escape')
    await menu.waitFor({state:'detached'})
    await page.waitForFunction(()=>document.activeElement?.classList.contains('mobile-menu37'))
    await show()
    const notifications=menu.locator('nav button').nth(5)
    assert.equal(await notifications.locator('.bellCount47').count(),0)
    const arrival=async (next,muted)=>{
      await page.evaluate(()=>{window.bellEffects=[]})
      unread=next
      await page.waitForFunction(value=>document.querySelector('.menuSheet37 .bellCount47')?.textContent===String(value),next)
      if (!muted) await page.waitForFunction(()=>window.audioPlays[0]?.started)
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))
      const state=await page.evaluate(()=>({sounds:window.audioPlays.length, effects:window.bellEffects}))
      console.log('arrival',width,next,muted,state)
      assert.equal(state.sounds,1)
      assert.deepEqual(state.effects,width===320?[]:[800,745,590,590,next===1?200:320])
    }
    await arrival(1,false)
    await page.keyboard.press('Escape')
    await menu.waitFor({state:'detached'})
    await page.locator('.workspace-actions:visible button').first().tap()
    await page.waitForFunction(()=>localStorage.getItem('modulinkr-muted')==='1')
    await show()
    await arrival(2,true)
    const count=await notifications.getAttribute('aria-label')
    await notifications.tap()
    await inbox.waitFor()
    await menu.waitFor({state:'detached'})
    await inbox.locator('[role=tab]').first().waitFor()
    await page.screenshot({path:join(output,width+'-inbox.png')})
    await inbox.locator('[data-slot=sheet-close]').tap()
    await inbox.waitFor({state:'detached'})
    await show()
    assert.equal(await notifications.getAttribute('aria-label'),count)
    assert.deepEqual(writes,[])
    console.log('verified first tap, Escape, focus and unread inbox',width)
    for (const [index,destination] of [[1,'topology'],[2,'locations'],[3,'visualization'],[4,'modbus'],[6,'settings'],[7,'help'],[0,'overview']]) {
      await menu.locator('nav button').nth(index).tap()
      await menu.waitFor({state:'detached'})
      await page.waitForURL(url=>url.searchParams.get('screen')===destination)
      if (destination==='overview') await page.locator('[data-equipment]').first().waitFor()
      await show()
      assert.equal(await menu.locator('nav button').nth(index).getAttribute('aria-current'),'page')
      console.log('verified navigation',width,destination)
    }
    await page.setViewportSize({width:980,height:720})
    await menu.waitFor({state:'detached'})
    await page.locator('[data-sidebar=menu-button]').first().waitFor()
    await page.setViewportSize({width,height:720})
    await open.waitFor()
    assert.equal(await menu.count(),0)
    await show()
    await menu.locator('nav button').last().tap()
    await page.waitForURL(origin+'/logout')
    assert.deepEqual(actions,['/logout'])
    console.log('verified resize and logout route',width)
    await page.close()
  }
  assert.deepEqual(failures,[])
} finally {
  await browser.close()
}
