import test from 'node:test'
import { renderToStaticMarkup } from 'react-dom/server'
import { createElement } from 'react'
import { LoadingSymbol } from '../src/components/ui/loading-symbol.ts'
import { gatewayResourceState } from '../src/hooks/use-gateway-resource.ts'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { readFileSync, readdirSync } from 'node:fs'
import ts from 'typescript'
import { createHash } from 'node:crypto'
import { gzipSync } from 'node:zlib'
import { advisories, assetProblems, diagnosticCatalog, groupSignature, languageProblems, visibleLiterals } from '../scripts/gui-quality.mjs'
import { availabilityIssues, compactRowIssues, searchFits, selectionBoundary } from '../scripts/gui-interactions.mjs'
import { alignmentIssues, dashboardIssues } from '../scripts/gui-alignment.mjs'
import { inspectControls, verify, inventory, copyIssues, installerFlows } from '../scripts/gui-review.mjs'
import { usesSingular, localizedCatalog, localizedDateFormat } from '../src/lib/locale.ts'
import { quarantineConfirmation } from '../src/review/quarantine-copy.ts'
import { backupStorageCatalog } from '../src/locales/backup-storage.catalog.ts'

test('cada idioma selecciona la forma de los conteos y mantiene la reserva para recursos incompletos', () => {
  for (const locale of Object.keys(backupStorageCatalog)) {
    assert.deepEqual([0,1,2].map(n => usesSingular(n,locale)), [false,true,false])
    assert.deepEqual(localizedCatalog({es:{user:'Usuario', labels:['Guardar','Editar']}, [locale]:locale === 'es'
      ? {user:'Usuario', labels:['Guardar','Editar']} : {user:'Prueba'}},locale).labels,['Guardar','Editar'])
  }
  assert.equal(usesSingular(-1),true)
})

test('una fecha sin nombres de mes en el navegador conserva el día, la zona y la hora', t => {
  const instant = new Date('2026-03-31T23:15:12Z')
  const options = { dateStyle: 'medium', timeStyle: 'medium', timeZone: 'Europe/Madrid' }
  assert.equal(localizedDateFormat(options).format(instant), new Intl.DateTimeFormat('es',options).format(instant))
  t.mock.method(Intl.DateTimeFormat, 'supportedLocalesOf', () => [])
  const numeric = Object.fromEntries(localizedDateFormat(options).formatToParts(instant)
    .filter(part => part.type !== 'literal').map(part => [part.type,part.value]))
  assert.deepEqual(numeric, {day:'01',month:'04',year:'2026',hour:'01',minute:'15',second:'12'})
  const month = localizedDateFormat({month:'short', day:'numeric', timeZone:'UTC'})
  assert.match(month.formatToParts(instant).find(part => part.type === 'month').value, /^0?3$/)
  assert.equal(options.dateStyle, 'medium')
})

test('el idioma de la instalación llega a acceso, ajustes y avisos generados por el servicio', () => {
  const { catalogs } = inventory()
  for (const [locale, text] of Object.entries(catalogs)) {
    const result = JSON.parse(execFileSync(process.execPath, ['--input-type=module', '-e', `
      globalThis.document = { documentElement: { lang: process.argv[1] } }
      const {initializeLocale, activeLocale} = await import('./src/lib/locale.ts')
      await initializeLocale()
      const {default: messages} = await import('./src/locales/messages.catalog.ts')
      const {default: settings} = await import('./src/review/admin-copy.catalog.ts')
      const {notificationText} = await import('./src/lib/notification-copy.ts')
      const format = (code, values) => notificationText({code, values}, 'stored')
      console.log(JSON.stringify([
        activeLocale, messages.login.title, settings.appearance.language,
        format('availableUpdate',{component:'radio'}), format('availableVersion',{version:'1.2.3'}),
        format('incidentClosed',{reason:'node_no_response'}), format('availableVersion',{}),
        format('availableUpdate',{component:'__proto__'}), format('unknown',{})
      ]))
    `, locale], { cwd: new URL('../', import.meta.url), encoding: 'utf8' }))
    const base = '../../static/locales/update-notifications.es.json#'
    assert.deepEqual(result, [locale, text['locales/es.json#login.title'], text['review/admin-copy.es.json#appearance.language'],
      text[base+'availableTitle'].replace('{component}',text[base+'components.radio']),
      text[base+'availableDetail'].replace('{version}','1.2.3'),
      text['locales/es.json#common.updateClosed'].replace('{reason}',text['../../static/locales/firmware-incidents.es.json#reasons.node_no_response.title']),
      'stored', 'stored', 'stored'])
  }
})

test('la revisión distingue el texto nuevo, una variante cambiada y la evidencia ausente', () => {
  const button = inspectControls('example.tsx','<Button variant="destructive">{copy.remove}</Button>')[0]
  const current = {catalogs:{es:{name:'Nombre'}},controls:[button],source:'A',problems:[],viewports:['safari-2560'],
    routes:{home:'/'},requirements:['actions']}
  const decisions = {messages:{es:{name:{text:'Nombre',reason:'Campo de nombre',reference:'Formulario',decision:'keep'}}},
    instances:{[button.id]:{fingerprint:button.fingerprint,result:'conforms',usage:'Eliminar',pending:'Bloqueo',failure:'Reintentar'}}}
  const page = {actual:'/',url:'/',width:2560,height:950,title:'Inicio',ready:true,overflow:0,errors:[],theme:'light',engine:'safari',artifact:'safari.json'}
  const runs = {source:'A',requirements:{actions:{passed:true,detail:'Eliminar',artifact:'click.json'}},pages:{'safari-2560':{home:page}}}
  const check = () => verify(current,decisions,runs,()=>true)
  assert.deepEqual(check(),[])
  current.scenarios = {inbox:['read','clear']}
  runs.scenarios = {inbox:Object.fromEntries([1420,918,390,320].map(w=>[w,{checks:['read','clear'],errors:[],artifact:'journey.json'}]))}
  assert.deepEqual(check(),[])
  runs.scenarios.inbox[320].checks.pop()
  assert.deepEqual(check(),['scenario inbox 320'])
  runs.scenarios.inbox[320].checks.push('clear')
  page.actual = '/other'
  assert.deepEqual(check(),['safari-2560 home'])
  page.actual = '/'
  current.catalogs.es.name='Nombre completo'
  current.controls=inspectControls('example.tsx','<Button>{copy.remove}</Button>')
  delete runs.pages['safari-2560'].home
  assert.deepEqual(check(),['copy es name','control '+button.id,'safari-2560 home'])
  runs.source = 'B'
  assert.ok(check().includes('outdated browser run'))
  assert.ok(verify(current,decisions,runs,()=>false).includes('requirement actions'))
})

