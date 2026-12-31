// Mide el logo y su reserva en la tarjeta o ficha ya abierta.
export async function technologyGeometry(tab, selector = '[role="dialog"] .technology-image') {
  return tab.playwright.locator(selector).evaluateAll((images) => images.map((image) => {
    const rect = image.getBoundingClientRect(), slot = image.parentElement.getBoundingClientRect()
    const marker = image.nextElementSibling
    return { technology: image.className, x: rect.x, y: rect.y, width: rect.width, height: rect.height, slotWidth: slot.width, slotHeight: slot.height, offsetX: rect.x - slot.x, offsetY: rect.y - slot.y, marker: marker?.getAttribute('data-technology-marker'), label: image.parentElement.getAttribute('aria-label'), background: getComputedStyle(image.parentElement).backgroundColor }
  }))
}

export function compareTechnologyGeometry(before, after, tolerance = 0.01) {
  if (!before.length || before.length !== after.length) throw new Error('La colección de logos no coincide')
  const geometry = ['x', 'y', 'width', 'height', 'slotWidth', 'slotHeight', 'offsetX', 'offsetY']
  for (const logo of before) {
    const next = after.find((candidate) => candidate.technology === logo.technology)
    if (!next) throw new Error(`Falta ${logo.technology}`)
    for (const field of geometry) {
      if (Math.abs(logo[field] - next[field]) > tolerance) throw new Error(`${logo.technology}: ${field} cambia de ${logo[field]} a ${next[field]}`)
    }
    if (next.background !== 'rgba(0, 0, 0, 0)') throw new Error(`${logo.technology}: fondo de acción inesperado`)
    if (!next.label) throw new Error(`${logo.technology}: falta nombre accesible`)
  }
  return { logos: before.length, passed: true }
}

export async function statusSymbolGeometry(tab, selector = '.technology-secondary svg, [data-node-connection-notice] svg, .gateway-metric [data-slot="card-header"] svg, [data-slot="toast-icon"] svg, [data-slot="item-media"] svg') {
  return tab.playwright.locator(selector).evaluateAll((icons) => icons.filter((icon) => {
    const style = getComputedStyle(icon)
    return style.display !== 'none' && style.visibility !== 'hidden'
  }).map((icon) => {
    const rect = icon.getBoundingClientRect()
    const circles = [...icon.querySelectorAll('circle')].filter((circle) => getComputedStyle(circle).display !== 'none' && getComputedStyle(circle).visibility !== 'hidden')
    const slot = icon.closest('.technology-slot')
    return { symbol: icon.getAttribute('data-status-symbol'), classes: icon.getAttribute('class'), width: rect.width, height: rect.height, circles: circles.length, label: slot?.getAttribute('aria-label'), marker: slot?.querySelector('[data-technology-marker]')?.getAttribute('data-technology-marker') }
  }))
}

export function assertStatusSymbols(icons) {
  if (!icons.length) throw new Error('Falta la colección de símbolos')
  for (const icon of icons) {
    const question = icon.symbol === 'unknown' && icon.classes.includes('lucide-circle-question-mark')
    const unconfiguredMqtt = icon.marker === 'disabled' && icon.label?.startsWith('MQTT') && icon.classes.includes('lucide-circle-minus')
    if (icon.circles && !question && !unconfiguredMqtt) throw new Error(`Círculo no autorizado: ${JSON.stringify(icon)}`)
    if (question && icon.circles !== 1) throw new Error(`Falta círculo de interrogación: ${JSON.stringify(icon)}`)
    if (icon.width <= 0 || icon.height <= 0) throw new Error(`Símbolo sin reserva: ${JSON.stringify(icon)}`)
    if ((icon.marker === 'missing' || icon.marker === 'unconfirmed') && icon.symbol !== 'unknown') throw new Error(`Falta interrogación: ${JSON.stringify(icon)}`)
    if (icon.marker === 'incident' && !icon.classes.includes('lucide-triangle-alert')) throw new Error(`Falta triángulo: ${JSON.stringify(icon)}`)
  }
  return { symbols: icons.length, passed: true }
}
