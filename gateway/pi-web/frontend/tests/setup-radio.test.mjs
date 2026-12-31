import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import test from 'node:test'
import { locales, setupClient, SetupRequestError } from '../src/setup/setup-client.ts'
import { createSetupDemo, demoCode } from './fixtures/setup-demo.ts'
import { radioDefaults, radioSubmission } from '../src/setup/setup-radio.ts'

const cases = [
  ['EU868', 'HF', 869525000, 863000000, 870000000],
  ['US915', 'HF', 915000000, 902000000, 928000000],
  ['CN470', 'LF', 490000000, 470000000, 510000000],
  ['AS923', 'HF', 923200000, 920000000, 925000000],
]

test('region defaults do not certify the physical radio or antenna', () => {
  assert.equal(radioDefaults('').region, '')
  for (const [region, band, frequency_hz] of cases) {
    const draft = radioDefaults(region)
    assert.equal(draft.band, '')
    assert.equal(draft.confirmed, false)
    assert.equal(radioSubmission({ ...draft, band }).profile, undefined)
    assert.equal(radioSubmission({ ...draft, band, confirmed: 'false' }).profile, undefined)
    assert.equal(radioSubmission({ ...draft, confirmed: true }).profile, undefined)
    const wrong = band === 'HF' ? 'LF' : 'HF'
    assert.equal(radioSubmission({ ...draft, band: wrong, confirmed: true }).error, 'setup_radio_band_mismatch')
    assert.deepEqual(radioSubmission({ ...draft, band, confirmed: true }).profile, {
      region, band, frequency_hz, sf: 7, bw_khz: 125, network_id: 1, max_ttl: 4, tx_power_dbm: 10, confirmed: true,
    })
  }
})

test('both edges of every channel fit the selected band, down to one hertz', () => {
  for (const [region, band, , min, max] of cases) {
    for (const width of [125, 250, 500]) {
      const request = frequency => radioSubmission({
        ...radioDefaults(region), band, confirmed: true, bw_khz: String(width), frequency_hz: String(frequency),
      })
      const lower = min + width * 500
      const upper = max - width * 500
      for (const value of [lower, upper]) assert.equal(request(value).profile.frequency_hz, value)
      for (const value of [lower - 1, upper + 1]) assert.equal(request(value).error, 'setup_radio_channel_invalid')
    }
  }
})

test('network and transmission parameters are bounded integers', () => {
  const draft = { ...radioDefaults('EU868'), band: 'HF', confirmed: true }
  for (const [field, min, max] of [['network_id', 1, 254], ['sf', 7, 12], ['max_ttl', 1, 15], ['tx_power_dbm', 2, 22]]) {
    const request = value => radioSubmission({ ...draft, [field]: String(value) })
    for (const value of [min, max]) assert.equal(request(value).profile[field], value)
    for (const value of ['', min - 1, max + 1, min + 0.1, '1e1']) assert.equal(request(value).field, field)
  }
  for (const invalid of [{ bw_khz: '200' }, { frequency_hz: '869525000.0' }, { region: 'invalid' }]) {
    assert.equal(radioSubmission({ ...draft, ...invalid }).profile, undefined)
  }
})

test('first access sends only the selected action and explicit model confirmation', async t => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/setup/first-radio')
    assert.equal(options.credentials, 'same-origin')
    assert.equal(options.cache, 'no-store')
    assert.equal(options.redirect, 'error')
    calls.push([options.method, options.body && JSON.parse(options.body)])
    return Response.json({ phase: 'checking' })
  })
  await setupClient.firstRadio('check')
  await setupClient.firstRadio()
  await setupClient.firstRadio('confirm')
  await setupClient.firstRadio('cancel')
  assert.deepEqual(calls, [
    ['POST', { action: 'check' }],
    ['GET', undefined],
    ['POST', { action: 'confirm', model: 'Heltec WiFi LoRa 32 V3', replace: true }],
    ['POST', { action: 'cancel' }],
  ])
})

test('preparation checks first, polls without writing and confirms only the selected operation', async t => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/setup/radio-preparation')
    assert.equal(options.credentials, 'same-origin')
    calls.push([options.method, options.body && JSON.parse(options.body)])
    return Response.json({ phase: 'queued' })
  })
  await setupClient.prepareRadio('check')
  await setupClient.prepareRadio()
  await setupClient.prepareRadio('install', 'confirmed-check')
  assert.deepEqual(calls, [
    ['POST', { action: 'check', confirmation: null }],
    ['GET', undefined],
    ['POST', { action: 'install', confirmation: 'confirmed-check' }],
  ])
})

