export function layoutViolations(report) {
  const failures = []
  if (report.pageHeight > report.viewportHeight + 1) failures.push('page_vertical_overflow')
  if (report.pageWidth > report.viewportWidth + 1) failures.push('page_horizontal_overflow')
  for (const [index, item] of report.legends.entries()) {
    if (Math.abs(item.iconCenter - item.labelCenter) > 0.75) failures.push(`legend_alignment:${index}`)
  }
  for (const [index, item] of (report.itemStatuses ?? []).entries()) {
    if (item.gap < (item.wrapped ? 4 : 8) - 0.75) failures.push('item_status_gap:' + index)
  }
  for (const [index, list] of report.lists.entries()) {
    if (list.bottom > list.footerTop + 1) failures.push(`list_footer_overlap:${index}`)
    if (list.bottom > report.viewportHeight + 1) failures.push(`list_outside_viewport:${index}`)
  }
  for (const [index, footer] of report.footers.entries()) {
    if (footer.bottom > report.viewportHeight + 1) failures.push(`footer_outside_viewport:${index}`)
  }
  for (const [index, tooltip] of (report.tooltips ?? []).entries()) {
    if (Math.abs(tooltip.labelCenter - tooltip.center) > 0.75) failures.push(`tooltip_date_alignment:${index}`)
    if (!tooltip.measureCount) failures.push(`tooltip_measures_missing:${index}`)
  }
  return failures
}

export function networkFrameViolations(topology, map) {
  const failures = []
  for (const [part, properties] of [['heading', ['x', 'y']], ['intro', ['x', 'y']], ['frame', ['x', 'y', 'width', 'height']]]) {
    for (const property of properties) {
      if (Math.abs(topology[part][property] - map[part][property]) > 0.75) failures.push(`${part}_${property}`)
    }
  }
  return failures
}

export function toastActionViolations(report) {
  const failures = []
  const overlaps = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.75
    && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.75
  for (const [index, action] of report.actions.entries()) {
    if (action.rect.top < 0 || action.rect.bottom > report.viewport.height + 0.75) failures.push(`action_outside_viewport:${index}`)
    if (report.scroller && action.rect.bottom > report.scroller.rect.bottom + 0.75) failures.push(`action_outside_workspace:${index}`)
    if (!action.receivesPointer) failures.push(`action_pointer_intercepted:${index}`)
    if (report.toasts.some(toast => overlaps(action.rect, toast.rect))) failures.push(`toast_action_overlap:${index}`)
  }
  return failures
}

export function toastActionMovement(before, after) {
  return before.actions.flatMap(action => {
    const next = after.actions.find(item => item.name === action.name)
    if (!next) return [`action_missing:${action.name}`]
    return ['left', 'top', 'width', 'height'].some(property => Math.abs(action.rect[property] - next.rect[property]) > 0.75)
      ? [`action_moved:${action.name}`] : []
  })
}

export function collectLayoutMeasurements() {
  const visible = element => element.getClientRects().length > 0
  const rect = element => element.getBoundingClientRect()
  const center = element => { const box = rect(element); return box.top + box.height / 2 }
  return {
    viewportWidth: innerWidth, viewportHeight: innerHeight,
    pageWidth: document.documentElement.scrollWidth, pageHeight: document.documentElement.scrollHeight,
    itemStatuses: [...document.querySelectorAll('[data-slot="item-title"] > [data-slot="badge"]')].filter(visible).map(badge => {
      const range = document.createRange()
      range.selectNodeContents(badge.parentElement)
      range.setEndBefore(badge)
      const title = range.getBoundingClientRect()
      const status = rect(badge)
      const wrapped = status.top >= title.bottom
      return { wrapped, gap: wrapped ? status.top - title.bottom : status.left - title.right }
    }),
    legends: [...document.querySelectorAll('.recharts-legend-item')].filter(visible).map(item => ({
      label: item.textContent, iconCenter: center(item.querySelector('svg')), labelCenter: center(item.querySelector('.recharts-legend-item-text')),
    })),
    lists: [...document.querySelectorAll('[data-measure-list]')].filter(visible).map(list => ({
      bottom: rect(list).bottom,
      footerTop: rect(list.closest('[data-slot="card"]')?.querySelector('[data-slot="card-footer"]') ?? list.parentElement.parentElement.lastElementChild).top,
      clientHeight: list.querySelector('[data-slot="scroll-area-viewport"]').clientHeight,
      scrollHeight: list.querySelector('[data-slot="scroll-area-viewport"]').scrollHeight,
    })),
    tooltips: [...document.querySelectorAll('.recharts-tooltip-wrapper')].filter(element => visible(element) && element.textContent.trim()).map(element => {
      const panel = element.firstElementChild, label = panel.firstElementChild
      const box = rect(panel), heading = rect(label)
      return { center: box.left + box.width / 2, labelCenter: heading.left + heading.width / 2,
        measureCount: element.querySelectorAll('[style*="background-color"]').length, text: element.textContent }
    }),
    footers: [...document.querySelectorAll('.review-visualization [data-slot="card-footer"]')].filter(visible).map(footer => ({ bottom: rect(footer).bottom })),
  }
}
