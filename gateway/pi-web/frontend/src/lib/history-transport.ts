import type { HistoryPoint } from './demo-reading-history'
import { minMaxHistory } from './history-downsampling.ts'

export type TransportHistory = { lora: HistoryPoint[]; nbiot: HistoryPoint[] }
export type TransportPoint = {
  timestamp: number; lora: number | null; nbiot: number | null
  observedLora: number | null; observedNbiot: number | null
}
const source = (point: TransportPoint) => point.observedLora !== null && point.observedNbiot === null ? 'lora' : point.observedNbiot !== null && point.observedLora === null ? 'nbiot' : null

export function transportHistory(data: HistoryPoint[], sources: TransportHistory, width: number, bucketSeconds: number) {
  const lora = new Map(sources.lora.map((point) => [point.timestamp, point.value]))
  const nbiot = new Map(sources.nbiot.map((point) => [point.timestamp, point.value]))
  const timestamps = [...new Set([...data.map((point) => point.timestamp), ...lora.keys(), ...nbiot.keys()])].sort((a, b) => a - b)
  const steps = timestamps.slice(1).map((at, index) => at - timestamps[index]).filter((step) => step > 0).sort((a, b) => a - b)
  const cadence = steps.length >= 3 ? steps[Math.floor(steps.length / 2)] : 0
  const gap = Math.max(bucketSeconds * 2000, cadence * 3)
  const rows: TransportPoint[] = []
  for (const timestamp of timestamps) {
    const previous = rows.at(-1)
    if (previous && gap > 0 && timestamp - previous.timestamp > gap) rows.push({ timestamp: previous.timestamp + 1, lora: null, nbiot: null, observedLora: null, observedNbiot: null })
    const observedLora = lora.get(timestamp) ?? null, observedNbiot = nbiot.get(timestamp) ?? null
    rows.push({ timestamp, lora: observedLora, nbiot: observedNbiot, observedLora, observedNbiot })
  }
  for (let index = 1; index < rows.length; index++) {
    const previous = rows[index - 1], current = rows[index], before = source(previous), after = source(current)
    // El tramo entre dos muestras conocidas adopta la vía de llegada; el puente no es otra muestra.
    if (before && after && before !== after) previous[after] = previous[before]
  }
  const keep = new Set<number>()
  for (const key of ['lora', 'nbiot'] as const) {
    for (const point of minMaxHistory(rows.map((row) => ({ timestamp: row.timestamp, value: row[key] })), width)) keep.add(point.timestamp)
  }
  rows.forEach((row, index) => {
    const next = rows[index + 1]
    if (next && ((row.observedLora === null) !== (next.observedLora === null) || (row.observedNbiot === null) !== (next.observedNbiot === null))) {
      keep.add(row.timestamp); keep.add(next.timestamp)
    }
  })
  const points = rows.filter((point) => keep.has(point.timestamp))
  return { points, reduced: points.length < rows.length }
}
