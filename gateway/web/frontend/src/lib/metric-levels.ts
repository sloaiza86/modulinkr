export type MetricLevel = 'normal' | 'warning' | 'critical' | 'unknown'
export type ResourceMetric = 'cpu' | 'memory' | 'storage' | 'dutyCycle'

export const resourceThresholds: Record<ResourceMetric, { warning: number; critical: number }> = {
  cpu: { warning: 80, critical: 95 },
  memory: { warning: 80, critical: 90 },
  storage: { warning: 80, critical: 95 },
  dutyCycle: { warning: 8, critical: 9.5 },
}

function isPercentage(value: number | null | undefined): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100
}

export function resourceLevel(metric: ResourceMetric, value: number | null | undefined): MetricLevel {
  if (!isPercentage(value)) return 'unknown'
  const { warning, critical } = resourceThresholds[metric]
  return value >= critical ? 'critical' : value >= warning ? 'warning' : 'normal'
}

export function onlineLevel(online: number | null | undefined, total: number | null | undefined): MetricLevel {
  if (online == null || total == null || !Number.isInteger(online) || !Number.isInteger(total) || total <= 0 || online < 0 || online > total) return 'unknown'
  return online === total ? 'normal' : online === 0 ? 'critical' : 'warning'
}

export const coverageCritical = 99
export const availabilityObjective = 99.9
export const availabilityCritical = 99.5

export function availabilityLevel(value: number | null | undefined): MetricLevel {
  if (!isPercentage(value)) return 'unknown'
  if (value < availabilityCritical) return 'critical'
  return value < availabilityObjective ? 'warning' : 'normal'
}