test('la interfaz nombra cada carga, conserva variables y diferencia una traducción de su reserva', () => {
  const {problems,catalogs,controls} = inventory()
  assert.deepEqual(problems,[])
  assert.ok(controls.some(c => c.name === 'ReviewLoading'))
  assert.match(catalogs['oc-aranes']['locales/backup-storage.catalog.ts#host'], /adreça IP/)
  const required = Object.keys(catalogs.es).filter(id => !id.startsWith('../catalog/')).sort()
  for (const [lang, catalog] of Object.entries(catalogs)) {
    const recoveryLink = catalog['locales/setup.es.json#flowReview.login.forgotPassword']
    assert.ok(recoveryLink?.trim(),lang)
    assert.equal(recoveryLink,catalog['review/users-copy.es.json#recovery.link'],lang)
    if (lang === 'es') continue
    assert.deepEqual(Object.keys(catalog).sort(),required,lang)
    for (const key of ['passwordTooShort','passwordTooLong','passwordCharacters','passwordRequirements']) {
      const expected = catalog['locales/setup.es.json#'+(key === 'passwordRequirements' ? 'demo.passwordHelp' : 'flowReview.errors.'+key)]
      assert.equal(catalog['locales/es.json#access.'+key],expected,lang + ' ' + key)
      assert.equal(catalog['review/users-copy.es.json#errors.'+key],expected,lang + ' ' + key)
    }
  }
  // Los estados de una operación no deben confundirse con la acción para iniciarla.
  for (const [locale, text] of Object.entries(catalogs)) {
    const updates = key => text['review/updates-copy.es.json#'+key]
    assert.notEqual(updates('ready'),updates('install'),locale)
    assert.notEqual(updates('phases.installing'),updates('install'),locale)
    assert.notEqual(text['review/certificates-copy.es.json#download'],
      text['review/certificates-copy.es.json#purposes.viewer_https'],locale)
    assert.notEqual(text['review/admin-copy.es.json#notification.pending'],
      text['review/admin-copy.es.json#notification.emptyPending'],locale)
    assert.notEqual(text['locales/backup.es.json#confirmReenrollEquipment'],
      text['locales/setup.es.json#installationFailure.check'],locale)
  }
  assert.equal(catalogs.en['review/updates-copy.es.json#current'],'Up to date')
  assert.match(catalogs.en['locales/es.json#network.metricFacts.nodesOffline'],/^Offline/)
  assert.match(catalogs.en['locales/es.json#network.dutyCycle'],/duty cycle/i)
  assert.match(catalogs.eu['review/updates-copy.es.json#automatic'],/bilatu/i)
  assert.match(catalogs.gl['locales/es.json#network.viewDetail'],/^Ver /)
  assert.doesNotMatch(catalogs.en['locales/backup.es.json#equipmentReenrollmentDescription'],/\b(teams?|chips?)\b/i)
  assert.ok(catalogs.es['locales/backup-storage.catalog.ts#host'])
})

test('los términos distinguen tramas, altas, dispositivos y direcciones de red', () => {
  const { catalogs } = inventory()
  assert.match(catalogs.gl['locales/es.json#network.communication.loraIntermediate'], /saída por NB-IoT/)
  assert.match(catalogs.gl['../../static/locales/cloud-api.es.json#errors.quarantine_target_changed'], /revisar os rexistros/)
  assert.match(catalogs.eu['review/admin-copy.es.json#examples.5.at'], /urr\./)
  for (const [locale,boot] of [['ca','arrencada'],['ca-valencia','arrancada']]) {
    const copy = catalogs[locale]
    assert.match(copy['../../firmware-attempts.es.json#reasons.firmware_unavailable.title'], /Firmware/)
    assert.ok(copy['../../firmware-attempts.es.json#reasons.boot_confirmation_failed.title'].includes(boot))
    assert.ok(copy['../../static/locales/firmware-incidents.es.json#reasons.deadline_reached.detail'].includes(boot))
    assert.ok(copy['locales/atom-usb.es.json#changedIdentity'].includes('UID'))
    assert.match(copy['../../static/locales/firmware-incidents.es.json#reasons.hash_engine_failed.detail'], /hash/)
  }
  assert.match(catalogs.eu['locales/es.json#network.manual'], /Eskuz/)
  assert.match(catalogs.eu['locales/es.json#review.certificateNotice'], /Ezin/)
  assert.match(catalogs.gl['locales/es.json#network.rejectedDescription'], /Non se aplicou/)
  for (const [locale, text] of Object.entries(catalogs)) {
    const scope = name => text['review/admin-copy.es.json#quarantine.'+name]
    const quarantine = Object.fromEntries(['deleteSelected','deleteFiltered','deleteAll','deleteImpact'].map(key=>[key,scope(key)]))
    const actions = new Set()
    for (const [range, count] of [['selected',1],['filtered',12],['all',81]]) {
      const {title, detail} = quarantineConfirmation(quarantine,range,count)
      assert.ok(title.trim() && detail.includes(String(count)) && !detail.includes('{'),locale+' '+range)
      actions.add(title)
    }
    assert.equal(actions.size,3,locale)
    for (const [code, group] of [[1,1],[2,0],[3,3],[4,2]]) {
      const label = text['locales/modbus-console.es.json#functions.'+code]
      const family = text['review/admin-copy.es.json#node.readFamilies.'+group]
      assert.ok(label.toLowerCase().endsWith(family.toLowerCase()),locale+' '+label+' / '+family)
    }
    assert.equal(text['review/admin-copy.es.json#node.writeFamilies.1'],text['review/admin-copy.es.json#node.readFamilies.3'])
  }
  const english = catalogs.en
  assert.equal(english['locales/node-map.es.json#zoomOut'], 'Zoom out')
  assert.equal(english['review/bacnet-copy.es.json#points.object'], 'Object ID')
  assert.match(english['review/admin-copy.es.json#networkConnection.offline'], /cable is disconnected/i)
  const campaign = 'review/firmware-campaign-copy.es.json#'
  assert.match(catalogs.eu[campaign+'pauseSampling'], /^Eten /)
  assert.match(catalogs.eu[campaign+'summary'], /[Aa]bioa berretsi/)
  assert.match(catalogs.eu[campaign+'errors.campaign_timezone_invalid'], /Europe\/Madrid/)
  assert.equal(english['review/firmware-campaign-copy.es.json#allRoutes'], 'All routes')
  assert.match(english['review/firmware-campaign-copy.es.json#route'], /\broute\b/i)
  for (const [locale, text] of Object.entries(catalogs)) {
    const labels = text['review/admin-fields.es.json#fields.coil-labels.value'].split('\n')
    assert.equal(labels.filter(label => label.trim()).length, 3, locale)
  }
  assert.equal(english['review/modbus-catalog.es.json#register'], 'Modbus register')
  const certificates = 'review/certificates-copy.es.json#'
  assert.equal(english[certificates+'expiresOn'], 'Expires {date}')
  assert.match(catalogs.eu[certificates+'expiresOn'], /iraungitze/i)
  assert.equal(english[certificates+'services.mqtt_local_server'], 'Internal MQTT')
  assert.match(english['review/bacnet-copy.es.json#fields.restrict_write_peers'], /writes.+IP addresses/)
  for (const locale of ['ca','ca-valencia']) assert.equal(catalogs[locale][certificates+'states.expired'], 'Caducat')
  assert.equal(english['review/modbus-catalog.es.json#writeCount'], '{n} writes')
  assert.match(english['locales/es.json#access.recoveryCompleteHelp'], /two-step verification/i)
  assert.match(english['review/certificates-copy.es.json#authorities.chain'], /certificate chain/i)
  assert.match(catalogs.gl['../../static/locales/firmware-incidents.es.json#reasons.gateway_busy.detail'], /apraz/)
  assert.match(catalogs.eu['review/certificates-copy.es.json#certificates.fingerprint'], /hatz-marka/)
  for (const locale of ['ca', 'ca-valencia']) {
    assert.match(catalogs[locale]['review/certificates-copy.es.json#certificates.fingerprint'], /empremta/i)
    assert.match(catalogs[locale]['review/modbus-assistant.es.json#errors.description_too_long'], /320 bytes/)
  }
  assert.match(english['locales/modbus-console.es.json#errors.node_busy'], /wait for the current operation/i)
  assert.match(english['locales/modbus-console.es.json#interpretation.exception'], /exception code/i)
  assert.match(english['review/certificates-copy.es.json#actions.enroll.label'], /enroll/i)
  assert.match(english['locales/workspace-operations.es.json#configuration.rakMaintenanceUnavailable'], /before adding the node/)
  assert.match(catalogs.eu['review/bacnet-copy.es.json#access.address'], /helbidea/)
  assert.match(catalogs.gl['review/certificates-copy.es.json#recovery.gateway_mqtt'], /alta do cliente MQTT/)
  for (const [locale, text] of Object.entries(catalogs)) {
    const mobile = 'locales/es.json#network.mobile.'
    const labels = ['home', 'topology', 'map', 'history', 'alerts', 'menu'].map(k => text[mobile+k])
    assert.equal(new Set(labels).size, 6, locale)
    assert.ok(labels.every(label => label?.trim()), locale)
    assert.match(text[mobile+'unread'], /\{count\}/)
    if (locale === 'ca' || locale === 'ca-valencia') {
      for (const sentence of Object.values(text)) assert.doesNotMatch(sentence, /\p{L}- (?:ho|la|lo|les|se|ne|te|li)\b/u)
    }
  }
})

