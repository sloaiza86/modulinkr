import { LoadingPanel } from '@/components/ui/workspace-loading'
import { ChevronRight as ChevronRightIcon, X as XIcon } from 'lucide-react'
import { getHistory, getStrictHistoryBatch, historySeries, SessionExpired } from '@/lib/network-api'
import { historyInterpolation, minMaxHistory } from '@/lib/history-downsampling'
import { equipmentPercentAxis, equipmentTrace } from '@/lib/equipment-trace'
import { percent } from '@/lib/system-readings'
import { transportHistory } from '@/lib/history-transport'
import { usesSingular } from '@/lib/locale'
import { geoLabels, networkText } from './labels.js'
import { isNodeCountChannel, nodeCountAxis } from '@/lib/equipment-history'
import { nodeHistoryCache } from '@/lib/node-history-cache'
import * as React from 'react'
import {
  ResponsiveContainer,
  DefaultLegendContent,
  Legend,
  Tooltip,
  Dot,
  ReferenceLine,
  CartesianGrid,
  Line,
  Area,
  XAxis,
  YAxis,
  ComposedChart,
} from 'recharts'
import { cn } from 'cn'
import {
  numericLocale,
  formattedValue,
  locale,
  messages,
  resolveDateLocale,
  unitParts,
} from './formatting.js'
import {
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  ToggleGroup,
  ToggleGroupItem,
  WorkspaceButton,
  WorkspaceCard,
} from './controls.jsx'
import { periodRange, timeTicks } from './periods.js'
import { Alert, AlertDescription, Empty, EmptyDescription, EmptyHeader } from './feedback.jsx'
import { useTooltipContext } from './context.js'
import { gridOptions, radioDashes, radioLegend, historyNumber } from './series.js'
function Quantity({ value: e, unit: t, unitClassName: n }) {
  let r = unitParts(e, t)
  return (
    <React.Fragment>
      {r.prefix && <span className={n}>{r.prefix}</span>}
      {r.value}
      {r.suffix && <span className={n}>{r.suffix}</span>}
    </React.Fragment>
  )
}
const periodPresets = [`now-1h`, `now-24h`, `now-7d`, `now-30d`]
function PeriodSelector({ period: e, reference: t, onChange: n }) {
  let r = periodPresets.find((t) => t === e.preset)
  return (
    <ToggleGroup
      size="sm"
      spacing={0.5}
      className="shrink-0 rounded-full bg-muted p-0.5 data-[size=sm]:rounded-full"
      aria-label={messages.network.historyPeriod.label}
      value={r ? [r] : []}
      onValueChange={(e) => {
        let r = periodPresets.find((t) => t === e[0])
        if (r) {
          n(periodRange(r, t ?? Date.now()))
        }
      }}
    >
      {periodPresets.map((e) => (
        <ToggleGroupItem
          value={e}
          aria-label={messages.network.historyPeriod.presets[e]}
          className="h-6 min-w-8 rounded-full px-1 text-xs font-normal text-muted-foreground hover:text-foreground aria-pressed:bg-card aria-pressed:font-medium aria-pressed:text-foreground aria-pressed:shadow-xs data-[state=on]:bg-card motion-reduce:transition-none max-md:min-h-11 max-md:min-w-11 pointer-coarse:min-h-11 pointer-coarse:min-w-11"
          key={e}
        >
          {messages.network.compactPeriods[e]}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  )
}
function HistoryStatus({ state: e }) {
  let t = messages.network
  return e === `loading` ? (
    <LoadingPanel chart label={t.readingHistoryLoading} />
  ) : e === `error` ? (
    <div className="flex h-full items-center">
      <Alert variant="destructive">
        <AlertDescription>{t.readingHistoryError}</AlertDescription>
      </Alert>
    </div>
  ) : (
    <Empty role="status" className="h-full">
      <EmptyHeader>
        <EmptyDescription>{messages.bench.noData}</EmptyDescription>
      </EmptyHeader>
    </Empty>
  )
}
function TransitionProvider({ children: e }) {
  let [t] = React.useState(() => {
    let e
    let t = false
    return (n) => {
      if (e !== n) {
        t = e !== void 0
        e = n
      }
      return t
    }
  })
  return <TransitionContext.Provider value={t}>{e}</TransitionContext.Provider>
}
function useTransitionState(e, t, n, r) {
  let i = React.useContext(TransitionContext)
  let a = React.useRef(new WeakMap())
  React.useLayoutEffect(() => {
    if (!n || !e) return
    let o = a.current
    let s = window.matchMedia(`(prefers-reduced-motion: reduce)`)
    let c = []
    let l = () => {
      let n = r ? e.querySelectorAll(seriesSelector) : [e]
      for (let e of n) {
        if (o.get(e) === t || (r && !e.querySelector(`path[d], circle`))) continue
        o.set(e, t)
        let n = i(t)
        if (s.matches || typeof e.animate != `function`) continue
        let a = e.animate(
          [
            {
              clipPath: n ? `inset(-8px -8px -8px 95%)` : `inset(-8px 100% -8px -8px)`,
              opacity: n ? 0.5 : 0.6,
            },
            {
              clipPath: `inset(-8px -8px -8px -8px)`,
              opacity: 1,
            },
          ],
          {
            duration: n ? 450 : 600,
            easing: `cubic-bezier(.16, 1, .3, 1)`,
          },
        )
        c.push({
          animation: a,
          layer: e,
        })
      }
    }
    let u = r ? new MutationObserver(l) : null
    u?.observe(e, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: [`d`],
    })
    l()
    let d = ({ matches: e }) => {
      if (e) {
        c.forEach(({ animation: e }) => e.cancel())
      }
    }
    s.addEventListener(`change`, d)
    return () => {
      u?.disconnect()
      s.removeEventListener(`change`, d)
      for (let { animation: e, layer: t } of c) {
        if (e.playState !== `finished` && !s.matches) {
          o.delete(t)
        }
        e.cancel()
      }
    }
  }, [e, i, t, n, r])
}
function FadeContent({ children: e, motionKey: t }) {
  let [n, r] = React.useState(null)
  useTransitionState(n, t, true, false)
  return <div ref={r}>{e}</div>
}
function MetricTransition({ children: e, motionKey: t, compact: n = false }) {
  let [r, i] = React.useState(null)
  let [a, o] = React.useState(false)
  React.useEffect(() => {
    if (!r) return
    let e = () => {
      let e = r.querySelector(`.recharts-wrapper > svg.recharts-surface`)
      let t = {
        width: r.clientWidth,
        height: r.clientHeight,
      }
      let n = Number(e?.getAttribute(`width`))
      let i = Number(e?.getAttribute(`height`))
      o(!!e && t.width > 0 && t.height > 0 && i > 0 && Math.abs(n - t.width) < 2)
    }
    let t = new ResizeObserver(e)
    let n = new MutationObserver(e)
    t.observe(r)
    n.observe(r, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: [`width`, `height`],
    })
    e()
    return () => {
      t.disconnect()
      n.disconnect()
    }
  }, [r])
  useTransitionState(r, t, a, true)
  return (
    <div
      ref={i}
      className="relative flex h-full min-h-0 w-full min-w-0 flex-1 flex-col"
      aria-busy={!a}
      data-chart-ready={a}
    >
      <div
        className="flex min-h-0 w-full grow flex-col"
        style={{
          visibility: a ? `visible` : `hidden`,
        }}
        aria-hidden={!a}
      >
        {e}
      </div>
      {!a && !n && (
        <div className="absolute inset-0">
          <HistoryStatus state="loading" />
        </div>
      )}
    </div>
  )
}
const TransitionContext = React.createContext(() => false)
const seriesSelector = `.recharts-area, .recharts-line`
const previewLabels = messages.network
const PreviewColumnContext = React.createContext(void 0)
function ReadingPreviewDialog({
  previewColumn: e,
  label: t,
  name: n,
  value: r,
  unit: i,
  lastReading: a,
  period: o,
  reference: s,
  onPeriodChange: c,
  onViewMore: l,
  children: u,
  valueText: d,
  emptyValueText: f = previewLabels.unknown,
  maximumFractionDigits: p = 1,
  compactChart: m = false,
}) {
  let h = React.useContext(PreviewColumnContext)
  let g = e ?? h
  let _ = new Intl.NumberFormat(numericLocale, {
    maximumFractionDigits: p,
  })
  return (
    <DialogContent
      showCloseButton={false}
      overlayClassName="reading-history-backdrop"
      className={cn(
        `flex max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] min-w-0 max-w-4xl flex-col gap-0 overflow-hidden p-0 sm:max-w-4xl`,
        g === 0 ? `realPopup7` : g ? `readPopup30 col6` + g : ``,
      )}
      data-review-column={g}
      data-reading-history="true"
    >
      <div className="grid shrink-0 gap-4 px-4 pt-4 sm:px-6 sm:pt-6 md:grid-cols-[minmax(0,1fr)_auto] md:items-end md:gap-6">
        <div className="flex min-w-0 flex-col gap-3">
          <DialogHeader className="min-w-0 gap-1 pr-12">
            <DialogTitle className="wrap-anywhere">{t}</DialogTitle>
            <DialogDescription className="wrap-anywhere">{n}</DialogDescription>
          </DialogHeader>
          <div className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-1">
            <p className="text-3xl font-semibold tracking-tight tabular-nums">
              {r == null ? (
                f
              ) : (
                <Quantity
                  value={d ?? _.format(r)}
                  unit={i}
                  unitClassName="text-lg font-normal text-muted-foreground"
                />
              )}
            </p>
            {r != null && a && <p className="text-sm text-muted-foreground">{a}</p>}
          </div>
        </div>
        <div className="min-w-0">
          <PeriodSelector period={o} reference={s} onChange={c} />
        </div>
      </div>
      <div
        className="flex min-h-0 flex-col overflow-y-auto px-4 pt-6 sm:px-6"
        data-reading-history-scroll="true"
      >
        <div
          className={cn(`min-h-0 w-full shrink`, m ? `h-32 sm:h-36` : `h-60 sm:h-80`)}
          data-reading-history-frame="true"
        >
          <TransitionProvider>{u}</TransitionProvider>
        </div>
      </div>
      <DialogFooter className="mx-0 mt-4 mb-0 shrink-0 flex-row justify-end px-4 sm:px-6">
        <WorkspaceButton type="button" variant="ghost" size="sm" onClick={l}>
          {previewLabels.viewMoreData}
          <ChevronRightIcon data-icon="inline-end" />
        </WorkspaceButton>
      </DialogFooter>
      <DialogClose
        render={
          <WorkspaceButton
            variant="ghost"
            size="comfortable"
            className="absolute top-2 right-2 aspect-square px-0"
          />
        }
      >
        <XIcon />
        <span className="sr-only">{messages.common.close}</span>
      </DialogClose>
    </DialogContent>
  )
}
function ModuleGrid({ className: e, ...t }) {
  return <div className={cn(`module-grid`, e)} {...t} />
}
function ModuleCard({ kind: e, className: t, ...n }) {
  return <WorkspaceCard className={cn(`module-card`, t)} data-module-kind={e} {...n} />
}
function ChartTip({ children: e }) {
  return (
    <div className="bg-popover text-popover-foreground grid min-w-32 items-start gap-1.5 rounded-md px-2.5 py-1.5 text-xs shadow-md ring-1 ring-foreground/10">
      {e}
    </div>
  )
}
function ChartLineItem({ color: e, name: t, value: n }) {
  return (
    <div className="flex items-center gap-1.5">
      {e !== void 0 && (
        <div
          className="size-2.5 shrink-0 rounded-[2px]"
          style={{
            backgroundColor: e,
          }}
        />
      )}
      {t !== void 0 && <span className="text-muted-foreground">{t}</span>}
      <span className="ml-auto pl-3 font-medium tabular-nums">{n}</span>
    </div>
  )
}
function FloatingTooltip({ active: e, children: t, flip: n, x: r, y: i }) {
  let a = React.useRef(null)
  let [o, s] = React.useState(0)
  React.useLayoutEffect(() => {
    let t = a.current
    let i = t?.parentElement
    if (!e || !t || !i) return
    let o = () => {
      let e = n ? r - 10 - t.offsetWidth : r + 10
      s(Math.max(0, Math.min(e, i.clientWidth - t.offsetWidth)))
    }
    o()
    let c = new ResizeObserver(o)
    c.observe(i)
    c.observe(t)
    return () => c.disconnect()
  }, [e, n, r])
  return e ? (
    <div
      ref={a}
      aria-hidden
      className="pointer-events-none absolute top-0 left-0 z-10 w-max max-w-full transition-transform duration-400 ease-out motion-reduce:transition-none"
      style={{
        transform: `translate(${o}px, ${i + 10}px)`,
      }}
    >
      <ChartTip>{t}</ChartTip>
    </div>
  ) : null
}
function ChartPlaceholder({ className: e, height: t = 180 }) {
  let n = useTooltipContext()
  return (
    <div
      aria-hidden
      data-slot="chart-placeholder"
      className={cn(
        `w-full`,
        n === `loading`
          ? `bg-muted animate-pulse rounded-md motion-reduce:animate-none`
          : `border-b border-dashed`,
        e,
      )}
      style={{
        height: t,
      }}
    />
  )
}
function useChartContext() {
  let e = React.useContext(ChartContext)
  if (!e) throw Error(`useChart must be used within a <ChartContainer />`)
  return e
}
function Chart({
  id: e,
  className: t,
  children: n,
  config: r,
  initialDimension: i = defaultChartSize,
  onResize,
  ...a
}) {
  let o = React.useId()
  let s = `chart-${e ?? o.replace(/:/g, ``)}`
  return (
    <ChartContext.Provider
      value={{
        config: r,
      }}
    >
      <div
        data-slot="chart"
        data-chart={s}
        className={cn(
          `flex aspect-video justify-center text-xs [&_.recharts-cartesian-axis-tick_text]:fill-muted-foreground [&_.recharts-cartesian-grid_line[stroke='#ccc']]:stroke-border/50 [&_.recharts-curve.recharts-tooltip-cursor]:stroke-border [&_.recharts-dot[stroke='#fff']]:stroke-transparent [&_.recharts-layer]:outline-hidden [&_.recharts-polar-grid_[stroke='#ccc']]:stroke-border [&_.recharts-radial-bar-background-sector]:fill-muted [&_.recharts-rectangle.recharts-tooltip-cursor]:fill-muted [&_.recharts-reference-line_[stroke='#ccc']]:stroke-border [&_.recharts-sector]:outline-hidden [&_.recharts-sector[stroke='#fff']]:stroke-transparent [&_.recharts-surface]:outline-hidden`,
          t,
        )}
        {...a}
      >
        <ChartStyle id={s} config={r} />
        <ResponsiveContainer initialDimension={i} onResize={onResize}>{n}</ResponsiveContainer>
      </div>
    </ChartContext.Provider>
  )
}
function ChartTooltipContent({
  active: e,
  payload: t,
  className: n,
  indicator: r = `dot`,
  hideLabel: i = false,
  hideIndicator: a = false,
  label: o,
  labelFormatter: s,
  labelClassName: c,
  formatter: l,
  color: u,
  nameKey: d,
  labelKey: f,
}) {
  let { config: p } = useChartContext()
  let m = React.useMemo(() => {
    if (i || !t?.length) return null
    let [e] = t
    let n = `${f ?? e?.dataKey ?? e?.name ?? `value`}`
    let r = payloadConfig(p, e, n)
    let a = !f && typeof o == `string` ? (p[o]?.label ?? o) : r?.label
    return s ? (
      <div className={cn(`font-medium`, c)}>{s(a, t)}</div>
    ) : a ? (
      <div className={cn(`font-medium`, c)}>{a}</div>
    ) : null
  }, [o, s, t, i, c, p, f])
  if (!e || !t?.length) return null
  let h = t.length === 1 && r !== `dot`
  return (
    <div
      className={cn(
        `grid min-w-32 items-start gap-1.5 rounded-lg border border-border/50 bg-background px-2.5 py-1.5 text-xs shadow-xl`,
        n,
      )}
    >
      {h ? null : m}
      <div className="grid gap-1.5">
        {t
          .filter((e) => e.type !== `none`)
          .map((e, t) => {
            let n = `${d ?? e.name ?? e.dataKey ?? `value`}`
            let i = payloadConfig(p, e, n)
            let o = u ?? e.payload?.fill ?? e.color
            return (
              <div
                className={cn(
                  `flex w-full flex-wrap items-stretch gap-2 [&>svg]:h-2.5 [&>svg]:w-2.5 [&>svg]:text-muted-foreground`,
                  r === `dot` && `items-center`,
                )}
                key={t}
              >
                {l && e?.value !== void 0 && e.name ? (
                  l(e.value, e.name, e, t, e.payload)
                ) : (
                  <React.Fragment>
                    {i?.icon ? (
                      <i.icon />
                    ) : (
                      !a && (
                        <div
                          className={cn(`shrink-0 rounded-[2px] border-(--color-border) bg-(--color-bg)`, {
                            'h-2.5 w-2.5': r === `dot`,
                            'w-1': r === `line`,
                            'w-0 border-[1.5px] border-dashed bg-transparent': r === `dashed`,
                            'my-0.5': h && r === `dashed`,
                          })}
                          style={{
                            '--color-bg': o,
                            '--color-border': o,
                          }}
                        />
                      )
                    )}
                    <div
                      className={cn(
                        `flex flex-1 justify-between leading-none`,
                        h ? `items-end` : `items-center`,
                      )}
                    >
                      <div className="grid gap-1.5">
                        {h ? m : null}
                        <span className="text-muted-foreground">{i?.label ?? e.name}</span>
                      </div>
                      {e.value != null && (
                        <span className="font-mono font-medium text-foreground tabular-nums">
                          {typeof e.value == `number` ? e.value.toLocaleString(locale) : String(e.value)}
                        </span>
                      )}
                    </div>
                  </React.Fragment>
                )}
              </div>
            )
          })}
      </div>
    </div>
  )
}
function ChartLegendContent({
  className: e,
  hideIcon: t = false,
  payload: n,
  verticalAlign: r = `bottom`,
  nameKey: i,
}) {
  let { config: a } = useChartContext()
  return n?.length ? (
    <div className={cn(`flex items-center justify-center gap-4`, r === `top` ? `pb-3` : `pt-3`, e)}>
      {n
        .filter((e) => e.type !== `none`)
        .map((e, n) => {
          let r = `${i ?? e.dataKey ?? `value`}`
          let o = payloadConfig(a, e, r)
          return (
            <div
              className={cn(
                `flex items-center gap-1.5 [&>svg]:h-3 [&>svg]:w-3 [&>svg]:text-muted-foreground`,
              )}
              key={n}
            >
              {o?.icon && !t ? (
                <o.icon />
              ) : (
                <div
                  className="h-2 w-2 shrink-0 rounded-[2px]"
                  style={{
                    backgroundColor: e.color,
                  }}
                />
              )}
              {o?.label}
            </div>
          )
        })}
    </div>
  ) : null
}
function payloadConfig(e, t, n) {
  if (typeof t != `object` || !t) return
  let r = `payload` in t && typeof t.payload == `object` && t.payload !== null ? t.payload : void 0
  let i = n
  if (n in t && typeof t[n] == `string`) {
    i = t[n]
  } else {
    if (r && n in r && typeof r[n] == `string`) {
      i = r[n]
    }
  }
  return i in e ? e[i] : e[n]
}
export function SourceLegend({ entries }) {
  if (!entries.length) return null
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[0.8125rem]">
      <span className="text-muted-foreground">{networkText.visualization.originLegend}</span>
      <div aria-hidden="true">
        <DefaultLegendContent align="left" iconSize={24} iconType="plainline"
          labelStyle={{ color: 'var(--foreground)' }} payload={entries} />
      </div>
      <span className="sr-only">{entries.map(item => item.value).join(', ')}</span>
    </div>
  )
}

