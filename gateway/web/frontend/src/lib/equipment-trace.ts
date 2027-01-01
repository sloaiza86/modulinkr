import type { HistoryPoint } from './demo-reading-history.ts'
import { equipmentPercentDomain } from './equipment-history.ts'
import { minMaxHistory } from './history-downsampling.ts'

// MinMax conserva los dos extremos por intervalo. En la ampliación se muestran más intervalos.
export function equipmentTrace(points: readonly HistoryPoint[], width: number, compact: boolean, stepped: boolean) {
  return stepped ? points : minMaxHistory(points, width / (compact ? 6 : 3))
}

export function equipmentPercentAxis(points: readonly HistoryPoint[], limit?: number) {
  const values = points.flatMap(({ value }) => value !== null && Number.isFinite(value) ? [value] : [])
  if (limit !== undefined) values.push(0, limit)
  const [low, high] = values.length ? equipmentPercentDomain([Math.min(...values), Math.max(...values)]) : [0, 100]
  // Se ajustan los límites a la misma división para no introducir marcas irregulares en los extremos.
  const step = [0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 2.5, 5, 10, 20, 25].find(size =>
    Math.ceil(high / size) - Math.floor(low / size) <= 4) ?? 25
  const first = Math.floor(low / step)
  const count = Math.ceil(high / step) - first + 1
  const ticks = Array.from({ length: count }, (_, i) => Number(((first + i) * step).toFixed(2)))
  return { ticks, domain: [ticks[0], ticks.at(-1)!] }
}