test('el encendido de Q0 conserva los cuatro trazados y la secuencia de V52', () => {
  const sha = data => createHash('sha256').update(data).digest('hex')
  const svg = renderToStaticMarkup(createElement(LoadingSymbol))
  const monochrome = renderToStaticMarkup(createElement(LoadingSymbol, {monochrome:true}))
  assert.equal(monochrome, svg.replace('#FBBD01', 'currentColor'))
  assert.match(svg, /viewBox="0 0 256 256"/)
  const paths = Array.from(svg.matchAll(/<path data-segment="(\d)" fill="([^"]+)" fill-rule="evenodd" d="([^"]+)"/g), match => match.slice(1))
  assert.equal(sha(JSON.stringify(paths)), '9b95b31f713bc93394230bd3dd68eb84dac11788fc237370e07b59a67c53e9e7')
  const css = readFileSync(new URL('../src/components/ui/loading-symbol.css',import.meta.url), 'utf8')
  const frames = css.match(/@keyframes illuminate-[0-3]\{(?:[^{}]+\{[^{}]*\})+\}/g)
  assert.equal(sha(frames.join('').replaceAll('illuminate-', 'light31_')), '161182347af28cc18a4c67466c4e910e9e7edb56d21b190f480f44eb315ad6dd')
  assert.equal(css.match(/animation:illuminate-[0-3] 22250ms steps\(1,end\) infinite both/g)?.length,4)
})

test('el inicio del asistente no acredita el reintento ni la llegada al acceso vacío', () => {
  const current = {source:'A', catalogs:{}, controls:[], problems:[], viewports:[], requirements:[],
    installerFlows:{native:{checks:['retry-otp','blank-login'], views:['otp','login']}}}
  const runs = {source:'A', installer:{}}
  for (const width of [2560,1420,918,390,320]) {
    const key = width+'-native'
    runs.installer[key] = {errors:[], checks:['retry-otp','blank-login'], artifact:'results.json',
      views:Object.fromEntries(['otp','login'].map(name=>[name, {width, height:800, heading:name, theme:'light',
        overflow:0, clip:[], artifact:'install-'+key+'-'+name+'.png'}]))}
  }
  const check = () => verify(current,{},runs,()=>true)
  assert.deepEqual(check(),[])
  delete runs.installer['320-native'].views.otp
  runs.installer['2560-native'].checks.pop()
  runs.installer['918-native'].views.login.clip.push('submit')
  assert.deepEqual(check(),['installer 2560-native','installer 918-native login','installer 320-native otp'])
})

test('el alta exige confirmar la red LoRa y la restauración solo la variante y la antena', () => {
  const current = {source:'A', catalogs:{}, controls:[], problems:[], viewports:[], requirements:[], installerFlows}
  const runs = {source:'A', installer:{}}
  for (const [mode, flow] of Object.entries(installerFlows)) {
    for (const width of [2560,1420,918,390,320]) {
      const key = width+'-'+mode
      runs.installer[key] = {errors:[], checks:[...flow.checks], artifact:'results.json',
        views:Object.fromEntries(flow.views.map(name=>[name, {width, height:800, heading:name, theme:'light',
          overflow:0, clip:[], artifact:'install-'+key+'-'+name+'.png'}]))}
    }
  }
  const check = () => verify(current,{},runs,()=>true)
  assert.deepEqual(check(),[])
  for (const mode of ['native','container','existing','restore']) {
    const flow = installerFlows[mode]
    const restoring = mode === 'restore'
    const view = restoring ? 'radio-hardware' : 'radio'
    assert.deepEqual(flow.views.slice(0,3),['unlock',view,restoring ? 'scope' : 'server'])
    const record = runs.installer['320-'+mode]
    const original = record.views[view]
    delete record.views[view]
    assert.deepEqual(check(),['installer 320-'+mode+' '+view])
    record.views[view] = original
    for (const name of ['radio-variant','radio-antenna','radio-retry',...(restoring ?
      ['radio-hardware-only','radio-profile-preserved'] :
      ['radio-region-reset','radio-channel','radio-incompatible','radio-profile-confirmed'])]) {
      record.checks = flow.checks.filter(value=>value!==name)
      assert.deepEqual(check(),['installer 320-'+mode],mode+' '+name)
      record.checks = [...flow.checks]
    }
  }
})

test('el catálogo y los rótulos de las funciones se comprueban en cada ancho', () => {
  const current = {source:'A',catalogs:{},controls:[],problems:[],viewports:[],requirements:['catalog']}
  const runs = {source:'A',requirements:{catalog:{passed:true,detail:'Revisión de filtros',artifact:'results.json'}}}
  const pending = verify(current,{},runs,()=>true)
  for (const width of [2560,1420,918,390,320]) {
    assert.ok(pending.includes('catalog '+width))
    assert.ok(pending.includes('function labels '+width))
  }
})

test('el encaje de página no acredita centrado, superficie táctil ni visibilidad de las pestañas', () => {
  const section = {
    pairs: [{type:'tabs-list',host:'card-header',title:'Comando',dy:0}],
    segments: [{title:'Modo',hit:44,paint:34,clip:0,targets:[[60,44],[83,44]]}],
    dimensions:[['input-group','node',288,44]],
  }
  const check = () => alignmentIssues(section,320,'modbus')
  assert.deepEqual(check(),[])
  section.pairs[0].dy = -14
  assert.deepEqual(check(),['offset Comando'])
  section.pairs[0].dy = 0
  section.segments[0].paint = 50
  assert.deepEqual(check(),['surface Modo'])
  section.segments[0].paint = 34
  section.segments[0].clip = 27.84
  assert.deepEqual(check(),['clipped Modo'])
  section.segments[0].clip = 0
  section.segments[0].targets[1][1] = 34
  assert.deepEqual(check(),['touch Modo'])
  section.segments[0].targets[1][1] = 44
  section.dimensions[0][3] = 58
  assert.deepEqual(check(),['node'])
  section.pairs = []
  assert.ok(check().includes('command'))
  assert.ok(alignmentIssues(section,918,'radio').includes('service'))
  assert.ok(alignmentIssues(section,918,'certificates').includes('columns'))
})

