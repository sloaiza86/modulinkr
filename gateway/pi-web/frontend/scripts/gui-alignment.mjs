// Se ejecuta dentro del documento de la vista. También admite el documento de un marco de Safari.
export function measureAlignment(doc = document) {
  const box = el => el.getBoundingClientRect()
  const css = (el, layer) => doc.defaultView.getComputedStyle(el, layer)
  const shown = el => el && box(el).width > 1 && box(el).height > 1 &&
    css(el).visibility !== 'hidden' && !el.closest('[hidden],[aria-hidden=true],.sr-only')
  const name = el => (el.innerText || el.getAttribute('aria-label') || el.title || el.id || el.dataset.slot || '')
    .trim().replace(/\s+/g,' ').slice(0,40)
  const mid = rect => (rect.top + rect.bottom) / 2
  const pairs = [], seen = new Set(), dimensions = [], segments = []
  const checkboxRows = []
  const inputs = 'input:not([type=hidden],[type=checkbox],[type=radio]),textarea,select,[role=combobox],[data-slot=select-trigger]'
  const parts = '[data-slot=field-label],label,[data-slot=field-description],[data-slot=field-error],[role=alert]'
  const overlap = (a,b) => Math.min(a.bottom,b.bottom) - Math.max(a.top,b.top)
  for (const check of doc.querySelectorAll('[role=checkbox],input[type=checkbox]')) {
    if (!shown(check)) continue
    const field = check.closest('[data-slot=field]') ?? check.parentElement
    let row = field.parentElement
    // Algunas cuadrículas interponen un contenedor para el campo o su etiqueta.
    while (row && row.children.length === 1) row = row.parentElement
    if (!row || !['grid','inline-grid','flex','inline-flex'].includes(css(row).display)) continue
    const controls = Array.from(row.querySelectorAll(inputs)).filter(shown)
    if (!controls.length) continue
    const a = box(check)
    const cell = el => el.closest('[data-slot=field]') ?? el.parentElement
    const siblings = controls.filter(el => {
      const other = cell(el)
      return other !== field && (other.parentElement === row || other.parentElement?.parentElement === row)
    })
    if (!siblings.length) continue
    const blocks = [field,...new Set(siblings.map(cell))]
    const labels = blocks.flatMap(el => Array.from(el.querySelectorAll(parts)).filter(shown))
    const clipped = labels.some(el => el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1)
    const collides = (x,y) => overlap(x,y) > 1 && Math.min(x.right,y.right) - Math.max(x.left,y.left) > 1
    const items = [check,...siblings,...labels]
    const collision = items.some((el,index) => items.slice(index+1).some(other =>
      !el.contains(other) && !other.contains(el) && collides(box(el),box(other))))
    const peers = siblings.filter(el => {
      const b = box(el)
      return (a.right <= b.left || a.left >= b.right) && overlap(box(field),box(cell(el))) > 1
    })
    checkboxRows.push({
      label:name(field), peers:peers.map(el => ({id:el.id,dy:Math.round((mid(a)-mid(box(el)))*10)/10})),
      clipped, collision,
    })
  }
  const headings = 'h1,h2,h3,h4,[data-slot=card-title],[data-slot=item-title],[data-slot=dialog-title],[data-slot=field-legend],[data-slot=field-label],[data-slot=alert-title]'
  const targets = '[data-slot=badge],[data-slot=tabs-list],[data-slot=toggle-group],[data-slot=card-action],[data-slot=button],[data-slot=switch],[data-slot=input-group],[data-slot=select-trigger],button:not([role=tab]),[role=status]'
  for (const heading of doc.querySelectorAll(headings)) {
    if (!shown(heading) || heading.querySelector(headings)) continue
    let stem = heading
    for (let depth = 0; stem.parentElement && depth < 4; depth++, stem = stem.parentElement) {
      const row = stem.parentElement
      if (row.matches('body,main,[data-slot=card-content],[role=tabpanel],[data-slot=field-group]')) break
      if (!['flex','inline-flex','grid','inline-grid'].includes(css(row).display)) continue
      for (const sib of row.children) {
        if (sib === stem || !shown(sib) || sib.matches('[data-slot=field],[data-slot=alert-action]')) continue
        const control = sib.matches(targets) ? sib : Array.from(sib.querySelectorAll(targets)).find(shown)
        if (!shown(control)) continue
        // Dos columnas con formularios propios se comparan por sus controles homólogos.
        if (sib.matches('section,[data-slot=card]') && !sib.matches(targets)) continue
        if (!row.matches('[data-slot=item],[data-slot=field]') && sib.querySelector(headings) && !sib.matches(targets)) continue
        const block = stem.matches('.equipment-identity') || row.matches('[data-slot=item],[data-slot=field]') && stem !== heading && shown(stem) &&
          Array.from(stem.querySelectorAll('p,[data-slot=card-description],[data-slot=item-description]')).some(shown)
        const a = box(block ? stem : heading)
        const b = box(block && sib.matches('[data-slot=item-actions]') ? sib : control)
        if (Math.min(a.bottom,b.bottom) <= Math.max(a.top,b.top) || (a.left < b.right - 1 && a.right > b.left + 1)) continue
        const key = [a.x,a.y,b.x,b.y].join('/')
        if (seen.has(key)) continue
        seen.add(key)
        pairs.push({
          title:name(heading), control:name(control), type:control.dataset.slot || control.tagName,
          host:row.dataset.slot || row.tagName, block, dy:Math.round(10 * (mid(a) - mid(b))) / 10,
          heights:[a.height,b.height], alignment:css(row).alignItems,
        })
      }
    }
  }
  // Se separa la altura visible de la zona de pulsación centrada que generan los controles compactos.
  function hitHeight(el) {
    const b = box(el)
    if (el.matches('.quick-period')) {
      const buttons = Array.from(el.querySelectorAll('button')).filter(shown)
      return buttons.length ? Math.min(...buttons.map(hitHeight)) : 0
    }
    const after = css(el,'::after')
    if (after.content === 'none' || after.display === 'none' || after.visibility === 'hidden' ||
      after.position !== 'absolute' || (after.pointerEvents === 'none' && !el.disabled) ||
      !(parseFloat(after.width) >= el.clientWidth - 1) ||
      Math.abs(parseFloat(after.top) - parseFloat(after.bottom)) > 1) return b.height
    return Math.max(b.height,parseFloat(after.height) || 0)
  }
  const slots = ['tabs-list','tabs-trigger','toggle-group','toggle-group-item','input-group','input','select-trigger']
  for (const el of doc.querySelectorAll([...slots.map(s => '[data-slot='+s+']'),'[data-mobile-action]'].join(','))) {
    if (!shown(el)) continue
    const style = css(el), b = box(el)
    dimensions.push([el.dataset.slot || el.dataset.mobileAction, el.id || name(el), Math.round(b.width),
      Math.round(b.height), style.fontSize, style.fontWeight, style.backgroundClip,hitHeight(el)])
    if (el.matches('[data-slot=tabs-list][data-variant=default]:not([data-orientation=vertical])')) {
      const backdrop = css(el,'::before')
      const tabs = Array.from(el.querySelectorAll('[role=tab]')).filter(shown)
      const view = box(el.parentElement)
      const clip = Math.max(0, view.left - b.left, b.right - view.right, b.right - doc.documentElement.clientWidth, -b.left,
        ...tabs.map(tab => Math.max(tab.scrollWidth - tab.clientWidth, b.left - box(tab).left, box(tab).right - b.right)))
      const command = el.matches('.command-mode')
      const active = tabs.find(tab => tab.matches('[aria-selected=true]'))
      const paint = command ? backdrop : active && css(active,'::after')
      segments.push({
        title:name(el), hit:b.height, pattern:command ? 'command' : 'navigation',
        inHeader:!!el.closest('[data-slot=card-header]'),
        paint:paint && paint.display !== 'none' && paint.content !== 'none' ? parseFloat(paint.height) : 0,
        targets:tabs.map(tab => [box(tab).width,hitHeight(tab)]), clip,
      })
    }
  }
  const gateway = doc.getElementById('setup-gateway-tls-mode')
  const server = doc.getElementById('setup-server-tls-mode')
  if (shown(gateway) && shown(server) && Math.abs(box(gateway).left - box(server).left) > 2) {
    pairs.push({title:gateway.id, control:server.id, type:'certificates', host:'columns',
      dy:Math.round(10 * (mid(box(gateway)) - mid(box(server)))) / 10})
  }
  const certificates = []
  for (const title of doc.querySelectorAll('[id^="certificate-group-"][data-slot=item-title]')) {
    if (!shown(title)) continue
    const row = title.closest('[data-slot=item]')
    const badge = row?.querySelector('[data-slot=badge]')
    const action = row?.querySelector('[data-slot=dialog-trigger]')
    if (!shown(badge) || !shown(action)) continue
    const a = box(badge), b = box(action)
    certificates.push({name:name(title), x:a.left, end:b.right, dy:mid(a) - mid(b), below:a.top >= box(title).bottom})
  }
  // Se mide la fila completa aunque una acción haya saltado debajo de los indicadores.
  const statusRows = []
  const groups = new Set(Array.from(doc.querySelectorAll('.network-card > [data-slot=card-header] .technology-slot'),
    icon => icon.parentElement))
  for (const group of groups) {
    const icons = Array.from(group.querySelectorAll('.technology-slot')).filter(shown)
    if (!icons.length) continue
    const boxes = icons.map(box), bounds = box(group)
    statusRows.push({
      label:name(icons[0]), protocols:icons.length, count:icons.length,
      dy:Math.max(...boxes.map(b => Math.abs(mid(b)-mid(boxes[0])))),
      gap:Math.min(bounds.width,...boxes.slice(1).map((b,i) => b.left-boxes[i].right)),
      hit:Math.min(...boxes.map(b => Math.min(b.width,b.height))),
      clip:Math.max(0,group.scrollWidth-group.clientWidth,...boxes.flatMap(b => [bounds.left-b.left,b.right-bounds.right])),
    })
  }
  for (const row of doc.querySelectorAll('[data-slot=card-footer], [data-slot=dialog-footer], [data-slot=item-actions], [data-slot=card-action]')) {
    if (!shown(row)) continue
    const icons = Array.from(row.querySelectorAll('.technology-slot')).filter(shown)
    const badges = Array.from(row.children).filter(el => el.matches('[data-slot=badge],[role=status]') && shown(el))
    const states = icons.length ? icons : badges
    if (!states.length) continue
    const action = Array.from(row.children).find(el => el.matches('button,a') && !states.includes(el) && shown(el))
    if (!action) continue
    const controls = [...states,action]
    const boxes = controls.map(box)
    const last = box(action), bounds = box(row)
    statusRows.push({
      label:name(action), protocols:icons.length, count:states.length,
      dy:Math.max(...boxes.map(b => Math.abs(mid(b) - mid(last)))),
      gap:Math.min(...boxes.slice(1).map((b,i) => b.left - boxes[i].right)),
      hit:Math.min(...(icons.length ? boxes : [last]).map(b => Math.min(b.width,b.height))),
      clip:Math.max(0, ...boxes.flatMap((b,i) => [bounds.left - b.left,b.right - bounds.right,
        controls[i].scrollWidth - controls[i].clientWidth,controls[i].scrollHeight - controls[i].clientHeight])),
    })
  }
  // El pie agrupa las cantidades por estado. Cada etiqueta debe conservar su espacio al cambiar de fila.
  const systemRows = []
  for (const summary of doc.querySelectorAll('.network-card > [data-slot=card-footer] > .system-summary')) {
    if (!shown(summary)) continue
    const footer = summary.parentElement
    const button = footer.querySelector('[data-system-detail]')
    if (!shown(button)) continue
    const icon = Array.from(footer.querySelectorAll('.technology-slot')).find(shown)
    const state = box(summary), action = box(button), bounds = box(footer)
    const innerTop = bounds.top + parseFloat(css(footer).borderTopWidth)
    const innerEnd = bounds.bottom - parseFloat(css(footer).borderBottomWidth)
    const stacked = state.bottom <= action.top && (!icon || state.bottom <= box(icon).top)
    const badges = [...summary.querySelectorAll('[data-slot=badge]')].filter(shown)
    const loose = [...summary.childNodes].some(node => node.textContent.trim() && !node.matches?.('[data-slot=badge]'))
    const gaps = badges.slice(1).map((badge, index) => {
      const a = box(badges[index]), b = box(badge)
      return b.top >= a.bottom ? { gap:b.top-a.bottom, offset:b.left-state.left } :
        { gap:b.left-a.right, offset:mid(b)-mid(a) }
    })
    const middle = !stacked && badges.length === 1 ? mid(box(badges[0])) : mid(state)
    const block = [state,action,...(icon ? [box(icon.parentElement)] : [])]
    systemRows.push({
      host:button.dataset.systemDetail, count:badges.length, stacked, loose, gaps,
      offset:stacked ? state.left - innerLeft(footer) : middle - mid(action),
      padding:[Math.min(...block.map(b => b.top)) - innerTop, innerEnd - Math.max(...block.map(b => b.bottom))],
      hit:Math.min(action.height, action.width),
      clip:Math.max(0,footer.scrollWidth-footer.clientWidth,summary.scrollWidth-summary.clientWidth,
        ...badges.map(b => b.scrollWidth-b.clientWidth)),
    })
  }
  function innerLeft(element) {
    return box(element).left + parseFloat(css(element).paddingLeft) + parseFloat(css(element).borderLeftWidth)
  }
  const retryRows = []
  for (const action of doc.querySelectorAll('[data-slot=alert-action]')) {
    const alert = action.closest('[data-slot=alert]')
    const title = alert?.querySelector('[data-slot=alert-title]')
    const button = action.querySelector('button')
    if (!shown(title) || !shown(button)) continue
    const description = alert.querySelector('[data-slot=alert-description]')
    const a = box(alert), t = box(title), b = box(button)
    const last = shown(description) ? box(description) : t
    const end = Math.max(last.right,t.right)
    const beside = b.left >= end - 0.25
    retryRows.push({label:name(button), beside,
      offset:beside ? mid(b) - (t.top + last.bottom) / 2 : b.left - t.left,
      gap:beside ? b.left - end : b.top - last.bottom,
      clip:Math.max(0,alert.scrollWidth - alert.clientWidth,b.right - a.right,b.bottom - a.bottom),
    })
  }
  // Las etiquetas de los indicadores y el botón Aplicar tienen ejes que una prueba de desbordamiento no ve.
  const grids = []
  const visibleChild = (root,selector) => Array.from(root.querySelectorAll(selector)).find(el =>
    box(el).width > 1 && box(el).height > 1 && css(el).visibility !== 'hidden')
  // Se mide el texto real y el radio libre de las pistas del indicador, no el ancho de la tarjeta.
  const gaugeGeometry = (svg,value) => {
    if (!svg || !value) return null
    const bounds = box(svg)
    const center = svg.viewBox.baseVal.width / 2
    const radii = Array.from(svg.querySelectorAll('path[stroke-width]'), path => {
      const start = path.getPointAtLength(0)
      return Math.hypot(start.x - center, start.y - center) - parseFloat(css(path).strokeWidth) / 2
    })
    if (!radii.length) return null
    const radius = Math.min(...radii) * bounds.width / (2 * center)
    const range = doc.createRange()
    range.selectNodeContents(value)
    const text = box(range)
    const x = bounds.left + bounds.width / 2, y = bounds.top + bounds.width / 2
    const dx = Math.max(x - text.left, text.right - x)
    const dy = Math.max(y - text.top, text.bottom - y)
    return {diameter:bounds.width, font:parseFloat(css(value).fontSize), clearance:radius - Math.hypot(dx,dy)}
  }
  for (const grid of doc.querySelectorAll('.gateway-resources,.node-readings.module-grid,.node-control-grid')) {
    if (!shown(grid)) continue
    const type = grid.matches('.gateway-resources') ? 'metrics' : grid.matches('.node-readings') ? 'readings' : 'controls'
    const items = []
    const options = grid.querySelector(':scope > .metric-options')
    if (options) {
      for (const button of options.querySelectorAll('[data-gateway-metric]')) {
        if (!shown(button)) continue
        const title = button.querySelector(':scope > span > span')
        const value = button.querySelector('strong')
        const gauge = button.querySelector('.gateway-gauge')
        const b = box(button)
        const valid = [title,value,gauge].every(el => el && box(el).width > 0 && box(el).height > 0)
        const text = title && box(title.parentElement)
        const dial = gauge && box(gauge)
        items.push({
          name:title && name(title), row:b.top, height:b.height, selected:button.matches('[aria-pressed=true]'),
          clearance:valid ? Math.max(text.left-dial.right,text.top-dial.bottom) : null,
          clip:valid ? Math.max(0,button.scrollWidth-button.clientWidth,button.scrollHeight-button.clientHeight,
            title.scrollWidth-title.clientWidth,value.scrollWidth-value.clientWidth,
            ...[text,dial].flatMap(rect => [b.left-rect.left,rect.right-b.right,b.top-rect.top,rect.bottom-b.bottom])) : null,
        })
      }
      grids.push({type,items,optionsWidth:box(options).width})
      continue
    }
    for (const card of grid.querySelectorAll(':scope > .module-card')) {
      if (!shown(card)) continue
      const child = selector => visibleChild(card,selector)
      const bounds = box(card)
      const position = (element,center = false) => element ? (center ? mid(box(element)) : box(element).top) - bounds.top : null
      const title = child('.module-heading > span,h3')
      const detail = child('[data-control-slot=feedback] p,p:not(.reading-value)')
      const history = child('[data-control-slot=feedback] [data-control-history] svg')
      const firstLine = detail && position(detail) + parseFloat(css(detail).paddingTop) + parseFloat(css(detail).lineHeight) / 2
      const submit = child('form button[type=submit]')
      const b = submit && box(submit)
      const compact = submit?.matches('[data-command=apply]')
      const action = compact && child('[data-control-history]')
      const editor = compact && child('[data-control-slot=editor]')
      const value = child('.reading-value,[data-slot=gauge-value]')
      items.push({
        name:title && name(title), kind:card.dataset.moduleKind, row:bounds.top, height:bounds.height,
        title:position(title,type === 'metrics'), badge:position(child('[data-slot=badge]'),true),
        value:position(value,type === 'metrics'),
        gauge:type === 'metrics' ? gaugeGeometry(child('[role=meter] svg'),value) : null,
        editor:position(child('[data-control-slot=editor]')), detail:position(detail),
        compact, gap:action ? box(action).left - b.right : null,
        editorOffset:editor && box(editor).right <= b.left ? mid(box(editor))-mid(b) : null,
        historyOffset:action ? mid(box(action))-mid(b) : history && detail ? position(history,true) - firstLine : null,
        submit:position(submit), padding:parseFloat(css(card).paddingBottom),
        margins:b ? [b.left - bounds.left, bounds.right - b.right, bounds.bottom - b.bottom] : null,
        clip:Math.max(0,card.scrollWidth - card.clientWidth,card.scrollHeight - card.clientHeight),
      })
    }
    const panel = {type,items}
    if (type === 'metrics') {
      const container = grid.closest('.equipment-content') ?? doc.documentElement
      panel.widthEm = box(grid).width / Math.max(parseFloat(css(doc.documentElement).fontSize),parseFloat(css(container).fontSize))
    }
    grids.push(panel)
  }
  const destinations = Array.from(doc.querySelectorAll('a[data-slot=item][href]')).filter(shown)
    .map(el => new URL(el.href).searchParams.get('section')).filter(Boolean)
  const editors = []
  for (const row of doc.querySelectorAll('[data-user-directory] .review-table-compact [data-slot=item]')) {
    if (!shown(row)) continue
    const action = row.querySelector('[data-slot=item-actions] button')
    const title = row.querySelector('.user-identity > div > div > span:first-child')
    editors.push(shown(title) && shown(action) && box(title).right <= box(action).left &&
      box(action).right <= box(row).right+1 && box(title).top < box(action).bottom && box(title).bottom > box(action).top)
  }
  return {checkboxRows,pairs,dimensions,segments,certificates,statusRows,systemRows,retryRows,grids,destinations,editors}
}

