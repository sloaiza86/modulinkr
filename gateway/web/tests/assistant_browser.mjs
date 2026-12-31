// Comprueba el recorrido en el emulador local con transporte y nodo simulados.
import assert from 'node:assert/strict'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const [pdf, output, port = '58642', mode = 'fixture'] = process.argv.slice(2)
if (!pdf || !output || !/^\d+$/.test(port) || !['fixture','--live-name','--live-pdf'].includes(mode)) throw Error('usage: assistant_browser.mjs manual.pdf evidence-directory [port]')
const base = 'http://127.0.0.1:' + port
const fieldCatalog = JSON.parse(await readFile(new URL('../frontend/src/review/admin-fields.es.json',import.meta.url),'utf8')).fields
const {node: nodeLabels, statuses} = JSON.parse(await readFile(new URL('../frontend/src/review/admin-copy.es.json',import.meta.url),'utf8'))
const labels = JSON.parse(await readFile(new URL('../frontend/src/review/modbus-catalog.es.json',import.meta.url),'utf8'))
const assistant = JSON.parse(await readFile(new URL('../frontend/src/review/modbus-assistant.es.json',import.meta.url),'utf8'))

const browser = await chromium.launch({headless:true, ...(process.env.CHROMIUM_PATH ? {executablePath:process.env.CHROMIUM_PATH} : {})})
await mkdir(output,{recursive:true})
try {
  for (const [width, height, scheme] of (mode === 'fixture' ? [[1440,900,'light'],[1280,900,'light'],[768,900,'light'],[390,844,'dark']] : [[1440,900,'light']])) {
    const motion = mode === 'fixture' && width === 1280
    const context = await browser.newContext({viewport:{width,height},colorScheme:scheme, reducedMotion:motion?'no-preference':'reduce'})
    await context.addInitScript(theme => localStorage.setItem('modulinkr-theme',theme),scheme)
    const page = await context.newPage()
    await page.route('**/*', route => {
      const url = new URL(route.request().url())
      return url.origin === base || ['data:','blob:'].includes(url.protocol) ? route.continue() : route.abort()
    })
    const writes = [], errors = []
    page.on('pageerror', err => errors.push(err.message))
    page.on('request', req => { if (req.method() === 'POST') writes.push(new URL(req.url()).pathname) })
    if (mode === 'fixture') {
      const providerPath = '/api/ai/provider'
      let providerReads = 0
      page.on('request', req => { if (req.method() === 'GET' && new URL(req.url()).pathname === providerPath) providerReads++ })
      const badge = text => page.getByRole('status').getByText(text, {exact:true})
      await page.goto(base+'/?screen=settings&section=ai')
      await badge('Clave API activa').waitFor()
      await page.getByText('Deja este campo vacío para conservar la clave actual.', {exact:true}).waitFor()
      assert.equal(await page.getByLabel('Clave API', {exact:true}).and(page.locator('input')).inputValue(), '')
      assert.equal(await page.getByText('Conexión comprobada', {exact:true}).count(), 0)
      assert.equal(providerReads, 1)
      await page.screenshot({animations:'disabled',path:path.join(output, `provider-${width}.png`)})
      if (width === 1440) {
        const simulate = async route => {
          if (route.request().method() !== 'GET') return route.fallback()
          return route.fulfill({json:{provider:'openai', model:'', base_url:'https://api.openai.com/v1',
            available:false, credential_configured:false, connection_tested:false}})
        }
        await page.route(base + providerPath, simulate)
        await page.reload()
        await badge(statuses.labels.unconfigured).waitFor()
        await page.getByLabel('Modelo de IA', {exact:true}).fill('gpt-5.4-mini')
        await page.getByLabel('Clave API', {exact:true}).and(page.locator('input')).fill('emulator-test-only')
        await page.getByRole('button', {name:'Comprobar y guardar', exact:true}).click()
        await badge('Clave API activa').waitFor()
        await page.getByText(assistant.saved, {exact:true}).waitFor()
        assert.equal(await page.getByLabel('Clave API', {exact:true}).and(page.locator('input')).inputValue(), '')
        assert.equal(providerReads, 2)
        await page.unroute(base + providerPath, simulate)
        const unavailable = route => route.fulfill({status:503, json:{detail:'unavailable'}})
        await page.route(base + providerPath, unavailable)
        await page.reload()
        await page.getByRole('alert').filter({hasText:'No se pudo cargar la configuración'}).waitFor()
        await page.getByRole('button',{name:'Reintentar',exact:true}).waitFor()
        assert.equal(await badge(statuses.labels.unconfigured).count(), 0)
        await page.unroute(base + providerPath, unavailable)
      }
    }
    await page.goto(base+'/?screen=settings&section=nodes')
    const button = (name) => page.getByRole('button',{name,exact:true})
    await button('Seleccionar nodo por USB').click()
    const picker = page.getByRole('dialog',{name:'Seleccionar nodo USB'})
    await picker.getByRole('button',{name:'Seleccionar Sensor del laboratorio, Nodo 7, UID aaaaaaaaaaaa',exact:true}).click()
    await button('Editar configuración').click()
    await page.getByText('Modbus',{exact:true}).last().click()
    await button('Añadir dispositivo').click()
    const deviceDialog = page.locator('[data-modbus-device-view]')
    const deviceNameField = deviceDialog.getByLabel('Nombre del dispositivo',{exact:true})
    if (mode !== 'fixture') await deviceNameField.fill('Prueba documental')
    const deviceName = await deviceNameField.inputValue()
    const configureWithAssistant = () => deviceDialog.getByRole('button',{name:nodeLabels.ai,exact:true}).click()
    await configureWithAssistant()
    const dialog = page.getByRole('dialog',{name:assistant.title,exact:true})
    await dialog.locator('[data-lirki=modbus]:not([data-active])').waitFor()
    const action = name => dialog.getByRole('button',{name,exact:true})
    const model = process.env.ASSISTANT_MODEL || 'Waveshare Modbus RTU IO 8CH'
    const scenario = mode === 'fixture' ? 'sample' : mode === '--live-name' ? model.replace(/[^a-z0-9]+/gi,'-') : 'pdf'
    const label = scenario + '-' + width
    let prepared, catalog
    let signalFailure
    const failed=new Promise((_, reject)=>{signalFailure=reject})
    void failed.catch(()=>{})
    page.on('response', async response => {
      const target = new URL(response.url()).pathname
      if (!target.startsWith('/api/ai/catalogs/') || !response.ok()) return
      const data=await response.json().catch(()=>null)
      if (!data) return
      if (data.status==='failed') signalFailure(new Error('Análisis: '+data.error))
      if (target.endsWith('/preview')) prepared=data
      else if (target.endsWith('/result')) {
        catalog=data
        await writeFile(path.join(output,label+'-catalog.json'),JSON.stringify(data,null,2))
      }
    })
    await dialog.getByLabel('Modelo del equipo',{exact:true}).waitFor()
    const bounds=async()=>{
      await dialog.evaluate(el=>Promise.allSettled(el.getAnimations().map(a=>a.finished)))
      return dialog.boundingBox()
    }
    const initial = await bounds()
    async function checkWidth(){
      const box=await bounds()
      assert.ok(box && initial && Math.abs(box.width-initial.width)<2 && box.x>=-1 && box.y>=-1 && box.x+box.width<=width+1 && box.y+box.height<=height+1,JSON.stringify({initial,box,width,height}))
      assert.equal(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth+2),true)
    }
    await page.screenshot({animations:'disabled',path:path.join(output,label+'-entry.png')})
    if (mode === '--live-name') await dialog.getByLabel('Modelo del equipo',{exact:true}).fill(model)
    else {
      const file = page.waitForEvent('filechooser')
      await dialog.getByLabel(labels.pdf,{exact:true}).click()
      await (await file).setFiles(pdf)
    }
    const created = page.waitForResponse(r => new URL(r.url()).pathname === '/api/ai/catalogs' && r.request().method() === 'POST')
    void created.catch(()=>{})
    await action('Analizar').click()
    await dialog.getByRole('heading',{name:labels.activity}).waitFor()
    if (mode === 'fixture') {
      const activity = dialog.getByRole('region',{name:labels.activity})
      await activity.locator('time[datetime]').waitFor()
      assert.equal(await activity.locator('li[aria-current=step] [role=status]').count(),1)
      const activeMark = activity.locator('[data-lirki=modbus][data-active]').first()
      await activeMark.waitFor()
      assert.equal(await activeMark.evaluate(el=>el.getAnimations({subtree:true}).length>0),motion)
    }
    await checkWidth()
    await page.screenshot({animations:'disabled',path:path.join(output,label+'-progress.png')})
    assert.equal((await created).status(),202)
    await action('Cerrar').click()
    await configureWithAssistant()
    const tabs=dialog.getByRole('tablist',{name:'Operaciones del catálogo'})
    await Promise.race([tabs.waitFor({timeout:900000}),failed])
    const expectedReads=JSON.parse(process.env.ASSISTANT_EXPECT_SIGNALS || '[]').map(expected=>{
      const signal=catalog.entries.find(r=>r.kind==='read' && r.function===expected.function && new RegExp(expected.name,'i').test(r.name))
      assert.ok(signal && !signal.issue,'Lectura documentada ausente o pendiente: '+expected.name)
      if (expected.reviewed && process.env.ASSISTANT_REVIEW_INSTRUCTION) return signal
      assert.equal(signal.address,expected.address,'Dirección documental de '+expected.name)
      assert.equal(signal.scale,expected.scale,'Conversión de '+expected.name)
      if (expected.type) assert.equal(signal.type,expected.type)
      if (expected.byte_order) assert.equal(signal.byte_order,expected.byte_order)
      return signal
    })
    await checkWidth()
    assert.doesNotMatch(await dialog.innerText(),/Fuente omitida|Tokens de entrada|Trabajo admitido/)
    const selectable=dialog.locator('tbody [role="checkbox"]:not([aria-disabled="true"]):not([data-disabled]):not(:disabled)')
    const first=selectable.first()
    await first.waitFor()
    if (process.env.ASSISTANT_TEST_CAPACITY==='1' && width===1440){
      const unchecked=selectable.and(dialog.locator('[aria-checked="false"]'))
      for (let n=0;n<8;n++) await unchecked.first().click()
      await dialog.getByText('Has alcanzado el máximo de lecturas.',{exact:true}).waitFor()
      assert.equal(await unchecked.count(),0)
      await page.screenshot({animations:'disabled',path:path.join(output,label+'-limit.png')})
      const checked=dialog.locator('tbody [role="checkbox"][aria-checked="true"]')
      while (await checked.count()) await checked.first().click()
      await first.waitFor()
    }
    const firstName=expectedReads[0]?.name || await first.getAttribute('aria-label')
    const search=dialog.getByRole('searchbox')
    if (expectedReads.length){
      for (const signal of expectedReads){
        await search.fill(signal.name)
        await dialog.getByRole('checkbox',{name:signal.name,exact:true}).first().click()
      }
    } else await first.click()
    await search.fill('zzzz-no-match')
    await dialog.getByText('Ningún resultado coincide con la búsqueda.').waitFor()
    await search.fill(expectedReads.length ? firstName : '')
    assert.equal(await dialog.getByRole('checkbox',{name:firstName,exact:true}).first().getAttribute('aria-checked'),'true')
    await search.fill('')
    const writesTab=tabs.getByRole('tab',{name:/Escrituras/})
    if (catalog.entries.some(x=>x.kind==='write' && !x.issue)){
      await writesTab.click()
      await selectable.first().waitFor()
      if (process.env.ASSISTANT_TEST_CAPACITY==='1' && width===1440){
        const unchecked=selectable.and(dialog.locator('[aria-checked="false"]'))
        for (let n=0;n<4;n++) await unchecked.first().click()
        await dialog.getByText('Has alcanzado el máximo de escrituras.',{exact:true}).waitFor()
        assert.equal(await unchecked.count(),0)
        const marked=dialog.locator('tbody [role="checkbox"][aria-checked="true"]')
        while (await marked.count()) await marked.first().click()
      }
      await selectable.first().click()
    }
    const instruction=process.env.ASSISTANT_REVIEW_INSTRUCTION
    if(instruction){
      const readSelection=()=>page.evaluate(()=>JSON.parse(sessionStorage.getItem(
        Object.keys(sessionStorage).find(k=>k.endsWith('.v3.selected'))) || '{}').selected ?? [])
      const selectedBefore=await readSelection()
      assert.ok(selectedBefore.length)
      const original=catalog
      await writeFile(path.join(output,label+'-before-review.json'),JSON.stringify({selected:selectedBefore,catalog:original},null,2))
      const trigger=action('Solicitar revisión')
      const question=labels.reviewQuestion
      const request=page.getByRole('dialog',{name:question,exact:true})
      const instructionBox=request.getByRole('textbox',{name:question,exact:true})
      const triggerBox=await trigger.boundingBox(), searchBox=await search.boundingBox()
      // En móvil el buscador ocupa la siguiente línea cuando ya no caben los dos controles.
      const beside=triggerBox.x+triggerBox.width<=searchBox.x+1 && Math.abs(triggerBox.y-searchBox.y)<5
      const above=triggerBox.y+triggerBox.height<=searchBox.y && Math.abs(triggerBox.x-searchBox.x)<2
      assert.ok(beside || (width<640 && above), JSON.stringify({width,triggerBox,searchBox}))
      await trigger.click()
      await request.waitFor()
      await request.evaluate(el=>Promise.allSettled(el.getAnimations().map(a=>a.finished)))
      const promptBounds=await request.boundingBox()
      assert.ok(promptBounds && promptBounds.width<initial.width && promptBounds.width<=385 && promptBounds.y>=0 && promptBounds.height<height)
      assert.ok(Math.abs(promptBounds.x+promptBounds.width/2-width/2)<2)
      assert.ok(Math.abs(promptBounds.y+promptBounds.height/2-height/2)<2)
      assert.deepEqual(await readSelection(),selectedBefore)
      await page.keyboard.press('Escape')
      await request.waitFor({state:'hidden'})
      await trigger.waitFor()
      await page.waitForFunction(()=>document.activeElement?.innerText==='Solicitar revisión')
      assert.deepEqual(await readSelection(),selectedBefore)
      await trigger.click()
      const hint='Falta la escritura del umbral de alarma. Comprueba también la escala de temperatura.'
      assert.equal(await instructionBox.getAttribute('placeholder'),hint)
      const send=request.getByRole('button',{name:labels.sendReview,exact:true})
      assert.equal(await send.isDisabled(),true)
      await page.screenshot({animations:'disabled',path:path.join(output,label+'-request-review.png')})
      await instructionBox.click()
      assert.equal(await instructionBox.getAttribute('placeholder'),'')
      await instructionBox.blur()
      assert.equal(await instructionBox.getAttribute('placeholder'),hint)
      await instructionBox.fill(instruction)
      if (mode==='fixture' && width===1440) {
        await page.route('**/api/ai/catalogs/*/review',route=>route.fulfill({status:503,json:{detail:'provider_unavailable'}}),{times:1})
        await send.click()
        await request.getByRole('alert').waitFor()
        assert.equal(await instructionBox.inputValue(),instruction)
        assert.deepEqual(await readSelection(),selectedBefore)
      }
      const posted=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/review') && r.request().method()==='POST')
      const reviewed=page.waitForResponse(async r=>{
        if(!new URL(r.url()).pathname.endsWith('/result') || !r.ok())return false
        const d=await r.json().catch(()=>null)
        return d && d.review_pending!==undefined && d.revision>original.revision+1
      },{timeout:900000})
      void reviewed.catch(()=>{})
      await send.click()
      const accepted=await posted
      assert.equal(accepted.status(),202)
      assert.equal(accepted.request().postDataJSON().instruction,instruction)
      await request.waitFor({state:'hidden'})
      await dialog.locator('[aria-current="step"]').filter({hasText:'Análisis'}).waitFor()
      await dialog.getByRole('heading',{name:labels.activity}).waitFor()
      await tabs.waitFor({state:'hidden'})
      await checkWidth()
      await page.screenshot({animations:'disabled',path:path.join(output,label+'-review-analysis.png')})
      await action('Cerrar').click()
      await configureWithAssistant()
      const changed=await (await Promise.race([reviewed,failed])).json()
      await dialog.locator('[aria-current="step"]').filter({hasText:'Selección'}).waitFor()
      await dialog.getByText(changed.review_pending?'La revisión dejó datos por confirmar en Pendientes.':'Revisión completada.',{exact:true}).waitFor()
      assert.deepEqual(await readSelection(),selectedBefore)
      for (const prior of original.entries) {
        const retained=changed.entries.find(r=>r.key===prior.key)
        assert.ok(retained && retained.id===prior.id && retained.kind===prior.kind)
        if (!retained.review_state) assert.deepEqual(retained,prior)
      }
      const additions=changed.entries.filter(r=>r.review_state==='added')
      if (process.env.ASSISTANT_REVIEW_ONLY_EXPECTED==='1') {
        assert.equal(changed.entries.length,original.entries.length)
        const requested=new Set(expectedReads.map(row=>row.key))
        for(const prior of original.entries.filter(row=>!requested.has(row.key))){
          assert.deepEqual(changed.entries.find(row=>row.key===prior.key),prior)
        }
      }
      for(const [index,expected] of JSON.parse(process.env.ASSISTANT_EXPECT_SIGNALS || '[]').entries()){
        const row=changed.entries.find(r=>r.key===expectedReads[index].key)
        assert.ok(row && !row.issue)
        if (expected.allowPending && !row.review_state) {
          const pending=changed.pending.filter(p=>p.name===row.name && (p.issue||p.reason))
          assert.ok(changed.review_pending>0 && pending.length && changed.pending.length>original.pending.length)
          assert.deepEqual(row,expectedReads[index])
          continue
        }
        assert.equal(row.function,expected.function)
        assert.equal(row.address,expected.address)
        assert.equal(row.scale,expected.scale)
        if(expected.type)assert.equal(row.type,expected.type)
        if(expected.byte_order)assert.equal(row.byte_order,expected.byte_order)
        if(expected.reviewed)assert.ok(row.review_state==='updated' || row.review_state==='confirmed')
      }
      const checkedRows=selectedBefore.map(key=>changed.entries.find(r=>r.key===key))
      for(const row of [...checkedRows,...additions]){
        assert.ok(row)
        await tabs.getByRole('tab',{name:row.kind==='read'?/Lecturas/:/Escrituras/}).click()
        await search.fill(row.name)
        assert.equal(await dialog.getByRole('checkbox',{name:row.name,exact:true}).first().getAttribute('aria-checked'),String(selectedBefore.includes(row.key)))
      }
      if(mode==='fixture'){
        assert.equal(changed.entries.find(r=>r.key==='read-0').address,8)
        assert.ok(additions.some(r=>r.name==='Alarma'))
      }
      assert.ok(changed.entries.some(r=>r.review_state) || changed.review_pending>0)
      await search.fill('')
      await checkWidth()
      await page.screenshot({animations:'disabled',path:path.join(output,label+'-review-result.png')})
    }
    await page.screenshot({animations:'disabled',path:path.join(output,label+'-selection.png')})
    await action('Revisar cambios').click()
    await dialog.getByRole('heading',{name:'Revisar cambios'}).waitFor()
    await checkWidth()
    await action('Volver a la selección').click()
    await action('Revisar cambios').click()
    assert.ok(prepared.preview.additions.length)
    assert.equal(prepared.preview.conflicts.length+prepared.preview.issues.length,0)
    await page.screenshot({animations:'disabled',path:path.join(output,label+'-review.png')})
    await action('Añadir al borrador').click()
    await dialog.waitFor({state:'hidden'})
    await deviceDialog.waitFor()
    const deviceDialogElement = await deviceDialog.elementHandle()
    const fields = []
    for (const {candidate_id,kind,operation:op} of prepared.preview.additions) {
      await deviceDialog.getByRole('tab',{name:kind==='read'?nodeLabels.reads:nodeLabels.writes,exact:true}).click()
      const row = deviceDialog.locator('tr:visible,[role=listitem]:visible').filter({has:page.getByText(op.name,{exact:true})})
        .filter({has:page.getByRole('button',{name:'Editar',exact:true})}).last()
      await row.getByRole('button',{name:'Editar',exact:true}).click()
      assert.equal(await deviceDialogElement.getAttribute('data-modbus-operation-view'),'')
      const editor = page.locator('[data-modbus-operation-view]')
      const actual = {kind,name:await editor.locator('#admin-operation-name').inputValue(),address:Number(await editor.locator('#admin-operation-address').inputValue()),
        count:Number(await editor.locator('#admin-operation-count').inputValue()),unit:await editor.locator('#admin-operation-unit').inputValue()}
      assert.equal(actual.name,op.name)
      assert.equal(actual.address,op.address)
      assert.equal(actual.count,op.count)
      assert.equal(actual.unit,op.unit || '')
      if (kind === 'read') {
        const families = ['read_discrete_inputs','read_coils','read_input_registers','read_holding_registers']
        actual.functionLabel = await editor.locator('#operation-family').innerText()
        assert.equal(actual.functionLabel.trim(),nodeLabels.readFamilies[families.indexOf(op.function)])
      } else {
        actual.functionLabel = await editor.locator('#admin-operation-function').innerText()
        const writeCodes = {write_single_coil:'0x05',write_single_register:'0x06',write_multiple_coils:'0x0F',write_multiple_registers:'0x10'}
        assert.ok(actual.functionLabel.includes(writeCodes[op.function]))
      }
      if (op.type) {
        actual.typeLabel = await editor.locator('#admin-operation-type').innerText()
        actual.scale = Number(await editor.locator('#admin-operation-scale').inputValue())
        assert.equal(actual.typeLabel.trim(),fieldCatalog['operation-type'].options.find(o=>o.value===op.type).label)
        actual.offset = Number(await editor.locator('#admin-operation-offset').inputValue())
        assert.equal(actual.offset,op.offset ?? 0)
        assert.equal(actual.scale,op.scale ?? 1)
        if (op.byte_order) {
          actual.byteOrder = await editor.locator('#admin-operation-order').innerText()
          assert.equal(actual.byteOrder.trim(),fieldCatalog['operation-order'].options.find(o=>o.value===op.byte_order).label)
        }
      }
      if (kind === 'read' && prepared.descriptions[candidate_id]) {
        actual.description=await editor.getByLabel('Descripción',{exact:true}).inputValue()
        assert.equal(actual.description,prepared.descriptions[candidate_id])
      }
      if (op.ui?.description) {
        actual.description=await editor.getByLabel('Descripción',{exact:true}).inputValue()
        assert.equal(actual.description,op.ui.description)
      }
      fields.push(actual)
      if (fields.length === 1) await page.screenshot({animations:'disabled',path:path.join(output,label+'-fields.png')})
      await editor.getByRole('button',{name:'Cancelar',exact:true}).click()
    }
    await page.screenshot({animations:'disabled',path:path.join(output,label+'-form.png')})
    await deviceDialog.getByRole('button',{name:nodeLabels.saveDevice,exact:true}).click()
    await deviceDialog.waitFor({state:'hidden'})
    await button(`4 ${nodeLabels.steps[3]}`).click()
    const config = JSON.parse(await page.locator('#node-json').textContent())
    const savedDevice = config.modbus.devices.find(device=>device.name===deviceName)
    assert.ok(savedDevice)
    for (const {kind,name,address} of fields)
      assert.ok(savedDevice[kind==='read'?'reads':'writes'].some(operation=>operation.name===name && operation.address===address))
    assert.deepEqual(errors,[])
    assert.equal(writes.filter(p=>p==='/api/ai/catalogs').length,1)
    assert.equal(writes.some(p=>/\/(scope|extract|validate|compare|refine|enviar|requests|comandos)$|modbus\/raw/.test(p)),false)
    const result = {label,source:mode,model:catalog.device.model,detected:catalog.entries.length,pending:catalog.pending.length,fields,prepared:prepared.preview.additions,physicalWrites:0,browserErrors:errors}
    await writeFile(path.join(output,label+'.json'),JSON.stringify(result,null,2))
    console.log(JSON.stringify({label,fields:fields.length,physicalWrites:0,browserErrors:0}))
    await context.close()
  }
} catch (error) {
  console.error(error)
  process.exitCode=1
} finally { await browser.close() }
