import { measurementLocale, formatMeasurement } from '@/lib/measurement'
import { activeLocale, localizedDateFormat } from '../../lib/locale.ts'
import { ChartTooltipItem } from '@/components/dashboardblocks/chart'
import { ChartReadyFrame } from '@/components/network/chart-ready-frame'
import messages from '@/locales/messages.catalog.ts'
import { useEffect, useId, useMemo, useState } from 'react'
import { Fragment } from 'react'
import { Area, ComposedChart, Dot, Line, CartesianGrid, ReferenceLine, XAxis, YAxis } from 'recharts'
import { ChartContainer, ChartLegend, ChartLegendContent, ChartTooltip, ChartTooltipContent } from '@/components/ui/chart'
import { ReadingHistoryState } from '@/components/network/reading-history-state'
import type { HistoryPoint } from '@/lib/demo-reading-history'
import type { HistoryPeriod } from '@/lib/history-period'
import { historyTicks, horizontalGrid } from '@/lib/history-ticks'
import { equipmentPercentDomain } from '@/lib/equipment-history'
import { minMaxHistory } from '@/lib/history-downsampling'
import { transportHistory } from '@/lib/history-transport'
import type { TransportHistory, TransportPoint } from '@/lib/history-transport'

const percentage = new Intl.NumberFormat(measurementLocale, { maximumFractionDigits: 2 })
const general = new Intl.NumberFormat(measurementLocale, { maximumFractionDigits: 1 })
const time = new Intl.DateTimeFormat(activeLocale, { hour: '2-digit', minute: '2-digit' })
const day = localizedDateFormat({ day: 'numeric', month: 'short' })
const dateTime = localizedDateFormat({ day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
type Props = { label: string; data: HistoryPoint[]; unit: string; period: HistoryPeriod; sources?: TransportHistory; bucketSeconds?: number; scaleMaximum?: number; percentageAxis?: boolean; axisWidth?: number; referenceLine?: { value: number; label: string } }

export default function ReadingHistoryChart({ label, data, unit, period, sources, bucketSeconds = 0, scaleMaximum, percentageAxis, axisWidth, referenceLine }: Props) {
  const number = percentageAxis ? percentage : general
  const gradientId = `history-fill-${useId().replace(/:/g, '')}`
  const [element, setElement] = useState<HTMLDivElement | null>(null)
  const [width, setWidth] = useState(800)
  useEffect(() => {
    if (!element) return
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)))
    observer.observe(element)
    return () => observer.disconnect()
  }, [element])
  const plotted = useMemo(() => minMaxHistory(data, Math.max(1, width - 64)), [data, width])
  const transports = useMemo(() => sources ? transportHistory(data, sources, Math.max(1, width - 64), bucketSeconds) : null, [data, sources, width, bucketSeconds])
  const reduced = transports ? transports.reduced : plotted.length < data.length
  const hasData = data.some(({ value }) => value !== null && Number.isFinite(value))
  if (!hasData) return <ReadingHistoryState state="empty" />
  return <ChartReadyFrame motionKey={`${period.start}:${period.end}`}><ChartContainer ref={setElement} config={{ value: { label, color: 'var(--chart-1)' }, lora: { label: messages.operationalLog.lora, color: 'var(--transport-lora)' }, nbiot: { label: messages.operationalLog.nbiot, color: 'var(--transport-nbiot)' } }} initialDimension={{ width: 800, height: 320 }} className="reading-history-chart h-full w-full aspect-auto [&_.recharts-surface]:overflow-visible" data-reading-history-chart="true" data-transport-history={Boolean(transports)}>
      <ComposedChart<HistoryPoint | TransportPoint> accessibilityLayer aria-label={label} data={transports?.points ?? plotted} margin={{ top: 8, right: 0, bottom: 0, left: 0 }}>
        <defs>{['value', 'lora', 'nbiot'].map((key) => <linearGradient key={key} id={`${gradientId}-${key}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={`var(--color-${key})`} stopOpacity={0.18} /><stop offset="100%" stopColor={`var(--color-${key})`} stopOpacity={0} /></linearGradient>)}</defs>
        <CartesianGrid {...horizontalGrid} />
        <XAxis dataKey="timestamp" type="number" domain={[period.start, period.end]} ticks={historyTicks(period, width)} tick={{ fill: 'var(--muted-foreground)' }} tickFormatter={(timestamp) => period.end - period.start <= 2 * 86400000 ? time.format(timestamp) : day.format(timestamp)} minTickGap={24} tickLine={false} axisLine={false} tickMargin={8} />
        <YAxis width={axisWidth ?? 'auto'} domain={percentageAxis
          ? equipmentPercentDomain
          : scaleMaximum === undefined ? ['dataMin - 1', 'dataMax + 1'] : [0, (maximum: number) => Math.max(scaleMaximum, maximum)]} tick={{ fill: 'var(--muted-foreground)' }} tickFormatter={(value) => formatMeasurement(number.format(value), unit)} tickLine={false} axisLine={false} tickMargin={8} />
        {referenceLine && <ReferenceLine y={referenceLine.value} stroke="var(--metric-warning)" strokeDasharray="4 4" ifOverflow="extendDomain" label={{ value: referenceLine.label, position: 'insideTopRight', fill: 'var(--muted-foreground)', fontSize: 12 }} />}
        <ChartTooltip isAnimationActive={false} content={({ active, payload }) => <ChartTooltipContent active={active} payload={payload?.filter((item) => item.type !== 'none' && (!transports || item.dataKey === 'lora' && item.payload?.observedLora !== null || item.dataKey === 'nbiot' && item.payload?.observedNbiot !== null))} className="min-w-0" hideIndicator labelClassName="w-full text-center" labelFormatter={(_label, payload) => typeof payload[0]?.payload?.timestamp === 'number' ? dateTime.format(payload[0].payload.timestamp) : label} formatter={(value, name) => <ChartTooltipItem color={transports ? name === messages.operationalLog.lora ? 'var(--transport-lora)' : 'var(--transport-nbiot)' : 'var(--chart-1)'} name={transports ? `${label} · ${name}` : label} value={formatMeasurement(number.format(Number(value)), unit)} />} />} />
        {transports && <ChartLegend content={(props) => props.payload?.some((item) => item.type !== 'none') ? <div className="flex flex-wrap items-center justify-center gap-x-4 gap-y-2 pt-3"><span className="text-muted-foreground">{messages.network.receivedBy}</span><ChartLegendContent payload={props.payload} verticalAlign={props.verticalAlign} className="flex-wrap pt-0" /></div> : null} />}
        {transports ? (['lora', 'nbiot'] as const).map((key) => <Fragment key={key}>
          <Area dataKey={key} type={reduced ? 'linear' : 'monotoneX'} stroke="none" fill={`url(#${gradientId}-${key})`} tooltipType="none" legendType="none" dot={false} activeDot={false} connectNulls={false} isAnimationActive={false} />
          <Line dataKey={key} name={messages.operationalLog[key]} legendType={transports.points.some((point) => point[key === 'lora' ? 'observedLora' : 'observedNbiot'] !== null) ? 'line' : 'none'} type={reduced ? 'linear' : 'monotoneX'} stroke={`var(--color-${key})`} strokeWidth={2}
            dot={(props) => props.index !== undefined && transports.points[props.index - 1]?.[key] == null && transports.points[props.index + 1]?.[key] == null ? <Dot key={props.key} cx={props.cx} cy={props.cy} r={3} fill={`var(--color-${key})`} stroke="none" /> : <Fragment key={props.key} />}
            activeDot={(props) => <Dot cx={props.cx} cy={props.cy} r={props.payload?.[key === 'lora' ? 'observedLora' : 'observedNbiot'] == null ? 0 : 4} fill={`var(--color-${key})`} stroke="var(--popover)" strokeWidth={2} />}
            connectNulls={false} isAnimationActive={false} />
        </Fragment>) : <Area dataKey="value" type={reduced ? 'linear' : 'monotoneX'} stroke="var(--color-value)" fill={`url(#${gradientId}-value)`} strokeWidth={2}
          dot={percentageAxis ? ({ index, cx, cy }) => index !== undefined && plotted[index]?.value != null && plotted[index-1]?.value == null && plotted[index+1]?.value == null
            ? <Dot key={index} cx={cx} cy={cy} r={3} fill="var(--color-value)" stroke="none" /> : <Fragment key={index} /> : false}
          activeDot={{ r: 4, stroke: 'var(--popover)', strokeWidth: 2 }} connectNulls={false} isAnimationActive={false} />}
      </ComposedChart>
    </ChartContainer></ChartReadyFrame>
}
