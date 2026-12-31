import { Check as CheckIcon, TriangleAlert as TriangleAlertIcon } from 'lucide-react'
import { useIndicatorHistory } from '../network'
import { equipmentChannel } from '@/lib/equipment-history'
import { openChannelVisualization } from '@/lib/workspace-navigation'
import { noData, percent } from '@/lib/system-readings'
import * as React from 'react'
import { Dot, CartesianGrid, Line, Area, XAxis, YAxis, AreaChart } from 'recharts'
import { cn } from 'cn'
import { messages, resolveDateLocale } from './formatting.js'
import { useTooltipContext } from './context.js'
import {
  ChannelHistory,
  Chart,
  ChartLegendContent,
  ChartLineItem,
  ChartPlaceholder,
  ChartTooltipContent,
  FadeContent,
  FloatingTooltip,
  HistoryStatus,
  MetricTransition,
  ReadingHistoryChart,
  ReadingPreviewDialog,
  RechartsLegend,
  RechartsTooltip,
} from './trends.jsx'
import { periodRange, timeTicks } from './periods.js'
import { availabilitySegments, connectionSegments, gridOptions } from './series.js'
import { availabilityStates, axisDateFormat } from './resource-charts.js'
import { Dialog, DialogTrigger } from './controls.jsx'
import { ChartErrorBoundary } from './readings.jsx'
import { overviewLabels } from './labels.js'
import { StatusInformationIcon } from './status-icons.jsx'
function formatUptime(e) {
  return percent(Math.floor(e * 100) / 100)
}
function StatusChart({ className: e, statuses: t }) {
  return (
    <ul className={cn(`text-muted-foreground flex flex-wrap items-center gap-x-4 gap-y-1 text-xs`, e)}>
      {t.map((e) => (
        <li className="flex items-center gap-1.5" key={e}>
          <span aria-hidden className={cn(`h-2.5 w-1 rounded-[1px]`, availabilityColors[e].fill)} />
          {availabilityColors[e].label}
        </li>
      ))}
    </ul>
  )
}
function uptimeTooltip(e) {
  if (!e) return ``
  let t = [e.label, availabilityColors[e.status].label]
  if (e.uptime !== void 0 && e.status !== `unknown`) {
    t.push(`${availabilityLabels.availability}: ${formatUptime(e.uptime)}`)
  }
  if (e.note) {
    t.push(e.note)
  }
  return t.join(`, `)
}
function UptimeBar({ className: e, days: t, label: n }) {
  let [r, i] = React.useState(null)
  let [a, o] = React.useState({
    index: 0,
    x: 0,
    y: uptimeStepCount,
  })
  let s = React.useRef(null)
  let c = useTooltipContext()
  let l = t.length - 1
  let u = t[a.index]
  if (c) return <ChartPlaceholder className={e} height={uptimeStepCount} />
  let d = (e) => {
    let n = s.current?.offsetWidth ?? 0
    i(e)
    o({
      index: e,
      x: ((e + 0.5) / t.length) * n,
      y: s.current?.offsetHeight ?? uptimeStepCount,
    })
  }
  let f = (e) => {
    let n = s.current?.getBoundingClientRect()
    if (!n || t.length === 0) return
    let r = (e.clientX - n.left) / n.width
    d(Math.min(l, Math.max(0, Math.floor(r * t.length))))
  }
  return (
    <div className={cn(`@container relative`, e)}>
      <div
        ref={s}
        role="slider"
        tabIndex={0}
        aria-label={n}
        aria-orientation="horizontal"
        aria-valuemax={t.length}
        aria-valuemin={1}
        aria-valuenow={(r ?? l) + 1}
        aria-valuetext={uptimeTooltip(t[r ?? l])}
        data-slot="uptime-bar"
        className="focus-visible:ring-ring/50 flex h-8 cursor-default gap-px rounded-[3px] outline-none focus-visible:ring-[3px] pointer-coarse:h-11 @md:gap-0.5"
        onBlur={() => i(null)}
        onFocus={() => d(r ?? l)}
        onKeyDown={(e) => {
          let t = r ?? l
          let n =
            e.key === `ArrowLeft`
              ? t - 1
              : e.key === `ArrowRight`
                ? t + 1
                : e.key === `Home`
                  ? 0
                  : e.key === `End`
                    ? l
                    : null
          if (n !== null) {
            e.preventDefault()
            d(Math.min(l, Math.max(0, n)))
          }
        }}
        onPointerLeave={(e) => {
          if (e.pointerType !== `touch`) {
            i(null)
          }
        }}
        onPointerMove={f}
        onPointerDown={(e) => {
          e.currentTarget.focus()
          f(e)
        }}
      >
        {t.map((e, t) => (
          <span
            aria-hidden
            data-status={e.status}
            className={cn(
              `h-full min-w-0 flex-1 rounded-[2px] transition-opacity duration-150`,
              availabilityColors[e.status].fill,
              r !== null && r !== t && `opacity-50`,
            )}
            key={`${e.label}-${t}`}
          />
        ))}
      </div>
      {u && (
        <FloatingTooltip active={r !== null} flip={a.index > t.length / 2} x={a.x} y={a.y}>
          <span className="font-medium">{u.label}</span>
          <ChartLineItem
            color={availabilityColors[u.status].color}
            name={availabilityColors[u.status].label}
            value={u.uptime !== void 0 && u.status !== `unknown` ? formatUptime(u.uptime) : ``}
          />
          {u.note && <span className="text-muted-foreground max-w-48">{u.note}</span>}
        </FloatingTooltip>
      )}
    </div>
  )
}
function useChartBounds() {
  let [e, t] = React.useState(null)
  let [n, r] = React.useState(800)
  React.useEffect(() => {
    if (!e) return
    let t = new ResizeObserver(([e]) => r(Math.floor(e.contentRect.width)))
    t.observe(e)
    return () => t.disconnect()
  }, [e])
  return {
    setElement: t,
    width: n,
  }
}
function ConnectionsChart({ data: e, period: t, label: n }) {
  let { setElement: r, width: i } = useChartBounds()
  return e.some(({ total: e }) => e !== null) ? (
    <MetricTransition motionKey={`${t.start}:${t.end}`}>
      <Chart
        ref={r}
        config={{
          lora: {
            label: messages.operationalLog.lora,
            color: `var(--transport-lora)`,
          },
          nbiot: {
            label: messages.operationalLog.nbiot,
            color: `var(--transport-nbiot)`,
          },
          total: {
            label: resourceLabels.total,
          },
        }}
        initialDimension={{
          width: 800,
          height: 320,
        }}
        className={`reading-history-chart h-full w-full aspect-auto [&_.recharts-surface]:overflow-visible`}
        data-gateway-history="connections"
      >
        <AreaChart
          accessibilityLayer
          aria-label={n}
          data={e}
          margin={{
            top: 8,
            right: 0,
            bottom: 0,
            left: 0,
          }}
        >
          <CartesianGrid {...gridOptions} />
          <XAxis
            dataKey="timestamp"
            type="number"
            domain={[t.start, t.end]}
            ticks={timeTicks(t, i)}
            interval="preserveStartEnd"
            tick={{
              fill: `var(--muted-foreground)`,
            }}
            tickFormatter={(e) => axisDateFormat(e, t)}
            minTickGap={24}
            tickLine={false}
            axisLine={false}
            tickMargin={8}
          />
          <YAxis
            width="auto"
            domain={[0, (e) => Math.max(1, Math.ceil(e))]}
            allowDecimals={false}
            tick={{
              fill: `var(--muted-foreground)`,
            }}
            tickLine={false}
            axisLine={false}
            tickMargin={8}
          />
          <RechartsTooltip
            isAnimationActive={false}
            content={({ payload: e, active: t }) => {
              let r = e?.[0]?.payload
              return (
                <ChartTooltipContent
                  active={t}
                  payload={
                    r?.total == null
                      ? []
                      : [
                          ...(e ?? []),
                          {
                            name: `total`,
                            dataKey: `total`,
                            graphicalItemId: `total`,
                            value: r.total,
                            color: `var(--foreground)`,
                          },
                        ]
                  }
                  labelFormatter={() => (r ? dateTimeFormat.format(r.timestamp) : n)}
                  labelClassName="w-full text-center"
                  className={`[&_.font-mono]:font-sans`}
                />
              )
            }}
          />
          <RechartsLegend content={<ChartLegendContent />} />
          {[`lora`, `nbiot`].map((e) => (
            <Area
              dataKey={e}
              name={e}
              type="stepAfter"
              stackId="nodes"
              stroke="none"
              fill={`var(--color-${e})`}
              fillOpacity={0.25}
              dot={false}
              activeDot={({ cx: t, cy: n, payload: r }) =>
                (r[e] ?? 0) > 0 ? (
                  <Dot
                    cx={t}
                    cy={n}
                    r={4}
                    fill={`var(--color-${e})`}
                    stroke="var(--popover)"
                    strokeWidth={2}
                  />
                ) : null
              }
              connectNulls={false}
              isAnimationActive={false}
              key={e}
            />
          ))}
          {[`lora`, `nbiot`].map((t) => (
            <Line
              data={connectionSegments(e, t)}
              dataKey="value"
              type="linear"
              stroke={`var(--color-${t})`}
              strokeWidth={2}
              dot={false}
              activeDot={false}
              tooltipType="none"
              legendType="none"
              connectNulls={false}
              isAnimationActive={false}
              key={`${t}-outline`}
            />
          ))}
        </AreaChart>
      </Chart>
    </MetricTransition>
  ) : (
    <HistoryStatus state="empty" />
  )
}
function AvailabilityChart({ segments: e = [], observedBars: t, period: n, label: r }) {
  let i = t ?? availabilitySegments(e, n)
  if (!i.length) return <HistoryStatus state="empty" />
  let a = i.map(({ startMs: e, endMs: t, percentage: n, state: r }) => ({
    label: resourceLabels.interval
      .replace(`{start}`, dateTimeFormat.format(e))
      .replace(`{end}`, dateTimeFormat.format(t)),
    status: availabilityStates[r],
    uptime: n ?? void 0,
  }))
  return (
    <div className="flex h-full w-full flex-col gap-3" data-gateway-history="availability">
      <FadeContent motionKey={`${n.start}:${n.end}`}>
        <UptimeBar days={a} label={r} />
      </FadeContent>
      <div className="flex justify-between gap-4 text-xs text-muted-foreground">
        <span>{dateTimeFormat.format(n.start)}</span>
        <span className="text-right">{dateTimeFormat.format(n.end)}</span>
      </div>
      <StatusChart statuses={[`operational`, `partial`, `major`, `unknown`]} />
    </div>
  )
}
const ResourceHistoryView = React.lazy(() =>
  Promise.resolve().then(() => ({
    default: ReadingHistoryChart,
  })),
)
const AvailabilityHistoryView = React.lazy(() =>
  Promise.resolve()
    .then(() => ({
      GatewayAvailabilityChart: AvailabilityChart,
      GatewayConnectionsChart: ConnectionsChart,
    }))
    .then((e) => ({
      default: e.GatewayAvailabilityChart,
    })),
)
function HostResourceMetric({ hostName, host, id, label, value, maximum, display, reference }) {
  const [open, setOpen] = React.useState(false)
  const [period, setPeriod] = React.useState(() => periodRange('now-24h', reference))
  const history = useIndicatorHistory(host, id, period, open)
  const channel = equipmentChannel(host, id)
  const summary = id === 'availability' || id === 'coverage'
  const availabilityTitle =
    host === 'gateway' ? messages.network.gatewayCatalog.availability : messages.network.gatewayHistory.availability
  const metricTitle = id === 'availability' ? availabilityTitle : label
  const historyTitle = summary ? `${metricTitle} · ${messages.network.historyPeriod.presets[period.preset]}` : label
  const unit = id === 'online' ? '' : '%'
  function chart() {
    if (id === 'online' || id === 'dutyCycle')
      return (
        <ChannelHistory
          equipment
          channel={channel}
          label={label}
          unit={unit}
          period={period}
          maximum={id === 'dutyCycle' ? maximum : undefined}
        />
      )
    if (history.failed || !history.ready)
      return <HistoryStatus state={history.failed ? 'error' : 'loading'} />
    if (id === 'availability')
      return <AvailabilityHistoryView label={historyTitle} observedBars={history.bars} period={period} />
    return (
      <ResourceHistoryView
        equipment
        label={historyTitle}
        data={history.points ?? []}
        unit={unit}
        period={period}
        percentageAxis
      />
    )
  }
  return (
    <Dialog
      open={open}
      onOpenChange={function (next) {
        if (next) setPeriod(periodRange('now-24h', reference))
        setOpen(next)
      }}
    >
      <DialogTrigger
        className="absolute inset-0 z-10 cursor-pointer rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
        data-no-drag="true"
        aria-label={overviewLabels.openReadingHistory.replace('{metric}', label).replace('{name}', hostName)}
      />
      <ReadingPreviewDialog
        label={historyTitle}
        name={hostName}
        value={summary ? history.percentage : value}
        valueText={id === 'online' ? display : undefined}
        emptyValueText={noData}
        maximumFractionDigits={2}
        unit={unit}
        lastReading={null}
        period={period}
        reference={reference}
        onPeriodChange={setPeriod}
        onViewMore={
          channel === null
            ? undefined
            : () => {
                setOpen(false)
                openChannelVisualization(channel, period)
              }
        }
        compactChart={id === 'availability'}
      >
        {open && (
          <ChartErrorBoundary>
            <React.Suspense fallback={<HistoryStatus state="loading" />}>{chart()}</React.Suspense>
          </ChartErrorBoundary>
        )}
      </ReadingPreviewDialog>
    </Dialog>
  )
}
const healthColors = {
  bad: `text-destructive`,
  good: `text-status-success`,
  info: `text-status-info`,
  neutral: `text-muted-foreground`,
  warning: `text-status-warning`,
}
function normalizeGauge(e, t, n) {
  let r = n - t
  return r <= 0 ? 0 : Math.min(1, Math.max(0, (e - t) / r))
}
function buildBands(e, t) {
  return t.length === 0
    ? void 0
    : t.find((n, r) => e >= n.from && (e < n.to || (r === t.length - 1 && e <= n.to))) ||
        (e < t[0].from ? t[0] : t[t.length - 1])
}
function useInView(e = {}) {
  let { rootMargin: t = `0px`, threshold: n = 1 } = e
  let r = React.useRef(null)
  let [i, a] = React.useState(false)
  React.useLayoutEffect(() => {
    let e = r.current
    if (!e) return
    let i = new IntersectionObserver(
      ([e]) => {
        a(e.isIntersecting)
      },
      {
        threshold: n,
        rootMargin: t,
      },
    )
    i.observe(e)
    return () => {
      i.disconnect()
    }
  }, [t, n])
  return {
    isInView: i,
    ref: r,
  }
}
function useVisibleBar(e) {
  let { isInView: t, ref: n } = useInView({
    threshold: 0.3,
  })
  let [r, i] = React.useState(!e)
  React.useEffect(() => {
    if (!e || !t) return
    let n = requestAnimationFrame(() => i(true))
    return () => cancelAnimationFrame(n)
  }, [e, t])
  return {
    ref: n,
    revealed: r,
  }
}
const resourceStates = {
  caution: {
    icon: <TriangleAlertIcon aria-hidden />,
    soft: `bg-status-warning/10 text-status-warning`,
    stroke: `stroke-status-warning`,
    swatch: `bg-status-warning`,
    text: healthColors.warning,
    tone: `warning`,
  },
  critical: {
    icon: <TriangleAlertIcon aria-hidden />,
    soft: `bg-destructive/10 text-destructive`,
    stroke: `stroke-destructive`,
    swatch: `bg-destructive`,
    text: healthColors.bad,
    tone: `bad`,
  },
  neutral: {
    icon: <StatusInformationIcon aria-hidden />,
    soft: `bg-muted text-foreground`,
    stroke: `stroke-muted-foreground`,
    swatch: `bg-muted-foreground`,
    text: healthColors.neutral,
    tone: `neutral`,
  },
  positive: {
    icon: <CheckIcon aria-hidden />,
    soft: `bg-status-success/10 text-status-success`,
    stroke: `stroke-status-success`,
    swatch: `bg-status-success`,
    text: healthColors.good,
    tone: `good`,
  },
}
const gaugeSurface = `var(--gauge-surface, var(--color-card))`
const roundCoordinate = (e) => Math.round(e * 100) / 100
function gaugePoint(e, t) {
  let n = (e * Math.PI) / 180
  return {
    x: roundCoordinate(50 + t * Math.sin(n)),
    y: roundCoordinate(50 - t * Math.cos(n)),
  }
}
function gaugeArc(e, t, n) {
  let r = gaugePoint(e, n)
  let i = gaugePoint(t, n)
  let a = +(t - e > 180)
  return `M ${r.x} ${r.y} A ${n} ${n} 0 ${a} 1 ${i.x} ${i.y}`
}
function AnimatedBands({
  animated: e = true,
  bands: t = [],
  children: n,
  className: r,
  color: i = `var(--color-chart-2)`,
  colorByBand: a = false,
  fillStyle: o = `solid`,
  formatScale: s,
  indicator: c = `fill`,
  label: l,
  max: u = 100,
  min: d = 0,
  origin: f = d,
  sweep: p = 180,
  target: m,
  thickness: h = 10,
  value: g,
  valueText: _,
}) {
  let v = React.useId()
  let y = c === `fill` && o === `gradient-marker`
  let { ref: b, revealed: S } = useVisibleBar(e)
  let C = useTooltipContext()
  let w = 46 - h / 2
  let T = -p / 2
  let E = p / 2
  let D = (e) => T + normalizeGauge(e, d, u) * p
  let O = gaugePoint(E, w)
  let k = roundCoordinate(Math.max(O.y, 50) + h / 2 + 4)
  let A = gaugeArc(T, E, w)
  let j = buildBands(g, t)
  let M = normalizeGauge(g, d, u)
  let N = normalizeGauge(f, d, u)
  let P = S ? M : N
  let F = Math.min(N, P) * 100
  let I = Math.abs(P - N) * 100
  let L = (h / 2 / ((w * p * Math.PI) / 180)) * 100
  let R = F > 0 ? L : 0
  let z = F + I < 100 ? L : 0
  let B = F + R
  let V = Math.max(0, I - R - z)
  let H = c === `marker` ? w : w - h / 2 - 2.5 - 3 / 2
  let ee = c === `marker` ? h : 3
  let te = (1.5 / H) * (180 / Math.PI)
  let ne = gaugePoint(D(d + P * (u - d)), w)
  let re =
    a && j
      ? `var(--color-${
          {
            positive: `status-success`,
            caution: `status-warning`,
            critical: `destructive`,
            neutral: `muted-foreground`,
          }[j.tone]
        })`
      : i
  let ie = `duration-1000 ease-[cubic-bezier(0.33,1,0.68,1)] motion-reduce:transition-none`
  let ae = `${gaugePoint(T, w).x}%`
  return (
    <div
      ref={b}
      role={C ? void 0 : `meter`}
      aria-label={C ? void 0 : l}
      aria-valuemax={C ? void 0 : u}
      aria-valuemin={C ? void 0 : d}
      aria-valuenow={C ? void 0 : g}
      aria-valuetext={C ? void 0 : _}
      className={cn(`relative shrink-0`, r)}
    >
      <div className="relative">
        <svg
          aria-hidden
          viewBox={`0 0 100 ${k}`}
          className={cn(
            `block h-auto w-full overflow-visible`,
            C === `loading` && `animate-pulse motion-reduce:animate-none`,
          )}
          fill="none"
        >
          {y && !C && (
            <defs>
              <linearGradient id={v} x1="0%" y1="100%" x2="100%" y2="0%">
                <stop offset="0%" stopColor={re} stopOpacity=".35" />
                <stop offset="68%" stopColor={re} />
              </linearGradient>
            </defs>
          )}
          {(C || c === `fill` || t.length === 0) && (
            <path
              d={A}
              className="stroke-muted"
              style={
                y && !C
                  ? {
                      stroke: `color-mix(in oklch, ${re} 16%, transparent)`,
                    }
                  : void 0
              }
              strokeLinecap={c === `fill` ? `round` : `butt`}
              strokeWidth={h}
            />
          )}
          {!C &&
            t.map((e, n) => {
              // El 100 % exacto se señala con una marca final, sin adelantar el umbral.
              const tick = e.from === e.to
              const next = t[n + 1]
              const endTick = next && next.from === next.to
              const r = D(e.from) + (tick ? -te : n > 0 ? te / 2 : 0)
              const i = D(e.to) + (tick ? te : endTick ? -te * 3 : next ? -te / 2 : 0)
              return i <= r ? null : (
                <path
                  d={gaugeArc(r, i, H)}
                  className={resourceStates[e.tone].stroke}
                  strokeWidth={ee}
                  strokeLinecap={tick ? 'round' : 'butt'}
                  key={e.label}
                />
              )
            })}
          {!C && c === `fill` && (
            <path
              d={A}
              pathLength={100}
              className={cn(
                `transition-[stroke-dasharray,stroke-dashoffset]`,
                ie,
                a && j && resourceStates[j.tone].stroke,
              )}
              style={
                y
                  ? {
                      stroke: `url(#${v})`,
                    }
                  : a && j
                    ? void 0
                    : {
                        stroke: i,
                      }
              }
              strokeDasharray={`${roundCoordinate(V)} ${roundCoordinate(200 - V)}`}
              strokeDashoffset={roundCoordinate(200 - B)}
              strokeLinecap="round"
              strokeOpacity={+(I > 0)}
              strokeWidth={h}
            />
          )}
          {!C && y && (
            <circle
              cx={ne.x}
              cy={ne.y}
              r={h / 2 - 0.5}
              className={cn(`transition-[cx,cy]`, ie)}
              fill={re}
              stroke={gaugeSurface}
              strokeWidth={1.5}
            />
          )}
          {!C && m !== void 0 && m >= d && m <= u && (
            <g strokeLinecap="round">
              {[
                {
                  stroke: gaugeSurface,
                  width: 5,
                },
                {
                  stroke: `var(--color-foreground)`,
                  width: 2,
                },
              ].map((e) => {
                let t = D(m)
                let n = gaugePoint(t, w - h / 2 - 2.5)
                let r = gaugePoint(t, w + h / 2 + 2.5)
                return (
                  <line
                    stroke={e.stroke}
                    strokeWidth={e.width}
                    x1={n.x}
                    x2={r.x}
                    y1={n.y}
                    y2={r.y}
                    key={e.width}
                  />
                )
              })}
            </g>
          )}
          {!C && c === `marker` && (
            <g
              className={cn(`transition-transform`, ie)}
              style={{
                transform: `rotate(${roundCoordinate(T + P * p)}deg)`,
                transformOrigin: `50px 50px`,
              }}
            >
              <circle
                className="stroke-foreground"
                cx={50}
                fill={gaugeSurface}
                cy={50 - w}
                r={h / 2 + 1}
                strokeWidth={2.5}
              />
            </g>
          )}
        </svg>
        {n && (
          <div
            aria-hidden={!C || void 0}
            className={cn(
              `absolute inset-x-0 flex flex-col items-center text-center`,
              p === 180 ? `bottom-0 justify-end` : `-translate-y-1/2`,
            )}
            style={
              p === 180
                ? void 0
                : {
                    top: `${(50 / k) * 100}%`,
                  }
            }
          >
            {n}
          </div>
        )}
      </div>
      {s && (
        <div
          aria-hidden
          className="text-muted-foreground mt-1 flex justify-between text-xs tabular-nums"
          style={{
            paddingInline: p === 180 ? 0 : ae,
          }}
        >
          <span>{s(d)}</span>
          <span>{s(u)}</span>
        </div>
      )}
    </div>
  )
}
const availabilityLabels = messages.network.gatewayHistory
const availabilityColors = {
  operational: {
    color: `var(--availability-available)`,
    fill: `bg-(--availability-available)`,
    label: availabilityLabels.states.available,
  },
  partial: {
    color: `var(--availability-interrupted)`,
    fill: `bg-(--availability-interrupted)`,
    label: availabilityLabels.states.interrupted,
  },
  major: {
    color: `var(--availability-unavailable)`,
    fill: `bg-(--availability-unavailable)`,
    label: availabilityLabels.states.unavailable,
  },
  unknown: {
    color: `var(--availability-unknown)`,
    fill: `bg-(--availability-unknown)`,
    label: availabilityLabels.states.unknown,
  },
}
const uptimeStepCount = 32
const resourceLabels = messages.network.gatewayHistory
const dateTimeFormat = resolveDateLocale({
  day: `numeric`,
  month: `short`,
  hour: `2-digit`,
  minute: `2-digit`,
})
export { AnimatedBands, HostResourceMetric }
