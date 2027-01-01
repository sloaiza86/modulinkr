import { demoReadingHistory } from './demo-reading-history.ts'
import { metricPoints } from './demo-metrics.ts'
import { connectionHistoryInPeriod, exclusiveConnectionCounts } from './gateway-history.ts'
import type { GatewayNodeState } from './gateway-history.ts'
import type { HistoryInterval } from './history-period.ts'

export type GatewayResourceId = 'cpu' | 'memory' | 'storage' | 'dutyCycle'
const factors = [0.8, 0.75, 0.72, 0.85, 0.9, 1.05, 1.2, 1.35, 1.1, 0.95, 0.9, 1.1, 1.25, 1.4, 1.2, 1.05, 0.85, 0.8, 0.9, 1.05, 1.2, 1.1, 0.95, 1.05, 1]

export function demoGatewayResourceHistory(id: GatewayResourceId | 'coverage', current: number | null, endMs: number, period: HistoryInterval) {
  const scale = id === 'coverage' ? 0 : id === 'storage' ? 0.06 : id === 'memory' ? 0.2 : 1
  const values = factors.map((factor) => current === null ? null : Math.round(Math.min(id === 'dutyCycle' ? Infinity : 100, Math.max(0, current * (1 + (factor - 1) * scale))) * 100) / 100)
  return demoReadingHistory(metricPoints(values), endMs, period)
}

export function demoGatewayConnectionHistory(nodes: readonly GatewayNodeState[], endMs: number, period: HistoryInterval) {
  const points = Array.from({ length: 25 }, (_, index) => {
    const hoursAgo = 24 - index
    const states = nodes.map((node, nodeIndex) => {
      if (hoursAgo === 0) return node
      if (hoursAgo >= 19 && hoursAgo <= 21 && nodeIndex === 0) return { ...node, online: false }
      if (hoursAgo >= 6 && hoursAgo <= 11 && node.nbiotAvailable) return { ...node, loraAvailable: false }
      return node
    })
    return { timestamp: endMs - hoursAgo * 3600000, ...exclusiveConnectionCounts(states) }
  })
  return connectionHistoryInPeriod(points, endMs, period)
}