export function dashboardIssues(grids, width, requireExamples = false) {
  const issues = []
  if (!Array.isArray(grids)) return ['missing modules']
  const panels = grids.filter(grid => grid.type === 'metrics')
  const fonts = new Map()
  if (requireExamples) {
    const counts = panels.map(grid => grid.items.length).sort()
    if (counts.join() !== '5,7' || panels.some(grid => grid.items.some(item =>
      !item.name || grid.optionsWidth == null && width >= 768 && item.badge == null))) issues.push('gauges')
    if (!grids.some(g => g.type === 'readings' && g.items.filter(x => x.value != null).length > 1)) issues.push('readings')
    if (!grids.some(g => g.type === 'controls' && g.items.filter(x => x.submit != null && x.historyOffset != null).length > 1)) issues.push('writes')
  }
  for (const {type,items,widthEm,optionsWidth} of grids) {
    if (optionsWidth != null) {
      const count = items.length
      const expected = optionsWidth < 640 ? count === 7 ? [2,2,2,1] : [2,2,1]
        : count === 7 && optionsWidth < 1180 ? [4,3] : count === 5 && optionsWidth < 830 ? [3,2] : [count]
      const rows = new Map()
      for (const item of items) {
        rows.set(item.row,(rows.get(item.row) ?? 0)+1)
        if (!item.name || !Number.isFinite(item.clearance) || item.clearance < 0 ||
          !(item.height > 0 && Number.isFinite(item.clip) && item.clip <= 1)) issues.push('metric '+item.name)
      }
      if (![5,7].includes(count) || [...rows.values()].join() !== expected.join()) issues.push('gauge columns '+count)
      if (items.filter(item => item.selected).length !== 1) issues.push('selected metric')
      continue
    }
    if (type === 'metrics' && widthEm != null) {
      // En la última fila deben caber juntos los dos indicadores de las últimas 24 horas.
      const count = items.length
      const expected = width < 768 ? Array(count).fill(1)
        : widthEm >= 9.5 * count ? [count]
        : count === 7 ? widthEm >= 38 ? [4,3] : widthEm >= 28.5 ? [3,2,2] : [2,2,1,2]
        : widthEm >= 28.5 ? [3,2] : [2,1,2]
      const rows = new Map()
      for (const item of items) rows.set(item.row,(rows.get(item.row) ?? 0) + 1)
      if ([...rows.values()].join() !== expected.join()) issues.push('gauge columns '+count)
    }
    for (const item of items) {
      if (!(item.clip <= 1 && item.height > 0)) issues.push('card '+item.name)
      if (type === 'metrics' && item.value != null) {
        const {diameter,font,clearance} = item.gauge ?? {}
        if (width < 768 || !(diameter > 0 && font > 0 && clearance >= 1)) issues.push('gauge clearance '+item.name)
        if (!item.gauge) continue
        const key = Math.round(diameter * 10)
        if (!fonts.has(key)) fonts.set(key,font)
        if (Math.abs(fonts.get(key) - font) > 0.1) issues.push('gauge font '+item.name)
      }
      if (item.historyOffset != null && !(Math.abs(item.historyOffset) <= 1)) issues.push('history '+item.name)
      if (item.compact && !(item.historyOffset != null && item.gap >= 0 &&
        (item.editorOffset == null || Math.abs(item.editorOffset) <= 1))) issues.push('actions '+item.name)
      if (item.submit != null && !item.compact && !(Math.abs(item.padding - 12) <= 1 && item.margins?.length === 3 &&
        item.margins.every(value => Math.abs(value - item.padding) <= 1))) issues.push('button margin '+item.name)
    }
    const rows = new Set(items.map(item => item.row))
    for (const top of rows) {
      const row = items.filter(item => item.row === top)
      for (const field of ['title','badge','value','editor','detail','submit']) {
        const values = row.map(item => item[field]).filter(y => y != null)
        if (values.length > 1 && !(Math.max(...values) - Math.min(...values) <= 1)) issues.push(type+' '+field)
      }
    }
  }
  return issues
}

