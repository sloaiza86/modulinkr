export async function modbusConsoleLayout(tab) {
  return tab.playwright.locator('.modbus-console:not([hidden])').evaluate(root => {
    const rect = element => {
      if (!element) return null
      const box = element.getBoundingClientRect()
      return { x: box.x, y: box.y + scrollY, width: box.width, height: box.height }
    }
    const cards = [...root.querySelectorAll('[data-slot="card"]')].filter(element => element.getClientRects().length)
    const command = rect(cards[1])
    const controls = Object.fromEntries(['function', 'address', 'count', 'values'].map(name => {
      const element = root.querySelector('#raw-' + name), box = rect(element)
      return [name, box && { ...box, x: box.x - command.x, y: box.y - command.y, disabled: element.disabled, value: element.value }]
    }))
    return {
      sections: cards.map(rect), controls,
      fn: Number.parseInt(root.querySelector('#raw-function').textContent.match(/0x([0-9a-f]+)/i)[1], 16),
      gap: Number.parseFloat(getComputedStyle(root).rowGap),
      viewport: { width: innerWidth, height: innerHeight, font: getComputedStyle(document.documentElement).fontSize },
      overflow: document.documentElement.scrollWidth > innerWidth,
    }
  })
}

export function assertModbusConsoleLayout(actual, reference = null, { allowVerticalGrowth = false, tolerance = 1 } = {}) {
  const near = (left, right) => Math.abs(left - right) <= tolerance
  if (actual.overflow) throw new Error('Modbus layout overflows horizontally')
  if (reference && actual.viewport && reference.viewport && (actual.viewport.width !== reference.viewport.width || actual.viewport.height !== reference.viewport.height || actual.viewport.font !== reference.viewport.font)) throw new Error('Browser viewport changed during the layout comparison')
  if (actual.sections.length !== 3) throw new Error('Expected three visible Modbus sections')
  const [destination, command, exchange] = actual.sections
  for (const section of [command, exchange]) {
    if (!near(section.x, destination.x) || !near(section.width, destination.width)) throw new Error('Modbus section edges are not aligned')
  }
  if (!near(command.y - destination.y - destination.height, actual.gap) || !near(exchange.y - command.y - command.height, actual.gap)) throw new Error('Unexpected gap between Modbus sections')
  for (const name of ['function', 'address', 'count', 'values']) {
    const current = actual.controls[name]
    if (!current || current.width <= 0 || current.height <= 0) throw new Error(`Missing permanent Modbus control: ${name}`)
    if (!reference) continue
    for (const key of ['x', 'y', 'width', 'height']) {
      const expected = reference.controls[name][key]
      if (key === 'y' && allowVerticalGrowth && current.y >= expected - tolerance) continue
      if (!near(current[key], expected)) throw new Error(`Modbus control moved: ${name}.${key}`)
    }
  }
  const single = actual.fn === 5 || actual.fn === 6
  if (actual.controls.count.disabled !== single || single && actual.controls.count.value !== '1') throw new Error('Single-write quantity is not fixed at one')
  if (actual.controls.values.disabled !== (actual.fn < 5)) throw new Error('Modbus value availability does not match the function')
  return { passed: true, fn: actual.fn, sections: 3, controls: 4 }
}
