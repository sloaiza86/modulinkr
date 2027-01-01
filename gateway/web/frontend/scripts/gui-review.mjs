// El inventario se genera aparte de la revisión. Ninguna clave queda aceptada al extraerla.
import { createHash } from 'node:crypto'
import { existsSync, readFileSync, realpathSync, statSync, readdirSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'
import { checkQuality, checkPointer, checkDelivery, diagnose, lintReport, visibleLiterals } from './gui-quality.mjs'
import { alignmentIssues, dashboardIssues } from './gui-alignment.mjs'
import { checkInteractions } from './gui-interactions.mjs'
import operationCopy from '../src/locales/operations.json' with { type: 'json' }
import { backupStorageCatalog } from '../src/locales/backup-storage.catalog.ts'
import { settingsReviewStates } from '../src/review/settings-status.ts'
import admin from '../src/review/admin-copy.es.json' with { type: 'json' }

const here = dirname(fileURLToPath(import.meta.url))
const frontend = resolve(here, '..')
const src = join(frontend, 'src')
const read = file => readFileSync(file, 'utf8')
const hash = text => createHash('sha256').update(text).digest('hex')
const languages = Object.keys(backupStorageCatalog)
const slots = text => [...text.matchAll(/\{([\w.-]+)\}/g)].map(match => match[1]).sort().join(',')
const components = new Set(('CardHeader TabsList TabsTrigger SettingsTabsList SettingsCategoryList ComboboxInput ToggleGroupItem Button button DialogContent AlertDialogContent AlertDialogAction AlertDialogCancel Badge Tooltip Popover Switch Checkbox ToggleGroup FieldDescription FieldError Alert InfoIcon Info img DialogFooter AlertDialogFooter CardAction ArrowLeftIcon AdminSection AdminOperation ReviewLoading WorkspaceLoading Input SelectTrigger Textarea SidebarTrigger SidebarMenuButton').split(' '))
export const routes = {
  overview: '/?screen=overview', topology: '/?screen=topology', locations: '/?screen=locations',
  visualization: '/?screen=visualization', modbus: '/?screen=modbus', login: '/login', setup: '/setup',
  recovery: '/recover-server', wifiRecovery: '/wifi-recovery',
  ...Object.fromEntries(['home', ...admin.pages.map(p => p.id)].map(k => [k, '/?screen=settings&section=' + k])),
}
export const viewports = ['chromium-2560','chromium-1420','chromium-918','chromium-390','chromium-320','safari-2560','safari-918','safari-390']
export const requirements = ['interactions','diagnostics','sidebar-pointer','route-assets','secondary-states','actions','confirmation','account-delivery','loading','plural','expansion','localization','keyboard','mobile','contrast','navigation','proxy','notifications','passwords','catalog','branding','editorial','installation','alignment','rendered-samples','locale-switch','composition','copy-context']
// Los recorridos críticos requieren un resultado por estado y ancho, con el registro del ensayo.
export const scenarios = {
  proxy: ['direct','manual-test','hidden-until-checked','saved','host-change-requires-password','disable-auth-and-handle-failure'],
  inbox: ['explicit-read','outside','single','cancel','read-only-cleared','all-pages-read','clear-failure-retained','empty','new-after-clear'],
  profiles: ['profile-focus','cancel-retains','discard-returns'],
  setup: ['sudo-short-and-stable','visible-help','reject-11-review-password','reject-257-review-password','reject-12-review-confirm','accept-12','detail-11-review-password','detail-257-review-password','detail-12-review-confirm'],
  account: ['visible-help','reject-11-own-password-new','reject-257-own-password-new','reject-12-own-password-confirmation','detail-11-own-password-new','detail-257-own-password-new','detail-12-own-password-confirmation'],
  reset: ['visible-help','reject-11-password-new','reject-257-password-new','reject-12-password-confirm','detail-11-password-new','detail-257-password-new','detail-12-password-confirm'],
  loading: ['reduced-motion','retry'],
  users: ['partial','recover','deactivation','password-form','replace-password'],
  gateway: ['branch-risk','impact','focus','gateway-result'],
  both: ['branch-risk','impact','focus','credential-renewal'],
}
// Se distingue el primer documento de los pasos que comparten su ruta.
const radioChecks = ['radio-variant','radio-antenna','radio-retry']
const installationViews = ['unlock','radio','server','verified','account','progress','installing','ready','otp','completed','login']
const installationChecks = ['choose-language',...radioChecks,'radio-region-reset','radio-channel','radio-incompatible',
  'radio-profile-confirmed','single-address','destination','password-purpose','account-help','activation-pending',
  'same-action','pending-no-success','ready-services','otp-purpose','complete','blank-login','layout']
const provisioningViews = [...installationViews,'invalid-otp','recovery']
const provisioningChecks = [...installationChecks,'retry-otp','recovery-required']
export const installerFlows = {
  native: {
    views: [...provisioningViews,'offline','invalid','import','acme','fingerprint'],
    checks: [...provisioningChecks,'offline','invalid-code','import-certificates','acme-domain','fingerprint-mismatch'],
  },
  container: {views:provisioningViews,checks:provisioningChecks},
  existing: {views:installationViews,checks:[...installationChecks,'no-ssh']},
  languages: {views:languages,checks:languages.map(language => 'locale-'+language)},
  restore: {
    views: ['unlock','radio-hardware','scope','SFTP','FTPS','SMB','encrypted','pair','equipment'],
    checks: ['choose-language',...radioChecks,'radio-hardware-only','radio-profile-preserved',
      'protocol-SFTP','protocol-FTPS','protocol-SMB','verified-pair','equipment-pending','layout'],
  },
  failures: {
    views: ['gateway','docker','identity','services','connection','resume'],
    checks: ['diagnostic-gateway','retry-gateway','diagnostic-docker','retry-docker','diagnostic-identity',
      'diagnostic-services','retry-services','diagnostic-connection','resume','layout'],
  },
}
export function inspectControls(file, source, problems) {
  const tree = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true)
  if (problems && /\.[jt]sx$/.test(file)) {
    for (const text of visibleLiterals(tree)) problems.push('literal '+text)
  }
  const items = [], counts = new Map()
  function record(node, name, fields) {
    const ordinal = (counts.get(name) || 0) + 1
    counts.set(name, ordinal)
    const line = tree.getLineAndCharacterOfPosition(node.getStart()).line + 1
    items.push({id:file+'#'+name+'.'+ordinal, file, line, name, fingerprint:hash(node.getText()), ...fields})
  }
  function visit(node) {
    if (ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) {
      const tag = node.tagName.getText()
      const base = tag.startsWith('Workspace') ? tag.slice('Workspace'.length) : tag
      const name = components.has(base) ? base : tag
      if (components.has(name)) {
        const attrs = Object.fromEntries(node.attributes.properties.filter(ts.isJsxAttribute).map(a =>
          [a.name.getText(), a.initializer?.getText().replace(/^['"]|['"]$/g, '') ?? 'true']))
        const element = ts.isJsxOpeningElement(node) ? node.parent : node
        const title = element.children?.filter(child => ts.isJsxExpression(child) || ts.isJsxText(child))
          .map(child => child.getText().trim()).filter(Boolean).join(' ')
        const icon = element.getText().match(/<([A-Z]\w*Icon)\b/)?.[1]
        const attribute = attrs.id || attrs.name || attrs.htmlFor || attrs.placeholder || attrs.value || ''
        const relatedText = element.getText().match(/<(?:DialogTitle|AlertDialogTitle|AlertDescription|AlertTitle|CardTitle)\b[^>]*>\s*\{([\w.]+)\}/)?.[1]
        record(element, name, {icon, attribute, context:relatedText || attrs.title || attrs.description,
          inputType:attrs.type, label:attrs['aria-label'] || attrs.label || attrs.actionLabel || attrs.alt || title || attrs.title || '',
          variant:attrs.variant || (name === 'AlertDialogCancel' ? 'outline' : 'default'),
          size:attrs.size || 'default', disabled:attrs.disabled || '', action:attrs.onClick || attrs.onAction || attrs.onCheckedChange || ''})
      }
    }
    if (ts.isCallExpression(node) && /^(toast|toastManager|manager)\.(add|update)$/.test(node.expression.getText())) {
      record(node, 'toast', {label:node.arguments.at(-1)?.getText() ?? ''})
    }
    ts.forEachChild(node,visit)
  }
  visit(tree)
  return items
}

// Se distingue una hora de ejemplo de una variable y se protege el nombre de cada protocolo.
export function copyIssues(base, text) {
  const values = (s, pattern) => (s.match(pattern) ?? []).sort().join('|')
  const times = /\b\d{1,2}:\d{2}(?::\d{2})?\b/g
  const tokens = /\b(?:ModuLinkr|Modbus|MQTT|SSH|SFTP|FTPS|TLS|HTTPS?|NB-IoT|LoRa|BACnet\/IP|BACnet|UDP|ACK|ACME|CSR|Wi-Fi|USB|SHA-256|UID|RAW|DHCP|IPv[46]|Atom|Ethernet|AES-CCM|KiB|IP|LAN|ADC|SF|PDF|GPS|API|RAK|DNS|SMB|TCP|SQL|SMTP|OTP|JSON|QR|PEM|OTA|RSSI|RS-485|CRC|OLED|HDMI|RTU|TOTP)\b/gi
  const failures = []
  if (slots(base) !== slots(text)) failures.push('variables')
  if (base.split('\n').length !== text.split('\n').length) failures.push('lines')
  if (values(base,times) !== values(text,times)) failures.push('time')
  if (/(\d|\}) s\b/.test(base) && !/(\d|\}) (?:s\b|segund|second|segon)/.test(text)) failures.push('seconds')
  const zones = /\b(?:Africa|America|Antarctica|Arctic|Asia|Atlantic|Australia|Europe|Indian|Pacific)\/[A-Za-z0-9_+-]+(?:\/[A-Za-z0-9_+-]+)?\b/g
  if (values(base, zones) !== values(text, zones)) failures.push('timezone')
  const units = /\((?:ms|s|min|h|Hz|kHz|dB|dBm)\)/g
  if (values(base, units) !== values(text, units)) failures.push('units')
  if (base.includes('°C') && !text.includes('°C')) failures.push('temperature')
  if (values(base,/\b0x[\da-f]+\b/gi) !== values(text,/\b0x[\da-f]+\b/gi)) failures.push('hexadecimal')
  if (/\s{2,}|[⁇�]/.test(text) || base.endsWith('…') !== text.endsWith('…')) failures.push('typography')
  if (base.endsWith(' | ModuLinkr') && !text.endsWith(' | ModuLinkr')) failures.push('page title')
  if ((base.match(tokens) ?? []).some(token => !text.toLowerCase().includes(token.toLowerCase()))) failures.push('protocol')
  return failures
}

export function inventory() {
  const catalogs = Object.fromEntries(languages.map(language => [language,{}]))
  const controls = [], problems = [], digest = createHash('sha256')
  function collect(locale, file, value, key='') {
    if (typeof value === 'string') {
      const id = file+'#'+key
      if (Object.hasOwn(catalogs[locale],id)) problems.push('duplicate '+locale+' '+id)
      catalogs[locale][id] = value
    } else if (value && typeof value === 'object') {
      for (const [part,v] of Object.entries(value)) collect(locale,file,v,key ? key+'.'+part : part)
    }
  }
  for (const [language, data] of Object.entries(operationCopy)) collect(language,'locales/operations.json',data)
  for (const [language, data] of Object.entries(backupStorageCatalog)) {
    if (language === 'es' || data !== backupStorageCatalog.es) collect(language,'locales/backup-storage.catalog.ts',data)
  }
  for (const file of ['package.json','package-lock.json','.oxlintrc.json','../static/vendor/vis-network.min.js','scripts/gui-review.mjs','scripts/gui-alignment.mjs','scripts/gui-interactions.mjs','scripts/gui-quality.mjs']) {
    digest.update(file+'\0'+hash(read(join(frontend,file))))
  }
  const files = [ ...readdirSync(src, {recursive:true}), '../vite.config.ts', '../index.html', '../catalog/build.mjs', '../catalog/interactions.css', '../catalog/es.json', '../catalog/main.tsx', '../catalog/reference.tsx', '../catalog/samples.es.json', '../catalog/control-preview.tsx', '../catalog/review-index.tsx',
    '../../firmware-attempts.es.json', ...readdirSync(join(src,'../../static/locales')).map(f => '../../static/locales/'+f)]
  const sections = new Map(files.filter(f => f === 'locales/es.json' || f.endsWith('.es.json'))
    .map(f => [f === 'locales/es.json' ? 'messages' : f.split('/').at(-1).slice(0, -8), f]))
  for (const file of files.sort()) {
    if (!/\.([jt]sx?|json|css)$/.test(file) && !['../index.html','../catalog/build.mjs'].includes(file)) continue
    const text = read(join(src,file))
    digest.update(file+'\0'+hash(text))
    if (/\.[jt]sx?$/.test(file) && !file.startsWith('../')) controls.push(...inspectControls(file,text,problems))
    const locale = file.split(/[./]/).at(-2)
    if (file.endsWith('.json') && languages.includes(locale) && file !== '../catalog/samples.es.json') {
      if (file.startsWith('locales/workspace/')) {
        for (const [section, entries] of Object.entries(JSON.parse(text))) {
          if (!sections.has(section)) problems.push('unknown section '+section)
          else collect(locale, sections.get(section), entries)
        }
        continue
      }
      const key = file.slice(0,-(locale.length + 5))+'es.json'
      collect(locale, key, JSON.parse(text))
    }
  }
  for (const [language,map] of Object.entries(catalogs)) {
    for (const key of Object.keys(catalogs.es)) {
      if (!key.startsWith('../catalog/') && !Object.hasOwn(map,key)) problems.push('missing '+language+' '+key)
    }
    for (const [key,text] of Object.entries(map)) {
      const base = catalogs.es[key]
      if (base === undefined || (base && !text)) problems.push('empty or unknown '+language+' '+key)
      else for (const failure of copyIssues(base,text)) problems.push(failure+' '+language+' '+key)
    }
  }
  const samples = JSON.parse(read(join(frontend, 'catalog/samples.es.json')))
  const ids = new Set(controls.map(item => item.id))
  for (const id of Object.keys(samples)) if (!ids.has(id)) problems.push('unused sample '+id)
  for (const item of controls) {
    const sample = samples[item.id]
    if (!sample?.labels?.every(v => typeof v === 'string' && v.trim()) || !sample.labels.length) problems.push('missing sample '+item.id)
    if (['Button','button','AlertDialogAction','AlertDialogCancel','SidebarMenuButton'].includes(item.name) &&
        (!sample?.binding || !item.fingerprint.startsWith(sample.binding) || !sample.variants?.length || !sample.size)) {
      problems.push('action sample '+item.id)
    }
    if (item.name === 'ReviewLoading' && !item.label) problems.push('unnamed loading '+item.id)
  }
  return {source:digest.digest('hex'), catalogs, controls, samples, problems, routes, viewports, requirements, scenarios, installerFlows}
}

// Una decisión editorial se asocia a la clave y a su uso. Compartir texto no equivale a compartir contexto.
const scopeProfiles = { wide: [2560,1420], reduced: [918], mobile: [390,320] }
const actionKinds = ['Button','AlertDialogAction','AlertDialogCancel']

function previewMatches(sample, row) {
  if (!row || row.kind !== sample.name || !(row.width > 0) || !(row.height > 0) ||
      !(row.over <= 1) || row.hidden !== 0) return false
  if (sample.name === 'Badge') {
    const { labels, variants } = sample.example
    return row.badges?.length === labels.length && row.badges.every(([tone,text,clip],i) =>
      tone === variants?.[i] && text === labels[i] && clip <= 1)
  }
  if (!actionKinds.includes(sample.name)) return true
  const { labels, variants, size, showValue } = sample.example
  return row.actions?.length === Math.max(labels.length,variants.length) &&
    row.actions.every(([variant,observed,label,width,icons],i) =>
      variant === (variants[i] ?? variants[0]) && observed === size && label === (labels[i] ?? labels[0]) &&
      width > 0 && (!size.startsWith('icon') || showValue || icons > 0))
}

// Se comprueban los estados declarados por cada pantalla y las interacciones con la aplicación compilada.
const layers = ['gateway','node','command','chart','period','usb','ethernet','wifi','power','radio',
  'reboot','certificate','chain','client','update','app','codes','preview']
const services = ['users','certificates','updates','alarms','proxy','system','wifi','backups']

function checkSecondary(current, runs, exists, check) {
  const valid = (row, key, prefix) => row?.source === current.source && row.errors?.length === 0 &&
    row.overflow === 0 && row.artifact === prefix+key+'.png' && exists(row.artifact)
  for (const width of [320,390,918,1420]) {
    for (const [route,url] of Object.entries(current.routes)) {
      if (!url.includes('section=') || route === 'home') continue
      for (const state of settingsReviewStates(route)) {
        const key = [width,route,state].join('-')
        const row = runs.secondary?.[key]
        check(valid(row,key,'case-') && row.visible > 0 && row.bad?.length === 0, 'secondary '+key)
      }
    }
    const layer = (id, condition) => {
      const key = width+'-'+id
      const row = runs.extras?.[key]
      check(valid(row,key,'layer-') && row.issues?.length === 0 && condition(row), 'interaction '+key)
    }
    for (const name of layers) {
      layer('dialog-'+name, row => ['dialog','alertdialog'].includes(row.role) && row.focus === true &&
        row.closed === true && row.name?.trim() && row.rect?.w > 0 && row.rect.h > 0 &&
        row.rect.x >= -1 && row.rect.x + row.rect.w <= width+1 &&
        row.rect.y >= -1 && row.rect.y + row.rect.h <= row.viewportHeight+1)
    }
    if (width < 768) {
      const calendar = runs.extras?.[width+'-dialog-period']?.calendar
      check(calendar?.center <= 1 && calendar.width >= 7*44 && calendar.outside === 0 &&
        calendar.hourCount === 2 && calendar.bottomGap >= 0, 'period layout '+width)
    }
    layer('dialog-firmware', row => row.kind === 'toast' && row.toast?.trim())
    for (const service of services) {
      for (const mode of ['reader','failure']) layer(mode+'-'+service, row => row.calls > 0 && row.text?.trim())
    }
    layer('dynamic-users', row => row.calls > 0 && row.text?.trim())
  }
}

function checkCoverage(current, review, runs, exists, check) {
  if (current.requirements.includes('interactions')) checkInteractions(current,runs,exists,check)
  if (current.requirements.includes('diagnostics')) checkQuality(current,review,runs,check)
  if (current.requirements.includes('sidebar-pointer')) {
    check(runs['hover-current']?.source===current.source,'sidebar source')
    checkPointer(runs['hover-current'],check)
  }
  if (current.requirements.includes('route-assets')) {
    check(runs['route-assets']?.source===current.source && runs['map-test']?.source===current.source,'route source')
    checkDelivery(runs.diagnostics?.assets,runs['route-assets'],runs['map-test'],check)
  }
  if (current.requirements.includes('secondary-states')) checkSecondary(current,runs,exists,check)
  if (current.requirements.includes('copy-context')) {
    for (const [locale,messages] of Object.entries(current.catalogs)) {
      for (const [id,text] of Object.entries(messages)) {
        const usage = review.messages?.[locale]?.[id]?.usage
        check(usage?.id === id && usage.locale === locale && usage.role?.trim() && usage.area?.trim() &&
          usage.source?.trim() && usage.origin?.trim() && usage.variables === slots(text) &&
          usage.base === current.catalogs.es[id] && usage.reference?.trim(), 'context '+locale+' '+id)
      }
    }
  }
  if (current.requirements.includes('alignment') && current.routes?.overview) {
    const report = runs.communications
    check(report?.source === current.source && report.errors?.length === 0 && exists(report.artifact), 'communications')
    for (const width of [320,350,375,390,430,667,768,918,1024,1420,2560]) {
      const view = report?.views?.[width]
      for (const part of ['summary','detail']) {
        const rows = view?.[part]
        check(Array.isArray(rows) && rows.some(r => r.icons?.length === 4) &&
          rows.every(r => r.icons?.length && r.label?.trim() && r.gap >= 0 && r.dy >= 0 && r.dy <= 1 && r.clip <= 1 &&
            (width >= 768 || (r.button[2] >= 44 && r.button[3] >= 44 &&
              r.icons.every(([,,,w,h]) => w >= 44 && h >= 44)))) &&
          (width > 430 || exists('rows-after-'+width+'-'+part+'.png')), 'communications '+part+' '+width)
      }
      if ([350,390].includes(width)) check(view?.tip > 0 && exists('rows-after-'+width+'-tap.png'), 'protocol help '+width)
    }
  }
  if (current.requirements.includes('rendered-samples')) {
    for (const width of [320,390,918,1420,2560]) {
      const row = runs.samples?.[width]
      check(row?.source === current.source && row.errors?.length === 0 && exists(row.artifact), 'samples '+width)
      for (const item of current.controls) {
        const sample = current.samples[item.id]
        check(sample && previewMatches({name:item.name, example:sample},row?.items?.[item.id]),'sample '+width+' '+item.id)
      }
    }
  }
  if (current.requirements.includes('locale-switch')) {
    const tabs = runs['tab-metrics']
    check(tabs?.source === current.source && tabs.errors?.length === 0 && exists('tab-metrics.json'), 'locale tabs')
    for (const width of scopeProfiles.mobile) {
      const pages = runs.pages?.['chromium-'+width] ?? {}
      for (const [route, page] of Object.entries(pages)) {
        const expected = page.alignment?.segments
        if (!expected?.length) continue
        for (const locale of languages) {
          const segments = tabs?.measures?.[locale+'-'+route]?.[width]
          check(segments?.length === expected.length &&
            segments.every((group,i) => group.targets?.length === expected[i].targets?.length) &&
            !alignmentIssues({pairs:[],segments,dimensions:[]},width,'').length, 'locale tabs '+width+' '+locale+' '+route)
        }
      }
    }
    for (const width of [320,918,1420]) {
      const row = runs.languages?.[width]
      const order = [languages[1],...languages.slice(1),languages[0]]
      check(row?.source === current.source && row.retained === true && row.errors?.length === 0 && exists(row.artifact) &&
        row.calls?.length === order.length && order.every((l,i) => row.calls[i]?.locale === l), 'locale switch '+width)
      for (const locale of languages) {
        for (const key of ['appearance','login','proxy','manual','modbus','backups','overview','updates','certificates']) {
          const frame = row?.views?.[locale+'-'+key]
          if (key === 'certificates') {
            const expiry = frame?.expiry
            const wording = current.catalogs[locale]?.['review/certificates-copy.es.json#expiresOn']
            check(typeof expiry?.native === 'boolean' && /\d/.test(expiry.actual) &&
              (expiry.native || !/\p{L}/u.test(expiry.actual) && /\d{4}/.test(expiry.actual)) &&
              wording?.replace('{date}',expiry.actual)===expiry.display && frame.tabsOutside?.length===0,
              'locale expiry '+width+' '+locale)
          }
          if (key === 'overview' || key === 'updates') {
            const rows = frame?.statusRows
            check(rows?.length === (key === 'overview' ? 8 : 4) &&
              !alignmentIssues({pairs:[],segments:[],dimensions:[],statusRows:rows},width,key).length,
              'locale status '+width+' '+locale+' '+key)
          }
          check(frame?.lang === locale && frame.overflow === 0 && frame.clipped?.length === 0 &&
            frame.title?.trim() && exists(frame.artifact), 'locale view '+width+' '+locale+' '+key)
        }
      }
    }
  }
  if (current.requirements.includes('composition')) {
    const notes = runs.composition
    const used = new Set()
    check(notes?.source === current.source && exists(notes.artifact),'visual review')
    for (const [size,widths] of Object.entries(scopeProfiles)) {
      const inspect = (id, observed) => {
        const entry = notes?.[size]?.[id]
        const note = entry?.observation?.trim()
        check(note && !used.has(note) && widths.every(w => entry.images?.[w] &&
          entry.images[w] === observed(w) && exists(entry.images[w])), 'composition '+size+' '+id)
        used.add(note)
      }
      for (const route of Object.keys(current.routes)) inspect(route,w => runs.pages?.['chromium-'+w]?.[route]?.artifact)
      for (const [mode, flow] of Object.entries(current.installerFlows)) {
        inspect('setup-'+mode,w => runs.installer?.[w+'-'+mode]?.views?.[flow.views[0]]?.artifact)
        for (const view of flow.views) {
          check(widths.every(w => {
            const name = runs.installer?.[w+'-'+mode]?.views?.[view]?.artifact
            return name && notes?.[size]?.['setup-'+mode]?.states?.[w]?.[view] === name && exists(name)
          }), 'composition '+size+' '+mode+' '+view)
        }
      }
    }
  }
}


export function verify(current, review, runs, exists) {
  const problems = [...current.problems]
  const check = (condition, id) => {if (!condition) problems.push(id)}
  checkCoverage(current, review, runs, exists, check)
  check(runs.source === current.source, 'outdated browser run')
  for (const [language,map] of Object.entries(current.catalogs)) {
    for (const [id,text] of Object.entries(map)) {
      const item = review.messages?.[language]?.[id]
      check(item?.text === text && ['keep','changed','data','optional','sample'].includes(item.decision) && item.reason?.trim() && item.reference?.trim()
        && (item.decision !== 'changed' || typeof item.previous === 'string' && item.previous !== text), 'copy '+language+' '+id)
    }
  }
  for (const {id,fingerprint} of current.controls) {
    const item = review.instances?.[id]
    check(item?.fingerprint === fingerprint && ['conforms','fixed','exception'].includes(item.result)
      && item.usage?.trim() && item.pending?.trim() && item.failure?.trim() && (item.result !== 'exception' || item.reason?.trim()),'control '+id)
  }
  for (const id of current.requirements) {
    const record = runs.requirements?.[id]
    check(record?.passed === true && record.detail?.trim() && record.artifact && exists(record.artifact), 'requirement '+id)
  }
  for (const [flow,states] of Object.entries(current.scenarios ?? {})) {
    for (const width of [1420,918,390,320]) {
      const record = runs.scenarios?.[flow]?.[width]
      if (flow === 'setup' && current.requirements.includes('passwords')) {
        const dialog = record?.dialog
        check(dialog?.length >= 3 && dialog.every(box => box.length === 2 && box.every(Number.isFinite) &&
          box[1] > 0 && box[0] === dialog[0][0] && box[1] === dialog[0][1]), 'sudo geometry '+width)
      }
      check(record && !record.fail && Array.isArray(record.errors) && !record.errors.length &&
        Array.isArray(record.checks) && states.every(state => record.checks.includes(state)) &&
        record.artifact && exists(record.artifact), 'scenario '+flow+' '+width)
    }
  }
  for (const [mode, flow] of Object.entries(current.installerFlows ?? {})) {
    for (const width of [2560,1420,918,390,320]) {
      const key = width+'-'+mode
      const record = runs.installer?.[key]
      check(record && !record.fail && Array.isArray(record.errors) && !record.errors.length &&
        Array.isArray(record.checks) && flow.checks.every(state => record.checks.includes(state)) &&
        record.artifact && exists(record.artifact), 'installer '+key)
      if (current.requirements.includes('alignment')) check(record?.source === current.source, 'installer source '+key)
      if (mode === 'native' && current.requirements.includes('installation')) {
        check(record?.checks?.includes('initially-empty'), 'installer initial '+key)
      }
      for (const view of flow.views) {
        const frame = record?.views?.[view]
        if (current.requirements.includes('alignment')) {
          const layout = frame?.alignment
          const checks = alignmentIssues(layout, width, view === 'server' ? 'installer-server' : view)
          if (['native','container'].includes(mode) && ['server','import','acme','verified'].includes(view)) {
            checks.push(...alignmentIssues(layout,width,'installer-certificates').filter(issue => issue === 'columns'))
          }
          for (const issue of checks) check(false,'installer layout '+key+' '+view+' '+issue)
        }
        check(frame?.width === width && frame.height > 0 && frame.heading?.trim() && frame.overflow === 0 &&
          ['dark','light'].includes(frame.theme) && Array.isArray(frame.clip) && !frame.clip.length &&
          frame.artifact === 'install-'+key+'-'+view+'.png' && exists(frame.artifact), 'installer '+key+' '+view)
      }
    }
  }
  if (current.requirements.includes('navigation')) {
    for (const width of [320,390,918,1420,2560]) {
      const row = runs.panel?.[width]
      const keys = width < 768 ? ['sheet','restore-focus','close-route','mobile-navigate','layout'] :
        ['keyboard-collapse','focus-open-icon','symbol','aligned','hover-icon','click-expand','space-route','layout']
      check(row && !row.fail && row.errors?.length === 0 && keys.every(k => row.checks?.includes(k)) &&
        (width < 768 || (row.centers?.length > 2 && Math.max(...row.centers)-Math.min(...row.centers) <= 1)) &&
        exists(row.artifact), 'navigation '+width)
    }
  }
  if (current.requirements.includes('mobile')) {
    const paths = ['six-targets','direct-notifications','current','six-in-view','organize','graph','topology','name-by-search','reset','map',
      'data','modbus','search-detail','up','input','danger','keep-draft','discard','layout']
    for (const [id, states] of Object.entries({
      '320-screen':paths, '390-screen':paths, '390-layout':['end-visible','start-visible','767','768','return','layout'],
      '390-setup':['aranese-code','outside-session','layout'],
    })) {
      const row = runs.handset?.[id]
      check(row && !row.fail && row.errors?.length === 0 && states.every(k => row.checks?.includes(k)) &&
        (!id.endsWith('screen') || (row.nav?.length === 6 && row.nav.every(([,w,h]) => w>=44 && h>=44))) &&
        exists(row.artifact), 'mobile '+id)
    }
  }
  if (current.requirements.includes('branding')) {
    for (const [width,theme] of [[320,'light'],[390,'dark'],[918,'light'],[1420,'dark']]) {
      for (const page of ['menu','login','forgot','wifi','recovery','setup','reset']) {
        const id = [width,theme,page].join('-')
        const mark = runs.brand?.[id]
        const mobile = width <= 850
        const expected = page === 'menu' ? 158 : page === 'setup' ? (mobile ? 152 : 160)
          : ['wifi','recovery'].includes(page) ? 185 : mobile ? 148 : 178
        // La cabecera del asistente centra T1 en 34 px. El menú carga el SVG a escala.
        const height = page === 'setup' ? 34 : expected * 256 / 1471
        const [sourceWidth, sourceHeight] = page === 'menu' ? [158, 27] : [1471, 256]
        check(mark?.visible === 1 && mark.theme === theme && mark.clipped === false && mark.overflow === 0 &&
          mark.position?.[2] === expected && Math.abs(mark.position[3] - height) <= 1 &&
          mark.logo?.[0] === sourceWidth && mark.logo[1] === sourceHeight && exists(mark.artifact),'brand '+id)
      }
    }
  }
  if (current.requirements.includes('catalog')) {
    for (const width of [2560,1420,918,390,320]) {
      const sample = runs.catalog?.[width]
      check(sample && !sample.fail && sample.errors?.length === 0 && sample.network?.length === 0 &&
        ['mobile-return','theme','switch','stable-dialog','clear-read','outside','retry','pagination','instances','copy',
          'english','example-link','password-11-true','password-257-true','password-12-false','password-12-true'].every(key => sample.checks?.includes(key)) &&
        exists(sample.artifact),'catalog '+width)
      const choices = runs.modbus?.[width]
      check(choices && !choices.fail && choices.errors?.length === 0 && choices.items?.length === 8 &&
        choices.clips?.length === 8 && choices.clips.every(values => values.every(v => v <= 1)) &&
        choices.items.every(option => option.value?.trim() && option.dims?.every(v => v === 0)) &&
        exists(choices.artifact), 'function labels '+width)
    }
  }
  for (const profile of current.viewports) {
    const [engine,width] = profile.split('-')
    for (const [route,url] of Object.entries(current.routes)) {
      const record = runs.pages?.[profile]?.[route]
      if (current.requirements.includes('alignment')) {
        check(record?.source === current.source, 'page source '+profile+' '+route)
        // Una pantalla de carga puede tener el título correcto y carecer de los controles de la vista.
        const layout = record?.alignment
        if (route === 'overview' && current.requirements.includes('interactions')) {
          check(!dashboardIssues(layout?.grids,Number(width),true).length, 'modules '+profile)
        }
        check(layout?.dimensions?.length > 0 || layout?.pairs?.length > 0, 'content '+profile+' '+route)
        if (engine === 'safari') {
          const peer = runs.pages?.['chromium-'+width]?.[route]?.alignment
          check(['pairs','dimensions','segments','statusRows'].every(key => layout?.[key]?.length >= peer?.[key]?.length),
            'controls '+profile+' '+route)
          if (route === 'proxy') {
            const proof = runs.safari?.[width]
            check(proof?.manual && proof.credentials && proof.overflow === 0, 'proxy safari '+width)
          }
        }
        const issues = alignmentIssues(record?.alignment, Number(width), route)
        for (const issue of issues) check(false, 'layout '+profile+' '+route+' '+issue)
      }
      if (engine === 'chromium' && current.requirements.includes('contrast')) {
        const colors = record?.metrics?.colors
        check(Array.isArray(colors) && colors.length > 0 && colors.every(row => Number.isFinite(row[2]) && row[2] >= 4.5),
          'contrast '+profile+' '+route)
      }
      if (engine === 'chromium' && current.requirements.includes('expansion')) {
        const expanded = record?.expansion
        check(expanded?.count > 0 && expanded.added > 0 && expanded.overflow === 0 &&
          expanded.clip?.length === 0 && record.metrics?.trouble?.length === 0, 'expansion '+profile+' '+route)
      }
      if (engine === 'chromium' && current.requirements.includes('alignment')) {
        const notes = record?.consoleLog
        check(Array.isArray(notes) && notes.every(([kind,text]) => route === 'locations' &&
          kind === 'error' && text === 'Failed to load resource: net::ERR_FAILED'), 'console '+profile+' '+route)
      }
      check(record?.url === url && record.actual === url && record.width === Number(width) && record.height > 0 && record.title?.trim()
        && record.ready === true && record.overflow === 0 && Array.isArray(record.errors) && !record.errors.length && record.engine === engine
        && ['light','dark'].includes(record.theme) && record.artifact && exists(record.artifact), profile+' '+route)
    }
  }
  return problems
}

// Se altera una sola observación en memoria. Solo se acepta el rechazo por el criterio que se pone a prueba.
export function exercise(current, review, runs, exists) {
  const results = []
  const page = runs.pages['chromium-320']
  const test = (id, object, key, value, expected) => {
    const saved = object[key]
    try {
      object[key] = value
      const rejected = verify(current, review, runs, exists)
      results.push({id, expected, detected: rejected.some(reason => reason.startsWith(expected))})
    } finally {
      object[key] = saved
    }
  }
  const scenario = (name, state) => {
    const sample = runs.scenarios[name][320]
    test(name, sample, 'checks', sample.checks.filter(key => key !== state), 'scenario '+name+' 320')
  }
  test('build', runs, 'source', '', 'outdated browser run')
  test('lint-warning', runs.diagnostics.lint, 'diagnostics',[{severity:'warning'}],'static analysis')
  test('advisory-without-review', review, 'advisories',{},'language findings')
  test('unreviewed-context', review.usageGroups.eu[0], 'signature','', 'language context eu')
  test('missing-certificate-date',runs.languages[320].views['eu-certificates'],'expiry',null,'locale expiry 320 eu')
  test('clipped-user-history',runs['tab-metrics'].measures['eu-users'][320][0],'clip',26,'locale tabs 320 eu users')
  test('hidden-certificate-tab',runs['tab-metrics'].measures['eu-certificates'][320][0],'targets',[],'locale tabs 320 eu certificates')
  test('hover-without-click',runs['hover-current'].checks.app.afterKeyboardHover,'opacity','0','sidebar pointer app')
  const wifi = runs['choices-current'].views['320-es'].states.bacnet.rows[0]
  test('checkbox-gap',wifi,'gap',40,'selection 320-es bacnet label')
  test('port-wrapped',wifi.fields[1],'top',wifi.fields[0].top+53,'selection 320-es bacnet port')
  const sample = runs['choices-current'].views['390-es'].states.quarantine
  test('missing-interface-legend',runs['choices-current'].views['320-es'].states.bacnet.group,'legend','','selection 320-es bacnet group')
  test('missing-page-separator',sample.group,'separation',0,'selection 390-es quarantine group')
  test('hidden-campaign-count',runs['campaign-selection-current'].views['320-es'].hierarchy,'count','','campaign selection 320-es')
  test('availability-in-description',runs['campaign-selection-current'].views['390-es'].availability[0],'separate',false,'campaign availability 390-es')
  test('unlabelled-desktop-status',runs['campaign-selection-current'].views['1420-es'].availability[0],'count',0,'campaign availability 1420-es')
  const badgeId = 'interface/settings/Firmware39Campaign.jsx#Badge.1'
  test('wrong-badge-tone',runs.samples[320].items[badgeId].badges[0],0,'secondary','sample 320 '+badgeId)
  test('search-label-lost',runs['search-current'].views['320-eu-alarms'].inputs[0],'label','','search 320-eu alarms')
  test('sample-gap',sample.rows[0],'margin',16,'selection 390-es quarantine facts')
  test('wrong-node-filter',sample,'allNodes','Todas','selection 390-es quarantine filter')
  test('hover-stuck',runs['pointer-current'].checks[1440],'restored',false,'help 1440')
  test('missing-tap',runs['pointer-current'].checks[320],'metricDismissed',false,'help 320')
  test('retry-offset',runs['retry-current'].checks['1440-catalog'],'dy',7,'retry 1440 catalog')
  test('retry-twice',runs['retry-current'].checks['390-es-1'],'changed',false,'retry 390 es-1')
  test('other-page',runs['quarantine-flow'].cases['operational-390'].scopes[0],1,51,'quarantine operational 390')
  const board = runs['tiles-current'].views['1420-es'].grids
  const metrics = board.find(g => g.type === 'metrics').items
  const control = board.flatMap(g => g.items).find(c => c.submit != null)
  test('gauge-overlap',metrics[3],'clearance',-2,'cards 1420-es metric ')
  test('button-gap',control,'gap',-2,'cards 1420-es actions ')
  test('history-offset',control,'historyOffset',8,'cards 1420-es history')
  test('asset-size',runs.diagnostics.assets[0],'bytes',2000000,'asset budget')
  const topology = runs.diagnostics.assets.find(a=>a.name.startsWith('vis-network.min-'))
  test('altered-topology',topology,'hash','f'.repeat(64),'asset budget')
  test('eager-topology',runs['route-assets'].overview,'files',[...runs['route-assets'].overview.files,topology.name],'route assets overview')
  test('eager-map',runs['route-assets'].overview,'files',runs['route-assets'].locations.files,'route assets overview')
  test('map-without-tiles',runs['map-test'].online,'tiles',{},'map online')
  test('route', page.login, 'actual', '/setup', 'chromium-320 login')
  test('image', page.users, 'artifact', '', 'chromium-320 users')
  test('loading-title', runs.pages['safari-2560'].smtp.alignment, 'dimensions', [], 'controls safari-2560 smtp')
  test('missing-status', page.wifi.alignment, 'pairs', [], 'layout chromium-320 wifi service')
  test('status-wrap', page.overview.alignment.statusRows.find(r => r.protocols === 4), 'dy', 48, 'layout chromium-320 overview status row')
  test('detail-wrap', runs.communications.views[350].detail[0], 'dy', 56, 'communications detail 350')
  test('status-overlap', runs.communications.views[320].summary[0], 'gap', -3, 'communications summary 320')
  test('vertical-offset', page.modbus.alignment.pairs.find(p => p.type === 'tabs-list'), 'dy', -14, 'layout chromium-320 modbus offset')
  test('tab-surface', page.modbus.alignment.segments[0], 'paint', 50, 'layout chromium-320 modbus surface')
  test('tab-target', page.modbus.alignment.segments[0], 'targets', [[44,34]], 'layout chromium-320 modbus touch')
  test('clip', runs.installer['320-native'].views.server.alignment.segments[0], 'clip', 28, 'installer layout 320-native server clipped')
  test('certificate-columns', runs.installer['918-native'].views.server.alignment, 'pairs', [], 'installer layout 918-native server columns')
  test('installer-path', runs.installer['320-container'].views, 'otp', null, 'installer 320-container otp')
  test('installer-radio', runs.installer['320-existing'].views, 'radio', null, 'installer 320-existing radio')
  test('restore-radio', runs.installer['390-restore'].views, 'radio-hardware', null, 'installer 390-restore radio-hardware')
  const restore = runs.installer['918-restore']
  test('restore-profile', restore, 'checks', restore.checks.filter(name => name !== 'radio-profile-preserved'), 'installer 918-restore')
  test('installer-retry', runs.installer['320-native'], 'checks', [], 'installer 320-native')
  test('sudo-size', runs.scenarios.setup[320], 'dialog', [[0,300],[0,309],[0,300]], 'sudo geometry 320')
  test('expanded', page.modbus.expansion, 'clip', ['function'], 'expansion chromium-320 modbus')
  test('contrast', page.users.metrics, 'colors', [['SPAN','',3.1]], 'contrast chromium-320 users')
  test('script-error', page.alarms, 'errors', ['error'], 'chromium-320 alarms')
  test('menu', runs.panel[390], 'checks', [], 'navigation 390')
  test('logo', runs.brand['390-dark-menu'], 'clipped', true, 'brand 390-dark-menu')
  test('mobile-bar', runs.handset['390-screen'], 'nav', [], 'mobile 390-screen')
  test('catalog', runs.catalog[320], 'checks', [], 'catalog 320')
  test('modbus-choices', runs.modbus[390], 'items', [], 'function labels 390')
  const button = current.controls.find(item => item.name === 'Button')
  test('instance', review.instances[button.id], 'fingerprint', '', 'control '+button.id)
  const key = 'locales/es.json#access.passwordRequirements'
  test('copy', review.messages.es[key], 'text', '', 'copy es '+key)
  test('editorial', review.messages.es[key], 'reason', '', 'copy es '+key)
  test('certificate-row', page.certificates.alignment.certificates[0], 'below', false, 'layout chromium-320 certificates certificate rows')
  test('context',review.messages.es[key].usage,'id','other','context es '+key)
  test('translated',review.messages.eu[key].usage,'base','','context eu '+key)
  test('no-preview',runs.samples[320].items,button.id,null,'sample 320 '+button.id)
  const multiple = current.controls.find(row => row.name === 'Button' && current.samples[row.id].labels.length > 1)
  test('missing-action',runs.samples[390].items[multiple.id],'actions',[], 'sample 390 '+multiple.id)
  test('wrong-variant',runs.samples[918].items[button.id].actions[0],0,'unrecognized','sample 918 '+button.id)
  test('hidden-preview',runs.samples[1420].items[button.id],'height',0,'sample 1420 '+button.id)
  test('stale-state',runs.secondary['918-wifi-stale'],'source','other','secondary 918-wifi-stale')
  test('missing-state-image',runs.secondary['320-users-empty'],'artifact','','secondary 320-users-empty')
  test('calendar-offset',runs.extras['320-dialog-period'].calendar,'center',10,'period layout 320')
  test('hidden-time',runs.extras['390-dialog-period'].calendar,'bottomGap',-12,'period layout 390')
  test('dialog-focus',runs.extras['390-dialog-period'],'focus',false,'interaction 390-dialog-period')
  test('dialog-title',runs.extras['1420-dialog-usb'],'name','','interaction 1420-dialog-usb')
  test('service-failure',runs.extras['918-failure-proxy'],'calls',0,'interaction 918-failure-proxy')
  test('missing-language',runs.languages[320].views,'oc-aranes-manual',null,'locale view 320 oc-aranes manual')
  test('save-rejected',runs.languages[1420],'retained',false,'locale switch 1420')
  test('missing-visual',runs.composition.reduced.modbus,'observation','','composition reduced modbus')
  test('duplicate-visual',runs.composition.mobile.users,'observation',runs.composition.mobile.account.observation,'composition mobile users')
  test('missing-setup-review',runs.composition.wide['setup-native'].states[1420],'otp',null,'composition wide native otp')
  for (const [name, states] of Object.entries(current.scenarios)) scenario(name, states[0])
  return results
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [, , command, folder] = process.argv
  if (command === 'inventory') console.log(JSON.stringify(inventory(),null,2))
  else if (command === 'diagnose' && folder && process.argv[4]) {
    console.log(JSON.stringify(diagnose(inventory(),folder,process.argv[4]),null,2))
  } else if (['verify','exercise'].includes(command) && folder) {
    const report = name => JSON.parse(read(join(folder,name+'.json')))
    const runs = report('runs')
    const root = realpathSync(folder)
    const checked = new Set()
    const valid = file => {
      if (checked.has(file)) return true
      if (typeof file !== 'string' || !file) return false
      const path = resolve(root,file)
      if (!existsSync(path) || relative(root,realpathSync(path)).startsWith('..') || !statSync(path).isFile()) return false
      const data = readFileSync(path)
      if (!data.length || hash(data) !== runs.digests?.[file]) return false
      checked.add(file)
      return true
    }
    for (const key of ['secondary','extras','tab-metrics','diagnostics','hover-current','route-assets','map-test','pointer-current','retry-current','tiles-current','quarantine-flow','choices-current','campaign-selection-current','search-current']) {
      if (valid(key+'.json')) runs[key] = report(key)
      else delete runs[key]
    }
    const current = inventory()
    const review = report('decisions')
    const result = verify(current, review, runs, valid)
    if (JSON.stringify(runs.diagnostics?.lint) !== JSON.stringify(lintReport())) result.push('lint report')
    if (!valid('decisions.json')) result.push('review digest')
    for (const file of Object.keys(runs.digests ?? {})) if (!valid(file)) result.push('artifact '+file)
    if (command === 'exercise' && !result.length) {
      const checks = exercise(current, review, runs, valid)
      result.push(...checks.filter(row => !row.detected).map(row => row.id))
      console.log(JSON.stringify({passed: !result.length, checks},null,2))
    } else console.log(JSON.stringify({passed: !result.length, count:result.length, pending:result}))
    if (result.length) process.exitCode = 1
  } else {
    console.log('gui-review.mjs inventory | diagnose <dist> <i18n-cli> | verify <evidence-directory> | exercise <evidence-directory>')
    if (command !== '--help') process.exitCode = 2
  }
}
