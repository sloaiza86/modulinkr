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
const integrations = JSON.parse(await readFile(new URL('../frontend/src/locales/integrations.es.json', import.meta.url)))
const admin = JSON.parse(await readFile(new URL('../frontend/src/review/admin-copy.es.json', import.meta.url)))
const interfaceText = JSON.parse(await readFile(new URL('../frontend/src/locales/interface.es.json', import.meta.url)))
const base = 'http://127.0.0.1:' + port
await mkdir(dir, {recursive:true})
const browser = await chromium.launch({...(process.env.CHROMIUM_PATH && {executablePath:process.env.CHROMIUM_PATH})})
const errors = []
const sleep = n => new Promise(resolve=>setTimeout(resolve,n))

// Se ejecuta sobre el simulador temporal. El nombre permite verificar cada regla por separado.
const wind = 'Crea una alarma si la velocidad del viento supera 6 m/s'
const expected = new Set()

async function checkFlow(width, locale='es', equipment=false) {
  const ui = locale==='es'? t : JSON.parse(await readFile(new URL('../frontend/src/locales/workspace/'+locale+'.json',import.meta.url))).lirki
  const page = await browser.newPage({viewport:{width,height:width===320 ? 620 : 900}, timezoneId:'Europe/Madrid',
    colorScheme:width===1280?'dark':'light', reducedMotion:'reduce'})
  page.setDefaultTimeout(9500)
  page.on('pageerror',e=>errors.push(e.message))
  await page.route(/https?:.*/,async route=>{
    const req = route.request()
    if (!req.url().startsWith(base+'/')) return route.abort()
    if (locale==='es'||req.resourceType()!=='document') return route.continue()
    const response = await route.fetch()
    const body = (await response.text()).replace(/<html[^>]*>/,'<html lang="'+locale+'">')
    return route.fulfill({response,body})
  })
  const panel = page.locator('[data-lirki-chat]')
  const form = panel.locator('form[data-lirki-step]')
  const confirm = panel.locator('[data-lirki-confirm]')
  const toggle = page.locator('[data-lirki-toggle]')
  async function shot(name, expectedDialogs=0) {
    await page.mouse.move(2,2)
    await sleep(220)
    const details = await panel.evaluate(el=>[el,...el.querySelectorAll('form,dl,fieldset,[data-lirki-step],button,dd')].filter(a=>
      a.clientWidth&&a.scrollWidth>a.clientWidth+2).map(a=>[a.tagName,a.clientWidth,a.scrollWidth,a.textContent.slice(0,40)]))
    await page.screenshot({path:dir+'/'+locale+'-'+width+'-'+name+'.png'})
    assert.deepEqual(details,[], 'Horizontal overflow '+JSON.stringify(details))
    assert.equal(await page.getByRole('alertdialog').count(),expectedDialogs)
  }
  async function checkNodeActions(entry) {
    const next = entry.locator('.node-footer39').getByRole('button',{name:admin.actions.next,exact:true})
    const cancel = entry.locator('.taskFoot52').getByRole('button',{name:messages.common.cancel,exact:true})
    await cancel.scrollIntoViewIfNeeded()
    const a = await next.boundingBox()
    const b = await cancel.boundingBox()
    assert(a && b && a.y+a.height<=b.y,'Node navigation overlaps cancellation')
    assert.equal(await next.evaluate(button=>{
      const range = document.createRange()
      range.selectNodeContents([...button.childNodes].find(n=>n.nodeType===Node.TEXT_NODE && n.textContent.trim()))
      return range.getClientRects().length
    }),1,'Next label wraps')
    await shot('node-actions')
  }
  async function post(path, trigger) {
    const response = page.waitForResponse(r=>r.url().endsWith('/chat/'+path))
    await trigger()
    const result = await response
    assert.equal(result.status(),200, path+' returned '+result.status())
    const body = await result.json()
    await sleep(180)
    return body
  }
  async function ask(question) {
    const input = panel.getByPlaceholder(ui.placeholder)
    await input.fill(question)
    return post('ask',()=>input.press('Enter'))
  }
  const next = ()=>post('prepare',()=>form.locator('button[type=submit]').click())
  const decide = apply=>post('execute',()=>confirm.locator('[data-slot=card-footer] button').nth(apply?1:0).click())
  const rules = async()=>page.evaluate(async()=> (await (await fetch('/api/alarms')).json()).rules.map(r=>r.name))
  const preference = page.waitForResponse('**/api/ai/chat?preference=true')
  await page.goto(base+'/')
  const response = await preference
  assert.equal(response.status(),200)
  await response.finished()
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  await toggle.click()
  await panel.getByText(ui.suggestions,{exact:true}).waitFor()
  const label = 'Viento fuerte · Estación ' + ((await rules()).length + 1)
  try {
    if (equipment) {
      const current = await ask('Modifica el nodo 7')
      assert.equal(current.turn.answer.kind,'editor')
      assert.equal(current.form.origin,7)
      const entry = panel.locator('[data-lirki-equipment]')
      const submitted = []
      const announcements = []
      page.on('request',req=>{
        if(req.url().endsWith('/api/config/mesh/enviar')) submitted.push(req.postDataJSON())
        if(req.url().endsWith('/chat/equipment')) announcements.push(req.postDataJSON().operation)
      })
      // Solo se simula la asociación al dispositivo de la demostración.
      await page.route(base+'/api/identidad/estado',route=>route.fulfill({json:{
        deployment_id:'ffffffffffff',bindings:[{origin:7,conflict:false,device_uid:current.form.identity}],sightings:[]}}))
      const picker = page.locator('.node-picker41')
      const choose = entry.getByRole('button',{name:admin.node.editTarget,exact:true})
      await choose.click()
      await picker.waitFor()
      await page.keyboard.press('Escape')
      await picker.waitFor({state:'hidden'})
      await choose.click()
      await picker.getByRole('button',{name:admin.node.openConfiguration,exact:true}).click()
      const name = entry.locator('#admin-f-name')
      await page.waitForFunction(()=>document.querySelector('#admin-f-name')?.value==='Sensor del laboratorio',null,{timeout:17000})
      assert.equal(await name.inputValue(),'Sensor del laboratorio')
      await name.fill('Sensor de pruebas')
      await shot('node-draft')
      await checkNodeActions(entry)
      const step = label=>entry.locator('.node-footer39').getByRole('button',{name:label,exact:true}).click()
      const send = interfaceText.nodeTransfer.send
      const review = async()=>{
        for (let i=0;i<3;i++) await step(admin.actions.next)
        const changes = entry.locator('.changes52')
        await changes.getByText('Sensor del laboratorio',{exact:true}).waitFor()
        await changes.getByText('Sensor de pruebas',{exact:true}).waitFor()
        await step(send)
      }
      const dialog=page.getByRole('alertdialog')
      await review()
      await dialog.waitFor()
      assert((await dialog.innerText()).includes('Sensor de pruebas'))
      await shot('node-review',1)
      assert.equal(submitted.length,0)
      assert.equal(announcements.length,0)
      await dialog.getByRole('button',{name:messages.common.cancel,exact:true}).click()
      await dialog.waitFor({state:'hidden'})
      for(let i=0;i<3;i++) await step(admin.actions.back)
      assert.equal(await name.inputValue(),'Sensor de pruebas')
      if (width===1280) {
        await review()
        const result = await post('equipment',()=>dialog.getByRole('button',{name:send,exact:true}).click())
        assert.equal(result.confirmed,true)
        const close = entry.getByRole('button',{name:messages.common.close,exact:true})
        await close.waitFor({timeout:17000})
        await shot('node-submitted')
        assert.deepEqual(announcements,['lora'])
        assert.equal(submitted.length,1)
        assert.equal(submitted[0].origin,7)
        assert.equal(JSON.parse(submitted[0].config).node.name,'Sensor de pruebas')
        await close.click()
        await panel.getByText(ui.tasks.state.native,{exact:true}).waitFor()
      } else {
        const cancelled = await post('prepare',()=>entry.locator('.taskFoot52').getByRole('button',{name:messages.common.cancel,exact:true}).click())
        assert.equal(cancelled.turn.answer.kind,'cancelled')
        assert.deepEqual(announcements,[])
        assert.deepEqual(submitted,[])
      }
      // El alta de usuario se cancela después de comprobar las condiciones de la contraseña.
      const user = await ask('Crea un usuario')
      assert.equal(user.turn.answer.action,'user_create')
      await form.locator('input[type=text]').first().fill('cuenta_prueba')
      await form.locator('input[type=email]').fill('cuenta@example.org')
      await form.locator('input[type=tel]').fill('+34600000000')
      await form.locator('select').nth(0).selectOption('limited')
      await form.locator('select').nth(2).selectOption('manual')
      await next()
      const passwordFields = confirm.locator('input[type=password]')
      const submit = confirm.locator('[data-slot=card-footer] button').last()
      const temporary = crypto.randomUUID()
      await passwordFields.nth(0).fill(temporary.slice(0,11))
      await passwordFields.nth(1).fill(temporary.slice(0,11))
      assert(await submit.isDisabled())
      await passwordFields.nth(0).fill(temporary)
      assert(await submit.isDisabled())
      await passwordFields.nth(1).fill(temporary)
      assert(await submit.isEnabled())
      assert(!(await confirm.innerText()).includes(messages.network.unknown))
      await shot('account-review')
      const discarded = await decide(false)
      assert.equal(discarded.turn.answer.kind,'cancelled')
      assert(!JSON.stringify(discarded).includes(temporary))

      // Se crea y se comprueba un archivo cifrado solo en la memoria del simulador.
      const copyTask = await ask('Crea una copia del Servidor')
      assert.equal(copyTask.form.fields[0].key,'component')
      await form.locator('select').selectOption('server')
      const pending = await next()
      if (pending.form?.fields?.[0]?.type === 'ssh') {
        const button = name=>entry.getByRole('button',{name,exact:true})
        assert(await button(admin.actions.next).isDisabled())
        await button('Verificar identidad del host').click()
        await entry.locator('input[id$="-user"]').fill('operador')
        await button('Comprobar acceso SSH').click()
        await button(admin.actions.next).waitFor()
        await shot('backup-ssh')
        const proposed = await post('prepare',()=>button(admin.actions.next).click())
        assert.equal(proposed.turn.answer.kind,'review')
        assert.equal(proposed.turn.answer.facts.find(item=>item.key==='host').value,'server.example.test')
      } else {
        assert.equal(pending.turn.answer.kind,'review')
      }
      const password = crypto.randomUUID()
      const inputs = confirm.locator('input[type=password]')
      await inputs.nth(0).fill(password)
      await inputs.nth(1).fill(password.slice(0,8))
      assert(await confirm.locator('[data-slot=card-footer] button').last().isDisabled())
      await inputs.nth(1).fill(password)
      await shot('backup')
      const created = await decide(true)
      assert.equal(created.turn.answer.kind,'backups')
      const fingerprint = created.disclosure.backup_fingerprint
      assert.equal(fingerprint.length,64)
      const download = panel.locator('a[download]').last()
      await download.waitFor()
      const response = await page.request.get(new URL(await download.getAttribute('href'),base).href)
      assert.equal(response.status(),200)
      const content = await response.body()
      assert(content.length>0)
      const stored = await page.evaluate(async id=>{
        const response = await fetch('/api/ai/chat/'+id)
        if (!response.ok) throw Error('history unavailable: '+response.status)
        return response.text()
      },copyTask.id)
      assert(!stored.includes(password) && !stored.includes(fingerprint))
      const restore = await ask('Restaura la copia')
      assert.equal(restore.turn.answer.kind,'restore')
      await entry.getByText(interfaceText.chat.restoreHint,{exact:true}).waitFor()
      await shot('restore')
      if (width===390) {
        assert.equal((await post('prepare',()=>page.keyboard.press('Escape'))).turn.answer.kind,'cancelled')
      } else {
        const button = name=>entry.getByRole('button',{name,exact:true})
        await entry.locator('input[type=file]').setInputFiles({name:'demo.mlbackup',mimeType:'application/octet-stream',buffer:content})
        await button('Comprobar copia').click()
        await entry.locator('input[type=password]').fill(password)
        await button('Comprobar copia').click()
        await entry.locator('textarea[maxlength="64"]').fill(fingerprint)
        const serverHost = entry.locator('input[id$="-server-host"]')
        const originalHost = await serverHost.inputValue()
        if (originalHost !== 'api.example.test') {
          const separate = entry.getByRole('checkbox', {name:'Usar otra dirección para SSH'})
          if (!await separate.isChecked()) {
            await separate.click()
            await entry.locator('input[id$="-server-host-ssh"]').fill(originalHost)
          }
          await serverHost.fill('api.example.test')
        }
        await button('Verificar identidad del host').click()
        await entry.getByRole('textbox',{name:'Nombre de usuario SSH',exact:true}).fill('operador')
        await button('Comprobar acceso SSH').click()
        await button('Revisar restauración').click()
        const applyRestore = dialog.getByRole('button',{name:'Restaurar Servidor',exact:true})
        await applyRestore.waitFor()
        await dialog.getByText(fingerprint,{exact:true}).waitFor()
        await shot('restore-review',1)
        assert.deepEqual(announcements,['lora'])
        const requested = await post('equipment',()=>applyRestore.click())
        assert.equal(requested.confirmed,true)
        await entry.getByText('Restauración finalizada',{exact:true}).waitFor()
        assert.deepEqual(announcements,['lora','restore'])
        await shot('restored')
      }
      console.log('verified equipment',width)
      return
    }
    const initial = await ask(wind)
    assert.equal(initial.turn.answer.kind,'form')
    assert.equal(await form.locator('input').first().inputValue(),'6')
    const recipient = form.getByRole('checkbox').first()
    await recipient.waitFor()
    assert(!await recipient.isChecked())
    assert(await form.locator('button[type=submit]').isDisabled())
    assert((await form.innerText()).includes(ui.tasks.suggest.ownEmail.split('{option}')[0]))
    await shot('wind')
    await form.getByRole('textbox').nth(2).fill(label)
    await recipient.click()
    let proposal = await next()
    if (proposal.form?.fields?.[0]?.key === 'alarmMail') {
      await shot('mail-needed')
      await form.locator('select').selectOption('mail_settings')
      await next()
      await form.locator('input').nth(0).fill('smtp.example.org')
      await form.locator('input[type=email]').fill('avisos@example.org')
      await shot('mail-settings')
      const review = await next()
      assert.equal(review.turn.answer.action,'mail_settings')
      assert.equal(await confirm.getByText('STARTTLS', {exact:true}).count(), 1)
      await shot('mail-confirm')
      proposal = await decide(true)
      assert.equal(proposal.turn.prerequisite,'mail_settings')
      assert(!(await rules()).includes(label))
      assert.notEqual(proposal.confirmation,review.confirmation)
    }
    await confirm.waitFor()
    assert.equal(proposal.turn.answer.kind,'review')
    assert((await confirm.innerText()).includes('> 6'))
    assert((await confirm.innerText()).includes(ui.tasks.notice.strictHigh))
    await shot('review')
    await confirm.locator('[data-slot=card-footer]').scrollIntoViewIfNeeded()
    await shot('review-actions')
    if (width < 768) assert((await confirm.locator('[data-slot=card-footer] button').first().boundingBox()).height >= 44)
    const apply = width===1440 || width===390
    const saved = await decide(apply)
    assert.equal(saved.turn.answer.kind,apply ? 'completed':'cancelled')
    const names = await rules()
    assert.equal(names.filter(n=>n===label).length,Number(apply))
    if (apply) expected.add(label)
    await shot(apply ? 'saved':'cancelled')
    const network = await ask('Cambia la IP y el Wi-Fi del Gateway')
    assert.equal(network.turn.answer.notice,'networkOnly')
    assert.equal(network.turn.answer.chapter,4)
    assert(!network.form && !network.confirmation)
    const warning = panel.getByText(ui.tasks.notice.networkOnly,{exact:true})
    await warning.scrollIntoViewIfNeeded()
    await shot('network-help')
    if (width===1440) {
      await panel.getByRole('button',{name:messages.common.close,exact:true}).click()
      await page.goto(base+'/?screen=settings&section=alarms')
      await page.getByRole('tab',{name:'Reglas', exact:true}).click()
      await page.getByText(label,{exact:true}).first().waitFor()
      await page.screenshot({path:dir+'/rules.png'})
    } else if (width===390 || width===320 && locale==='es') {
      const blank = await ask('Cambia la consigna del laboratorio')
      assert.equal(blank.form.fields[0].key,'requested')
      assert.equal(blank.form.fields[0].initial,'')
      await shot('missing-value')
      await form.getByRole('textbox').fill('22,5')
      const recheck = await next()
      assert.equal(recheck.turn.answer.requested,22.5)
      await shot('write-review')
      await post('decision',()=>page.keyboard.press('Escape'))
      await panel.getByText(ui.cancelled,{exact:true}).waitFor()
      for (const [question,kind] of [['Catálogo','catalog'],['Topología','topology'],['Muestras de temperatura del laboratorio','samples'],['Tendencia de temperatura del laboratorio','trend'],['Informe de temperatura del laboratorio','form']]) {
        const reply = await ask(question)
        assert.equal(reply.turn.answer.kind,kind)
        if (kind==='samples') {
          const more = await post('ask',()=>panel.getByText(ui.tasks.ui.more,{exact:true}).last().click())
          assert.equal(more.turn.answer.kind,'samples')
          assert(!more.turn.answer.more)
        }
        if (kind==='form') {
          const review = await next()
          if (review.turn.answer.kind==='existing') assert(!review.confirmation)
          else {
            await shot('report-confirm')
            assert.equal((await decide(true)).turn.answer.kind,'scheduled')
            await panel.getByText(ui.tasks.state.scheduled,{exact:true}).waitFor()
          }
        }
        await shot(kind)
      }
    }
    if (locale==='es' && [390,1280].includes(width)) {
      const equipment = await ask('Añade un nodo')
      assert.equal(equipment.turn.answer.kind,'editor')
      const entry = panel.locator('[data-lirki-equipment]')
      await entry.waitFor()
      await sleep(600)
      await shot('node')
      await checkNodeActions(entry)
      const cancelled = await post('prepare',()=>entry.locator('.taskFoot52').getByRole('button',{name:messages.common.cancel,exact:true}).click())
      assert.equal(cancelled.turn.answer.kind,'cancelled')
      await panel.getByRole('button',{name:messages.common.close,exact:true}).click()
    }
    if (locale==='es' && [390,1440].includes(width)) {
      await page.goto(base+'/?screen=settings&section=external-mcp')
      await page.locator('#integration-create').click()
      const info = page.getByText(integrations.mcp.networkHelp,{exact:true}).first()
      await info.scrollIntoViewIfNeeded()
      await page.screenshot({path:dir+'/mcp-'+width+'.png'})
      assert(await page.evaluate(()=>document.documentElement.scrollWidth <= document.documentElement.clientWidth+1))
    }
    console.log('verified',width,locale)
  } catch (error) {
    await page.screenshot({path:dir+'/error-'+width+'.png'})
    if (!equipment) console.log((await panel.count()? await panel.innerText() : 'panel unavailable').slice(-650))
    throw error
  } finally {await page.close()}
}
try {
  if (process.env.LIRKI_EQUIPMENT_ONLY!=='1') {
    for (const width of [1440,390,1280,320]) await checkFlow(width)
    for (const lang of ['en','ca','ca-valencia','gl','eu','oc-aranes']) await checkFlow(320,lang)
    assert.equal(expected.size,2)
  }
  for (const width of [1280,390]) await checkFlow(width,'es',true)
  assert.deepEqual(errors,[])
} finally { await browser.close() }