test('setup posts the full profile only on initial installation and preserves service errors', async t => {
  const profile = radioSubmission({ ...radioDefaults('CN470'), band: 'LF', confirmed: true }).profile
  const hardware = { band: 'HF', confirmed: true }
  const calls = []
  let detail = ''
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push([url, JSON.parse(options.body)])
    assert.equal(options.method, 'POST')
    assert.equal(options.credentials, 'same-origin')
    assert.equal(options.redirect, 'error')
    return detail ? Response.json({ detail }, { status: 400 }) : Response.json({ ok: true })
  })
  await setupClient.radio(profile)
  await setupClient.radioHardware({ ...profile, ...hardware })
  assert.deepEqual(calls, [['/api/setup/radio', profile], ['/api/setup/radio-hardware', hardware]])
  for (const code of ['setup_radio_required', 'setup_radio_unconfirmed', 'setup_radio_band_mismatch', 'setup_radio_profile_invalid']) {
    detail = code
    await assert.rejects(setupClient.radio(profile), err => err instanceof SetupRequestError && err.message === code)
  }
})

test('the simulator requires an unlocked session and does not commission a radio during restore', async () => {
  const demo = createSetupDemo()
  const profile = radioSubmission({ ...radioDefaults('EU868'), band: 'HF', confirmed: true }).profile
  await assert.rejects(demo.radio(profile), /setup_session_required/)
  await demo.unlock(demoCode, 'es')
  assert.deepEqual(await demo.radioHardware({ band: 'LF', confirmed: true }), { ok: true })
  const details = { mode: 'existing', gatewayCertificate: { mode: 'local' } }
  await assert.rejects(demo.deploy(details), /setup_radio_required/)
  assert.deepEqual(await demo.radio(profile), { ok: true })
  assert.deepEqual(await demo.deploy(details), { phase: 'checking' })
})

test('restore reports localized setup failures and preserves radio messages', async () => {
  const aliases = registerHooks({
    resolve(specifier, context, next) {
      if (!specifier.startsWith('@/locales/setup.')) return next(specifier, context)
      const source = new URL('../src/' + specifier.slice(2), import.meta.url)
      return { ...next(source.href, context), importAttributes: { type: 'json' } }
    },
  })
  const { setupCopy, restoreSetupError } = await import('../src/setup/setup-copy.ts').finally(() => aliases.deregister())
  for (const locale of Object.keys(locales)) {
    const copy = setupCopy[locale]
    for (const code of ['setup_gateway_certificate_unavailable', 'setup_closed', 'setup_host_unverified',
      'setup_radio_required', 'setup_radio_unconfirmed']) {
      assert.ok(copy.errors[code].length)
      assert.equal(restoreSetupError(code, locale), copy.errors[code])
    }
    assert.equal(restoreSetupError('setup_radio_band_mismatch', locale), copy.radio.restoreMismatch)
    assert.equal(restoreSetupError('setup_radio_confirmation_required', locale), copy.radio.restoreRequired)
    assert.equal(restoreSetupError('unknown', locale), undefined)
  }
})

test('each setup language has the radio controls, failure reasons and variable step counts', () => {
  const catalog = locale => JSON.parse(readFileSync(new URL('../src/locales/setup.' + locale + '.json', import.meta.url)))
  const source = catalog('es')
  for (const locale of Object.keys(locales)) {
    const copy = catalog(locale)
    assert.match(copy.flowReview.oledCode, /HDMI/)
    assert.match(copy.firstRadio.approve, /Heltec WiFi LoRa 32 V3/)
    assert.match(copy.firstRadio.window, /90/)
    for (const section of [copy.heltec, copy.firstRadio, copy.radio, copy.errors]) {
      for (const text of Object.values(section)) {
        assert.doesNotMatch(text.replaceAll('Heltec WiFi LoRa 32 V3', ''), /Heltec/i)
      }
    }
    for (const group of ['radio', 'heltec', 'firstRadio', 'errors']) {
      for (const [key, text] of Object.entries(source[group])) {
        if (group === 'errors' && !key.startsWith('setup_radio_')) continue
        assert.ok(copy[group][key].length, locale + ' ' + key)
        const parameters = value => (value.match(/\{\w+\}/g) ?? []).sort()
        assert.deepEqual(parameters(copy[group][key]), parameters(text))
      }
    }
    assert.match(copy.flowReview.step, /\{step\}/)
    assert.match(copy.flowReview.step, /\{total\}/)
  }
})
