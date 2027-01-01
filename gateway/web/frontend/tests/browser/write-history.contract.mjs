// Se mide la gráfica una vez resueltas las consultas y cargada la fuente de la interfaz.
export function writeHistoryLayout(tab) {
  return tab.playwright.locator('[data-review-chart-frame]').evaluate(frame => {
    const rect = element => element.getBoundingClientRect()
    const mid = box => (box.top + box.bottom) / 2
    const ticks = [...frame.querySelectorAll('svg.recharts-surface text')].map(rect)
    const panels = [...frame.querySelectorAll('[data-unit-panel]')].map(panel => {
      // Recharts puede insertar las líneas en un orden distinto del cronológico.
      return [...panel.querySelectorAll('line.recharts-reference-line-line')].map(rect)
        .sort((a, b) => a.left - b.left).map(line => ({ x: line.left, bottom: line.bottom }))
    })
    const markers = [...frame.querySelectorAll('[data-write-marker]')].map(button => {
      const area = rect(button)
      const glyph = rect(button.querySelector('[data-slot=badge],svg'))
      const covered = ticks.some(tick => glyph.left < tick.right && glyph.right > tick.left &&
        glyph.top < tick.bottom && glyph.bottom > tick.top)
      return { x: area.left + area.width / 2, y: mid(area), width: area.width, height: area.height,
        count: Number(button.dataset.count), covered }
    })
    const offsets = [...document.querySelectorAll(':is([data-write-row],[data-write-event]) [data-slot=badge]')]
      .filter(badge => badge.getClientRects().length).map(badge => {
        const peer = rect(badge.previousElementSibling)
        const box = rect(badge)
        const text = document.createRange()
        text.selectNodeContents(badge)
        return Math.max(Math.abs(mid(box) - mid(text.getBoundingClientRect())),
          peer.bottom > box.top && peer.top < box.bottom ? Math.abs(mid(box) - mid(peer)) : 0)
      })
    return { markers, panels, offsets, outerScroll: frame.closest('main').scrollTop }
  })
}

export function assertWriteHistoryLayout({ markers, panels, offsets, outerScroll }, expected, tolerance = 1) {
  if (Math.abs(outerScroll) > tolerance) throw new Error('History header scrolled with the chart')
  if (!markers.length || markers.reduce((sum, item) => sum + item.count, 0) !== expected)
    throw new Error('Write events missing from the chart')
  if (!panels.length || panels.some(lines => lines.length !== markers.length))
    throw new Error('Missing reference lines')
  for (const [i, mark] of markers.entries()) {
    if (mark.covered || Math.min(mark.width, mark.height) < 44 - tolerance)
      throw new Error('Write marker covers an axis label or is too small')
    if (i && mark.x - markers[i - 1].x < (markers[i - 1].width + mark.width) / 2 - tolerance)
      throw new Error('Write targets overlap')
    if (panels.some(lines => Math.abs(lines[i].x - mark.x) > tolerance) ||
        Math.abs(panels.at(-1)[i].bottom - mark.y) > tolerance)
      throw new Error('Write marker is offset from the timestamp')
  }
  if (offsets.some(value => value > tolerance)) throw new Error('Write result badge is misaligned')
}
