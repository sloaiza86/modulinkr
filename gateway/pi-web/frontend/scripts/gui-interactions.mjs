import { dashboardIssues } from './gui-alignment.mjs'

// Las pruebas comprueban el resultado observado en el elemento.
// El estado global del recorrido no sustituye la comprobación de cada interacción.
function checkHelp(report, exists, check) {
  for (const width of [320,390,918,1440,2560]) {
    const row = report?.checks?.[width]
    const actions = ['responsive','samples','noFalseControls','metric','metricDismissed','protocol','protocolDismissed',
      'status','statusDismissed','range','invalid','fixed','passive']
    if (width >= 768) actions.push('keyboard','escape','openDetails','restored','realButton')
    check(row && actions.every(key => row[key] === true) && exists(row.section) && exists(row.help) &&
      row.rangeTitles?.some(text => text.trim()) && row.errorMessage?.trim(), 'help '+width)
    for (let i=0;i<4;i++) {
      const [rest,hover,focus] = row?.buttons?.slice(i*3,i*3+3) ?? []
      check(rest?.[0] === 'rest' && hover?.[0] === 'hover' && focus?.[0] === 'focus' &&
        rest[1]?.trim() && rest[3] !== focus[3] && (rest[2] !== hover[2] || rest[5] !== hover[5]) &&
        [rest,hover,focus].every(sample => sample[1] === rest[1] && Math.abs(sample[6] - rest[6]) < 1 &&
          sample[7] === rest[7] && sample[8] <= 1 && (width >= 768 || sample[7] >= 44)), 'button state '+width+' '+i)
    }
  }
}

function checkRetry(report, catalogs, exists, check) {
  for (const width of [320,390,918,1440]) {
    const cases = ['catalog','proxy','users','account']
    for (const locale of Object.keys(catalogs)) {
      for (let sample=0;sample<3;sample++) cases.push(locale+'-'+sample)
    }
    for (const key of cases) {
      const row = report?.checks?.[width+'-'+key]
      const positioned = row?.row === true ? Number.isFinite(row.dy) && Math.abs(row.dy) <= 1 :
        row?.row === false && Number.isFinite(row.dx) && Math.abs(row.dx) <= 1
      const demo = !['proxy','users','account'].includes(key)
      check(positioned && row.slot === 'alert-action' && row.label?.trim() && row.title?.trim() &&
        row.gap >= 5 && row.clip <= 1 && row.first <= 1 && row.target >= (width < 768 ? 44 : 28) &&
        (!demo || row.changed === true) && (key !== 'catalog' || row.row === (width >= 768)) &&
        exists(row.artifact), 'retry '+width+' '+key)
    }
  }
}

function checkQuarantine(report, exists, check) {
  for (const width of [320,390,918,1440]) {
    for (const type of ['operational','preview']) {
      const live = type === 'operational'
      const row = report?.cases?.[type+'-'+width]
      const counts = live ? [2,1,51,17,17] : [2,1,3,2,2]
      check(row?.complete === true && row.errors?.length === 0 && row.scopes?.length === counts.length &&
        counts.every((count,i) => row.scopes[i]?.[1] === count && row.scopes[i]?.[2] === (i === 4)) &&
        row.confirmed === (live ? 1 : 0) && row.planned?.join() === (live ? 'selected,selected,all,filtered,filtered' : '') &&
        row.shots?.length === counts.length && row.shots.every(exists), 'quarantine '+type+' '+width)
    }
  }
}

function checkTiles(report, catalogs, exists, check) {
  for (const width of [320,390,918,1420,2560]) {
    for (const locale of Object.keys(catalogs)) {
      const key = width+'-'+locale
      const view = report?.views?.[key]
      check(view?.lang === locale && view.overflow === 0 && view.errors?.length === 0 &&
        (locale !== 'es' || exists(view.metrics) && exists(view.controls)), 'cards '+key)
      for (const issue of dashboardIssues(view?.grids,width,true)) check(false,'cards '+key+' '+issue)
    }
  }
}

export function compactRowIssues(row, withPort = false) {
  const issues = []
  if (!(row?.name && row.gap >= 7 && row.gap <= 9 && Math.abs(row.dy) <= 1)) issues.push('label')
  if (!(row?.label?.[0] >= 44 && row.label[1] >= 44)) issues.push('target')
  if (!(row?.margin >= 0 && row.margin <= 8 && row.fields?.length >= 2 &&
    row.fields.every(field => field.text && field.value && field.clip <= 1))) issues.push('facts')
  if (withPort && !(row?.fields?.length === 3 && Number.isFinite(row.fields[0].top) &&
    Math.abs(row.fields[0].top - row.fields[1].top) <= 1 &&
    row.fields[0].lines === 1 && row.fields[1].lines === 1)) issues.push('port')
  return issues
}

export function selectionBoundary(group, legend) {
  if (!(group?.above && group.separation >= 1 && group.aligned <= 1 && group.clearance >= 0)) return false
  if (legend) return group.legend === legend && group.associated && group.independent
  return group.header && group.selectPage
}

