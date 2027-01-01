import { measurementLocale, formatMeasurement } from '@/lib/measurement'
import { lazy, Suspense, useEffect, useState, useSyncExternalStore } from 'react'
import { getHistory, getStrictHistoryBatch, historySeries, SessionExpired } from '@/lib/network-api'
import { periodFromPreset } from '@/lib/history-period'
import type { HistoryPeriod } from '@/lib/history-period'
import type { HistoryPoint } from '@/lib/demo-reading-history'
import type { TransportHistory } from '@/lib/history-transport'
import { nodeHistoryCache } from '@/lib/node-history-cache'
import { ReadingHistoryState } from '@/components/network/reading-history-state'
import messages from '@/locales/messages.catalog.ts'
const Chart = lazy(() => import('@/components/network/reading-history-chart'))

export function ApiHistoryChart({ channel, label, unit, period, maximum }: { channel: number | null; label: string; unit: string; period: HistoryPeriod; maximum?: number }) {
  const generation = useSyncExternalStore(nodeHistoryCache.subscribe, nodeHistoryCache.scope, nodeHistoryCache.scope)
  const scope = channel !== null && channel > 0 ? generation : null
  const [result, setResult] = useState<{ key: string; scope: AbortSignal | null; points: HistoryPoint[]; bucketSeconds: number; sources?: TransportHistory } | null>(null)
  const [failed, setFailed] = useState<{ key: string; scope: AbortSignal | null } | null>(null)
  const key = `${channel}:${period.start}:${period.end}`
  useEffect(() => {
    if (channel === null) return
    const controller = new AbortController()
    const canonical = periodFromPreset(period.preset, period.end)
    const request = scope && canonical.start === period.start && canonical.end === period.end
      ? nodeHistoryCache.load([channel], period.preset, period.end, getStrictHistoryBatch, true).then(data => historySeries(data, channel))
      : getHistory(channel, period, controller.signal)
    request.then(data => {
      if (!controller.signal.aborted && !scope?.aborted) {
        setResult({ key, scope, ...data })
        setFailed(null)
      }
    }).catch(reason => {
      if (!controller.signal.aborted && !scope?.aborted) {
        if (reason instanceof SessionExpired) location.assign('/login')
        setFailed({ key, scope })
      }
    })
    return () => controller.abort()
  }, [channel, key, period, scope])
  if (channel === null) return <ReadingHistoryState state="empty" />
  if (failed?.key === key && failed.scope === scope) return <ReadingHistoryState state="error" />
  if (result?.key !== key || result.scope !== scope) return <ReadingHistoryState state="loading" />
  return <div className="flex h-full min-h-0 flex-col gap-2">
    <div className="min-h-0 flex-1"><Suspense fallback={<ReadingHistoryState state="loading" />}><Chart label={label} data={result.points} unit={unit} period={period} sources={channel > 0 ? result.sources : undefined} bucketSeconds={result.bucketSeconds} scaleMaximum={maximum} referenceLine={maximum === undefined ? undefined : { value: maximum, label: messages.network.gatewayHistory.dutyLimit.replace('{limit}', formatMeasurement(maximum.toLocaleString(measurementLocale), '%')) }} /></Suspense></div>
  </div>
}
