import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { languages } from '../src/lib/locale.ts'
import { gatewayRequest, gatewayFailureText, GatewayRequestError } from '../src/lib/workspace-api.ts'
import { pollJob } from '../src/lib/settings-api.ts'
import reasons from '../src/locales/network-errors.es.json' with { type: 'json' }

const frontend = new URL('../', import.meta.url)

test('el aviso de red nombra los dos controles de confirmación en cada idioma', () => {
  for (const locale of languages) {
    const file = locale === 'es' ? './src/review/admin-copy.es.json' : './src/locales/workspace/' + locale + '.json'
    const copy = JSON.parse(readFileSync(new URL(file,frontend),'utf8'))
    const t = (copy['admin-copy'] ?? copy).networkConnection
    for (const message of [t.impact,t.ethernetImpact]) {
      for (const action of [t.keep,t.saveProfile]) assert.ok(message.includes(action),locale+' '+action)
    }
  }
})

test('cada motivo del gestor de red dispone de texto, incluidos los cambios sin confirmar', () => {
  const sources = ['../../pi-service/network_profile.py', '../../pi-service/network_config.py', '../../pi-service/network_time.py', '../networkapi.py']
  const codes = new Set(sources.flatMap(file => Array.from(
    readFileSync(new URL(file, frontend), 'utf8').matchAll(/['"](network_[a-z0-9_]+)['"]/g), match => match[1])))
  assert.deepEqual([...codes].sort(), Object.keys(reasons).filter(key => key.startsWith('network_')).sort())
})

test('la interfaz oculta detalles libres y conserva el campo y el estado del servicio', async t => {
  const raw = 'unstructured private diagnostic'
  const path = '/api/conexiones/red/preparar'
  const mock = t.mock.method(globalThis, 'fetch', async () => Response.json({
    code: 'invalid', field: 'address', error: { code: 'network_ipv4_invalid' }, detail: raw,
  }, { status: 400 }))
  await assert.rejects(gatewayRequest(path), error => {
    assert.ok(error instanceof GatewayRequestError)
    assert.equal(error.field, 'address')
    assert.equal(error.status, 400)
    assert.equal(error.code, 'network_ipv4_invalid')
    assert.equal(error.message, reasons.network_ipv4_invalid)
    return true
  })
  for (const [status, code, label] of [[409, 'constructor', reasons.network_operation_failed],
    [503, 'network_future_error', reasons.network_operation_failed], [403, 'unknown', reasons.gateway_permission_denied]]) {
    mock.mock.mockImplementation(async () => Response.json({code, error: raw}, {status}))
    await assert.rejects(gatewayRequest(path), error => error.message === label && gatewayFailureText(error, 'network') === label)
  }
  assert.equal(gatewayFailureText(new TypeError(raw), 'write'), reasons.gateway_request_failed)
  assert.equal(gatewayFailureText(new Error(raw), 'read'), reasons.gateway_load_failed)
})

test('una consulta fallida no muestra el diagnóstico interno ni invita a repetir una escritura a ciegas', async t => {
  const mock = t.mock.method(globalThis, 'fetch', async () => Response.json({ state: 'timeout', detail: 'raw', code: 'unrecognized' }))
  const poll = read => pollJob('/api/config/lora/estado', 9, new AbortController().signal, () => {}, read)
  await assert.rejects(poll(true), {message: reasons.config_read_failed})
  await assert.rejects(poll(false), {message: reasons.config_write_failed})
  mock.mock.mockImplementation(async () => Response.json({state: 'rejected', detail: 'raw', code: 'node_no_response'}))
  await assert.rejects(poll(true), {message: reasons.node_no_response})
})

test('los siete idiomas aplican el orden del porcentaje a valores y avisos sin alterar los datos', () => {
  for (const locale of languages) {
    const actual = JSON.parse(execFileSync(process.execPath, ['--input-type=module', '-e', `
      globalThis.document = { documentElement: { lang: process.argv[1] } }
      const {initializeLocale, activeLocale} = await import('./src/lib/locale.ts')
      await initializeLocale()
      const {formatMeasurement, measurementParts, unitLabel, localizedPercentText} = await import('./src/lib/measurement.ts')
      const {notificationText} = await import('./src/lib/notification-copy.ts')
      const {gatewayRequest, gatewayFailureText} = await import('./src/lib/workspace-api.ts')
      const {displayUnit} = await import('./src/lib/catalog-presentation.ts')
      const service = {}
      for (const [key, obj] of Object.entries({
        network_gateway_subnet:{error:{code:'network_gateway_subnet'}},
        identity_conflict:{code:'identity_conflict',error:'raw'},
        gateway_maintenance_busy:{error:'gateway_maintenance_busy'},
        diagnostics_read_failed:{error:'diagnostics_read_failed'},
      })) {
        globalThis.fetch = async () => Response.json(obj,{status:409})
        try { await gatewayRequest('/api/test') } catch(e) {service[key]=gatewayFailureText(e,'write')}
      }
      console.log(JSON.stringify({
        locale:activeLocale,percent:formatMeasurement('100','%'),
        browser:localizedPercentText('25 %'),progress:localizedPercentText('% 25'),
        indeterminate:localizedPercentText(''),customProgress:localizedPercentText('25 KB'),
        signed:formatMeasurement(new Intl.NumberFormat(activeLocale).format(-2.5),'%'),
        humidity:formatMeasurement('48',displayUnit('%RH')),label:unitLabel('% HR'),
        precision:formatMeasurement('12,00','°C'),custom:formatMeasurement('12','m%'),
        empty:formatMeasurement('0',''),parts:measurementParts('48','% HR'),
        disk:notificationText({code:'spaceDetail', values:{used:23,free:20}},'raw'),service,
      }))
    `,locale], {encoding:'utf8', cwd:frontend}))
    assert.equal(actual.locale, locale)
    const percent = new Intl.NumberFormat(locale,{style:'percent',maximumFractionDigits:2})
    assert.equal(actual.percent,percent.format(1))
    assert.equal(actual.browser,percent.format(0.25))
    assert.equal(actual.progress,actual.browser)
    assert.equal(actual.indeterminate,'')
    assert.equal(actual.customProgress,'25 KB')
    assert.equal(actual.signed,percent.format(-0.025))
    const symbol = locale === 'en' ? 'RH' : locale === 'eu' ? 'HE' : 'HR'
    assert.equal(actual.label,'% '+symbol)
    assert.equal(actual.humidity,percent.format(0.48)+'\u00a0'+symbol)
    assert.equal(actual.parts.prefix+actual.parts.value+actual.parts.suffix,actual.humidity)
    assert.equal(actual.precision,'12,00\u00a0°C')
    assert.equal(actual.custom,'12\u00a0m%')
    assert.equal(actual.empty,'0')
    assert.ok(actual.disk.replace(/\s+/g,' ').includes(percent.format(0.23).replace(/\s+/g,' ')),locale)
    const catalog = locale === 'es' ? reasons : JSON.parse(readFileSync(new URL('./src/locales/workspace/'+locale+'.json',frontend),'utf8'))['network-errors']
    assert.deepEqual(Object.keys(catalog).sort(),Object.keys(reasons).sort())
    for (const [key, text] of Object.entries(actual.service)) assert.equal(text,catalog[key],locale+' '+key)
    assert.equal(Object.keys(actual.service).length,4)
  }
})

test('el idioma de reserva del navegador no cambia el orden ni el espaciado de los porcentajes', () => {
  for (const [locale, expected] of [['eu','%\u00a048'], ['gl','48\u00a0%'], ['oc-aranes','48\u202f%']]) {
    const text = execFileSync(process.execPath, ['--input-type=module', '-e', `
      globalThis.document = { documentElement: { lang: process.argv[1] } }
      Intl.NumberFormat.supportedLocalesOf = () => []
      const {initializeLocale} = await import('./src/lib/locale.ts')
      await initializeLocale()
      const {formatMeasurement, localizedPercentText} = await import('./src/lib/measurement.ts')
      process.stdout.write(JSON.stringify([formatMeasurement('48','%'),localizedPercentText('48 %'),localizedPercentText('48 %','eu')]))
    `,locale], { encoding:'utf8', cwd:frontend })
    assert.deepEqual(JSON.parse(text),[expected,expected,'%\u00a048'])
  }
})
