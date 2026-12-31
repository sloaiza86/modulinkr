export async function controlLayout(tab, selector = '.node-control-grid') {
  return tab.playwright.locator(selector).evaluateAll((grids) => grids.flatMap((grid) => {
    const top = grid.getBoundingClientRect().y
    return [...grid.querySelectorAll('[data-control-slot], form [type="submit"]')].map((element) => {
      const rect = element.getBoundingClientRect()
      return { slot: element.getAttribute('data-control-slot') ?? 'submit', y: rect.y - top, height: rect.height }
    })
  }))
}

export function assertControlLayout(before, after, tolerance = 0.01) {
  if (!before.length || before.length !== after.length) throw new Error('La colección de filas de escritura ha cambiado')
  before.forEach((row, index) => {
    const next = after[index]
    if (row.slot !== next.slot || Math.abs(row.y-next.y) > tolerance || Math.abs(row.height-next.height) > tolerance) throw new Error(`Fila desplazada: ${JSON.stringify({ row, next })}`)
  })
  return { rows: before.length, passed: true }
}
