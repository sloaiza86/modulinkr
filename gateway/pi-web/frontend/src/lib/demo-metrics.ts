import type { GatewayStatus, LiveMetrics } from './system-status.ts'
import { availabilityPercentage } from './availability.ts'
import type { AvailabilityInterval } from './availability.ts'

export type MetricPoint = { hour: number; value: number | null }

export const metricPoints = (values: (number | null)[]): MetricPoint[] => values.map((value, index) => ({ hour: index - values.length + 1, value }))

export const gatewayMetrics = [
  { id: 'cpu' as const, value: 12, maximum: 100 },
  { id: 'memory' as const, value: 38, maximum: 100 },
  { id: 'storage' as const, value: 28, maximum: 100 },
  { id: 'dutyCycle' as const, value: 1.2, maximum: 10 },
]

const hourMs = 60 * 60 * 1000
const availabilityWindowHours = 24
const availabilityEndMs = Date.now()

export function getDemoGatewayAvailability(variedLevels = false) {
  const at = (hoursAgo: number) => availabilityEndMs - hoursAgo * hourMs
  const outageStartMs = at(3)
  const outageEndMs = outageStartMs + (variedLevels ? 75 : 180) * 1000
  const intervals: AvailabilityInterval[] = [
    { startMs: at(48), endMs: at(26), available: true },
    { startMs: at(26), endMs: at(25), available: false },
    { startMs: at(25), endMs: outageStartMs, available: true },
    { startMs: outageStartMs, endMs: outageEndMs, available: false },
    { startMs: outageEndMs, endMs: availabilityEndMs, available: true },
  ]
  const startMs = at(availabilityWindowHours)
  return { windowHours: availabilityWindowHours, startMs, endMs: availabilityEndMs, intervals, percentage: availabilityPercentage(intervals, startMs, availabilityEndMs) }
}

export function getDemoGatewayMetrics(variedLevels = false) {
  const trialValues = { cpu: 64, memory: 85, storage: 97, dutyCycle: null }
  return {
    resources: gatewayMetrics.map((metric) => ({ ...metric, value: variedLevels ? trialValues[metric.id] : metric.value })),
    availability: getDemoGatewayAvailability(variedLevels),
  }
}

export function demoGatewayMetrics(variedLevels = false): LiveMetrics {
  const { resources, availability } = getDemoGatewayMetrics(variedLevels)
  const metrics = Object.fromEntries(resources.map(({ id, value }) => [id, value]))
  return {
    storage: null, dutyCycle: null, ...metrics, cpuCores: 4, availability: availability.percentage,
    memoryUsage: metrics.memory === null ? null : { used: metrics.memory * 2e7, total: 2e9 },
    storageUsage: metrics.storage === null ? null : { used: metrics.storage * 32e7, total: 32e9 },
  }
}

export const demoGateway: GatewayStatus = {
  services: [['web', 'up'], ['communications', 'up'], ['bacnet', 'disabled']], coverage: 100, unobserved: 0,
  metrics: demoGatewayMetrics(),
  buffer: { pending: 18, total: 248, capacity: 1000, published: 230, dropped: 0, size: 2.4e6 },
}

export const nodeMetrics = {
  node: {
    temperature: [22.3, 22.1, 21.9, 21.6, 21.4, 21.3, 21.7, 22.2, 23, 23.5, 24.2, 24.8, 25.1, 25.5, 25.2, 24.7, 24.3, 23.9, 23.5, 23.8, 24.1, 24.3, 24.5, 24.4, 24.6],
    humidity: [53, 54, 55, 57, 58, 59, 57, 55, 53, 51, 49, 47, 46, 44, 45, 46, 47, 49, 50, 51, 50, 49, 48, 49, 48],
    pressure: [1015.2, 1015.1, 1014.9, 1014.8, 1014.6, 1014.5, 1014.3, 1014.1, 1013.9, 1013.7, 1013.5, 1013.3, 1013.1, 1012.9, 1012.8, 1012.9, 1013, 1013.1, 1013.2, 1013.3, 1013.4, 1013.5, 1013.4, 1013.3, 1013.4],
    illuminance: [280, 245, 210, 185, 160, 145, 150, 170, 220, 290, 360, 420, 465, 490, 470, 445, 420, 395, 365, 340, 350, 365, 375, 385, 380],
    co2: [510, 495, 480, 465, 450, 445, 460, 490, 550, 620, 690, 735, 760, 745, 710, 675, 640, 600, 570, 555, 565, 585, 605, 630, 620],
  },
  supernode: {
    temperature: [20.8, 20.6, 20.3, 20.1, 20, 20.2, 20.5, 21, 21.7, 22.2, 22.8, 23.3, 23.7, 24, 23.8, 23.5, 23.2, 22.9, 22.5, 22.6, 22.8, 22.9, 23, 23.2, 23.1],
    humidity: [61, 62, 63, 64, 65, 64, 63, 62, 60, 58, 57, 55, 54, 52, 53, 54, 55, 57, 58, 59, 58, 57, 56, 55, 56],
  },
}

export function getDemoNodeReadings(kind: 'node' | 'supernode', missingHumidity = false) {
  const readings = [
    { id: 'temperature' as const, unit: '°C', values: nodeMetrics[kind].temperature },
    { id: 'humidity' as const, unit: '%', values: nodeMetrics[kind].humidity },
    ...(kind === 'node' ? [
      { id: 'pressure' as const, unit: 'hPa', values: nodeMetrics.node.pressure },
      { id: 'illuminance' as const, unit: 'lx', values: nodeMetrics.node.illuminance },
      { id: 'co2' as const, unit: 'ppm', values: nodeMetrics.node.co2 },
    ] : []),
  ]
  return readings.map(({ values, ...reading }) => ({
    ...reading,
    points: metricPoints(values.map((value, index) => missingHumidity && reading.id === 'humidity' && index === values.length - 1 ? null : value)),
  }))
}

export type HistoryCatalogStatus = 'loading' | 'error' | 'ready'
export type DemoNodeReading = { id: string; label?: string; unit: string; points: MetricPoint[]; live?: boolean; value?: number | null; channelId?: number | null; bucketSeconds?: number; historyCatalogStatus?: HistoryCatalogStatus }

export function readingAvailability(readings: readonly { points: readonly MetricPoint[] }[]) {
  return { total: readings.length, available: readings.filter((reading) => Number.isFinite(reading.points.at(-1)?.value)).length }
}
