import { measurementLocale, formatMeasurement } from './measurement.ts'
import type { CatalogAction, ControlValue } from './control-api'
import messages from '@/locales/messages.catalog.ts'

export function liveControlValue(action: CatalogAction, value: ControlValue | null): string {
  if (value === null) return messages.bench.noData
  const t = messages.network
  if (typeof value === 'boolean') return value ? t.on : t.off
  if (Array.isArray(value)) return value.map((bit, index) => `${action.labels[index] || messages.liveControls.outputIndex.replace('{index}', String(index + 1))}: ${bit ? t.on : t.off}`).join(', ')
  return action.options.find((option) => option.value === value)?.label ?? formatMeasurement(new Intl.NumberFormat(measurementLocale, { maximumFractionDigits: 6 }).format(value), action.unit)
}