const equipmentTime = resolveDateLocale({ hour: '2-digit', minute: '2-digit', second: '2-digit' })

export function EquipmentTooltip({ active, payload, unit }) {
  const point = payload?.[0]?.payload
  if (!active || !Number.isFinite(point?.value)) return null
  const suffix = unit || (usesSingular(point.value) ? geoLabels.single : geoLabels.many)
  return (
    <div className="flex items-center gap-2 rounded-lg border border-border/50 bg-background px-2 py-1 text-xs tabular-nums text-foreground shadow-sm">
      <span className="text-muted-foreground">{equipmentTime.format(point.timestamp)}</span>
      <strong>{formattedValue(historyNumber.format(point.value), suffix)}</strong>
    </div>
  )
}

export function EquipmentLine({ points, stepped, color }) {
  const gradient = `equipment-${React.useId().replaceAll(':', '')}`
  const last = points.findLastIndex(point => point.value != null)
  return (
    <>
      <defs>
        <linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity={0.29} />
          <stop offset="100%" stopColor={color} stopOpacity={0.006} />
        </linearGradient>
      </defs>
      <Area
        dataKey="value"
        type={stepped ? 'stepAfter' : 'monotone'}
        stroke={color}
        strokeWidth={2.6}
        strokeLinecap="round"
        strokeLinejoin="round"
        fill={`url(#${gradient})`}
        fillOpacity={1}
        pointerEvents="none"
        isAnimationActive={false}
        connectNulls={false}
        dot={({ cx, cy, index }) => {
          const isolated = points[index - 1]?.value == null && points[index + 1]?.value == null
          return (index === last || isolated) && Number.isFinite(cy)
            ? <Dot key={index} pointerEvents="none" cx={cx} cy={cy} r={index === last ? 4.3 : 3} fill={color} stroke="var(--tile, var(--background))" strokeWidth={2} />
            : <React.Fragment key={index} />
        }}
        activeDot={{ pointerEvents: 'none', r: 5, fill: color, stroke: 'var(--tile, var(--popover))', strokeWidth: 2 }}
      />
    </>
  )
}