test('los indicadores y la acción siguen en el mismo eje aunque la tarjeta no desborde', () => {
  const row = {label:'Ver detalle',protocols:4,dy:0,gap:4,clip:0,hit:44}
  const section = {pairs:[],segments:[],dimensions:[],statusRows:[row]}
  const check = () => alignmentIssues(section,350,'overview')
  assert.deepEqual(check(),[])
  for (const fault of [{dy:48},{gap:-3},{clip:5}]) {
    section.statusRows = [{...row,...fault}]
    assert.deepEqual(check(),['status row Ver detalle'])
  }
  section.statusRows = [{...row,hit:34}]
  assert.deepEqual(check(),['status touch Ver detalle'])
  section.statusRows = []
  assert.deepEqual(check(),['protocols'])
})

test('el estado general se alinea con Ver detalle y se centra dentro del pie de la tarjeta', () => {
  const row = {host:'server',count:1,offset:0,padding:[4,4],clip:0,hit:44}
  const check = changes => alignmentIssues({pairs:[],segments:[],dimensions:[],systemRows:[{...row,...changes}]},390,'overview-server')
  assert.deepEqual(check({}),[])
  for (const fault of [{offset:2},{padding:[8,4]},{count:2,padding:[4,4]},{count:0},{clip:2},{hit:39}]) {
    assert.deepEqual(check(fault),['system footer server'])
  }
  const mixed = {count:2,padding:[8,8]}
  assert.deepEqual(check({...mixed,gaps:[{gap:8,offset:0}]}),[])
  for (const fault of [{loose:true},{gaps:[{offset:24,gap:8}]},{gaps:[{offset:0,gap:-4}]}]) {
    assert.deepEqual(check({...mixed,...fault}),['service groups server'])
  }
})

test('una casilla aprobada sin medidas de marca, navegación y contraste deja el cierre pendiente', () => {
  const current = {source:'A',catalogs:{},controls:[],problems:[],viewports:['chromium-390'],
    routes:{home:'/'},requirements:['contrast','navigation','mobile','branding']}
  const runs = {source:'A', requirements:Object.fromEntries(current.requirements.map(key =>
    [key,{passed:true,detail:'Resultado declarado',artifact:'results.json'}]))}
  const bad = verify(current,{},runs,()=>true)
  for (const id of ['brand 390-dark-menu','navigation 320','mobile 390-screen','contrast chromium-390 home']) {
    assert.ok(bad.includes(id))
  }
})


test('los avisos mantienen separadas las frases del catálogo y los datos opcionales', () => {
  const { catalogs } = inventory()
  const glued = /\p{Ll}[.!?…](?=\p{Lu}\p{Ll}{2,}|[¿¡]\p{L})/u
  for (const [locale, entries] of Object.entries(catalogs)) {
    for (const [key, text] of Object.entries(entries)) assert.doesNotMatch(text,glued,locale+' '+key)
  }

  // JSX elimina los saltos de línea que solo sirven para indentar dos expresiones.
  function adjacentMessages(file, text) {
    const source = ts.createSourceFile(file,text,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX)
    const issues = []
    function message(node) {
      if (!node) return false
      if (ts.isParenthesizedExpression(node)) return message(node.expression)
      if (ts.isConditionalExpression(node)) return message(node.whenTrue) || message(node.whenFalse)
      if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken) return message(node.right)
      if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression) &&
          ['replace','replaceAll'].includes(node.expression.name.text)) return message(node.expression.expression)
      return ts.isPropertyAccessExpression(node)
    }
    function visit(node) {
      if (ts.isJsxElement(node) && /^(?:p|span|.*(?:Description|Title|Error))$/.test(node.openingElement.tagName.getText())) {
        const parts = node.children.filter(child => !ts.isJsxText(child) || !child.text.includes('\n') || child.text.trim())
        const inline = child => ts.isJsxExpression(child) && message(child.expression)
        for (let i=1;i<parts.length;i++) {
          if (inline(parts[i-1]) && inline(parts[i])) issues.push(file+':'+(source.getLineAndCharacterOfPosition(parts[i].getStart()).line+1))
        }
      }
      ts.forEachChild(node,visit)
    }
    visit(source)
    return issues
  }
  assert.deepEqual(adjacentMessages('map.tsx', "<AlertDescription>{copy.detail}\n {date && copy.captured.replace('{date}', date)}</AlertDescription>"),['map.tsx:2'])
  assert.deepEqual(adjacentMessages('map.tsx', '<AlertDescription>{copy.detail} {date && copy.captured}</AlertDescription>'),[])
  assert.deepEqual(adjacentMessages('map.tsx', '<AlertDescription>{copy.detail}{date && <span className="block">{copy.captured}</span>}</AlertDescription>'),[])
  for (const folder of ['src','catalog']) {
    const root = new URL('../'+folder+'/',import.meta.url)
    for (const file of readdirSync(root,{recursive:true}).filter(name => name.endsWith('.tsx'))) {
      assert.deepEqual(adjacentMessages(file,readFileSync(new URL(file,root),'utf8')),[])
    }
  }
})

test('la traducción conserva horas, protocolos, variables, esperas y el título de la pestaña', () => {
  assert.deepEqual(copyIssues('Servidor SSH · 08:15','SSH server · 08:15'),[])
  assert.deepEqual(copyIssues('A las 09:16','A les 09: 16'),['time'])
  assert.deepEqual(copyIssues('Luz\nBomba','Light Pump'),['lines'])
  assert.deepEqual(copyIssues('Huella SSH','Fingerprint'),['protocol'])
  assert.deepEqual(copyIssues('Cifrado AES-CCM','Cifrado AES-CM'),['protocol'])
  assert.deepEqual(copyIssues('Ethernet y Wi-Fi','Entrada i Wi-Fi'),['protocol'])
  assert.deepEqual(copyIssues('32 KiB','32 KB'),['protocol'])
  assert.deepEqual(copyIssues('Interfaces LAN','Interfazeak'),['protocol'])
  assert.deepEqual(copyIssues('Configuración del Atom','Atomaren konfigurazioa'),[])
  assert.deepEqual(copyIssues('Asistente de IA','AI assistant'),[])
  assert.deepEqual(copyIssues('Versión {version}','Version'),['variables'])
  assert.deepEqual(copyIssues('Buscando…','Searching'),['typography'])
  assert.deepEqual(copyIssues('Inicio | ModuLinkr','Home ⁇ ModuLinkr'),['typography','page title'])
})

test('una ficha sin muestra, idioma en uso, observación o contexto impide el cierre', () => {
  const button = inspectControls('example.tsx','<Button>{copy.confirm}</Button>')[0]
  const current = {source:'A',catalogs:{es:{name:'Nombre'}},controls:[button],samples:{},routes:{home:'/'},
    installerFlows:{},problems:[],viewports:[],requirements:['rendered-samples','locale-switch','composition','copy-context']}
  const errors = verify(current,{}, {source:'A'},()=>true)
  for (const issue of ['context es name','locale view 320 eu login','locale tabs','composition mobile home','sample 390 '+button.id]) {
    assert.ok(errors.includes(issue))
  }
})

