import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import { equipmentChannel, trendPoints } from '@/lib/equipment-history'
import { getPreviewHistoryBatch, historySeries, SessionExpired } from '@/lib/network-api'
import { periodFromPreset } from '@/lib/history-period'
import { demoGatewayResourceHistory, demoGatewayConnectionHistory } from '@/lib/demo-gateway-history'
import { availabilityUptimeBars } from '@/lib/gateway-history'
import { CircleCheckIcon, CircleHelpIcon, Maximize2Icon, TriangleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { availabilityMinimum, availabilityReading, coverageReading, onlineReading, resourceReading } from '@/lib/system-readings'
import { GatewayHistoryDialog } from '@/components/network/gateway-history-dialog'
import { BlockStateProvider } from '@/components/dashboardblocks/block-state'
import { Gauge } from '@/components/dashboardblocks/gauge'
import { gatewayMetrics, demoGatewayMetrics, getDemoGatewayAvailability } from '@/lib/demo-metrics'
import type { GatewayNodeState } from '@/lib/gateway-history'
import { availabilityCritical, availabilityObjective, resourceThresholds } from '@/lib/metric-levels'
import type { ResourceMetric } from '@/lib/metric-levels'
import type { GaugeBand } from '@/lib/dashboardblocks/gauge-utils'
import { measurementLocale } from '@/lib/measurement'
import messages from '@/locales/messages.catalog.ts'
import type { LiveMetrics, ObservationPeriod } from '@/lib/system-status'

const MetricHistory = lazy(() => import('./metric-history'))

const dayDuration = new Intl.NumberFormat(measurementLocale, { style: 'unit', unit: 'hour', unitDisplay: 'short' }).format(24)
const t = messages.network
const tones = { normal: 'positive', warning: 'caution', critical: 'critical', unknown: 'neutral' } as const
const band = (from: number, to: number, level: keyof typeof tones): GaugeBand => ({
  from, to, label: t.metricLevels[level], tone: tones[level],
})

function resourceBands(id: ResourceMetric, maximum: number): GaugeBand[] {
  const { warning, critical } = resourceThresholds[id]
  return [band(0, warning, 'normal'), band(warning, critical, 'warning'), band(critical, maximum, 'critical')]
}

function useMetricLayout() {
  const group = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const grid = group.current
    if (!grid) return
    const measure = () => {
      // Se mide siempre en fila para poder volver a ella sin depender de la orientación anterior.
      grid.setAttribute('data-measuring', '')
      const stacked = Array.from(grid.children).some(button => {
        const label = button.querySelector('.metric-caption')
        if (!label) return false
        const end = button.getBoundingClientRect().right - parseFloat(getComputedStyle(button).paddingRight)
        const value = button.querySelector('strong')
        if (!value) return false
        return label.getBoundingClientRect().right + parseFloat(getComputedStyle(button).columnGap) + value.getBoundingClientRect().width > end + 0.5
      })
      grid.removeAttribute('data-measuring')
      grid.toggleAttribute('data-stacked', stacked)
    }
    // Al apilar el medidor cambia la altura del mismo grupo que se observa.
    let frame = 0
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(measure)
    })
    observer.observe(grid)
    document.fonts.addEventListener('loadingdone', measure)
    measure()
    return () => {
      observer.disconnect()
      cancelAnimationFrame(frame)
      document.fonts.removeEventListener('loadingdone', measure)
    }
  }, [])
  return group
}

