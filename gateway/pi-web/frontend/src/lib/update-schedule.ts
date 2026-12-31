export type PackageTarget = { component: 'gateway' | 'server'; sha256: string; version: string }
export type Schedule = PackageTarget & {
  operation_id: string
  scheduled_at: number
  state: 'reserving' | 'scheduled' | 'cancelling' | 'cancelled' | 'executing' | 'accepted' | 'installed' | 'missed' | 'denied' | 'failed'
}

export function schedulePending(item?: Schedule | null) {
  return !!item && ['reserving', 'scheduled', 'cancelling', 'executing', 'accepted'].includes(item.state)
}

export function scheduledMinute(date: string, time: string, now: number) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !/^\d{2}:\d{2}$/.test(time)) return null
  const local = new Date(date + 'T' + time)
  const [year, month, day, hour, minute] = [...date.split('-'), ...time.split(':')].map(Number)
  // Una hora inexistente por el cambio de horario se normaliza al construir Date.
  if (local.getFullYear() !== year || local.getMonth() + 1 !== month || local.getDate() !== day ||
      local.getHours() !== hour || local.getMinutes() !== minute || local.getTime() <= now) return null
  return local.getTime() / 1000
}
