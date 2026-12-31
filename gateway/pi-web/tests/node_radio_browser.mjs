// Se ejecuta con el puerto USB simulado de gui_v2_workspace_fixture.py --review.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const port = process.argv[2]
assert.match(port, /^\d{4,5}$/)
const origin = 'http://127.0.0.1:' + port
const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH})
const errors = []

async function check(locale, widths) {
  const copy = locale === 'es' ? require('../frontend/src/review/admin-copy.es.json')
    : require('../frontend/src/locales/workspace/' + locale + '.json')['admin-copy']
  const radio = require('../frontend/src/locales/node-radio.' + locale + '.json')
  const page = await browser.newPage({viewport:{width:widths[0], height:900}, reducedMotion:'reduce'})
  page.setDefaultTimeout(9500)
  page.on('pageerror', error => errors.push(error.message))
  await page.route(/.*/, async route => {
    const request = route.request()
    if (!request.url().startsWith(origin + '/')) return route.abort()
    if (request.resourceType() !== 'document') return route.continue()
    const response = await route.fetch()
    return route.fulfill({response,body:(await response.text()).replace(/<html[^>]*>/,'<html lang="' + locale + '">')})
  })
  const button = name => page.getByRole('button',{name,exact:true})
  try {
    await page.goto(origin + '/?screen=settings&section=nodes')
    assert(await page.evaluate(() => Boolean(globalThis.__modulinkrTestUsb)))
    await button(copy.node.identifyRead).click()
    await page.getByRole('button',{name:/000000000007/}).click()
    await button(copy.node.editExisting).click()
    for (let step = 0; step < 3; step++) await button(copy.actions.next).click()
    const base = page.getByLabel(radio.label,{exact:true})
    const antenna = page.getByRole('checkbox',{name:radio.antenna.replace('{region}','EU868')})
    await base.selectOption('A152-US915')
    await page.evaluate(() => globalThis.__modulinkrTestUsb.clearTrace())
    for (const width of widths) {
      await page.setViewportSize({width,height:900})
      await page.evaluate(() => document.fonts.ready)
      await page.getByText(radio.errors.radio_variant_incompatible,{exact:true}).waitFor()
      assert(await base.isVisible() && await antenna.isVisible() && await page.locator('#node-json').isVisible(), locale + ' ' + width)
      assert(await antenna.isDisabled())
      assert.equal(await base.inputValue(),'A152-US915')
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    }
    await base.selectOption('A152-EU868')
    await antenna.click()
    assert(await antenna.isChecked())
    await base.selectOption('AS923')
    assert(await antenna.isDisabled() && !await antenna.isChecked())
    assert.deepEqual(await page.evaluate(() => globalThis.__modulinkrTestUsb.trace.filter(item => item.event === 'cfg')),[])
    console.log('verified USB',locale,widths)
  } finally { await page.close() }
}

try {
  const widths = [320,390,768,918,1420,2560]
  for (const locale of ['es','en','ca','ca-valencia','eu','gl','oc-aranes']) {
    await check(locale,widths)
    widths.reverse()
  }
  assert.deepEqual(errors,[])
} finally { await browser.close() }
