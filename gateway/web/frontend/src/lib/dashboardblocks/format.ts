import { localizedDateFormat } from '../locale.ts'
import { localizedPercentText, measurementLocale } from '../measurement.ts'

const MINUS = '−'

const cache = new Map<string, Intl.NumberFormat>()

function numberFormat(options: Intl.NumberFormatOptions) {
  const key = JSON.stringify(options)
  let format = cache.get(key)
  if (!format) {
    format = new Intl.NumberFormat(measurementLocale, options)
    cache.set(key, format)
  }
  return format
}

interface FormatOptions {
  /** @default 1 */
  maximumFractionDigits?: number
  /** @default 0 */
  minimumFractionDigits?: number
}

function formatNumber(value: number, options: FormatOptions = {}) {
  return numberFormat({ maximumFractionDigits: 1, ...options }).format(value)
}

function formatCompact(value: number) {
  return numberFormat({ maximumFractionDigits: 1, notation: 'compact' }).format(value)
}

interface CurrencyOptions extends FormatOptions {
  /** Formato monetario abreviado. */
  compact?: boolean
  /** @default 'USD' */
  currency?: string
}

/** Importes sin decimales salvo indicación explícita; el formato abreviado conserva uno. */
function formatCurrency(value: number, options: CurrencyOptions = {}) {
  const { compact = false, currency = 'USD', ...digits } = options
  return numberFormat({
    currency,
    maximumFractionDigits: compact ? 1 : 0,
    ...(compact ? { minimumFractionDigits: 0, notation: 'compact' } : {}),
    style: 'currency',
    ...digits,
  }).format(value)
}

/** Recibe una proporción: `0.125` equivale al 12,5 %. */
function formatPercent(ratio: number, options: FormatOptions = {}) {
  return localizedPercentText(numberFormat({ maximumFractionDigits: 1, style: 'percent', ...options }).format(ratio))
}

/** Diferencia con signo, incluido el signo menos tipográfico. */
function formatSigned(value: number, format: (value: number) => string = formatNumber) {
  if (value === 0) return format(0)
  return `${value > 0 ? '+' : MINUS}${format(Math.abs(value))}`
}

/** Puntos porcentuales. */
function formatPoints(value: number, options: FormatOptions = {}) {
  const text = formatNumber(value, options)
  return `${text} ${Math.abs(value) === 1 ? 'pt' : 'pts'}`
}

const dayFormatter = localizedDateFormat({
  day: 'numeric',
  month: 'short',
  timeZone: 'UTC',
})

const yearFormatter = localizedDateFormat({
  day: 'numeric',
  month: 'short',
  timeZone: 'UTC',
  year: 'numeric',
})

/** Intervalos de fechas interpretados en UTC. */
function formatDateRange({ end, start }: { end: Date; start: Date }) {
  if (start.getUTCFullYear() !== end.getUTCFullYear()) {
    return `${yearFormatter.format(start)} – ${yearFormatter.format(end)}`
  }
  const first = dayFormatter.format(start)
  if (start.getUTCMonth() !== end.getUTCMonth()) {
    return `${first} – ${dayFormatter.format(end)}`
  }
  if (start.getUTCDate() !== end.getUTCDate()) return `${first} – ${end.getUTCDate()}`
  return first
}

/** Une las partes presentes con un punto medio. */
function joinDetails(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(' · ')
}

export {
  formatCompact,
  formatCurrency,
  formatDateRange,
  formatNumber,
  formatPercent,
  formatPoints,
  formatSigned,
  joinDetails,
}

export type { CurrencyOptions, FormatOptions }
