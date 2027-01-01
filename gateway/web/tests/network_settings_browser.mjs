// Se utiliza el simulador local del visor y se interceptan los cambios de red y reloj.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const port = process.argv[2] || '58496'
assert.match(port, /^\d{4,5}$/)
const origin = 'http://127.0.0.1:' + port
const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH})
const errors = []
const captures = process.env.NETWORK_SCREENSHOTS

async function exercise(width, theme, locale = 'es') {
  const workspace = locale === 'es' ? {} : require('../frontend/src/locales/workspace/' + locale + '.json')
  const copy = workspace['admin-copy'] ?? require('../frontend/src/review/admin-copy.es.json')
  const messages = workspace['network-errors'] ?? require('../frontend/src/locales/network-errors.es.json')
  const assistant = workspace['modbus-assistant'] ?? require('../frontend/src/review/modbus-assistant.es.json')
  const t = copy.networkConnection
  const page = await browser.newPage({viewport:{width,height:900}})
  page.setDefaultTimeout(5000)
  page.on('pageerror', error => errors.push(error.message))
  await page.addInitScript(theme => localStorage.setItem('modulinkr-theme',theme), theme)
  const path = '/api/conexiones/red'
  let host = false, missing = '', scans = 0, server = '', synced = false, job = null, config = null
  await page.route(/.*/, async route => {
    const request = route.request(), url = new URL(request.url())
    if (url.origin !== origin) return route.abort()
    if (request.resourceType() === 'document' && locale !== 'es') {
      const response = await route.fetch()
      return route.fulfill({response,body:(await response.text()).replace('<html lang="es">','<html lang="'+locale+'">')})
    }
    if (url.pathname === '/api/ai/provider/me') return route.fulfill({json:{
      provider:'openai',model:'example',available:true,can_configure:false,
    }})
    if (url.pathname === '/api/wifi/escanear') scans++
    if (!url.pathname.startsWith(path)) return route.continue()
    const send = json => route.fulfill({ json })
    const data = request.method() === 'POST' ? request.postDataJSON() : {}
    switch (url.pathname.slice(path.length)) {
      case '': {
        const interfaces = ['wifi','ethernet'].filter(kind => kind !== missing).map(kind => ({
          kind, name:kind === 'ethernet' ? 'eth0' : 'wlan0', managed:true, connected:false, addresses:[], dns:[], gateway:'',
        }))
        return send({interfaces, pending:job, management:host ? 'host' : undefined})
      }
      case '/ntp':
        if (data.server === 'invalid server') return route.fulfill({status:400,json:{field:'server',code:'network_time_server_invalid'}})
        if (typeof data.server === 'string') server = data.server
        return send({available:true, synchronized:synced, server})
      case '/perfil':
        return send({...data, method:'auto', gateway:'', address:'', prefix:24, dns_auto:true, dns:[], ipv6_method:'auto'})
      case '/preparar':
        config = data
        job = {id:'trial', interface:data.interface, state:'prepared', remaining_s:120, offline:true}
        return send(job)
      case '/activar': job = {...job,state:'applying',can_confirm:true}; return send(job)
      case '/estado': return send(job)
      case '/conservar': job = {...job,state:'confirmed',can_confirm:false}; return send(job)
      default: throw new Error(url.pathname)
    }
  })
  const visit = section => page.goto(origin+'/?screen=settings&section='+section)
  const button = name => page.getByRole('button',{name, exact:true})
  const select = async (id, name) => {
    await page.locator('#network-'+id).click()
    await page.getByRole('option',{name, exact:true}).click()
  }
  const record = async name => {
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),name)
    if (captures) await page.screenshot({path:captures+'/'+name+'-'+locale+'-'+width+'-'+theme+'.png'})
  }
  const submit = async name => {
    await button(name).click()
    const dialog = page.getByRole('alertdialog')
    await dialog.getByText(name === t.apply ? t.ethernetImpact : t.impact,{exact:true}).waitFor()
    await record(name === t.apply ? 'confirm-ethernet' : 'confirm-wifi')
    await dialog.getByRole('button').last().click()
    await page.getByText(name === t.apply ? t.offline : t.offlineWifi,{exact:true}).waitFor()
    await button(t.saveProfile).click()
    await page.getByText(t.saved,{exact:true}).first().waitFor()
  }
  try {
    await visit('ethernet')
    await button(t.parameters).click()
    await page.locator('#network-vlan').fill('4095')
    assert.ok(await button(t.apply).isDisabled())
    assert.equal(await page.locator('#network-vlan-help').innerText(),t.vlanHelp)
    await record('invalid-vlan')
    await page.locator('#network-vlan').fill('34')
    await select('ethernet-method6',t.manual)
    await page.locator('#network-ethernet-address6').fill('2001:db8::1')
    await select('ethernet-dns6-mode',t.manual)
    await page.locator('#network-ethernet-dns6-0').fill('2001:db8::2')
    await record('vlan')
    await submit(t.apply)
    assert.equal(config.vlan,34)
    assert.deepEqual(config.dns6,['2001:db8::2'])
    await visit('wifi')
    await button(copy.wifi.manual).click()
    await page.locator('input[id*="wifi-ssid"]').fill('Lab')
    await select('wifi-auth',t.enterprise)
    await page.locator('#network-wifi-identity').fill('example')
    await page.locator('#network-wifi-domain').fill('radius.example.org')
    await page.locator('#network-wifi-auth').scrollIntoViewIfNeeded()
    await record('peap')
    await submit(t.connect)
    assert.equal(config.auth,'peap')
    assert.equal(config.domain,'radius.example.org')
    await visit('timezone')
    await select('time-mode',t.manual)
    await page.locator('#network-time-server').fill('invalid server')
    await button(copy.actions.save).click()
    await page.locator('#network-time-error').waitFor()
    assert.equal(await page.locator('#network-time-error').innerText(),messages.network_time_server_invalid)
    await record('ntp-error')
    await page.locator('#network-time-server').fill('time.example.org')
    await record('ntp')
    await button(copy.actions.save).click()
    await page.getByText(t.timeSaved,{exact:true}).first().waitFor()
    assert.equal(server,'time.example.org')
    synced = true
    await visit('timezone')
    await page.getByText(t.synced,{exact:true}).waitFor()
    assert.equal(await page.locator('#network-time-server').inputValue(),server)
    await select('time-mode',t.timeDefault)
    await button(copy.actions.save).click()
    await page.getByText(t.timeSaved,{exact:true}).first().waitFor()
    assert.equal(server,'')
    const previous = scans
    for (missing of ['wifi','ethernet']) {
      await visit(missing)
      await page.getByText(t.noInterface,{exact:true}).waitFor()
    }
    host = true
    await visit('wifi')
    await page.getByText(copy.serverSettings.hostNetwork,{exact:true}).first().waitFor()
    assert.equal(scans,previous)
    await visit('ai')
    const panel = page.locator('.ai43')
    await panel.getByText('example',{exact:true}).waitFor()
    await panel.getByText(assistant.apiActive,{exact:true}).waitFor()
    assert.equal(await panel.locator('[role="tab"],input,button,[role="combobox"]').count(),0)
    await record('provider-read-only')
    console.log('ok',locale,width,theme)
  } catch (error) {
    console.log(page.url(), (await page.locator('body').innerText()).slice(-950))
    throw error
  } finally { await page.close() }
}

try {
  if (process.env.NETWORK_LOCALES) {
    for (const locale of ['es','ca','ca-valencia','gl','eu','oc-aranes','en']) {
      await Promise.all([exercise(320,'light',locale),exercise(1420,'dark',locale)])
    }
  } else {
    for (const width of [320,390,918,1420,2560]) for (const theme of ['light','dark']) await exercise(width,theme)
  }
  assert.deepEqual(errors,[])
} finally { await browser.close() }
