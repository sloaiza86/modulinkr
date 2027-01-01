import { useCallback, useEffect, useMemo, useRef } from 'react'
import { useLiveNetwork } from '@/hooks/use-live-network'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import { liveNetwork, getPreviewHistoryBatch, historySeries, apiGet, SessionExpired } from '@/lib/network-api'
import type { LiveEquipment } from '@/lib/network-api'
import { trackActivity } from '@/lib/login-api'
import { availabilityReading, coverageReading, databaseFacts, noData, onlineReading, resourceReading, serviceSummary } from '@/lib/system-readings'
import { equipmentChannel, type EquipmentMetric } from '@/lib/equipment-history'
import type { HistoryInterval } from '@/lib/history-period'
import type { SystemHost } from '@/lib/system-status'
import type { HistoryPoint } from '@/lib/demo-reading-history'
import type { AvailabilityUptimeBar } from '@/lib/gateway-history'
import { periodFromPreset } from '@/lib/history-period'
import { elapsedAgo } from '@/lib/elapsed-time'
import messages from '@/locales/messages.catalog'
import labels from '@/locales/server-status.catalog'

const resources = ['cpu', 'memory', 'storage'] as const
const hosts = ['gateway', 'server'] as const

export function useNetwork(enabled: boolean) {
  const {data, error, catalog, catalogStatus, systemReady, refresh, refreshSystemStatus} = useLiveNetwork(enabled)
  useEffect(() => trackActivity(), [])
  return useMemo(() => {
    const network = data ?? liveNetwork(null, null, null, null, noData, 'loading')
    const [gateway, ...nodes] = network.equipment
    const equipment = hosts.map(host => {
      const current = network[host]
      const services = serviceSummary(current.services)
      const indicators = [
        ...resources.map(id => resourceReading(id, current.metrics)),
        ...(host === 'gateway'
          ? [resourceReading('dutyCycle', current.metrics), onlineReading(nodes, network.known)]
          : []),
        availabilityReading(host, current.metrics),
        coverageReading(current),
      ]
      return {
        host, indicators, services,
        name: host === 'gateway' ? gateway.name : labels.server,
        online: host === 'gateway' ? gateway.online : network.server.connected,
        technologies: host === 'gateway' ? gateway.technologies : [],
      }
    })
    return {
      status: { gateway: network.gateway, server: network.server }, known: network.known,
      observation: network.observation, refresh, refreshSystemStatus, equipment, nodes, gateway, catalog, catalogStatus, storage: databaseFacts(network.server),
      error, systemReady, ready: Boolean(data), stale: Boolean(network.stale),
      empty: network.confirmedEmpty, deployment: network.deployment, reference: network.generatedAt,
    }
  }, [data, error, catalog, catalogStatus, systemReady, refresh, refreshSystemStatus])
}

export function nodeTimes(node: LiveEquipment, time: number) {
  return [node.lastReadingSeconds, node.lastSeenSeconds].map(age => elapsedAgo(age, time) ?? noData)
}

export function linkState(connected: boolean | null) {
  return connected === null ? noData : connected ? messages.network.statusConnected : messages.network.statusOffline
}

function propagateSessionError(reason: unknown, signal: AbortSignal): never {
  if (!signal.aborted && reason instanceof SessionExpired) location.assign('/login')
  throw reason
}

export function useIndicatorTrend(host: SystemHost, metric: EquipmentMetric, reference: number, deployment: string, enabled: boolean) {
  const channel = equipmentChannel(host, metric)
  const clock = useRef(reference)
  useEffect(() => { clock.current = reference }, [reference])
  const load = useCallback(async (_: string, signal: AbortSignal) => {
    if (channel === null) throw new Error('unknown_indicator_channel')
    const period = periodFromPreset('now-24h', clock.current)
    try {
      const response = await getPreviewHistoryBatch([channel], period, signal)
      return historySeries(response, channel).points.map(({ timestamp, value }) =>
        ({ timestamp, value, h: (timestamp - period.end) / 3600000 }))
    } catch (reason) { return propagateSessionError(reason, signal) }
  }, [channel])
  return useGatewayResource(enabled && channel !== null ? deployment + ':' + channel : null, 30000, load, { visibleOnly: true })
}

type Samples = {
  points?: HistoryPoint[]
  bars?: (AvailabilityUptimeBar & { coverage?: number | null })[]
  percentage?: number | null
  coverage?: number | null
}

// El Servidor y el Gateway comparten la ruta de histórico. El parámetro equipo identifica al Servidor.
export function useIndicatorHistory(host: SystemHost, metric: EquipmentMetric, period: HistoryInterval, open: boolean) {
  const aggregate = metric === 'availability' || metric === 'coverage'
  const query = new URLSearchParams({ desde: new Date(period.start).toISOString(), hasta: new Date(period.end).toISOString() })
  if (host === 'server') query.set('equipo', 'cloud')
  if (!aggregate) query.set('metrica', metric)
  const path = '/api/datos/gateway/' + (aggregate ? 'disponibilidad' : 'recursos') + '?' + query
  const load = useCallback(async (url: string, signal: AbortSignal) => {
    try {
      const data = await apiGet(url, signal) as Samples
      if (!Array.isArray(aggregate ? data.bars : data.points)) throw new Error('invalid_equipment_history')
      return data
    } catch (reason) { return propagateSessionError(reason, signal) }
  }, [aggregate])
  const result = useGatewayResource(open && metric !== 'online' && metric !== 'dutyCycle' ? path : null, 0, load)
  const data = result.data
  return {
    failed: Boolean(result.error), ready: Boolean(data), bars: data?.bars,
    percentage: (metric === 'coverage' ? data?.coverage : data?.percentage) ?? null,
    points: metric === 'coverage' ? data?.bars?.map(bar => ({ timestamp: bar.startMs, value: bar.coverage ?? null })) : data?.points,
  }
}