export function searchFits(field) {
  if (!(field?.label?.trim() && field.avail > 0 && field.overflow === 0 && field.clip <= 1 && field.stable)) return false
  return field.display ? field.hint === '' : Boolean(field.hint?.trim() && field.length > 0 && field.length <= field.avail)
}

export function availabilityIssues(rows, catalog) {
  const values = key => catalog['review/firmware-campaign-copy.es.json#'+key]
  const states = [
    ['online', 'success', false], ['unsupported', 'warning', false], ['unsupported', 'warning', false],
    ['offline', 'warning', false], ['identityBlocked', 'warning', true],
    ['alreadyInstalled', 'success', true], ['unsupported', 'warning', false],
  ]
  if (rows?.length !== states.length) return ['nodes']
  const problems = []
  for (const [i,[name,tone,disabled]] of states.entries()) {
    const row = rows[i]
    if (row?.text !== values(name) || row.variant !== tone || row.count !== 1 || row.disabled !== disabled) problems.push('label '+i)
    if (!row?.linked || !row.separate || !Number.isFinite(row.align) || row.align > 1 || !Number.isFinite(row.clip) || row.clip > 1) problems.push('position '+i)
  }
  const first = rows[0], installed = rows[5]
  if (first?.route !== values('direct') || !first.version?.includes(values('nodeVersions.lastKnown')) ||
    first.version.includes(values('unknown')) || first.version.includes(values('online'))) problems.push('historical')
  if (!installed?.version?.includes('0.0.199') || installed.version.includes(values('nodeVersions.lastKnown'))) problems.push('current')
  return problems
}

function checkGroupControls(runs, catalogs, exists, check) {
  for (const width of [320,390,918,1420,2560]) {
    for (const locale of width <= 918 ? Object.keys(catalogs) : ['es']) {
      const key = width+'-'+locale
      const view = runs['campaign-selection-current']?.views?.[key]
      const group = view?.hierarchy
      check(group?.global && group.count && group.lang === locale && group.overflow === 0 &&
        group.area === (width < 1024 ? 'list' : 'table') && group.border >= 1 && group.order &&
        group.gap >= 7 && group.gap <= 9 && group.aligned <= 1 &&
        view.before?.[1] > 0 && view.before[2] === 0 && view.checked?.[2] === view.before[1] &&
        view.restored?.[2] === 0 && view.individual && view.filtered && !view.errors?.length &&
        (locale !== 'es' || exists(view.file)), 'campaign selection '+key)
      check(availabilityIssues(view?.availability,catalogs[locale]).length === 0, 'campaign availability '+key)
      for (const name of ['home','inbox','firmware','diagnostic','users','logs','visualization','alarms']) {
        const row = runs['search-current']?.views?.[key+'-'+name]
        check(row?.lang === locale && row.errors?.length === 0 && row.inputs?.length > 0 &&
          row.inputs.every(searchFits), 'search '+key+' '+name)
      }
    }
  }
}

function checkSelections(report, catalogs, exists, check) {
  for (const width of [320,390,918]) {
    for (const [locale,catalog] of Object.entries(catalogs)) {
      const key = width+'-'+locale
      const view = report?.views?.[key]
      check(view?.errors?.length === 0, 'selection '+key)
      for (const name of ['bacnet','points','quarantine']) {
        const state = view?.states?.[name]
        const prefix = 'selection '+key+' '+name
        check(state?.lang === locale && state.overflow === 0 && state.rows?.length >= (name === 'quarantine' ? 1 : 2) &&
          state.tap && state.keyboard && (locale !== 'es' || exists(state.file)),prefix)
        if (name !== 'points') {
          const label = name === 'bacnet' ? catalog['review/bacnet-copy.es.json#access.label'] : null
          check(selectionBoundary(state?.group, label),prefix+' group')
        }
        if (name === 'bacnet') check(state?.long?.lines === 1 && state.long.clip <= 1 &&
          state.long.value === '255.255.255.255',prefix+' address')
        if (name === 'quarantine') check(state?.allNodes && state.allNodes ===
          catalog['review/admin-fields.es.json#fields.quar-node.options.0.label'],prefix+' filter')
        for (const row of state?.rows ?? []) {
          for (const issue of compactRowIssues(row,name === 'bacnet')) check(false,prefix+' '+issue)
        }
      }
    }
  }
}

export function checkInteractions(current, runs, exists, check) {
  for (const key of ['pointer-current','retry-current','tiles-current','quarantine-flow','choices-current','campaign-selection-current','search-current']) {
    const data = runs[key]
    check(data?.source === current.source && (key === 'quarantine-flow' || data?.errors?.length === 0), 'interaction report '+key)
  }
  checkGroupControls(runs,current.catalogs,exists,check)
  checkSelections(runs['choices-current'],current.catalogs,exists,check)
  checkHelp(runs['pointer-current'],exists,check)
  checkRetry(runs['retry-current'],current.catalogs,exists,check)
  checkQuarantine(runs['quarantine-flow'],exists,check)
  checkTiles(runs['tiles-current'],current.catalogs,exists,check)
}
