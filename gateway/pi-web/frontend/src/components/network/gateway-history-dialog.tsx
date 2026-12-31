import { measurementLocale, formatMeasurement } from '@/lib/measurement'
import { openChannelVisualization } from '@/lib/workspace-navigation'
import { lazy, Suspense, useEffect, useMemo, useState } from 'react'
import { Dialog, DialogTrigger } from '@/components/ui/dialog'
import { ReadingHistoryContent } from '@/components/network/reading-history-content'
import { HistoryBoundary } from '@/components/network/reading-history-dialog'
import { ReadingHistoryState } from '@/components/network/reading-history-state'
import { demoGatewayConnectionHistory, demoGatewayResourceHistory } from '@/lib/demo-gateway-history'
import { equipmentChannel, type EquipmentMetric } from '@/lib/equipment-history'
import type { SystemHost } from '@/lib/system-status'
import services from '@/locales/server-status.catalog'
import { availabilitySegments } from '@/lib/gateway-history'
import type { AvailabilityUptimeBar, GatewayNodeState } from '@/lib/gateway-history'
import type { HistoryPoint } from '@/lib/demo-reading-history'
import { apiGet, SessionExpired } from '@/lib/network-api'
import type { AvailabilityInterval } from '@/lib/availability'
import { availabilityPercentage } from '@/lib/availability'
import { periodFromPreset } from '@/lib/history-period'
import type { HistoryPeriod } from '@/lib/history-period'
import messages from '@/locales/messages.catalog.ts'
import { ApiHistoryChart } from '@/components/network/api-history-chart'

const ReadingHistoryChart = lazy(() => import('@/components/network/reading-history-chart'))
const ConnectionsChart = lazy(() => import('@/components/network/gateway-history-charts').then((module) => ({ default: module.GatewayConnectionsChart })))
const AvailabilityChart = lazy(() => import('@/components/network/gateway-history-charts').then((module) => ({ default: module.GatewayAvailabilityChart })))
const t = messages.network
type Props = { displayName?: string; host: SystemHost; id: EquipmentMetric; label: string; value: number | null; maximum: number; display: string; reference: number; nodes: GatewayNodeState[]; availability: AvailabilityInterval[]; live?: boolean }

export function GatewayHistoryDialog({ displayName, host, id, label, value, maximum, display, reference, nodes, availability, live = false }: Props) {
  const name = host === 'server' ? services.server : displayName ?? t.gatewayName
  const channel = equipmentChannel(host, id)
  const aggregate = id === 'availability' || id === 'coverage'
  const [open, setOpen] = useState(false)
  const [period, setPeriod] = useState<HistoryPeriod>(() => periodFromPreset('now-24h', reference))
  const [observed, setObserved] = useState<{ key: string; points?: HistoryPoint[]; bars?: AvailabilityUptimeBar[]; percentage?: number | null } | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  const key = `${host}:${id}:${period.start}:${period.end}`
  useEffect(() => {
    if (!open || !live || id === 'online' || id === 'dutyCycle') return
    const controller = new AbortController()
    const query = new URLSearchParams({ desde: new Date(period.start).toISOString(), hasta: new Date(period.end).toISOString() })
    if (host === 'server') query.set('equipo', 'cloud')
    if (!aggregate) query.set('metrica', id)
    apiGet(`/api/datos/gateway/${aggregate ? 'disponibilidad' : 'recursos'}?${query}`, controller.signal).then((payload) => {
      if (controller.signal.aborted) return
      const data = payload as { points?: HistoryPoint[]; bars?: (AvailabilityUptimeBar & { coverage?: number | null })[]; percentage?: number | null; coverage?: number | null }
      if (aggregate ? !Array.isArray(data.bars) : !Array.isArray(data.points)) throw new Error('invalid_equipment_history')
      setFailed(null)
      if (id === 'coverage') {
        setObserved({ key, percentage: data.coverage, points: data.bars?.map(bar => ({ timestamp: bar.startMs, value: bar.coverage ?? null })) })
      } else {
        setObserved({ ...data, key })
      }
    }).catch((reason) => { if (!controller.signal.aborted) { if (reason instanceof SessionExpired) location.assign('/login'); setFailed(key) } })
    return () => controller.abort()
  }, [open, live, id, key, period, host, aggregate])
  const resource = id !== 'online' && id !== 'availability'
  const historyLabel = id === 'availability' ? t.gatewayHistory.availability : label
  const historyValue = aggregate && live
    ? observed?.key === key && failed !== key ? observed.percentage ?? null : null
    : id === 'availability' ? availabilityPercentage(availability, period.start, period.end) : value
  const data = useMemo(() => !live && resource && open ? demoGatewayResourceHistory(id, value, reference, period) : [], [live, resource, open, id, value, reference, period])
  function renderChart() {
    if (live) {
      if (id === 'online' || id === 'dutyCycle') {
        return <ApiHistoryChart channel={channel} label={historyLabel} unit={id === 'online' ? '' : '%'}
          period={period} maximum={id === 'dutyCycle' ? maximum : undefined} />
      }
      if (failed === key) return <ReadingHistoryState state="error" />
      if (observed?.key !== key) return <ReadingHistoryState state="loading" />
      if (id === 'availability') return <AvailabilityChart label={historyLabel} observedBars={observed.bars} period={period} />
      return <ReadingHistoryChart label={label} data={observed.points ?? []} unit="%" period={period} percentageAxis />
    }
    if (id === 'online') return <ConnectionsChart label={label} data={demoGatewayConnectionHistory(nodes, reference, period)} period={period} />
    if (id === 'availability') return <AvailabilityChart label={historyLabel} segments={availabilitySegments(availability, period)} period={period} />
    return <ReadingHistoryChart label={label} data={data} unit="%" period={period}
      scaleMaximum={id === 'dutyCycle' ? maximum : undefined}
      referenceLine={id === 'dutyCycle' ? { value: maximum, label: t.gatewayHistory.dutyLimit.replace('{limit}', formatMeasurement(maximum.toLocaleString(measurementLocale), '%')) } : undefined} />
  }

  return <Dialog open={open} onOpenChange={(nextOpen) => {
    if (nextOpen) {
      setFailed(null)
      setObserved(null)
      setPeriod(periodFromPreset('now-24h', reference))
    }
    setOpen(nextOpen)
  }}>
    <DialogTrigger className="absolute inset-0 z-10 cursor-pointer rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset" data-no-drag="true" aria-label={t.openReadingHistory.replace('{metric}', label).replace('{name}', name)} />
    <ReadingHistoryContent label={historyLabel} name={name} value={historyValue}
      valueText={id === 'online' ? display : undefined} unit={id === 'online' ? '' : '%'}
      emptyValueText={live ? messages.bench.noData : id === 'availability' ? t.gatewayHistory.insufficientData : undefined}
      maximumFractionDigits={2} lastReading={null} period={period} reference={reference} onPeriodChange={setPeriod}
      onViewMore={live && channel !== null ? () => { setOpen(false); openChannelVisualization(channel, period) } : undefined}>
      {open && <HistoryBoundary key={key}>
        <Suspense fallback={<ReadingHistoryState state="loading" />}>{renderChart()}</Suspense>
      </HistoryBoundary>}
    </ReadingHistoryContent>
  </Dialog>
}
