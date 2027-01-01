// Se mantiene pendiente la respuesta de la página hasta medir el símbolo y el texto.
export function pageLoadingLayout(tab) {
  return tab.playwright.locator('.canvas').evaluate(canvas => {
    const loading = canvas.querySelector(
      '.frame > .section-loading, .frame > div:not([hidden]) > .section-loading, .frame > .network39 > .section-loading'
    )
    if (!loading || loading.getAttribute('role') !== 'status') throw new Error('Missing page loading status')
    const area = canvas.getBoundingClientRect()
    const heading = loading.parentElement.querySelector(':scope > .mobileHeading39')
    const top = heading?.getClientRects().length
      ? heading.getBoundingClientRect().bottom + parseFloat(getComputedStyle(heading).marginBottom)
      : canvas.querySelector('.head').getBoundingClientRect().bottom
    const bottom = innerHeight - parseFloat(getComputedStyle(canvas).paddingBottom)
    const icon = loading.querySelector('svg').getBoundingClientRect()
    const label = loading.querySelector('span').getBoundingClientRect()
    return {
      width: innerWidth, height: innerHeight,
      iconOffset: (icon.left + icon.right - area.left - area.right) / 2,
      labelOffset: (label.left + label.right - area.left - area.right) / 2,
      groupOffset: (icon.top + label.bottom - top - bottom) / 2,
      visible: icon.height > 0 && label.height > 0 && icon.top >= top && icon.bottom <= label.top
        && label.bottom <= bottom && label.left >= area.left && label.right <= area.right,
      overflow: document.documentElement.scrollWidth - innerWidth,
    }
  })
}

export function assertPageLoadingLayout(layout, tolerance = 1) {
  if (!layout.visible || layout.overflow > tolerance) throw new Error('Page loading status is clipped')
  for (const offset of [layout.iconOffset, layout.labelOffset, layout.groupOffset]) {
    if (!Number.isFinite(offset) || Math.abs(offset) > tolerance) throw new Error('Page loading status is off center')
  }
}
