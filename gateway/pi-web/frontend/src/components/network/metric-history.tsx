import { measurementLocale, formatMeasurement, unitLabel } from '@/lib/measurement'
import { activeLocale } from '../../lib/locale.ts'
import { ChartReadyFrame } from '@/components/network/chart-ready-frame'
import { Fragment, memo, useId } from 'react'
import { equipmentPercentDomain } from '@/lib/equipment-history'
import { horizontalGrid } from '@/lib/history-ticks'
import { Area, AreaChart, CartesianGrid, Dot, XAxis, YAxis } from 'recharts'
import { ChartContainer, ChartTooltip, ChartTooltipContent } from '@/components/ui/chart'
import type { MetricPoint } from '@/lib/demo-metrics'
import { cn } from '@/lib/utils'
import messages from '@/locales/messages.catalog.ts'

type Props = { label: string; points: MetricPoint[]; unit?: string; color?: string; interactive?: boolean; compact?: boolean; equipment?: boolean; reference?: number; periodHours?: number }
const number = new Intl.NumberFormat(measurementLocale, { maximumFractionDigits: 1 })
const precise = new Intl.NumberFormat(measurementLocale, { maximumFractionDigits: 2 })
const time = new Intl.DateTimeFormat(activeLocale, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const seconds = new Intl.RelativeTimeFormat(activeLocale, { numeric: 'auto', style: 'short' })

function MetricHistory({ label, points, unit = '%', color = 'var(--network-resource)', interactive = true, compact = false, equipment = false, reference = 0, periodHours = 24 }: Props) {
  const reading = equipment ? precise : number
  const t = messages.network
  const lastObserved = points.findLastIndex(({ value }) => value !== null && Number.isFinite(value))
  const gradientId = `metric-fill-${useId().replace(/:/g, '')}`
  const relativeTime = (hour: number) => Math.abs(hour) < 1 / 60
    ? seconds.format(Math.min(0, Math.round(hour * 3600)), 'second')
    : t.hoursAgo.replace('{hours}', number.format(Math.abs(hour)))
  return <><ChartReadyFrame motionKey={periodHours} compact><ChartContainer config={{ value: { label, color } }} initialDimension={{ width: 240, height: equipment ? 133 : compact ? 32 : 64 }} className={cn('w-full min-w-0 aspect-auto', equipment ? 'h-[133px]' : compact ? 'h-8' : 'h-16')}>
    <AreaChart accessibilityLayer={false} aria-label={`${label}: ${messages.network.historyPeriod.label}`} data={points} margin={{ top: 8, right: 6, bottom: 4, left: 6 }}>
      <defs><linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="var(--color-value)" stopOpacity={0.18} /><stop offset="100%" stopColor="var(--color-value)" stopOpacity={0} /></linearGradient></defs>
      {equipment && <CartesianGrid {...horizontalGrid} strokeDasharray="3 4" />}
      <XAxis dataKey="hour" type="number" domain={[-periodHours, 0]} hide={!equipment}
        ticks={equipment ? [-24, -18, -12, -6, 0] : undefined} tickLine={false} axisLine={false} height={22}
        tick={{ fontSize: 11 }} tickFormatter={hour => hour === 0 ? t.now : time.format(reference + hour * 3600000)} />
      <YAxis domain={equipment && unit === '%' ? equipmentPercentDomain : ['dataMin - 1', 'dataMax + 1']} hide={!equipment}
        tickLine={false} axisLine={false} width={equipment ? 66 : 'auto'} tickCount={3} allowDecimals={!equipment || unit !== ''}
        tick={{ fontSize: 11 }} tickFormatter={value => formatMeasurement(reading.format(value), unit)} />
      {interactive && <ChartTooltip position={{ y: -64 }} allowEscapeViewBox={{ x: false, y: true }} offset={0} isAnimationActive={false} content={<ChartTooltipContent className="min-w-0" hideIndicator labelFormatter={(_label, payload) => typeof payload[0]?.payload?.hour === 'number' ? relativeTime(payload[0].payload.hour) : t.unknown} formatter={(value) => formatMeasurement(reading.format(Number(value)), unit)} />} />}
      <Area dataKey="value" type="monotoneX" stroke="var(--color-value)" fill={`url(#${gradientId})`} strokeWidth={2} dot={({ cx, cy, index }) => index === lastObserved || (equipment && index !== undefined && points[index]?.value != null && points[index-1]?.value == null && points[index+1]?.value == null) ? <Dot key={index} cx={cx} cy={cy} r={3.5} fill="var(--color-value)" stroke="var(--card)" strokeWidth={2} /> : <Fragment key={index} />} activeDot={interactive ? { r: 4, stroke: 'var(--card)', strokeWidth: 2 } : false} isAnimationActive={false} connectNulls={false} />
    </AreaChart>
  </ChartContainer></ChartReadyFrame><div className="sr-only"><table><caption>{label}: {periodHours.toLocaleString(activeLocale, { style: 'unit', unit: 'hour', unitDisplay: 'long' })}</caption><thead><tr><th scope="col">{t.time}</th><th scope="col">{label}{unit && ` (${unitLabel(unit)})`}</th></tr></thead><tbody>{points.map(({ hour, value }) => <tr key={hour}><th scope="row">{relativeTime(hour)}</th><td>{value === null ? t.noHistory : reading.format(value)}</td></tr>)}</tbody></table></div></>
}

// Al volver al resumen se reconstruyen las series. La tabla accesible y la gráfica
// solo requieren una actualización si cambia la presentación o alguna muestra.
export default memo(MetricHistory, (previous, next) =>
  previous.reference === next.reference && previous.equipment === next.equipment && previous.label === next.label && previous.unit === next.unit && previous.color === next.color &&
  previous.interactive === next.interactive && previous.compact === next.compact && previous.periodHours === next.periodHours &&
  previous.points.length === next.points.length && previous.points.every(({ hour, value }, i) =>
    hour === next.points[i].hour && Object.is(value, next.points[i].value)))