test('el cierre exige estados, capturas y diálogos de la misma versión', () => {
  const current = {source:'A',catalogs:{},controls:[],problems:[],viewports:[],
    routes:{wifi:'/?screen=settings&section=wifi'},requirements:['secondary-states']}
  const state = {source:'A',errors:[],overflow:0,bad:[],visible:24,artifact:'case-918-wifi-stale.png'}
  const dialog = {source:'A',errors:[],overflow:0,issues:[],name:'Periodo',role:'dialog',closed:true,focus:true,
    calendar:{center:0,width:308,outside:0,hourCount:2,bottomGap:10},
    rect:{x:16,y:60,w:358,h:450},viewportHeight:744,artifact:'layer-390-dialog-period.png'}
  const runs = {source:'A',secondary:{'918-wifi-stale':state},extras:{'390-dialog-period':dialog}}
  const errors = (exists = () => true) => verify(current,{},runs,exists)
  const missing = errors()
  assert.ok(missing.includes('secondary 320-wifi-disconnected'))
  assert.ok(!missing.includes('secondary 918-wifi-stale'))
  assert.ok(!missing.includes('interaction 390-dialog-period'))
  assert.ok(!missing.includes('period layout 390'))
  runs.extras['390-dialog-period'] = {...dialog,calendar:{...dialog.calendar,center:10}}
  assert.ok(errors().includes('period layout 390'))
  runs.extras['390-dialog-period'] = {...dialog,calendar:{...dialog.calendar,bottomGap:-1}}
  assert.ok(errors().includes('period layout 390'))
  assert.ok(errors(file => file !== state.artifact).includes('secondary 918-wifi-stale'))
  state.source = 'B'
  assert.ok(errors().includes('secondary 918-wifi-stale'))
  for (const fault of [{name:''},{focus:false},{closed:false},{viewportHeight:460},{overflow:4}]) {
    runs.extras['390-dialog-period'] = {...dialog,...fault}
    assert.ok(errors().includes('interaction 390-dialog-period'))
  }
})

test('el texto visible y accesible se separa de clases, rutas, referencias y condiciones', () => {
  const tree = ts.createSourceFile('screen.tsx', [
    '<div className={cn("text-xs")} aria-labelledby="test-title">',
    '<span id="test-title">Nombre</span>',
    '<input aria-label={"Cuenta"} placeholder={enabled ? copy.on : "Desactivado"}/>',
    '<button title={copy.title}>{kind === "test" && "Comprobar"}</button>',
    '<Card description={`Usuarios: ${count}`} href="/users" />',
    '</div>',
  ].join('\n'),ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX)
  assert.deepEqual(visibleLiterals(tree),[
    'screen.tsx:2 Nombre','screen.tsx:3 Cuenta','screen.tsx:3 Desactivado',
    'screen.tsx:4 Comprobar','screen.tsx:5 Usuarios:',
  ])
})

test('una revisión lingüística caduca si cambia el original, el idioma o la ubicación del aviso', () => {
  const id = 'locales/es.json#button'
  const catalogs = {es:{[id]:'Radio'},gl:{[id]:'Radio'}}
  assert.deepEqual(diagnosticCatalog({...catalogs.es,'../catalog/guide.es.json#title':'Uso'}),{'messages.button':'Radio'})
  const signature = groupSignature(catalogs,'gl',[id])
  for (const key of ['gl','es']) {
    assert.notEqual(groupSignature({...catalogs,[key]:{[id]:'LoRa'}},'gl',[id]),signature)
  }
  const counts = {present:1,percentage:100,missing:0,orphaned:0}
  const report = {
    exitCode:1, summary:{missingKeys:0,orphanedKeys:0,structuralIssues:0,totalLocales:2,lowestCoverage:100,qualityIssues:1,hardcodedStrings:1},
    coverage:{perLocale:{es:counts,gl:counts},missingKeys:[],orphanedKeys:[]},
    quality:[{type:'copy_paste',key:'messages.button',sourceValue:'Radio',targetValue:'Radio',sourceLocale:'es',locale:'gl',severity:'warning'}],
    hardcoded:[{file:'src/form.tsx',text:'w-full',line:9,confidence:'MEDIUM'}],structural:[],
    bundle:['es','gl'].map(locale=>({locale,totalKeys:1,orphanedKeys:0})),
  }
  const review = Object.fromEntries(advisories(report).map(({group,id})=>[id,{
    quality:{category:'shared-term',reason:'El sustantivo coincide en ambos idiomas.'},
    hardcoded:{category:'style',reason:'Se usa en className.'},
    bundle:{category:'diagnostic-export',reason:'Se agrupan todas las claves solo para el diagnóstico.'},
  }[group]]))
  assert.deepEqual(languageProblems(catalogs,report,review),[])
  assert.ok(languageProblems(catalogs,report,{}).length)
  assert.ok(languageProblems({...catalogs,gl:{[id]:'LoRa'}},report,review).length)
  assert.ok(languageProblems(catalogs,{...report,exitCode:2},review).length)
  assert.ok(languageProblems(catalogs,{...report,quality:[]},review).length)
  report.hardcoded[0].line++
  assert.ok(languageProblems(catalogs,report,review).length)
})

test('la descarga de un certificado, copia o diagnóstico se reconoce por la misma acción en cada idioma', () => {
  const { catalogs } = inventory()
  const labels = Object.keys(catalogs.es).filter(id => !id.startsWith('../catalog/') && /^Descargar(?: |$)/.test(catalogs.es[id]))
  assert.ok(labels.includes('review/certificates-copy.es.json#downloadCandidate'))
  for (const [language, verb] of Object.entries({
    es:'Descargar', en:'Download', ca:'Descarrega', 'ca-valencia':'Descarrega',
    eu:'Deskargatu', gl:'Descargar', 'oc-aranes':'Descargar',
  })) {
    for (const id of labels) assert.equal(catalogs[language][id]?.split(' ')[0],verb,language + ' ' + id)
  }
})

test('el diagnóstico detecta unidades ausentes y cambios en los códigos de función', () => {
  assert.deepEqual(copyIssues('Espera {seconds} s','Wait {seconds} seconds'),[])
  assert.deepEqual(copyIssues('Espera {seconds} s','Wait {seconds}'),['seconds'])
  assert.deepEqual(copyIssues('Tiempo sin comunicación (s)','Temps sense comunicació'),['units'])
  assert.deepEqual(copyIssues('Tiempo de espera (ms)','Timeout (s)'),['units'])
  assert.deepEqual(copyIssues('Umbral (dBm)','Llindar (dBm)'),[])
  assert.deepEqual(copyIssues('Habilitar BACnet/IP','Activa BACnet /IP'),['protocol'])
  assert.deepEqual(copyIssues('Puerto UDP','Port'),['protocol'])
  assert.deepEqual(copyIssues('Por ejemplo Europe/Madrid.', 'Adibidez Europe/Madril.'),['timezone'])
  assert.deepEqual(copyIssues('60 °C','60 ° C'),['temperature'])
  assert.deepEqual(copyIssues('0x03 · Leer registros de retención','0x04 · Read holding registers'),['hexadecimal'])
})

test('el selector de hora utiliza unidades de tiempo y distingue el segundo del ordinal', () => {
  const { catalogs } = inventory()
  const prefix = 'review/review-copy.es.json#visualization.timePicker.'
  for (const [language, labels] of Object.entries({
    es: ['Hora', 'Minuto', 'Segundo'],
    en: ['Hour', 'Minute', 'Second'],
    ca: ['Hora', 'Minut', 'Segon'],
    'ca-valencia': ['Hora', 'Minut', 'Segon'],
    eu: ['Ordua', 'Minutua', 'Segundoa'],
    gl: ['Hora', 'Minuto', 'Segundo'],
    'oc-aranes': ['Ora', 'Menuta', 'Segon'],
  })) {
    assert.deepEqual(['hour', 'minute', 'second'].map(part => catalogs[language][prefix + part]), labels, language)
  }
})

