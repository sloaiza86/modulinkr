import type { MetricPoint } from './demo-metrics.ts'
import type { HistoryInterval } from './history-period.ts'

export type HistoryPoint = { timestamp: number; value: number | null }

export function demoReadingHistory(points: MetricPoint[], endMs: number, period: HistoryInterval): HistoryPoint[] {
  if (!points.length || period.start > period.end) return []
  const yearStart = new Date(new Date(endMs).getFullYear(), 0, 1).getTime()
  const coverageStart = Math.min(yearStart, endMs + Math.min(...points.map(({ hour }) => hour)) * 3600000)
  const oldest = Math.max(coverageStart, period.start)
  const latest = Math.min(endMs, period.end)
  const all: HistoryPoint[] = []
  const recent = new Map(points.map(({ hour, value }) => [hour, value]))
  const valueAt = (timestamp: number): number | null => {
    if (timestamp < coverageStart || timestamp > endMs) return null
    const hour = (timestamp - endMs) / 3600000
    const valueForHour = (index: number) => recent.has(index) ? recent.get(index)! : points[((index % points.length) + points.length) % points.length].value
    const lower = Math.floor(hour)
    const upper = Math.ceil(hour)
    const left = valueForHour(lower)
    const right = valueForHour(upper)
    if (left == null || right == null || !Number.isFinite(left) || !Number.isFinite(right)) return null
    return left + (right - left) * (hour - lower)
  }
  const firstHour = Math.ceil((oldest - endMs) / 3600000)
  const lastHour = Math.floor((latest - endMs) / 3600000)
  for (let hour = firstHour; hour <= lastHour; hour++) {
    const source = points[((hour % points.length) + points.length) % points.length]
    const value = recent.has(hour) ? recent.get(hour)! : source.value
    all.push({ timestamp: endMs + hour * 3600000, value })
  }
  if (period.end < coverageStart || period.start > endMs) return []
  if (!all.length || all[0].timestamp > period.start) all.unshift({ timestamp: period.start, value: valueAt(period.start) })
  if (all.at(-1)!.timestamp < period.end) all.push({ timestamp: period.end, value: valueAt(period.end) })
  return all
}
