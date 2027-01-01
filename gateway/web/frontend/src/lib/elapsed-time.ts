import { activeLocale, usesSingular } from './locale.ts'
import { intervalToDuration } from 'date-fns'
import messages from '../locales/messages.catalog.ts'

const t = messages.network
const number = new Intl.NumberFormat(activeLocale, { maximumFractionDigits: 0 })

export function elapsedDuration(seconds: number | undefined, reference = Date.now()): string | null {
  if (seconds === undefined || !Number.isFinite(seconds) || seconds < 0 || !Number.isFinite(reference)) return null
  const start = new Date(reference - Math.floor(seconds) * 1000), end = new Date(reference)
  if (!Number.isFinite(+start) || !Number.isFinite(+end)) return null
  const duration = intervalToDuration({ start, end })
  const values = { years: duration.years ?? 0, months: duration.months ?? 0, weeks: Math.floor((duration.days ?? 0) / 7), days: (duration.days ?? 0) % 7, hours: duration.hours ?? 0, minutes: duration.minutes ?? 0, seconds: duration.seconds ?? 0 }
  const parts = Object.entries(values).filter(([, value]) => value > 0).slice(0, 2).map(([unit, value]) => `${number.format(value)} ${t.elapsedUnits[unit as keyof typeof values][usesSingular(value) ? 0 : 1]}`)
  return parts.length ? parts.join(' ') : `0 ${t.elapsedUnits.seconds[1]}`
}

export function elapsedAgo(seconds: number | undefined, reference = Date.now()): string | null {
  const duration = elapsedDuration(seconds, reference)
  return duration === null ? null : t.elapsedAgo.replace('{duration}', duration)
}

export function approximateExecutionAgo(seconds: number | undefined): string | null {
  if (seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return null
  const unit = seconds >= 86400 ? 'days' : seconds >= 3600 ? 'hours' : 'minutes'
  const scale = unit === 'days' ? 86400 : unit === 'hours' ? 3600 : 60
  const value = Math.max(1,Math.floor(seconds/scale))
  const duration = `${number.format(value)} ${t.elapsedUnits[unit][usesSingular(value) ? 0 : 1]}`
  return t.elapsedAgo.replace('{duration}', seconds < 60 ? t.elapsedLessThan.replace('{duration}',duration) : duration)
}