test('los avisos alinean la acción con el bloque o con el inicio del texto en una columna', () => {
  const row = {label:'Reintentar',offset:0,gap:8,clip:0}
  const issues = () => alignmentIssues({pairs:[],segments:[],dimensions:[],retryRows:[row]},918,'account')
  assert.deepEqual(issues(),[])
  for (const [field,value] of [['offset',7],['gap',0],['clip',2]]) {
    const saved = row[field]
    row[field] = value
    assert.deepEqual(issues(),['retry Reintentar'])
    row[field] = saved
  }
})

test('las etiquetas y las acciones se miden por fila aunque no desborde la tarjeta', () => {
  const frame = {row:40,height:200,clip:0}
  const metric = {...frame,name:'LoRa',badge:151,detail:177}
  const write = {...frame,name:'Consigna',submit:150,padding:12,margins:[12,12,12],historyOffset:0}
  const grids = [{type:'metrics',items:[{...metric,name:'CPU'},metric,{...metric,row:260,badge:160}]},
    {type:'controls',items:[write]}]
  assert.deepEqual(dashboardIssues(grids,1420),[])
  metric.badge += 20
  metric.detail += 20
  write.margins[2] = 33
  write.historyOffset = -8
  assert.deepEqual(dashboardIssues(grids,1420),['metrics badge','metrics detail','history Consigna','button margin Consigna'])
  assert.deepEqual(dashboardIssues([],320,true),['gauges','readings','writes'])
})

test('los indicadores miden el espacio interior y comparan los dos paneles con el mismo diámetro', () => {
  const panel = count => ({type:'metrics',items:Array.from({length:count}, () => ({
    row:0, height:200, clip:0, name:'CPU', badge:151, value:80,
    gauge:{diameter:144, font:16, clearance:10},
  }))})
  const gateway = panel(7), server = panel(5)
  const grids = [gateway,server]
  const issues = () => dashboardIssues(grids,1420)
  assert.deepEqual(issues(),[])
  const value = server.items[0].gauge
  value.font = 24
  assert.deepEqual(issues(),['gauge font CPU'])
  value.clearance = -1
  assert.deepEqual(issues(),['gauge clearance CPU','gauge font CPU'])
  value.font = 16
  assert.deepEqual(issues(),['gauge clearance CPU'])
  Object.assign(value,{diameter:112,font:14,clearance:6})
  assert.deepEqual(issues(),[])
  assert.deepEqual(dashboardIssues([server,gateway],1420,true),['readings','writes'])
  assert.deepEqual(dashboardIssues([gateway],1420,true),['gauges','readings','writes'])
  for (const group of grids) for (const item of group.items) {
    item.gauge = null
    item.value = null
  }
  assert.deepEqual(dashboardIssues(grids,390),[])
})

test('ambos paneles conservan la disponibilidad junto a la cobertura al estrechar la tarjeta', () => {
  const panel = (widthEm, rows) => ({
    type:'metrics',widthEm,
    items:rows.flatMap((count,row) => Array.from({length:count}, () => ({row,height:200,clip:0}))),
  })
  for (const [width, gateway, server] of [
    [67,[7],[5]], [66.5,[7],[5]], [60,[4,3],[5]], [47.5,[4,3],[5]],
    [38,[4,3],[3,2]], [37,[3,2,2],[3,2]], [28.5,[3,2,2],[3,2]], [18,[2,2,1,2],[2,1,2]],
  ]) assert.deepEqual(dashboardIssues([panel(width,gateway),panel(width,server)],1420),[])
  // A igual ancho se necesitan menos columnas si se amplía la letra.
  assert.deepEqual(dashboardIssues([panel(1100/16,[7]),panel(1100/20,[4,3]),panel(840/20,[3,2])],1420),[])
  assert.deepEqual(dashboardIssues([panel(1100/20,[7]),panel(840/20,[5])],1420),['gauge columns 7','gauge columns 5'])
  assert.deepEqual(dashboardIssues([panel(18,[2,2,1]),panel(46,[4,2,1])],1420),['gauge columns 5','gauge columns 7'])
  assert.deepEqual(dashboardIssues([panel(18,Array(7).fill(1)),panel(18,Array(5).fill(1))],390),[])
})

test('la biblioteca de Topología se valida por su contenido y no exime al código de aplicación del límite', () => {
  const bytes = readFileSync(new URL('../../static/vendor/vis-network.min.js', import.meta.url))
  const file = {
    name: 'vis-network.min-original.js', bytes: bytes.length,
    hash: createHash('sha256').update(bytes).digest('hex'),
    gzip: gzipSync(bytes, {level:9}).length,
  }
  const absent = assetProblems([])
  const expected = absent.filter(problem => problem !== 'topology')
  assert.ok(absent.includes('topology'))
  assert.deepEqual(assetProblems([file]), expected)
  for (const change of [{hash:'0'.repeat(64)}, {bytes: file.bytes - 1}, {gzip: file.gzip - 1}]) {
    assert.ok(assetProblems([{...file,...change}]).includes('topology module'))
  }
  assert.ok(assetProblems([{...file,name:'application.js'}]).includes('application.js'))
  assert.ok(assetProblems([file,{...file,name:'vis-network.min-other.js'}]).includes('topology'))
})

test('las listas conservan el área táctil sin apartar la casilla de su nombre y muestran juntos la IP y el puerto', () => {
  const field = {text:'Dirección IP',value:'192.0.2.7',top:48,lines:1,clip:0}
  const row = {name:'Wi-Fi',gap:8,dy:0,label:[110,44],margin:4,
    fields:[field,{...field,text:'Puerto UDP',value:'47808'},{...field,text:'Estado',value:'En servicio',top:101}]}
  assert.deepEqual(compactRowIssues(row,true),[])
  const old = {...row,gap:40,margin:16,fields:[field,{...row.fields[1],top:101},row.fields[2]]}
  assert.deepEqual(compactRowIssues(old,true),['label','facts','port'])
  assert.deepEqual(compactRowIssues({...row,label:[24,24]}),['target'])
  assert.deepEqual(compactRowIssues({...row,fields:[{...field,clip:8},field]}),['facts'])
  assert.deepEqual(compactRowIssues(undefined,true),['label','target','facts','port'])
})

test('la agrupación distingue el servicio, las interfaces y el alcance de la página', () => {
  const block = {above:true,separation:1,aligned:0,clearance:4}
  const name = 'Interfaces BACnet/IP'
  const interfaces = {...block,legend:name,associated:true,independent:true}
  const page = {...block,header:true,selectPage:true}
  assert.ok(selectionBoundary(interfaces,name))
  assert.ok(selectionBoundary(page))
  assert.ok(!selectionBoundary(interfaces))
  assert.ok(!selectionBoundary(page,name))
  assert.ok(!selectionBoundary({...interfaces,legend:''},name))
  assert.ok(!selectionBoundary({...page,separation:0}))
  assert.ok(!selectionBoundary({...page,aligned:40}))
  assert.ok(!selectionBoundary({...page,selectPage:false}))
})

test('la búsqueda mantiene la etiqueta completa y estable cuando no cabe en el campo', () => {
  const base = {label:'Buscar', stable:true, hint:'Buscar', length:50, avail:100, clip:0, overflow:0, display:false}
  assert.ok(searchFits(base))
  assert.ok(!searchFits({...base,avail:49}))
  assert.ok(searchFits({...base,avail:49,display:true,hint:''}))
  assert.ok(!searchFits({...base,hint:''}))
  assert.ok(!searchFits({...base,display:true,hint:'',clip:8}))
  assert.ok(!searchFits({...base,stable:false}))
})

