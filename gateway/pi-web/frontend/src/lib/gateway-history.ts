import type { AvailabilityInterval } from './availability.ts'
import { availabilityPercentage } from './availability.ts'
import type { HistoryInterval } from './history-period.ts'

export type GatewayNodeState = { id: string; online: boolean | null; loraAvailable: boolean | null; nbiotAvailable: boolean | null }
export type ConnectionCounts = { lora: number | null; nbiot: number | null; total: number | null }
export type ConnectionPoint = ConnectionCounts & { timestamp: number }
export type ConnectionOutlinePoint = { timestamp: number; value: number | null }
export type AvailabilitySegment = AvailabilityInterval & { state: 'available' | 'unavailable' | 'unknown'; range: [number, number] }
const unknownCounts: ConnectionCounts = { lora: null, nbiot: null, total: null }

export function connectionOutline(points: readonly ConnectionPoint[], transport: 'lora' | 'nbiot'): ConnectionOutlinePoint[] {
  const outline: ConnectionOutlinePoint[] = []
  let previous: ConnectionOutlinePoint | undefined
  for (const point of points) {
    const count = point[transport]
    const value = count !== null && count > 0 && point.total !== null ? transport === 'lora' ? count : point.total : null
    // El extremo conserva el escalón completo antes de interrumpir un transporte sin nodos.
    if (previous?.value != null && point.timestamp > previous.timestamp) outline.push({ timestamp: point.timestamp, value: previous.value })
    const current = { timestamp: point.timestamp, value }
    outline.push(current)
    previous = current
  }
  return outline
}

export function exclusiveConnectionCounts(nodes: readonly GatewayNodeState[]): ConnectionCounts {
  const ids = new Set<string>()
  let lora = 0
  let nbiot = 0
  for (const node of nodes) {
    if (ids.has(node.id) || node.online === null) return { ...unknownCounts }
    ids.add(node.id)
    if (!node.online) continue
    if (node.loraAvailable === true) lora++
    else if (node.loraAvailable === false && node.nbiotAvailable === true) nbiot++
    else return { ...unknownCounts }
  }
  return { lora, nbiot, total: lora + nbiot }
}

export function connectionHistoryInPeriod(points: readonly ConnectionPoint[], coverageEnd: number, period: HistoryInterval): ConnectionPoint[] {
  if (!points.length || !Number.isFinite(coverageEnd) || !Number.isFinite(period.start) || !Number.isFinite(period.end) || period.end <= period.start) return []
  const sorted = points.filter((point) => Number.isFinite(point.timestamp) && point.timestamp <= coverageEnd).sort((a, b) => a.timestamp - b.timestamp)
  const at = (timestamp: number): ConnectionPoint => {
    const point = timestamp <= coverageEnd ? sorted.findLast((entry) => entry.timestamp <= timestamp) : undefined
    return { ...(point ?? unknownCounts), timestamp }
  }
  const selected = sorted.filter((point) => point.timestamp > period.start && point.timestamp < period.end)
  if (period.end > coverageEnd && coverageEnd >= period.start) selected.push({ timestamp: coverageEnd + 1, ...unknownCounts })
  return [at(period.start), ...selected, at(period.end)].filter((point, index, all) => index === 0 || point.timestamp !== all[index - 1].timestamp)
}

export function availabilitySegments(intervals: readonly AvailabilityInterval[], period: HistoryInterval): AvailabilitySegment[] {
  if (!Number.isFinite(period.start) || !Number.isFinite(period.end) || period.end <= period.start) return []
  const valid = intervals.filter(({ startMs, endMs }) => Number.isFinite(startMs) && Number.isFinite(endMs) && endMs > startMs && endMs > period.start && startMs < period.end)
  const boundaries = [...new Set([period.start, period.end, ...valid.flatMap(({ startMs, endMs }) => [Math.max(period.start, startMs), Math.min(period.end, endMs)])])].sort((a, b) => a - b)
  const segments: AvailabilitySegment[] = []
  for (let index = 0; index < boundaries.length - 1; index++) {
    const startMs = boundaries[index]
    const endMs = boundaries[index + 1]
    const observations = valid.filter((interval) => interval.startMs <= startMs && interval.endMs >= endMs)
    const available = observations.length > 1 ? null : observations[0]?.available === true
    const state = available === true ? 'available' : available === false ? 'unavailable' : 'unknown'
    const previous = segments.at(-1)
    if (previous?.state === state) { previous.endMs = endMs; previous.range[1] = endMs }
    else segments.push({ startMs, endMs, available, state, range: [startMs, endMs] })
  }
  return segments
}

export type AvailabilityUptimeBar = { startMs: number; endMs: number; percentage: number | null; state: 'available' | 'interrupted' | 'unavailable' | 'unknown' }

export function availabilityUptimeBars(intervals: readonly AvailabilityInterval[], period: HistoryInterval): AvailabilityUptimeBar[] {
  const duration = period.end - period.start
  if (!Number.isFinite(period.start) || !Number.isFinite(period.end) || duration <= 0) return []
  const minute = 60000
  const hour = 60 * minute
  const day = 24 * hour
  const step = duration <= hour ? minute : duration <= day ? 15 * minute : duration <= 7 * day ? 6 * hour : duration <= 92 * day ? day : 7 * day
  const bars: AvailabilityUptimeBar[] = []
  for (let startMs = period.start; startMs < period.end; startMs += step) {
    const endMs = Math.min(startMs + step, period.end)
    const percentage = availabilityPercentage(intervals, startMs, endMs)
    const state = percentage === null ? 'unknown' : percentage === 100 ? 'available' : percentage === 0 ? 'unavailable' : 'interrupted'
    bars.push({ startMs, endMs, percentage, state })
  }
  return bars
}
