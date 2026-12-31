import { activeLocale, localizedDateFormat } from '../../lib/locale.ts'
import { ChartReadyFrame, HistoryBarMotion } from '@/components/network/chart-ready-frame'
import { useEffect, useState } from 'react'
import { Area, AreaChart, CartesianGrid, Dot, Line, XAxis, YAxis } from 'recharts'
import { ChartContainer, ChartLegend, ChartLegendContent, ChartTooltip, ChartTooltipContent } from '@/components/ui/chart'
import { ReadingHistoryState } from '@/components/network/reading-history-state'
import ReadingHistoryChart from '@/components/network/reading-history-chart'
import type { AvailabilitySegment, AvailabilityUptimeBar, ConnectionPoint } from '@/lib/gateway-history'
import { availabilityUptimeBars, connectionOutline } from '@/lib/gateway-history'
import { StatusLegend, UptimeBar, type StatusLevel } from '@/components/dashboardblocks/status'
import type { HistoryPeriod } from '@/lib/history-period'
import { historyTicks, horizontalGrid } from '@/lib/history-ticks'
import messages from '@/locales/messages.catalog.ts'

const t = messages.network.gatewayHistory
const time = new Intl.DateTimeFormat(activeLocale, { hour: '2-digit', minute: '2-digit' })
const day = localizedDateFormat({ day: 'numeric', month: 'short' })
const dateTime = localizedDateFormat({ day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
const dateLabel = (timestamp: number, period: HistoryPeriod) => period.end - period.start <= 2 * 86400000 ? time.format(timestamp) : day.format(timestamp)

function useChartWidth() {
  const [element, setElement] = useState<HTMLDivElement | null>(null)
  const [width, setWidth] = useState(800)
  useEffect(() => {
    if (!element) return
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)))
    observer.observe(element)
    return () => observer.disconnect()
  }, [element])
  return { setElement, width }
}

export function GatewayConnectionsChart({ data, period, label }: { data: ConnectionPoint[]; period: HistoryPeriod; label: string }) {
  const { setElement, width } = useChartWidth()
  if (!data.some(({ total }) => total !== null)) return <ReadingHistoryState state="empty" />
  return <ChartReadyFrame motionKey={`${period.start}:${period.end}`}><ChartContainer ref={setElement} config={{ lora: { label: messages.operationalLog.lora, color: 'var(--transport-lora)' }, nbiot: { label: messages.operationalLog.nbiot, color: 'var(--transport-nbiot)' }, total: { label: t.total } }} initialDimension={{ width: 800, height: 320 }} className="reading-history-chart h-full w-full aspect-auto [&_.recharts-surface]:overflow-visible" data-gateway-history="connections">
    <AreaChart accessibilityLayer aria-label={label} data={data} margin={{ top: 8, right: 0, bottom: 0, left: 0 }}>
      <CartesianGrid {...horizontalGrid} />
      <XAxis dataKey="timestamp" type="number" domain={[period.start, period.end]} ticks={historyTicks(period, width)} interval="preserveStartEnd" tick={{ fill: 'var(--muted-foreground)' }} tickFormatter={(timestamp) => dateLabel(timestamp, period)} minTickGap={24} tickLine={false} axisLine={false} tickMargin={8} />
      <YAxis width="auto" domain={[0, (maximum: number) => Math.max(1, Math.ceil(maximum))]} allowDecimals={false} tick={{ fill: 'var(--muted-foreground)' }} tickLine={false} axisLine={false} tickMargin={8} />
      <ChartTooltip isAnimationActive={false} content={({ payload, active }) => {
        const point = payload?.[0]?.payload as ConnectionPoint | undefined
        return <ChartTooltipContent active={active} payload={point?.total == null ? [] : [...(payload ?? []), { name: 'total', dataKey: 'total', graphicalItemId: 'total', value: point.total, color: 'var(--foreground)' }]} labelFormatter={() => point ? dateTime.format(point.timestamp) : label} labelClassName="w-full text-center" className="[&_.font-mono]:font-sans" />
      }} />
      <ChartLegend content={<ChartLegendContent />} />
      {(['lora', 'nbiot'] as const).map((transport) => <Area key={transport} dataKey={transport} name={transport} type="stepAfter" stackId="nodes" stroke="none" fill={`var(--color-${transport})`} fillOpacity={0.25} dot={false} activeDot={({ cx, cy, payload }) => ((payload as ConnectionPoint)[transport] ?? 0) > 0 ? <Dot cx={cx} cy={cy} r={4} fill={`var(--color-${transport})`} stroke="var(--popover)" strokeWidth={2} /> : null} connectNulls={false} isAnimationActive={false} />)}
      {(['lora', 'nbiot'] as const).map((transport) => <Line key={`${transport}-outline`} data={connectionOutline(data, transport)} dataKey="value" type="linear" stroke={`var(--color-${transport})`} strokeWidth={2} dot={false} activeDot={false} tooltipType="none" legendType="none" connectNulls={false} isAnimationActive={false} />)}
    </AreaChart>
  </ChartContainer></ChartReadyFrame>
}

const availabilityAxisWidth = 56
const availabilityStatuses = { available: 'operational', interrupted: 'partial', unavailable: 'major', unknown: 'unknown' } satisfies Record<string, StatusLevel>
export function GatewayAvailabilityChart({ segments = [], observedBars, period, label }: { segments?: AvailabilitySegment[]; observedBars?: AvailabilityUptimeBar[]; period: HistoryPeriod; label: string }) {
  const bars = observedBars ?? availabilityUptimeBars(segments, period)
  if (!bars.some(bar => bar.percentage !== null)) return <ReadingHistoryState state="empty" />
  const points = bars.map(({ startMs, percentage }) => ({ timestamp: startMs, value: percentage }))
  const days = bars.map(({ startMs, endMs, percentage, state }) => ({
    label: t.interval.replace('{start}', dateTime.format(startMs)).replace('{end}', dateTime.format(endMs)),
    status: availabilityStatuses[state],
    uptime: percentage ?? undefined,
  }))
  return <div className="flex h-full w-full flex-col gap-3" data-gateway-history="availability">
    <div className="min-h-32 flex-1">
      <ReadingHistoryChart label={label} data={points} unit="%" period={period} percentageAxis axisWidth={availabilityAxisWidth} />
    </div>
    <div style={{ marginInlineStart: availabilityAxisWidth }}>
      <HistoryBarMotion motionKey={`${period.start}:${period.end}`}><UptimeBar days={days} label={label} /></HistoryBarMotion>
    </div>
    <StatusLegend statuses={['operational', 'partial', 'major', 'unknown']} />
  </div>
}