test('al volver a consultar se conserva el fallo de la lectura anterior hasta recibir un dato nuevo', () => {
  const path = '/api/firmware/campaigns/options'
  const result = {path, revision:1, receivedAt:100, data:{online:true}, error:'service_unavailable', errorStatus:503}
  const failed = gatewayResourceState(path,1,result)
  assert.equal(failed.loading,false)
  assert.equal(failed.errorStatus,503)
  const retry = gatewayResourceState(path,2,result)
  assert.deepEqual(retry,{...failed,loading:true})
  assert.equal(retry.error,result.error)
  assert.equal(retry.data,result.data)
  const recovered = gatewayResourceState(path,2,{path,revision:2,receivedAt:200,data:{online:false},error:null})
  assert.deepEqual(recovered,{data:{online:false},receivedAt:200,error:null,errorStatus:undefined,loading:false})
})

test('al cambiar de recurso o repetir una consulta vacía no se arrastra otra lectura', () => {
  const path = '/api/conexiones/red'
  const unavailable = {path, revision:1, receivedAt:100, data:null, error:'unavailable', errorStatus:503}
  assert.equal(gatewayResourceState(path,1,unavailable).errorStatus,503)
  assert.equal(gatewayResourceState(path,2,unavailable).error,null)
  const previous = {...unavailable,data:{connected:true}}
  const fresh = {data:null,receivedAt:0,error:null,errorStatus:undefined,loading:true}
  assert.deepEqual(gatewayResourceState('/api/mqtt/estado',1,previous),fresh)
  assert.deepEqual(gatewayResourceState(null,1,previous),{...fresh,loading:false})
  const valid = gatewayResourceState(path,2,{...previous,error:null,errorStatus:undefined})
  assert.ok(valid.loading && valid.data.connected && valid.error === null)
})

test('la disponibilidad se indica junto al nodo y se separa de la ruta y la versión', () => {
  const cat = inventory().catalogs.es
  const states = [
    ['Conectado','success',false],['Envío aún no disponible','warning',false],['Envío aún no disponible','warning',false],
    ['Pendiente de conexión','warning',false],['Identidad sin verificar','warning',true],
    ['Imagen instalada','success',true],['Envío aún no disponible','warning',false],
  ].map(([text,variant,disabled]) => ({
    text,variant,disabled,linked:true,separate:true,align:0,clip:0,count:1,route:'LoRa directo',
    version:text === 'Imagen instalada' ? '0.0.199' : 'Última versión conocida: 0.0.144',
  }))
  assert.deepEqual(availabilityIssues(states,cat),[])
  const checkFirst = patch => availabilityIssues([{...states[0],...patch},...states.slice(1)],cat)
  assert.deepEqual(checkFirst({separate:false}),['position 0'])
  assert.deepEqual(checkFirst({linked:false}),['position 0'])
  assert.deepEqual(checkFirst({clip:8}),['position 0'])
  assert.deepEqual(checkFirst({variant:'secondary'}),['label 0'])
  assert.deepEqual(checkFirst({version:'Estado actual sin confirmar'}),['historical'])
  assert.deepEqual(checkFirst({route:'LoRa directo · Conectado'}),['historical'])
})

test('las muestras de acciones conservan los rótulos del producto, incluidas las opciones y la espera', () => {
  const {samples,catalogs} = inventory()
  function labels(control, file, keys) {
    const expected = keys.map(key => catalogs.es[file+'#'+key])
    assert.deepEqual(samples[control].labels,expected,control)
  }
  const campaign = 'review/firmware-campaign-copy.es.json'
  labels('interface/settings/Firmware39Campaign.jsx#Button.1',campaign,['retry'])
  labels('interface/settings/Firmware39Campaign.jsx#Button.13',campaign,['newUpdate','continueUpdate'])
  labels('interface/settings/Firmware39Campaign.jsx#Button.18',campaign,['program','busy'])
  labels('interface/controls/review/firmware-campaign-index.jsx#Button.2',campaign,['archive.action','archive.restore'])
  labels('interface/controls/review/firmware-campaign-index.jsx#Button.3',campaign,['archive.delete'])
  labels('interface/controls/review/settings-node.jsx#Button.4','locales/node-backup.es.json',['save'])
  labels('interface/controls/review/settings-node.jsx#Button.5','locales/node-backup.es.json',['restore','resume'])
  labels('interface/controls/review/settings-node.jsx#TabsTrigger.1','review/admin-copy.es.json',['node.tasks.0','node.tasks.1'])
  labels('interface/controls/review/settings-node.jsx#SettingsCategoryList.1','review/admin-copy.es.json',['node.tasks.0','node.tasks.1'])
  labels('interface/controls/review/users-settings.jsx#TabsTrigger.2','review/users-copy.es.json',['tabs.data','tabs.permissions','tabs.security'])
  labels('interface/controls/review/firmware-operation-detail.jsx#Button.1','review/firmware-copy.es.json',['detail'])
  const setup = 'locales/setup.es.json'
  labels('interface/access/setup/setup-entry.jsx#CardHeader.1',setup,['license.title'])
  labels('interface/access/setup/setup-entry.jsx#Button.1',setup,['back'])
  labels('interface/access/setup/setup-entry.jsx#Button.2',setup,['continue'])
  labels('interface/access/setup/setup-entry.jsx#CardHeader.2',setup,['title'])
  labels('interface/access/setup/setup-entry.jsx#Button.3','locales/backup.es.json',['newInstallation'])
  labels('interface/access/setup/setup-entry.jsx#Button.4','locales/backup.es.json',['restoreBackup'])
  labels('interface/access/setup/setup-workspace.jsx#CardHeader.1','locales/operations.json',['codeTitle'])
  labels('interface/access/setup/setup-workspace.jsx#Checkbox.1','locales/operations.json',['codeSaved'])
  labels('interface/settings/Firmware39Campaign.jsx#Checkbox.1',campaign,['selectAll'])
  labels('interface/access/setup/setup-workspace.jsx#CardHeader.2',setup,['flowReview.modulinkrReady'])
  labels('interface/access/setup/welcome-film.jsx#Button.1',setup,['welcome.skip'])
  labels('interface/controls/review/firmware-campaign-index.jsx#Button.1',campaign,['open'])
})

test('las opciones de los controles compuestos conservan su rótulo y su función', () => {
  const {catalogs} = inventory()
  function check(file, bindings) {
    const source = readFileSync(new URL('../src/interface/'+file,import.meta.url), 'utf8')
    for (const [expression,key] of bindings) {
      assert.ok(source.replace(/\s+/g,' ').includes(expression),file+' '+expression)
      for (const catalog of Object.values(catalogs)) assert.ok(catalog[key],key)
    }
  }
  check('heading.jsx', [
    ['overviewLabels.done', 'locales/es.json#network.done'],
    ['overviewLabels.organize', 'locales/es.json#network.organize'],
  ])
  check('settings/users46Parts.jsx', [
    ["value: 'inherit', label: s.keepRule", 'review/users-copy.es.json#securityLayout.keepRule'],
    ["value: 'required', label: s.require", 'review/users-copy.es.json#securityLayout.require'],
  ])
  check('settings/events45Editor.jsx', [['onClick={remove}>{operations.removeRule}', 'locales/operations.json#removeRule']])
  check('settings/Bacnet44.jsx', [['label={f.enabled} id="bacnet-enabled"', 'review/bacnet-copy.es.json#fields.enabled']])
  check('settings/Firmware39Campaign.jsx', [['description={copy.exclusiveHelp}', 'review/firmware-campaign-copy.es.json#exclusiveHelp']])
  check('view/details.jsx', [['equipmentLabels.viewDetail', 'locales/es.json#network.viewDetail']])
  check('view/navigation.jsx', [
    ['uncertain ? t.uncertain', 'review/admin-copy.es.json#notification.uncertain'],
  ])
})

