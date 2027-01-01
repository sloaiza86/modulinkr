import type { HistoryPoint } from './demo-reading-history.ts'
import type { SystemHost } from './system-status.ts'

// Los identificadores son los mismos que publica el catálogo de Datos históricos.
const channels = {
  gateway: { dutyCycle: -1, online: -4, cpu: -5, memory: -6, storage: -7, availability: -8, coverage: -12 },
  server: { cpu: -9, memory: -10, storage: -11, availability: -13, coverage: -14 },
} as const

export type EquipmentMetric = keyof typeof channels.gateway
export function equipmentChannel(host: SystemHost, metric: EquipmentMetric) {
  if (host === 'gateway') return channels.gateway[metric]
  if (metric === 'dutyCycle' || metric === 'online') return null
  return channels.server[metric]
}

export function isNodeCountChannel(channel: number) {
  return channel === -2 || channel === -3 || channel === channels.gateway.online
}

// Se deja margen para las series constantes sin introducir recuentos negativos.
export const nodeCountAxis = {
  allowDecimals: false,
  domain: ([low, high]: readonly [number, number]): [number, number] => [Math.max(0, low - 1), high + 1],
}

export function isEquipmentChannel(channel: number) {
  return isNodeCountChannel(channel) || Object.values(channels).some(group =>
    Object.values<number>(group).includes(channel))
}

// Se conserva la resolución de los porcentajes próximos al 100 % sin rebasar los límites.
export function equipmentPercentDomain([low, high]: readonly [number, number]): [number, number] {
  const margin = Math.min(1, Math.max(0.1, (high - low) / 10))
  return [Math.max(0, low - margin), Math.min(100, high + margin)]
}

export function trendPoints(points: readonly HistoryPoint[], end: number) {
  return points.map(({ timestamp, value }) => ({ hour: (timestamp - end) / 3600000, value }))
}
