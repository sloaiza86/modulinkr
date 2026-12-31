import type { HistoryInterval } from './history-period.ts'

// Recharts calcula las coordenadas incluso cuando la cuadrícula vertical está oculta.
export const horizontalGrid = { vertical: false, verticalCoordinatesGenerator: (): number[] => [] } as const

export function historyTicks(period: HistoryInterval, width: number): number[] {
  const { start, end } = period
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return []
  const count = Math.max(2, Math.min(8, Math.floor(width / 100)))
  const duration = end - start
  const ticks: number[] = []
  const cursor = new Date(start)
  if (duration <= 2 * 86400000) {
    const minutes = [1, 5, 15, 30, 60, 120, 180, 240, 360, 720, 1440].find((step) => step * 60000 >= duration / count) ?? 1440
    cursor.setSeconds(0, 0)
    cursor.setMinutes(0)
    cursor.setHours(0)
    const anchor = +cursor
    const first = anchor + Math.ceil((start - anchor) / (minutes * 60000)) * minutes * 60000
    for (let tick = first; tick <= end; tick += minutes * 60000) ticks.push(tick)
  } else if (duration <= 60 * 86400000) {
    let days = [1, 2, 7, 14, 30].find((step) => step * 86400000 >= duration / count) ?? 30
    cursor.setHours(0, 0, 0, 0)
    if (+cursor < start) cursor.setDate(cursor.getDate() + 1)
    const following = new Date(cursor)
    following.setDate(following.getDate() + days)
    if (+following > end) days = Math.max(1, Math.floor(duration / count / 86400000))
    for (; +cursor <= end; cursor.setDate(cursor.getDate() + days)) ticks.push(+cursor)
  } else {
    const months = [1, 2, 3, 6, 12].find((step) => step * 30 * 86400000 >= duration / count) ?? 12
    cursor.setDate(1)
    cursor.setHours(0, 0, 0, 0)
    if (+cursor < start) cursor.setMonth(cursor.getMonth() + 1)
    for (; +cursor <= end; cursor.setMonth(cursor.getMonth() + months)) ticks.push(+cursor)
  }
  return ticks
}