test('las muestras de ayuda y de validación conservan el texto del control correspondiente', () => {
  const {samples,catalogs} = inventory()
  const sources = {
    'interface/access/components/access-steps.jsx#Checkbox.1': 'locales/es.json#access.codesSaved',
    'interface/settings/events45Quarantine.jsx#Checkbox.1': 'review/admin-copy.es.json#quarantine.selectPage',
    'interface/settings/Firmware39Campaign.jsx#FieldDescription.1': 'review/firmware-campaign-copy.es.json#intro',
    'interface/settings/serviceProxy43.jsx#Checkbox.1': 'review/proxy-copy.es.json#enable',
    'interface/settings/serviceProxy43.jsx#Checkbox.2': 'review/proxy-copy.es.json#credentials',
    'interface/settings/serviceProxy43.jsx#FieldDescription.1': 'review/proxy-copy.es.json#bypassHelp',
    'interface/controls/review/firmware-campaign-index.jsx#Alert.1': 'review/firmware-campaign-copy.es.json#indexError',
    'interface/settings/health45Updates.jsx#Switch.1': 'review/updates-copy.es.json#automatic',
    'interface/controls/review/users-settings.jsx#FieldError.3': 'review/users-copy.es.json#errors.passwordTooShort',
    'interface/access/setup/setup-installation-failure.jsx#Alert.1': 'locales/setup.es.json#installationFailure.title',
    'interface/access/setup/ssh-host-dialog.jsx#Alert.2': 'locales/setup.es.json#sshCheck.mismatch',
  }
  for (const [id,key] of Object.entries(sources)) {
    assert.ok(catalogs.es[key],key)
    assert.deepEqual(samples[id].labels,[catalogs.es[key]],id)
  }
  for (const [id,sample] of Object.entries(samples)) {
    if (!/#(FieldDescription|FieldError|Checkbox|Switch)\./.test(id)) continue
    for (const label of sample.labels) {
      assert.doesNotMatch(label,/^(?:Completa este campo para continuar\.|Revisa el valor introducido\.|Seleccionar|Activar)$|\{\w+\}/u,id)
    }
  }
})

test('las etiquetas del catálogo representan los estados del producto y distinguen la ausencia de datos', async () => {
  const {serviceSummary} = await import('../src/lib/system-readings.ts')
  const {controls,samples,catalogs} = inventory()
  const labels = new Set(Object.values(catalogs.es))
  for (const count of [1,2]) {
    for (const state of ['Down','Disabled','Unknown']) {
      const key = (count === 1 ? 'service' : 'services') + state
      const value = catalogs.es['locales/server-status.es.json#'+key].replace('{count}',String(count))
      const services = ['api','database'].slice(0,count).map(id => [id, state.toLowerCase()])
      assert.deepEqual(serviceSummary(services), [{state:state.toLowerCase(), value}])
      labels.add(value)
    }
  }
  const examples = new Set(['Operador de turno','Verificación en dos pasos del perfil: Obligatorio'])
  for (const {id,name} of controls) {
    if (name!=='Badge') continue
    const sample = samples[id]
    assert.equal(sample.labels.length,sample.variants.length,id)
    for (const word of sample.labels) assert.ok(labels.has(word)||examples.has(word),id+' '+word)
  }
  assert.deepEqual(samples['interface/settings/serviceProxy43.jsx#Badge.1'].labels,['Disponible','No disponible','Probando…','Sin probar'])
  assert.deepEqual(samples['interface/settings/Preferences46.jsx#Badge.2'].variants,['success','destructive'])
  assert.deepEqual(samples['interface/settings/users46Parts.jsx#Badge.4'].labels,['Configurado','Pendiente de configurar','Sin configurar'])
  assert.equal(catalogs.es['review/admin-copy.es.json#notification.uncertain'], 'Sin confirmación actual')
  for (const c of Object.values(catalogs)) {
    const group = 'review/firmware-campaign-copy.es.json#'
    assert.ok(c[group+'nodeVersions.lastKnown'])
    assert.notEqual(c[group+'nodeVersions.lastKnown'],c[group+'online'])
    assert.equal(c[group+'historicalReport'].split('{date}').length,2)
  }
})

test('la banda de navegación, el selector de comandos y las áreas táctiles se miden por separado', () => {
  const navigation = {pattern:'navigation',title:'Vistas',hit:46,paint:3,clip:0,targets:[[60,46],[90,46]]}
  const command = {pattern:'command',title:'Modo',hit:44,paint:38,clip:0,targets:[[90,44],[90,44]],inHeader:true}
  const height = ['tabs-trigger','mode',90,38,null,null,null,44]
  const section = {pairs:[],segments:[navigation,command],dimensions:[height,['input-group','node',150,44]]}
  const check = () => alignmentIssues(section,320,'modbus')
  assert.deepEqual(check(),[])
  navigation.paint = 0
  command.inHeader = false
  height[7] = 38
  assert.deepEqual(check(),['surface Vistas','height','command'])
})

test('los indicadores con título al lado detectan solapamientos, selección doble y pérdida de columnas', () => {
  const items = [0,0,60,60,120].map((row,i)=>({name:String(i),row,height:54,clearance:6,clip:0,selected:i===0}))
  const check = () => dashboardIssues([{type:'metrics',optionsWidth:295,items}],320)
  assert.deepEqual(check(),[])
  Object.assign(items[1],{row:60,clearance:-2,selected:true})
  assert.deepEqual(check(),['metric 1','gauge columns 5','selected metric'])
})

test('las dos columnas de instalación se distinguen de los destinos y certificados del visor', () => {
  const section = {pairs:[{type:'certificates',dy:0}],segments:[],dimensions:[],destinations:['mqtt','database']}
  assert.deepEqual(alignmentIssues(section,918,'installer-certificates'),[])
  assert.deepEqual(alignmentIssues(section,918,'certificates'),['columns'])
  assert.deepEqual(alignmentIssues(section,918,'server'),[])
  assert.deepEqual(alignmentIssues(section,918,'installer-server'),['destination'])
  section.certificates = [{dy:0,x:20,end:300,below:true},{dy:0,x:20,end:290,below:true}]
  assert.deepEqual(alignmentIssues(section,320,'certificates'),['certificate rows'])
})

test('las casillas comparten centro con el control contiguo y conservan la etiqueta al apilarse', () => {
  const check = (peers, clipped = false, collision = false) => alignmentIssues({
    pairs: [], segments: [], dimensions: [],
    checkboxRows: [{ label: 'Casilla', peers, clipped, collision }],
  }, 1350, '')
  for (const dy of [12, 14, 5, 6, -12.9]) assert.deepEqual(check([{ dy }]), ['checkbox Casilla'])
  assert.deepEqual(check([{ dy: 0 }, { dy: -0.5 }]), [])
  assert.deepEqual(check([]), [])
  assert.deepEqual(check([], true), ['checkbox Casilla'])
  assert.deepEqual(check([], false, true), ['checkbox Casilla'])
})