export function GatewayMetrics({ displayName, server = false, period, nodes, editing, variedLevels = false, liveMetrics, live = liveMetrics !== undefined, known = true, reference }: { displayName?: string; server?: boolean; period: ObservationPeriod; nodes: GatewayNodeState[]; editing: boolean; variedLevels?: boolean; liveMetrics?: LiveMetrics; live?: boolean; known?: boolean; reference?: number }) {
  const metricGroup = useMetricLayout()
  const [initialReference] = useState(() => Date.now())
  const demo = live ? null : getDemoGatewayAvailability(variedLevels)
  const values = liveMetrics ?? (live ? { dutyCycle: null, storage: null } : demoGatewayMetrics(variedLevels))
  const metrics = [
    ...gatewayMetrics.filter(({ id }) => !server || id !== 'dutyCycle').map(({ id }) => {
      const reading = resourceReading(id, values)
      return { ...reading, bands: resourceBands(id, reading.maximum) }
    }),
    ...(!server ? [{ ...onlineReading(nodes, known), bands: [] }] : []),
    { ...availabilityReading(server ? 'server' : 'gateway', values),
      bands: [band(availabilityMinimum, availabilityCritical, 'critical'), band(availabilityCritical, availabilityObjective, 'warning'), band(availabilityObjective, 100, 'normal')] },
    { ...coverageReading(period), bands: [] },
  ]
  const [selected, setSelected] = useState('cpu')
  const active = metrics.find(item => item.id === selected) ?? metrics[0]
  const host = server ? 'server' : 'gateway'
  const end = demo?.endMs ?? reference ?? initialReference
  const channel = equipmentChannel(host, active.id)
  const trend = useTrend(live ? channel : null, end)
  let points = trend.data ?? []
  const historyProps = { host, live, nodes, reference: end, availability: demo?.intervals ?? [] } as const
  if (demo) {
    const period = periodFromPreset('now-24h', end)
    const preview = active.id === 'online'
      ? demoGatewayConnectionHistory(nodes, end, period).map(point => ({ timestamp: point.timestamp, value: point.total }))
      : active.id === 'availability'
        ? availabilityUptimeBars(demo.intervals, period).map(bar => ({ timestamp: bar.startMs, value: bar.percentage }))
        : demoGatewayResourceHistory(active.id, active.value, end, period)
    points = trendPoints(preview, end)
  }
  return <div className="gateway-resources system-metrics">
    <div className="metric-trend">
      <div className="metric-heading" data-level={active.level}>
        <h3>{active.label}</h3>
        <strong>{active.display}</strong>
        <span className="metric-status">
          {active.level === 'normal' ? <CircleCheckIcon /> : active.level === 'unknown' ? <CircleHelpIcon /> : <TriangleAlertIcon />}
          <span>{t.metricLevels[active.level]}</span>
        </span>
        {!editing && channel !== null &&
          <span className="metric-history-link">
            <span aria-hidden="true">{dayDuration}</span><Maximize2Icon aria-hidden="true" size={14} />
            <GatewayHistoryDialog displayName={displayName} id={active.id} label={active.label} value={active.value}
              maximum={active.maximum} display={active.display} {...historyProps} />
          </span>}
      </div>
      <div className="metric-plot">
        {trend.error || !points.some(point => point.value !== null)
          ? <span role="status">{trend.error ? t.historyError : trend.loading ? t.readingHistoryLoading : t.noHistory}</span> :
          <Suspense fallback={<span role="status">{t.readingHistoryLoading}</span>}>
            <MetricHistory equipment reference={end} label={active.label} unit={active.id === 'online' ? '' : '%'} color="var(--trend)" points={points} periodHours={24} />
          </Suspense>}
      </div>
    </div>
    <div ref={metricGroup} className="metric-options">
      {metrics.map(({ id, label, value, maximum, level, bands, display, details, description }) => (
        <Button key={id} type="button" className="gateway-metric" data-level={level} data-gateway-metric={id}
          aria-pressed={active.id === id} onClick={() => setSelected(id)} variant="ghost">
          <BlockStateProvider state={level === 'unknown' ? 'empty' : undefined}>
            <Gauge className="gateway-gauge" label={label} min={id === 'availability' ? availabilityMinimum : 0}
              value={Math.max(id === 'availability' ? availabilityMinimum : 0, value ?? 0)}
              valueText={t.metricDetail.replace('{level}', t.metricLevels[level]).replace('{detail}', description)}
              max={maximum} bands={bands} sweep={270} thickness={13} fillStyle="gradient-marker"
              color="var(--metric-color)" animated={false} />
          </BlockStateProvider>
          <span className="metric-caption"><span>{label}</span>{details && <small>{details}</small>}</span>
          <strong>{display}</strong>
        </Button>
      ))}
    </div>
  </div>

}

// Una consulta por indicador visible. El sondeo de estado no reinicia la solicitud en curso.
function useTrend(channel: number | null, reference: number) {
  const clock = useRef(reference)
  useEffect(() => { clock.current = reference }, [reference])
  const load = useCallback(async (id: string, signal: AbortSignal) => {
    const period = periodFromPreset('now-24h', clock.current)
    try {
      const result = await getPreviewHistoryBatch([Number(id)], period, signal)
      return trendPoints(historySeries(result, Number(id)).points, period.end)
    } catch (reason) {
      if (!signal.aborted && reason instanceof SessionExpired) location.assign('/login')
      throw reason
    }
  }, [])
  return useGatewayResource(channel === null ? null : String(channel), 30000, load)
}
