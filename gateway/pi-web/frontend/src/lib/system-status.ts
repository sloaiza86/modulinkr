export const systemStatusPath = '/api/sistema/estado'
export const systemRefreshMs = 5000

export type SystemHost = 'gateway' | 'server'
export type ServiceState = 'up' | 'down' | 'disabled' | 'unknown'
export type GatewayService = 'web' | 'communications' | 'bacnet'
export type ServiceEntry<Key extends string = string> = [Key, ServiceState]
export type ObservationPeriod = { coverage: number | null; unobserved: number | null }
export type LiveMetrics = {
  dutyCycle: number | null; storage: number | null; cpu?: number | null; memory?: number | null; availability?: number | null
  cpuCores?: number | null; loadAverage?: number | null
  memoryUsage?: { used: number; total: number } | null; storageUsage?: { used: number; total: number } | null
}
export type GatewayStatus = ObservationPeriod & {
  metrics: LiveMetrics
  services: ServiceEntry<GatewayService>[]
  buffer: Record<string, unknown>
}

export const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
export const magnitude = (value: unknown) => typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null
export function percentage(value: unknown) {
  const valid = magnitude(value)
  return valid !== null && valid <= 100 ? valid : null
}
function usage(rawUsed: unknown, rawTotal: unknown) {
  const used = magnitude(rawUsed), total = magnitude(rawTotal)
  return used !== null && total && used <= total ? { used, total } : null
}

export function systemObservation(system: unknown, fallbackTime?: number) {
  const snapshot = record(system), time = magnitude(snapshot.now) ?? fallbackTime
  const fresh = (at: unknown) => time !== undefined && magnitude(at) !== null && time >= Number(at) && time - Number(at) <= 90
  const local = record(snapshot.local), cloud = record(snapshot.cloud)
  const reachable = fresh(cloud.checked_at) && typeof cloud.connected === 'boolean' ? cloud.connected : null
  const localCurrent = local.current === true && (local.measured_at === undefined || fresh(local.measured_at))
    && (local.checked_at === undefined || fresh(local.checked_at))
  const cloudCurrent = cloud.current === true && fresh(cloud.measured_at) && (cloud.checked_at === undefined ? cloud.connected !== false : reachable === true)
  return { local, cloud, time, fresh, reachable, localCurrent, cloudCurrent }
}

export function resourceMetrics(raw: Record<string, unknown> | null, disk: Record<string, unknown> | null): LiveMetrics {
  const storageUsage = usage(disk?.used, disk?.total)
  const memoryUsage = usage(raw?.memory_used, raw?.memory_total)
  const cores = magnitude(raw?.cpu_cores)
  return {
    storage: storageUsage ? 100 * storageUsage.used / storageUsage.total : percentage(disk?.percent),
    ...(storageUsage && { storageUsage }),
    dutyCycle: null,
    ...(raw && {
      cpu: percentage(raw.cpu_pct), cpuCores: cores && Number.isInteger(cores) ? cores : null,
      loadAverage: magnitude(raw.load_avg_1m),
      memory: memoryUsage && 100 * memoryUsage.used / memoryUsage.total, memoryUsage,
    }),
  }
}

export function gatewayStatus(system: unknown, fallbackTime?: number): GatewayStatus {
  const { local, cloud, fresh, localCurrent, cloudCurrent } = systemObservation(system, fallbackTime)
  const raw = record(local.resources), disk = record(local.disk)
  // Una lectura de CPU puede seguir vigente aunque la cola local no se haya podido consultar.
  const metrics = resourceMetrics(fresh(raw.measured_at) ? raw : null,
    localCurrent && disk.current !== false && (disk.checked_at === undefined || fresh(disk.checked_at)) ? disk : null)
  const availability = record(cloud.node_availability)
  const nodePercentage = cloudCurrent ? percentage(availability.percentage) : null
  if (Object.keys(availability).length) metrics.availability = nodePercentage
  const period = magnitude(availability.periodSeconds), covered = magnitude(availability.coveredSeconds)
  // La suma de los intervalos puede superar la ventana por redondeo de coma flotante.
  const observed = nodePercentage !== null && period && covered !== null && covered <= period + 0.00001
  const states = record(local.services)
  const service = (key: GatewayService): ServiceEntry<GatewayService> => [
    key, !localCurrent || typeof states[key] !== 'boolean' ? 'unknown' : states[key] ? 'up' : 'down',
  ]
  const services = [service('web'), service('communications')]
  if (Object.hasOwn(states, 'bacnet')) {
    const value = states.bacnet
    services.push(['bacnet', localCurrent && (value === 'up' || value === 'down' || value === 'disabled') ? value : 'unknown'])
  }
  return {
    metrics, services,
    coverage: observed ? Math.min(100, 100 * covered / period) : null,
    unobserved: observed ? Math.max(0, Math.round(period - covered)) : null,
    buffer: localCurrent ? record(local.buffer) : {},
  }
}