function ReadingHistoryChart({
  label: e,
  data: t,
  unit: n,
  period: r,
  sources: i,
  bucketSeconds: a = 0,
  scaleMaximum: o,
  percentageAxis = false,
  stepped = false,
  equipment = false,
  referenceLine: s,
}) {
  let c = `history-fill-${React.useId().replace(/:/g, ``)}`
  const [width, setWidth] = React.useState(800)
  const plotWidth = Math.max(1, width - 64)
  const axis = React.useMemo(() => equipment && !stepped ? equipmentPercentAxis(t, o) : null, [equipment, stepped, t, o])
  // MinMax puede desplazar el regreso al recuento anterior dentro de una misma ventana.
  const p = React.useMemo(() => equipment
    ? equipmentTrace(t, plotWidth, false, stepped)
    : stepped ? t : minMaxHistory(t, plotWidth), [t, plotWidth, stepped, equipment])
  let m = React.useMemo(() => (i ? transportHistory(t, i, plotWidth, a) : null), [t, i, plotWidth, a])
  const reduced = m ? m.reduced : p.length < t.length
  const curve = equipment || reduced ? 'linear' : historyInterpolation(m?.points ?? p, (r.end - r.start) / plotWidth)
  return t.some(({ value: e }) => e !== null && Number.isFinite(e)) ? (
    <MetricTransition motionKey={`${r.start}:${r.end}`}>
      <Chart
        onResize={setWidth}
        config={{
          value: {
            label: e,
            color: `var(--chart-1)`,
          },
          lora: {
            label: messages.operationalLog.lora,
            color: `var(--chart-1)`,
          },
          nbiot: {
            label: messages.operationalLog.nbiot,
            color: `var(--chart-1)`,
          },
        }}
        initialDimension={{
          width: 800,
          height: 320,
        }}
        className={`reading-history-chart h-full w-full aspect-auto [&_.recharts-surface]:overflow-visible`}
        data-reading-history-chart="true"
        data-transport-history={!!m}
      >
        <ComposedChart
          accessibilityLayer
          aria-label={e}
          data={m?.points ?? p}
          margin={{
            top: 8,
            right: 0,
            bottom: 0,
            left: 0,
          }}
        >
          {!equipment && <defs>
            {[`value`, `lora`, `nbiot`].map((e) => (
              <linearGradient id={`${c}-${e}`} x1="0" y1="0" x2="0" y2="1" key={e}>
                <stop offset="0%" stopColor={`var(--color-${e})`} stopOpacity={0.18} />
                <stop offset="100%" stopColor={`var(--color-${e})`} stopOpacity={0} />
              </linearGradient>
            ))}
          </defs>}
          <CartesianGrid {...gridOptions} pointerEvents={equipment ? 'none' : undefined} />
          <XAxis
            dataKey="timestamp"
            type="number"
            padding={equipment ? { right: 4 } : undefined}
            domain={[r.start, r.end]}
            ticks={timeTicks(r, width)}
            tick={{
              fill: `var(--muted-foreground)`,
            }}
            tickFormatter={(e) =>
              r.end - r.start <= 1728e5 ? trendTimeFormat.format(e) : trendDateFormat.format(e)
            }
            minTickGap={24}
            tickLine={false}
            axisLine={false}
            tickMargin={8}
          />
          <YAxis
            width="auto"
            {...(stepped ? nodeCountAxis : axis ?? {
              domain: o === void 0 ? [`dataMin - 1`, `dataMax + 1`] : [0, (e) => Math.max(o, e)],
            })}
            tick={{
              fill: `var(--muted-foreground)`,
            }}
            tickFormatter={(e) => percentageAxis ? percent(e) : formattedValue(historyNumber.format(e), n)}
            tickLine={false}
            axisLine={false}
            tickMargin={8}
          />
          {s && (
            <ReferenceLine
              y={s.value}
              stroke="var(--metric-warning)"
              strokeDasharray="4 4"
              ifOverflow="extendDomain"
              label={{
                value: s.label,
                position: `insideTopRight`,
                fill: `var(--muted-foreground)`,
                fontSize: 12,
              }}
            />
          )}
          <RechartsTooltip
            isAnimationActive={false}
            content={equipment ? <EquipmentTooltip unit={n} /> : ({ active: t, payload: r }) => (
              <ChartTooltipContent
                active={t}
                payload={r?.filter(
                  (e) =>
                    e.type !== `none` &&
                    (!m ||
                      (e.dataKey === `lora` && e.payload?.observedLora !== null) ||
                      (e.dataKey === `nbiot` && e.payload?.observedNbiot !== null)),
                )}
                className="min-w-0"
                hideIndicator
                labelClassName="w-full text-center"
                labelFormatter={(t, n) =>
                  typeof n[0]?.payload?.timestamp == `number`
                    ? trendTimestampFormat.format(n[0].payload.timestamp)
                    : e
                }
                formatter={(t, r) => (
                  <ChartLineItem
                    color="var(--chart-1)"
                    name={m ? `${e} · ${r}` : e}
                    value={formattedValue(historyNumber.format(Number(t)), n)}
                  />
                )}
              />
            )}
          />
          {m && (
            <RechartsLegend content={() => (
              <div className="flex justify-center pt-3"><SourceLegend entries={radioLegend()} /></div>
            )} />
          )}
          {m ? (
            [`lora`, `nbiot`].map((e) => (
              <React.Fragment key={e}>
                <Area
                  dataKey={e}
                  type={curve}
                  stroke="none"
                  fill={`url(#${c}-${e})`}
                  tooltipType="none"
                  legendType="none"
                  dot={false}
                  activeDot={false}
                  connectNulls={false}
                  isAnimationActive={false}
                />
                <Line
                  dataKey={e}
                  name={messages.operationalLog[e]}
                  strokeDasharray={e === 'nbiot' ? radioDashes : undefined}
                  strokeLinecap="round"
                  type={curve}
                  stroke={`var(--color-${e})`}
                  strokeWidth={2}
                  dot={(t) =>
                    t.index !== void 0 &&
                    m.points[t.index - 1]?.[e] == null &&
                    m.points[t.index + 1]?.[e] == null ? (
                      <Dot cx={t.cx} cy={t.cy} r={3} fill={`var(--color-${e})`} stroke="none" key={t.key} />
                    ) : (
                      <React.Fragment key={t.key} />
                    )
                  }
                  activeDot={(t) => (
                    <Dot
                      cx={t.cx}
                      cy={t.cy}
                      r={t.payload?.[e === `lora` ? `observedLora` : `observedNbiot`] == null ? 0 : 4}
                      fill={`var(--color-${e})`}
                      stroke="var(--popover)"
                      strokeWidth={2}
                    />
                  )}
                  connectNulls={false}
                  isAnimationActive={false}
                />
              </React.Fragment>
            ))
          ) : equipment ? (
            <EquipmentLine points={p} stepped={stepped} color="var(--color-value)" />
          ) : (
            <Area
              dataKey="value"
              type={stepped ? `stepAfter` : curve}
              stroke="var(--color-value)"
              fill={`url(#${c}-value)`}
              strokeWidth={2}
              dot={false}
              activeDot={{
                r: 4,
                stroke: `var(--popover)`,
                strokeWidth: 2,
              }}
              connectNulls={false}
              isAnimationActive={false}
            />
          )}
        </ComposedChart>
      </Chart>
    </MetricTransition>
  ) : (
    <HistoryStatus state="empty" />
  )
}
const ReadingHistoryView = React.lazy(() =>
  Promise.resolve().then(() => ({
    default: ReadingHistoryChart,
  })),
)
function ChannelHistory({ channel: e, label: t, unit: n, period: r, maximum: i, equipment = false }) {
  let a = React.useSyncExternalStore(
    nodeHistoryCache.subscribe,
    nodeHistoryCache.scope,
    nodeHistoryCache.scope,
  )
  let o = e !== null && e > 0 ? a : null
  let [s, c] = React.useState(null)
  let [l, u] = React.useState(null)
  let d = `${e}:${r.start}:${r.end}`
  React.useEffect(() => {
    if (e === null) return
    let t = new AbortController()
    let n = periodRange(r.preset, r.end)
    ;(o && n.start === r.start && n.end === r.end
      ? nodeHistoryCache
          .load([e], r.preset, r.end, getStrictHistoryBatch, true)
          .then((t) => historySeries(t, e))
      : getHistory(e, r, t.signal)
    )
      .then((e) => {
        if (!t.signal.aborted && !o?.aborted) {
          c({
            key: d,
            scope: o,
            ...e,
          })
          u(null)
        }
      })
      .catch((e) => {
        if (!t.signal.aborted && !o?.aborted) {
          if (e instanceof SessionExpired) {
            location.assign(`/login`)
          }
          u({
            key: d,
            scope: o,
          })
        }
      })
    return () => t.abort()
  }, [e, d, r, o])
  return e === null ? (
    <HistoryStatus state="empty" />
  ) : l?.key === d && l.scope === o ? (
    <HistoryStatus state="error" />
  ) : s?.key !== d || s.scope !== o ? (
    <HistoryStatus state="loading" />
  ) : (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <div className="min-h-0 flex-1">
        <React.Suspense fallback={<HistoryStatus state="loading" />}>
          <ReadingHistoryView
            label={t}
            data={s.points}
            unit={n}
            period={r}
            equipment={equipment}
            stepped={isNodeCountChannel(e)}
            sources={e > 0 ? s.sources : void 0}
            bucketSeconds={s.bucketSeconds}
            scaleMaximum={i}
            referenceLine={
              i === void 0
                ? void 0
                : {
                    value: i,
                    label: messages.network.gatewayHistory.dutyLimit.replace(
                      `{limit}`,
                      formattedValue(i.toLocaleString(numericLocale), `%`),
                    ),
                  }
            }
          />
        </React.Suspense>
      </div>
    </div>
  )
}
const chartThemes = {
  light: ``,
  dark: `.dark`,
}
const defaultChartSize = {
  width: 320,
  height: 200,
}
const ChartContext = React.createContext(null)
const ChartStyle = ({ id: e, config: t }) => {
  let n = Object.entries(t).filter(([, e]) => e.theme ?? e.color)
  return n.length ? (
    <style
      dangerouslySetInnerHTML={{
        __html: Object.entries(chartThemes).map(
          ([t, r]) => `
${r} [data-chart=${e}] {
${n.map(([e, n]) => {
  let r = n.theme?.[t] ?? n.color
  return r ? `  --color-${e}: ${r};` : null
}).join(`
`)}
}
`,
        ).join(`
`),
      }}
    />
  ) : null
}
const RechartsTooltip = Tooltip
const RechartsLegend = Legend
const trendTimeFormat = new Intl.DateTimeFormat(locale, {
  hour: `2-digit`,
  minute: `2-digit`,
})
const trendDateFormat = resolveDateLocale({
  day: `numeric`,
  month: `short`,
})
const trendTimestampFormat = resolveDateLocale({
  day: `numeric`,
  month: `short`,
  hour: `2-digit`,
  minute: `2-digit`,
})
export {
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
  ModuleCard,
  ModuleGrid,
  PeriodSelector,
  Quantity,
  ReadingHistoryChart,
  ReadingPreviewDialog,
  RechartsLegend,
  RechartsTooltip,
  TransitionProvider,
}
