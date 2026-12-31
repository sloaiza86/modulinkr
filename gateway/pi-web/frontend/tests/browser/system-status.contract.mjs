// Las capturas se comparan contra la misma lectura del simulador para aislar el cambio de vista.
export async function systemCardGeometry(tab, host) {
  return tab.playwright.locator('[data-equipment="' + host + '"]').evaluate(card => {
    const rect = element => element.getBoundingClientRect()
    const brokenWords = []
    const walker = document.createTreeWalker(card,NodeFilter.SHOW_TEXT)
    while (walker.nextNode()) {
      const node = walker.currentNode
      const el = node.parentElement
      if (!el || el.closest('svg,[aria-hidden=true],.sr-only') || !rect(el).height) continue
      for (const word of node.nodeValue.matchAll(/[\p{L}\p{M}]{3,}|\d+[\u00a0\u202f]\p{L}+/gu)) {
        const range = document.createRange()
        range.setStart(node,word.index)
        range.setEnd(node,word.index + word[0].length)
        if (new Set(Array.from(range.getClientRects(),r => Math.round(r.top))).size > 1) brokenWords.push(word[0])
      }
    }
    const rows = [...card.querySelectorAll('[data-gateway-metric]')]
    const metrics = rows.map(row => {
      const meter = row.querySelector('[role=meter]')
      const displayed = row.querySelector('[data-slot=gauge-value]')
      const mobile = row.querySelector('[data-slot=item] > div:last-child > span')
      const detail = row.querySelector('[data-slot=item-description]')
      return {
        id:row.dataset.gatewayMetric, level:row.dataset.level, meter:meter?.getAttribute('aria-valuenow'),
        value:displayed && rect(displayed).height ? displayed.innerText : mobile?.innerText,
        y:rect(row).top, inset:detail && rect(detail).height ? rect(row).bottom - rect(detail).bottom : null,
        clip:Math.max(row.scrollWidth-row.clientWidth,row.scrollHeight-row.clientHeight),
      }
    })
    const footer = card.querySelector('.network-card > [data-slot=card-footer]')
    const summary = footer.querySelector('.system-summary')
    const action = footer.querySelector('[data-system-detail]')
    const mobile = Boolean(document.querySelector('[data-mobile-navigation]'))
    return {
      metrics, mobile, brokenWords, summary:summary.innerText,
      gap:rect(footer).top-rect(card.querySelector('.equipment-content')).bottom,
      label:action.getAttribute('aria-label'), hit:rect(action).height,
      width:innerWidth, overflow:Math.max(0,document.documentElement.scrollWidth-innerWidth,footer.scrollWidth-footer.clientWidth),
      services:card.querySelectorAll('[role=listitem] [data-slot=badge]').length,
    }
  })
}

export function checkSystemCard(host, result) {
  const {metrics, mobile, gap, hit, overflow, label} = result
  const expected = ['cpu','memory','storage',...(host === 'gateway' ? ['dutyCycle','online'] : []),'availability','coverage']
  if (metrics.map(m => m.id).join() !== expected.join()) throw new Error('system_metric_order: ' + host)
  if (overflow > 1 || metrics.some(m => m.clip > 1)) throw new Error('system_metric_clip: ' + host)
  if (result.brokenWords.length) throw new Error('system_split_text: ' + host + ' ' + result.brokenWords.join(', '))
  if (!label || mobile && hit < 44) throw new Error('system_detail_target: ' + host)
  if (mobile) {
    if (new Set(metrics.map(m => m.y)).size !== metrics.length) throw new Error('system_mobile_rows: ' + host)
    if (Math.abs(gap) > 1 || metrics.at(-1).inset > 12) throw new Error('system_footer_gap: ' + host)
  } else if (metrics.at(-1).y !== metrics.at(-2).y) throw new Error('system_split_period: ' + host)
}

export async function systemDetailSnapshot(tab) {
  return tab.playwright.locator('[role=tabpanel]:visible').last().evaluate(panel => {
    const visible = node => node.getBoundingClientRect().height > 0
    const services = [...panel.querySelectorAll('[data-slot=item-group] [data-slot=item]:has([data-slot=badge])')].filter(visible)
    const rows = [...panel.querySelectorAll('li')].filter(visible)
    return {
      tab:document.getElementById(panel.getAttribute('aria-labelledby'))?.innerText,
      values:rows.map(row => row.lastElementChild.firstElementChild.innerText),
      services:services.map(row => ({
        name:row.querySelector('[data-slot=item-title]').innerText,
        state:row.querySelector('[data-slot=badge]').innerText,
      })),
      overflow:Math.max(0,document.documentElement.scrollWidth-innerWidth,...[...rows,...services].map(node => node.scrollWidth-node.clientWidth)),
    }
  })
}
