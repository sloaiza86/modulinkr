import { useCallback, useEffect, useRef, useState } from 'react'
import { apiGet, liveNetwork, SessionExpired, unobservedNetwork } from '@/lib/network-api'
import { historyMinute } from '@/lib/history-period'
import { nodeHistoryCache } from '@/lib/node-history-cache'
import type { HistoryCatalogStatus } from '@/lib/demo-metrics'
import { redirectExpiredSession, type CatalogNode } from '@/lib/workspace-api'
import type { NotificationCatalogNode } from '@/lib/notification-target'
import { requestNetworkSummary } from '@/lib/initial-network-summary'
import { systemRefreshMs, systemStatusPath } from '@/lib/system-status'
import messages from '@/locales/messages.catalog.ts'

const noData = messages.bench.noData

export function useLiveNetwork(enabled: boolean, onCatalog?: (catalog: NotificationCatalogNode[]) => void) {
  const requestSystem = useRef<(() => void) | null>(null)
  const refreshSystemStatus = useCallback(() => requestSystem.current?.(), [])
  const [revision, setRevision] = useState(0)
  const refresh = useCallback(() => setRevision(value => value + 1), [])
  const [data, setData] = useState<ReturnType<typeof liveNetwork> | null>(null)
  const [error, setError] = useState(false)
  const [systemReady, setSystemReady] = useState(false)
  const [catalogData, setCatalogData] = useState<CatalogNode[]>([])
  const [catalogStatus, setCatalogStatus] = useState<HistoryCatalogStatus>('loading')
  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    let context = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    let summary: unknown = null, system: unknown = null, catalog: unknown = []
    let historyCatalogStatus: HistoryCatalogStatus = 'loading'
    let deployment: string | null = null, queryFailed = false
    let catalogAt = -Infinity, catalogBusy = false, catalogFailed = false, systemBusy = false
    let channels: number[] = [], reference = 0
    const publishCatalog = onCatalog ?? setCatalogData

    const publish = () => {
      if (controller.signal.aborted || summary === null) return
      const history = nodeHistoryCache.read(channels, 'now-24h', reference, 'preview').data
      const parsed = liveNetwork(summary, system, catalog, history, noData, historyCatalogStatus)
      if (catalogFailed) parsed.confirmedEmpty = false
      setData(queryFailed ? unobservedNetwork(parsed) : parsed)
    }
    const expired = (reason: unknown) => {
      if (!controller.signal.aborted && reason instanceof SessionExpired) redirectExpiredSession()
    }
    const refreshSystem = async (signal: AbortSignal) => {
      systemBusy = true
      try {
        const next = await apiGet(systemStatusPath, signal)
        if (!signal.aborted) system = next
      } catch (reason) {
        if (!signal.aborted) { system = null; expired(reason) }
      } finally {
        if (!signal.aborted) { systemBusy = false; publish(); setSystemReady(true) }
      }
    }
    requestSystem.current = () => {
      if (!systemBusy && summary !== null) void refreshSystem(context.signal)
    }
    const refreshCatalog = async (signal: AbortSignal) => {
      catalogBusy = true
      catalogAt = Date.now()
      try {
        const next = await apiGet('/api/datos/nodos?unificar=true', signal)
        if (signal.aborted || summary === null) return
        if (!Array.isArray(next)) throw new Error('invalid_network_catalog')
        const equipment = liveNetwork(summary, system, next, null, noData).equipment
        channels = equipment.flatMap(item => item.allReadings.flatMap(reading => reading.channelId == null ? [] : [reading.channelId]))
        nodeHistoryCache.retain(channels)
        catalog = next
        catalogFailed = false
        historyCatalogStatus = 'ready'
        setCatalogStatus('ready')
        publishCatalog(next)
        publish()
      } catch (reason) {
        if (!signal.aborted) {
          setCatalogStatus('error')
          catalogFailed = true
          if (historyCatalogStatus !== 'ready') historyCatalogStatus = 'error'
          expired(reason); setError(true); publish()
        }
      } finally {
        if (!signal.aborted) catalogBusy = false
      }
    }
    let polling = false
    const refresh = async () => {
      if (polling || document.hidden || controller.signal.aborted) return
      clearTimeout(timer)
      polling = true
      try {
        const next = await requestNetworkSummary(controller.signal)
        if (controller.signal.aborted) return
        const parsed = liveNetwork(next, null, null, null, noData)
        if (!parsed.known) throw new Error('invalid_network_summary')
        if (deployment !== parsed.deployment) {
          context.abort()
          context = new AbortController()
          deployment = parsed.deployment
          catalog = []; historyCatalogStatus = 'loading'; system = null; channels = []
          setCatalogStatus('loading')
          publishCatalog([])
          catalogAt = -Infinity; catalogBusy = false; catalogFailed = false; systemBusy = false
          nodeHistoryCache.selectDeployment(deployment)
        }
        reference = historyMinute(parsed.generatedAt)
        summary = next; queryFailed = false
        publish(); setError(false)
        if (!systemBusy) void refreshSystem(context.signal)
        if (!catalogBusy && Date.now() - catalogAt >= 60000) void refreshCatalog(context.signal)
      } catch (reason) {
        if (controller.signal.aborted) return
        expired(reason); queryFailed = true
        setData(previous => previous ? unobservedNetwork(previous) : null); setError(true)
      } finally {
        polling = false
        if (!controller.signal.aborted && !document.hidden) timer = setTimeout(refresh, systemRefreshMs)
      }
    }
    document.addEventListener('visibilitychange', refresh, { signal: controller.signal })
    void refresh()
    return () => { requestSystem.current = null; controller.abort(); context.abort(); clearTimeout(timer) }
  }, [enabled, onCatalog, revision])
  return {
    data: enabled ? data : null, error: enabled && error, refresh,
    catalog: enabled ? catalogData : [], catalogStatus: enabled ? catalogStatus : 'loading' as const,
    systemReady: enabled && systemReady, refreshSystemStatus,
  }
}
