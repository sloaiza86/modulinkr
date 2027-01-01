export const recentPresets = ['now-1h', 'now-12h', 'now-24h', 'now-7d', 'now-30d'] as const
export const calendarPresets = ['today', 'yesterday', 'this-week', 'this-month', 'this-quarter', 'this-year'] as const
export type HistoryPreset = typeof recentPresets[number] | typeof calendarPresets[number]
export type HistoryInterval = { start: number; end: number }
export type HistoryPeriod = HistoryInterval & { preset: HistoryPreset }

export function historyMinute(reference: number) {
  return Math.floor(reference / 60000) * 60000
}

export function periodFromPreset(preset: HistoryPreset, reference: number): HistoryPeriod {
  const now = new Date(reference)
  const day = (offset = 0) => new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset).getTime()
  let start: number
  let end = reference
  switch (preset) {
    case 'now-1h': start = reference - 3600000; break
    case 'now-12h': start = reference - 12 * 3600000; break
    case 'now-24h': start = reference - 24 * 3600000; break
    case 'today': start = day(); break
    case 'yesterday': start = day(-1); end = day() - 1; break
    case 'this-week': start = day(1 - (now.getDay() || 7)); break
    case 'this-month': start = new Date(now.getFullYear(), now.getMonth(), 1).getTime(); break
    case 'this-quarter': start = new Date(now.getFullYear(), Math.floor(now.getMonth() / 3) * 3, 1).getTime(); break
    case 'this-year': start = new Date(now.getFullYear(), 0, 1).getTime(); break
    case 'now-7d': start = day(-6); break
    case 'now-30d': start = day(-29); break
  }
  return { preset, start, end }
}

