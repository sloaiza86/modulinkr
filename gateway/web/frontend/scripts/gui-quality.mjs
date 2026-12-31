// Los informes de diagnóstico se conservan sin descartar avisos. Una excepción se revisa
// por contenido, ubicación y motivo. Cambiar cualquiera de ellos invalida la decisión.
import { createHash } from 'node:crypto'
import { spawnSync } from 'node:child_process'
import { closeSync, existsSync, mkdirSync, openSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { basename, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { gunzipSync, gzipSync } from 'node:zlib'
import ts from 'typescript'

const frontend = fileURLToPath(new URL('../',import.meta.url))
const digest = value => createHash('sha256').update(value).digest('hex')
const signature = value => digest(JSON.stringify(value))

// Solo se omiten reglas estáticas de posición, foco y aspecto. Se conserva
// la revisión de las interpolaciones, los atributos y el contenido generado.
function layoutStyle(node) {
  const parent = node.parent
  if (!ts.isJsxElement(parent) || parent.openingElement.tagName.getText() !== 'style' ||
      parent.openingElement.attributes.properties.length || parent.children.length !== 1 ||
      !node.expression || !ts.isNoSubstitutionTemplateLiteral(node.expression)) return false

  const css = node.expression.text.trim()
  const rules = css.replace(/^@media\s+[\w\s():,.-]+\{([\s\S]*)\}$/, '$1').trim()
  const blocks = rules.split('}')
  if (blocks.length < 2 || blocks.pop() !== '') return false
  const property = /^(position|inset|height|padding-block|margin-right|transform|translate|border-color|border-radius|background|outline|outline-offset|box-shadow|pointer-events)$/
  return blocks.every(block => {
    const parts = block.split('{')
    // Un delimitador dentro de comillas puede ser texto de un selector o de content.
    const selector = parts[0].trim().replace(/^\/\*[\s\S]*?\*\//, '').trim()
    if (parts.length !== 2 || !/^[\w\s.,:[\]=">-]+$/.test(selector)) return false
    return parts[1].trim().replace(/;$/, '').split(';').every(declaration => {
      const [name, value, extra] = declaration.split(':').map(part => part.trim())
      if (!value || extra !== undefined) return false
      if (name === 'content') return value === '""' || value === "''"
      if (name.startsWith('--')) return /^\d+px$/.test(value)
      return property.test(name) && /^[\w\s(),.%!*-]+$/.test(value)
    })
  })
}

// Solo se estudia el texto que puede llegar a la pantalla. Las condiciones, los nombres
// de atributo y los identificadores de los controles no son mensajes del usuario.
export function visibleLiterals(tree) {
  const found = []
  function add(node, text) {
    if (/\p{L}/u.test(text)) {
      const line = tree.getLineAndCharacterOfPosition(node.getStart()).line + 1
      found.push(tree.fileName+':'+line+' '+text.trim())
    }
  }
  function literal(node) {
    if (ts.isStringLiteralLike(node)) add(node,node.text)
    else if (ts.isTemplateExpression(node)) add(node,node.head.text + node.templateSpans.map(s => s.literal.text).join(''))
    else if (ts.isConditionalExpression(node)) { literal(node.whenTrue); literal(node.whenFalse) }
    else if (ts.isBinaryExpression(node) && [ts.SyntaxKind.QuestionQuestionToken,ts.SyntaxKind.BarBarToken,ts.SyntaxKind.AmpersandAmpersandToken].includes(node.operatorToken.kind)) literal(node.right)
    else if (ts.isJsxExpression(node) && node.expression) literal(node.expression)
  }
  function visit(node) {
    if (ts.isJsxText(node)) add(node,node.text)
    if (ts.isJsxExpression(node) && !ts.isJsxAttribute(node.parent) && !layoutStyle(node)) literal(node)
    if (ts.isJsxAttribute(node) && node.initializer &&
      /^(label|title|placeholder|alt|description|aria-label|aria-description|aria-valuetext|error|hint|emptyText|help|actionLabel|tooltip)$/.test(node.name.getText())) literal(node.initializer)
    if (ts.isPropertyAssignment(node) && /^(label|title|placeholder|description|emptyText|help|actionLabel|tooltip)$/.test(node.name.getText())) literal(node.initializer)
    ts.forEachChild(node,visit)
  }
  visit(tree)
  return found
}

export function diagnosticCatalog(entries) {
  const data = {}
  for (const [id,value] of Object.entries(entries)) {
    if (id.startsWith('../catalog/')) continue
    const [file,key] = id.split('#')
    const group = file === 'locales/es.json' ? 'messages' : basename(file).replace(/\.(?:es\.json|catalog\.ts)$/,'')
    const path = group+'.'+key
    if (Object.hasOwn(data,path)) throw new Error('Duplicate diagnostic key '+path)
    data[path] = value
  }
  return data
}

function jsonReport(command,args,file) {
  // La CLI termina con process.exit. Una tubería podría perder el final de un informe largo.
  const fd = file && openSync(file,'wx')
  try {
    const result = spawnSync(command,args,{
      cwd:frontend,encoding:'utf8',maxBuffer:32*1024*1024,
      stdio:['ignore',file ? fd : 'pipe','pipe'],env:{...process.env,GITHUB_STEP_SUMMARY:''},
    })
    if (result.error) throw result.error
    const text = file ? readFileSync(file,'utf8') : result.stdout
    if (result.signal || !text?.trim()) throw new Error(result.stderr || 'Incomplete diagnostic')
    return {code:result.status,data:JSON.parse(text)}
  } finally {
    if (file) closeSync(fd)
  }
}

export function lintReport() {
  const {code,data} = jsonReport(join(frontend,'node_modules/.bin/oxlint'),['--deny-warnings','--format','json'])
  return {code,files:data.number_of_files,rules:data.number_of_rules,diagnostics:data.diagnostics}
}

function languageReport(catalogs,cli) {
  const root = mkdtempSync(join(tmpdir(),'modulinkr-i18n-'))
  try {
    mkdirSync(join(root,'locales'))
    for (const [locale,map] of Object.entries(catalogs)) {
      writeFileSync(join(root,'locales',locale+'.json'),JSON.stringify(diagnosticCatalog(map),null,2)+'\n')
    }
    const {code,data} = jsonReport(process.execPath,[resolve(cli),'--cwd',root,'--locales-dir','locales',
      '--src',join(frontend,'src'),'--source-locale','es','--threshold','100','--ci'],join(root,'report.json'))
    if (code !== data.exitCode) throw new Error('Inconsistent i18n exit code')
    const {version,exitCode,summary,coverage,quality,hardcoded,structural,bundle} = data
    return {version,exitCode,summary,coverage,quality,structural,bundle,
      hardcoded:hardcoded.map(item => ({...item,file:relative(frontend,item.file)}))}
  } finally { rmSync(root,{recursive:true,force:true}) }
}

export function assetReport(distribution) {
  const dir = join(distribution,'assets')
  return readdirSync(dir).filter(name=>name.endsWith('.js')).sort().map(name => {
    const bytes = readFileSync(join(dir,name))
    const compressed = join(dir,name+'.gz')
    const gzip = existsSync(compressed) ? readFileSync(compressed) : null
    if (gzip ? !gunzipSync(gzip).equals(bytes) : gzipSync(bytes,{level:9}).length < bytes.length) {
      throw new Error('Missing or invalid compressed asset '+name)
    }
    return {name,bytes:bytes.length,gzip:gzip?.length ?? bytes.length,hash:digest(bytes)}
  })
}

export function diagnose(current,distribution,cli) {
  return {source:current.source,lint:lintReport(),assets:assetReport(distribution),languages:languageReport(current.catalogs,cli)}
}

// Se fija la biblioteca de Topología a su archivo original. Un cambio de nombre
// no puede hacer pasar código propio por la distribución de vis-network.
export function assetProblems(assets) {
  const errors = []
  const topology = readFileSync(join(frontend,'../static/vendor/vis-network.min.js'))
  const compressedTopology = gzipSync(topology,{level:9}).length
  const categories = {
    workspace:[/^live-workspace-/,400000,130000],
    worker:[/^maplibre-gl-worker-/,530000,155000],
    map:[/^maplibre-gl-(?!worker-)/,1150000,310000],
    topology:[/^vis-network\.min-[\w-]+\.js$/,topology.length,compressedTopology],
  }
  const seen = new Set()
  for (const {name,bytes,gzip,hash} of assets) {
    const [kind,limits] = Object.entries(categories).find(([,v])=>v[0].test(name)) ?? ['application',[null,500000,150000]]
    if (seen.has(name) || !/^[\w.-]+\.js$/.test(name) || !/^[a-f0-9]{64}$/.test(hash) ||
        !(Number.isInteger(bytes) && bytes > 0 && bytes <= limits[1] && Number.isInteger(gzip) && gzip > 0 && gzip <= bytes && gzip <= limits[2])) errors.push(name)
    if (kind === 'map' && hash !== digest(readFileSync(join(frontend,'node_modules/maplibre-gl/dist/maplibre-gl.mjs')))) errors.push('map module')
    if (kind === 'topology' && (hash !== digest(topology) || bytes !== topology.length || gzip !== compressedTopology)) errors.push('topology module')
    seen.add(name)
  }
  for (const [kind,[pattern]] of Object.entries(categories)) if (assets.filter(a=>pattern.test(a.name)).length!==1) errors.push(kind)
  for (const chunk of ['node-map','setup-workspace','settings-node','proxy-settings','users-settings','firmware-update','backup-settings']) {
    if (!assets.some(a=>a.name.startsWith(chunk+'-'))) errors.push(chunk)
  }
  return errors
}

export function advisories(report) {
  const all = []
  for (const group of ['quality','hardcoded','structural','bundle']) {
    for (const item of report[group]) {
      const id = signature([group,item])
      all.push({group,id,item})
    }
  }
  return all
}

const dispositions = {
  copy_paste:['technical','shared-term','shared-phrase','example','format'],
  suspiciously_short:['concise-action'],
  hardcoded:['style','identifier','attribute','transport','format','route'],
  naming_convention:['catalog-namespace'],
  bundle:['diagnostic-export'],
}

export function languageProblems(catalogs,report,decisions) {
  const errors = []
  const labels = Object.fromEntries(Object.entries(catalogs).map(([lang,map])=>[lang,diagnosticCatalog(map)]))
  const {summary,exitCode,coverage,quality,hardcoded,structural,bundle} = report
  if (![0,1].includes(exitCode) || exitCode === 1 && !(quality.length || hardcoded.length || structural.length) ||
      summary.missingKeys !== 0 || summary.orphanedKeys !== 0 || summary.structuralIssues !== 0 ||
      summary.totalLocales !== Object.keys(labels).length || summary.lowestCoverage !== 100 ||
      summary.qualityIssues !== quality.length || summary.hardcodedStrings !== hardcoded.length ||
      coverage.missingKeys?.length || coverage.orphanedKeys?.length || bundle.length !== summary.totalLocales) errors.push('coverage')
  for (const [locale,map] of Object.entries(labels)) {
    const entry = coverage.perLocale?.[locale]
    if (entry?.percentage !== 100 || entry?.missing || entry?.orphaned || entry?.present !== Object.keys(map).length ||
      !bundle.some(row=>row.locale===locale && row.totalKeys===entry.present && !row.orphanedKeys)) errors.push('coverage '+locale)
  }
  const ids = new Set()
  for (const {group,id,item} of advisories(report)) {
    const decision = decisions?.[id]
    const rule = ['structural','quality'].includes(group) ? item.type : group
    if (ids.has(id) || !dispositions[rule]?.includes(decision?.category) || !decision?.reason?.trim() ||
      group === 'structural' && item.severity !== 'info' ||
      group === 'hardcoded' && (item.confidence === 'HIGH' || !item.file.startsWith('src/') || !item.text) ||
      group === 'quality' && (item.severity !== 'warning' || item.sourceLocale !== 'es' ||
        labels.es[item.key] !== item.sourceValue || labels[item.locale]?.[item.key] !== item.targetValue)) errors.push('review '+id)
    ids.add(id)
  }
  for (const key of Object.keys(decisions ?? {})) if (!ids.has(key)) errors.push('stale '+key)
  return errors
}

export function groupSignature(catalogs,locale,keys) {
  return signature(keys.map(id=>[id,catalogs.es[id],catalogs[locale][id]]))
}

export function checkQuality(current,review,runs,check) {
  const results = runs.diagnostics
  check(results?.source === current.source,'diagnostic source')
  if (!results) return
  const lint = results.lint
  check(lint?.code === 0 && lint.diagnostics?.length === 0 && lint.files > 0 && lint.rules > 0,'static analysis')
  check(Array.isArray(results.assets) && assetProblems(results.assets).length===0,'asset budget')
  check(results.languages && languageProblems(current.catalogs,results.languages,review.advisories).length===0,'language findings')
  for (const [locale,entries] of Object.entries(current.catalogs)) {
    const covered = new Set()
    for (const group of review.usageGroups?.[locale] ?? []) {
      const keys = group.keys
      const valid = Array.isArray(keys) && keys.length && group.criterion?.trim() && group.reference?.startsWith('https://') &&
        group.signature === groupSignature(current.catalogs,locale,keys)
      check(valid,'language context '+locale)
      for (const id of keys ?? []) {
        if (covered.has(id) || !Object.hasOwn(entries,id)) check(false,'language group '+locale+' '+id)
        covered.add(id)
      }
    }
    check(covered.size===Object.keys(entries).length,'language coverage '+locale)
  }
}

export function checkPointer(report,check) {
  for (const stage of ['app','catalog']) {
    const group = report?.checks?.[stage]
    check(group?.expanded===true,'sidebar open '+stage)
    for (const name of ['initial','pointer','outside','outsideWindow','onWindowBlur','keyboard','focusedPointer','afterKeyboardHover','reclosed','mouseReclosed']) {
      const row = group?.[name], over = ['pointer','focusedPointer'].includes(name)
      check(row?.opacity===(over?'0':'1') && row.icon===over && (!over || row.hover) &&
        (!['keyboard','afterKeyboardHover'].includes(name) || row.focus && row.focusOutline) &&
        (!['afterKeyboardHover','outside','outsideWindow'].includes(name) || !row.hover),'sidebar pointer '+stage+' '+name)
    }
  }
}

export function checkDelivery(assets,network,cartography,check) {
  const built = new Set(assets?.map(a=>a.name))
  for (const name of ['login','overview','proxy','locations','topology']) {
    const row = network?.[name], files = row?.files ?? []
    const has = start => files.some(f=>f.startsWith(start))
    check(row?.ready && row.errors?.length===0 && files.length>0 && files.every(f=>built.has(f)) &&
      has('vis-network.min-')===(name==='topology') &&
      has('maplibre-gl-')===(name==='locations') && has('proxy-settings-')===(name==='proxy') &&
      !['users-settings-','firmware-update-','settings-node-','backup-settings-'].some(has),'route assets '+name)
  }
  for (const name of ['online','local','offline']) {
    const result = cartography?.[name]
    check(result?.passed===true && (name==='offline' ? result.unavailable === true :
      result.errors?.length === 0 && result.canvas === 1 && result.popover && result.before?.length===2 &&
      result.after?.length===2 && result.before[1][2]!==result.after[1][2] && result.updates>1 &&
      result.workers?.length>0 && result.files?.some(f=>f.startsWith('maplibre-gl-worker-') && built.has(f)) &&
      (name!=='online'||result.tiles?.[200]>1)),'map '+name)
  }
}