// El diagnóstico se identifica por su fila, incluso cuando la página no desborda.
export function alignmentIssues(report, width, route) {
  const issues = []
  if (!Array.isArray(report?.pairs) || !Array.isArray(report?.segments) || !Array.isArray(report?.dimensions)) return ['missing']
  const {pairs, segments, dimensions} = report
  for (const row of report.checkboxRows ?? []) {
    if (row.clipped || row.collision || row.peers.some(peer => Math.abs(peer.dy) > 1)) issues.push('checkbox '+row.label)
  }
  if (report.grids) issues.push(...dashboardIssues(report.grids,width))
  for (const row of report.retryRows ?? []) {
    if (!(Math.abs(row.offset) <= 1 && row.gap >= 5 && row.clip <= 1)) issues.push('retry '+row.label)
  }
  const rows = report.statusRows ?? []
  for (const entry of report.systemRows ?? []) {
    const [above,below] = entry.padding
    const mobilePadding = entry.count > 1 || entry.host === 'gateway' ? 8 : 4
    if (entry.loose || entry.gaps?.some(pair => Math.abs(pair.offset) > 1 || Math.abs(pair.gap-8) > 1)) {
      issues.push('service groups '+entry.host)
    }
    if (!(entry.count && Math.abs(entry.offset) <= 1 && Math.abs(above-below) <= 1 && entry.clip <= 1 &&
      (width >= 768 || (entry.hit >= 44 && Math.abs(above-mobilePadding) <= 1)))) issues.push('system footer '+entry.host)
  }
  if (route === 'overview' && !rows.some(row => row.protocols === 4)) issues.push('protocols')
  for (const row of rows) {
    if (!(row.dy >= 0 && row.dy <= 1 && row.gap >= 0 && row.clip <= 1)) issues.push('status row '+row.label)
    if (width < 768 && !(row.hit >= 44)) issues.push('status touch '+row.label)
  }
  for (const pair of pairs) {
    if (!Number.isFinite(pair.dy) || Math.abs(pair.dy) > 1) issues.push('offset '+pair.title)
  }
  for (const segment of segments) {
    if (!Number.isFinite(segment.clip) || segment.clip > 1) issues.push('clipped '+segment.title)
    if (width >= 768) continue
    if (!segment.targets?.length || segment.targets.some(([w,h]) => !(w >= 44 && h >= 44))) issues.push('touch '+segment.title)
    const aligned = segment.pattern === 'navigation' ? segment.hit >= 46 && segment.paint === 3
      : segment.hit >= 44 && segment.paint >= 33 && Math.abs(segment.hit - segment.paint - (segment.pattern === 'command' ? 6 : 10)) <= 1
    if (!aligned) {
      issues.push('surface '+segment.title)
    }
  }
  if (width < 768 && dimensions.some(row => !((row[7] ?? row[3]) >= 44))) issues.push('height')
  if (route === 'certificates' && width < 640) {
    const rows = report.certificates
    if (!rows?.length || rows.some(r => !r.below || !(Math.abs(r.dy) <= 1) ||
      !(Math.abs(r.x - rows[0].x) <= 1) || !(Math.abs(r.end - rows[0].end) <= 1))) issues.push('certificate rows')
  }
  if (route === 'modbus') {
    if (!(segments.some(s => s.pattern === 'command' && s.inHeader) ||
      segments.some(s => !s.pattern) && pairs.some(p => p.type === 'tabs-list' && p.host === 'card-header'))) issues.push('command')
    if (width < 768 && !dimensions.some(([slot,,,h]) => slot === 'input-group' && h === 44)) issues.push('node')
  }
  if (['radio','wifi','mqtt','bacnet','database','smtp','ai'].includes(route) &&
      !pairs.some(p => p.host === 'card-header' && p.type === 'card-action')) issues.push('service')
  if (route === 'users' && width <= 918 && (!report.editors?.length || !report.editors.every(Boolean))) issues.push('user')
  if (route === 'installer-server' && !segments.length) issues.push('destination')
  if (route === 'installer-certificates' && width >= 768 && !pairs.some(p => p.type === 'certificates')) issues.push('columns')
  if (route === 'server' && !['mqtt','database'].every(key => report.destinations?.includes(key))) issues.push('destination')
  if (route === 'certificates' && width >= 768) {
    const entries = report.certificates
    if (!entries?.length || entries.some(r => Math.abs(r.dy) > 1 || Math.abs(r.end-entries[0].end) > 1)) issues.push('columns')
  }
  return issues
}
