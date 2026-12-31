import messages from '../locales/messages.catalog.ts'
import copy from '../review/admin-copy.catalog.ts'
import t from '../locales/server-status.catalog.ts'
import { usesSingular } from './locale.ts'
import { elapsedAgo, elapsedDuration } from './elapsed-time.ts'
import { formatMeasurement, measurementLocale } from './measurement.ts'
import { availabilityCritical, coverageCritical, availabilityLevel, onlineLevel, resourceLevel, type ResourceMetric } from './metric-levels.ts'
import { coreServices, type ServerStatus, type ServiceKey } from './server-status.ts'
import type { LiveMetrics, ObservationPeriod, ServiceEntry, SystemHost, GatewayService } from './system-status.ts'

const network = messages.network
const number = new Intl.NumberFormat(measurementLocale, { maximumFractionDigits: 2 })
const threshold = new Intl.NumberFormat(measurementLocale, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export const noData = messages.bench.noData
export const percent = (value: number) => formatMeasurement(number.format(value), '%')
export const megabytes = (bytes: number | null) => bytes == null ? noData : formatMeasurement(number.format(bytes / 1e6), 'MB')
export const duration = (seconds: number | null) => elapsedDuration(seconds ?? undefined) ?? noData
export const availabilityMinimum = 97

function resourceDetails(id: ResourceMetric, maximum: number, metrics: LiveMetrics) {
  if (id === 'dutyCycle') return network.metricFacts.duty.replace('{limit}', percent(maximum))
  if (id === 'cpu') return metrics.cpuCores != null
    ? network.metricFacts.cores.replace('{count}', number.format(metrics.cpuCores)) : undefined
  const usage = id === 'memory' ? metrics.memoryUsage : metrics.storageUsage
  return usage ? network.metricFacts.capacity.replace('{used}', number.format(usage.used / 1e9)).replace('{total}', number.format(usage.total / 1e9)) : undefined
}

export function resourceReading(id: ResourceMetric, metrics: LiveMetrics) {
  const maximum = id === 'dutyCycle' ? 10 : 100
  const level = resourceLevel(id, metrics[id])
  const value = level === 'unknown' ? null : metrics[id] ?? null
  return {
    id, maximum, level, value, label: id === 'dutyCycle' ? network.nodeDetail.dutyCycle : network[id],
    details: resourceDetails(id, maximum, metrics),
    display: value === null ? noData : percent(value),
    description: value === null ? network.metricNoData : id === 'dutyCycle'
      ? network.dutyScaleDescription.replace('{value}', percent(value)).replace('{limit}', percent(maximum))
      : network.metricCurrentValue.replace('{value}', percent(value)),
  }
}

export function availabilityReading(host: SystemHost, metrics: LiveMetrics) {
  const value = metrics.availability ?? null
  return {
    id: 'availability' as const, label: host === 'gateway' ? copy.system.availability : network.availability.replace('{hours}', '24'),
    value, maximum: 100, level: availabilityLevel(value),
    details: network.metricFacts.availability.replace('{value}', formatMeasurement(threshold.format(availabilityCritical), '%')),
    display: value === null ? noData : percent(value),
    description: value === null ? network.metricNoData : network.availabilityDescription
      .replace('{percentage}', percent(value)).replace('{hours}', '24')
      .replace('{minimum}', percent(availabilityMinimum)).replace('{maximum}', percent(100)),
  }
}

export function onlineReading(nodes: readonly { online: boolean | null }[], known: boolean) {
  const online = nodes.filter(node => node.online).length, total = nodes.length
  const confirmed = known && nodes.every(node => node.online !== null)
  const display = confirmed ? network.onlineCount.replace('{online}', String(online)).replace('{total}', String(total)) : noData
  const level = confirmed ? onlineLevel(online, total) : 'unknown'
  const value = level === 'unknown' ? null : online / total * 100
  return {
    id: 'online' as const, label: network.onlineNodes, value, maximum: 100, level, display,
    details: value === null ? undefined : network.metricFacts.nodesOffline.replace('{count}', number.format(total - online)),
    description: value === null ? confirmed ? network.noConfiguredNodes : network.metricNoData
      : network.onlineGaugeDescription.replace('{count}', display).replace('{percentage}', percent(value)),
  }
}

export function databaseFacts(status: ServerStatus) {
  return [
    { key: 'size', label: t.dbSize, value: megabytes(status.size) },
    { key: 'saved', label: t.saved, value: elapsedAgo(status.savedSeconds) ?? noData },
  ]
}

export function coverageReading({ coverage, unobserved }: ObservationPeriod) {
  const gap = unobserved !== null && unobserved > 0
  const level = coverage === null ? 'unknown' : coverage < coverageCritical ? 'critical'
    : gap || coverage < 100 ? 'warning' : 'normal'
  // El redondeo no debe situar el porcentaje en la franja siguiente.
  const limit = level === 'critical' ? coverageCritical : 100
  const display = coverage === null ? noData
    : level !== 'normal' && percent(coverage) === percent(limit) ? t.below.replace('{value}', percent(limit)) : percent(coverage)
  return {
    id: 'coverage' as const, label: t.coverage, value: coverage, maximum: 100, level,
    display, details: gap ? t.gapDuration.replace('{duration}', duration(unobserved)) : network.history24h,
    description: coverage === null ? network.metricNoData : network.metricCurrentValue.replace('{value}', display),
  } as const
}

export function periodFacts(period: ObservationPeriod) {
  const { label, display, level } = coverageReading(period)
  return [
    { key: 'coverage', label, value: display, level, stateLabel: network.metricLevels[level] },
    { key: 'unobserved', label: t.unobserved, value: duration(period.unobserved) },
  ]
}

export const serviceVariant = { up: 'success', down: 'destructive', disabled: 'secondary', unknown: 'outline' } as const
export type EquipmentService = ServiceEntry<ServiceKey | GatewayService>
export function serviceName(key: EquipmentService[0]) {
  return key === 'web' || key === 'communications' ? copy.system[key] : t[key]
}

const groupedStates = {
  down: { one: t.serviceDown, other: t.servicesDown },
  disabled: { one: t.serviceDisabled, other: t.servicesDisabled },
  unknown: { one: t.serviceUnknown, other: t.servicesUnknown },
}

export function serviceSummary(services: EquipmentService[]) {
  // La desactivación de un servicio principal sí afecta a la disponibilidad del Servidor.
  const active = services.filter(([key, state]) => state !== 'disabled' || coreServices.some(id => id === key))
  if (!active.length) return [{ state: 'unknown' as const, value: t.unknown }]
  const issues = (['down', 'disabled', 'unknown'] as const).flatMap(state => {
    const count = active.filter(([, value]) => value === state).length
    if (!count) return []
    const label = groupedStates[state][usesSingular(count) ? 'one' : 'other']
    return [{ state, value: label.replace('{count}', number.format(count)) }]
  })
  return issues.length ? issues : [{ state: 'up' as const, value: t.operational }]
}
