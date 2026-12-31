import { magnitude, percentage, record, resourceMetrics, systemObservation } from './system-status.ts'
import type { LiveMetrics, ObservationPeriod, ServiceEntry } from './system-status.ts'

export const coreServices = ['api', 'database', 'mqtt', 'consumer'] as const
export const serviceGroups = {
  coreServices,
  otherServices: ['monitor', 'proxy', 'identity', 'authority', 'alarms', 'certificates', 'updates', 'operations'],
  scheduledTasks: ['mqtt_policy', 'consumer_identity', 'certificate_inventory'],
  integrations: ['external_mqtt', 'external_mcp', 'external_database'],
} as const
const services = Object.values(serviceGroups).flat()
export type ServiceKey = typeof services[number]
export type ServerStatus = ObservationPeriod & {
  connected: boolean | null
  metrics: LiveMetrics
  available: number | null
  unavailable: number | null
  size: number | null
  savedSeconds?: number
  services: ServiceEntry<ServiceKey>[]
}

export function serverStatus(system: unknown): ServerStatus {
  const { cloud, time, fresh, reachable, cloudCurrent } = systemObservation(system)
  const current = reachable && cloudCurrent
  const raw = record(cloud.resources), disk = record(cloud.disk), observed = record(cloud.server_availability)
  const resources = current && fresh(raw.measured_at) ? raw : {}
  const monitorCurrent = reachable && fresh(observed.measured_at)
  const availability = monitorCurrent ? observed : {}
  const metrics = resourceMetrics(resources, current && fresh(disk.checked_at) && disk.current !== false ? disk : null)
  const coverage = percentage(availability.coverage)
  const states = record(cloud.services), consumer = record(cloud.consumer), saved = magnitude(consumer.last_saved)
  const consumerCurrent = current && cloud.consumer_current === true && (consumer.checked_at === undefined || fresh(consumer.checked_at))
  return {
    connected: reachable, size: current ? magnitude(cloud.size) : null,
    savedSeconds: consumerCurrent && saved && time && time >= saved ? time - saved : undefined,
    coverage, unobserved: magnitude(availability.unknown_seconds),
    available: coverage ? magnitude(availability.available_seconds) : null,
    unavailable: coverage ? magnitude(availability.unavailable_seconds) : null,
    metrics: { ...metrics, availability: coverage ? percentage(availability.percentage) : null },
    services: services.filter((id, i) => i < coreServices.length || Object.hasOwn(states, id)).map(id => {
      const value = states[id]
      return [id, monitorCurrent && (value === 'up' || value === 'down' || value === 'disabled') ? value : 'unknown']
    }),
  }
}

export const demoServer: ServerStatus = {
  connected: true, coverage: 99.95, unobserved: 43, available: 86297, unavailable: 60, size: 34.2e6, savedSeconds: 12,
  metrics: { cpu: 16, cpuCores: 4, memory: 42, storage: 28, availability: 99.93, dutyCycle: null,
    memoryUsage: { used: 3.36e9, total: 8e9 }, storageUsage: { used: 44.8e9, total: 160e9 } },
  services: [['api','up'],['database','up'],['mqtt','up'],['consumer','up'],['monitor','up'],['proxy','up'],
    ['identity','up'],['authority','up'],['alarms','up'],['mqtt_policy','up'],['certificates','up'],
    ['consumer_identity','up'],['certificate_inventory','up'],['updates','up'],['operations','up'],['external_mqtt','disabled'],['external_mcp','disabled'],['external_database','disabled']],
}
