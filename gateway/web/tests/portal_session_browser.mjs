// Se ejecuta contra portal_session_fixture.py. El proveedor y la entrega de correo son sintéticos.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { randomUUID } from 'node:crypto'
import { readFile } from 'node:fs/promises'

const require = createRequire(import.meta.url)
const { chromium, webkit } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const { login, access } = JSON.parse(await readFile(new URL('../frontend/src/locales/es.json',import.meta.url)))
const port = process.argv[2]
assert.match(port,/^\d{4,5}$/)
const origin = 'https://127.0.0.1:' + port
const engine = process.env.PORTAL_BROWSER || 'chromium'
assert.ok(['chromium', 'webkit'].includes(engine))
const browser = engine === 'webkit' ? await webkit.launch() : await chromium.launch({executablePath:process.env.CHROMIUM_PATH})
const failures = []

async function run(width) {
  const page = await browser.newPage({viewport:{width,height:900},locale:'es-ES',ignoreHTTPSErrors:true})
  const path = url => new URL(url).pathname
  const responses = []
  page.setDefaultTimeout(7500)
  page.on('pageerror', e => failures.push(e.message))
  page.on('requestfailed', request => {
    const endpoint = path(request.url())
    if (endpoint.startsWith('/auth/')) failures.push([width, endpoint, request.failure()?.errorText])
  })
  page.on('response', r => {
    if (path(r.url()).startsWith('/auth/')) responses.push([path(r.url()),r.status()])
  })
  // Se evita cualquier servicio ajeno a la prueba, incluido el arranque de telemetría.
  await page.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin || !/^\/(?:auth\/|assets\/|login$|logout$|$)/.test(url.pathname)) return route.abort()
    return route.continue()
  })
  const step = async name => {
    await page.locator('main[data-step="'+name+'"]').waitFor()
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),name)
  }
  const button = name => page.getByRole('button',{name,exact:true})
  // El formulario aparece en estado de carga mientras se inicia o restablece la sesión.
  const loginReady = async () => {
    await step('login')
    await button(login.submit).waitFor()
    assert.ok(await button(login.submit).isEnabled())
  }
  const submit = () => page.locator('form button[type=submit]').click()
  const sessionId = async () => {
    const cookie = (await page.context().cookies(origin)).find(c=>c.name==='modulinkr_s')
    assert.ok(cookie?.httpOnly && cookie.secure && cookie.sameSite==='Strict')
    return cookie.value
  }
  const credentials = async user => {
    await step('login')
    await page.locator('#user').fill(user)
    await page.locator('#pass').fill(randomUUID())
    await submit()
  }
  const password = async () => {
    await step('update_password')
    const value = randomUUID()
    await page.locator('#password-new').fill(value)
    await page.locator('#password-confirm').fill(randomUUID())
    const before = responses.length
    await submit()
    await page.getByText(access.passwordMismatch,{exact:true}).waitFor()
    assert.equal(responses.length,before)
    await page.locator('#password-confirm').fill(value)
    await submit()
  }
  const checkSession = async authenticated => {
    const result = await page.request.get(origin+'/',{maxRedirects:0})
    assert.equal(result.status(),authenticated ? 200 : 303)
    if (!authenticated) assert.equal(result.headers().location,'/login')
  }
  const verify = async value => {
    await page.locator('#verification-code').fill(value)
    await submit()
  }
  try {
    await page.goto(origin+'/')
    await page.waitForURL(origin+'/login')
    await loginReady()
    await credentials('rejected')
    await page.locator('[data-slot=toast-title]').filter({hasText:login.credentialsTitle}).waitFor()
    await checkSession(false)
    await credentials('outage')
    await page.locator('a[href="/recover-server"]').waitFor()
    await checkSession(false)
    await credentials('denied')
    await step('otp')
    await verify('123456')
    await page.getByText(access.denied,{exact:true}).waitFor()
    await button(login.submit).waitFor()
    await checkSession(false)
    console.log('verified credentials, service outage and denied access',width)

    await credentials('first')
    await password()
    await step('otp')
    await verify('000000')
    await page.locator('#access-error').waitFor()
    await checkSession(false)
    await button(access.recoveryOption).click()
    await step('select_factor')
    await button(access.otpOption).click()
    await step('otp')
    await button(access.recoveryOption).click()
    await step('select_factor')
    await button(access.recoveryOption).click()
    await step('recovery_code')
    await button(access.backToLogin).click()
    await loginReady()
    await checkSession(false)
    console.log('verified mandatory password, invalid OTP, alternative and reset',width)

    await page.locator('form[aria-labelledby=login-title] button[type=button]').last().click()
    await step('forgot')
    const email = page.locator('#recovery-email')
    await email.fill('unavailable@example.invalid')
    await submit()
    await page.locator('#recovery-error').waitFor()
    await email.fill('recepcion@example.invalid')
    await submit()
    await page.locator('main[data-step=forgot] [role=status] p').waitFor()
    await checkSession(false)
    await page.goto(origin+'/login?recovery=1#action=expired')
    await step('expired')
    assert.equal(new URL(page.url()).hash,'')
    await button(access.backToLogin).click()
    await page.waitForURL(origin+'/login')
    await loginReady()
    for (const action of ['invalid','interrupted']) {
      await page.goto(origin+'/login?recovery=1#action='+action)
      if (action==='interrupted') {
        await step('confirm_action')
        await submit()
      }
      await step(action==='invalid'?'expired':'error')
      assert.equal(await page.locator('#user,#pass').count(),0)
      assert.equal(new URL(page.url()).hash,'')
      await button(access.backToLogin).click()
      await page.waitForURL(origin+'/login')
      await loginReady()
      await checkSession(false)
      await credentials('regular')
      await step('otp')
      assert.deepEqual(responses.at(-1),['/auth/start',200])
      await button(access.backToLogin).click()
      await loginReady()
    }
    await page.goto(origin+'/login?recovery=1#action=mail-action')
    await step('confirm_action')
    assert.equal(new URL(page.url()).hash,'')
    await submit()
    await password()
    await step('recovery_complete')
    await checkSession(false)
    await button(access.backToLogin).click()
    await page.waitForURL(origin+'/login')
    await loginReady()
    console.log('verified failed mail, retry, expired link and recovery without session',width)

    await credentials('enrol')
    await step('configure_totp')
    await page.locator('#setup-key').waitFor()
    assert.ok(await page.locator('main img[src^="data:image/png;base64,"]').evaluate(async img=>{
      await img.decode()
      return img.naturalWidth>0
    }))
    await verify('123456')
    await step('configure_recovery_codes')
    assert.equal((await page.locator('#recovery-codes').inputValue()).split('\n').length,12)
    assert.ok(await page.locator('form button[type=submit]').isDisabled())
    await checkSession(false)
    await page.locator('label[for=saved-codes]').click()
    // La carga del panel se retiene hasta comprobar la espera tras verificar la sesión.
    const workspace = Promise.withResolvers()
    const runtime = '**/assets/runtime-*.js'
    await page.route(runtime, async route => {
      await workspace.promise
      return route.fallback()
    }, {times:1})
    try {
      await Promise.all([page.waitForRequest(runtime), submit()])
      const loader = page.locator('#root > .workspace-loading > svg')
      await loader.waitFor()
      assert.equal(await loader.locator('path').count(),4)
      assert.equal(await loader.evaluate(el=>el.getAnimations({subtree:true}).length),4)
      await checkSession(true)
    } finally {
      workspace.resolve()
    }
    await page.waitForURL(origin+'/')
    await page.locator('#root > .workspace-loading').waitFor({state:'detached'})
    await checkSession(true)
    await page.locator('main.canvas').waitFor()
    await page.goto(origin+'/logout')
    await page.waitForURL(origin+'/login')
    await loginReady()
    await checkSession(false)
    console.log('verified authenticator setup and acknowledgement of recovery codes',width)

    for (const user of ['pending','regular']) {
      await credentials(user)
      await step('otp')
      const previous = await sessionId()
      if (user === 'pending') {
        await button(access.recoveryOption).click()
        await step('select_factor')
        await button(access.recoveryOption).click()
        await step('recovery_code')
        await verify('sample')
      } else {
        await verify('123456')
      }
      await page.waitForURL(origin+'/')
      assert.ok(previous !== await sessionId(), 'Session did not rotate')
      await checkSession(true)
      await page.locator('main.canvas').waitFor()
      await page.goto(origin+'/logout')
      await page.waitForURL(origin+(user==='pending'?'/login?logout=pending':'/login'))
      await loginReady()
      if (user==='pending') await page.getByText(access.logoutPending,{exact:true}).waitFor()
      else assert.equal(await page.locator('.issue52').count(),0)
      await checkSession(false)
    }
    assert.deepEqual(responses.filter(([,status])=>status>=400),[
      ['/auth/start',503],['/auth/step',403],['/auth/recovery/request',503],
      ['/auth/recovery/step',400],['/auth/recovery/step',503],
    ])
    console.log('verified session rotation, second factor, logout and pending logout',width)
  } catch (error) {
    console.error(width, await page.locator('main').first().getAttribute('data-step',{timeout:500}).catch(()=>null),responses)
    throw error
  } finally { await page.close() }
}

try {
  for (const width of [320,1420]) await run(width)
  assert.deepEqual(failures,[])
} finally { await browser.close() }
