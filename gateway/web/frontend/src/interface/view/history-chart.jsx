import { ScrollArea as ScrollAreaPrimitive } from '@base-ui/react/scroll-area'
import { CalendarDays as CalendarDaysIcon, ChevronRight as ChevronRightIcon } from 'lucide-react'
import { historySegmentCurve, historySegments, historySeriesColor, historyUnitAxis, historyUnitLabel, unitPanels } from '@/review/history-model'
import * as React from 'react'
import {
  DefaultLegendContent,
  useChartWidth,
  CartesianGrid,
  Line,
  Area,
  XAxis,
  YAxis,
  ComposedChart,
} from 'recharts'
import { cn } from 'cn'
import interfaceCopy from '@/locales/interface.catalog'
import { nodeCountAxis } from '@/lib/equipment-history'
import serverStatusCatalog from '@/locales/server-status.catalog'
import {
  settingsLabels,
  deviceLabels,
  displayIdentity,
  formattedValue,
  locale,
  resolveDateLocale,
} from './formatting.js'
import { networkText } from './labels.js'
import { SourceLegend, Chart, ChartLineItem, ChartTooltipContent, MetricTransition, RechartsTooltip } from './trends.jsx'
import {
  CardFooter,
  Separator,
  WorkspaceButton,
  WorkspaceCard,
  WorkspaceCardContent,
  WorkspaceCardHeader,
  WorkspaceCardTitle,
} from './controls.jsx'
import { useSmallViewport } from './context.js'
import { WriteLayer, WriteLegend } from './write-history.jsx'
import { gridOptions, radioDashes, radioLegend, historyNumber } from './series.js'
function ScrollArea({ className: e, children: t, ...n }) {
  return (
    <ScrollAreaPrimitive.Root data-slot="scroll-area" className={cn(`relative`, e)} {...n}>
      <ScrollAreaPrimitive.Viewport
        data-slot="scroll-area-viewport"
        className="size-full rounded-[inherit] transition-[color,box-shadow] outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-1"
      >
        {t}
      </ScrollAreaPrimitive.Viewport>
      <ScrollAreaScrollbar writesOnly={n['data-writes-only'] !== undefined} />
      <ScrollAreaPrimitive.Corner />
    </ScrollAreaPrimitive.Root>
  )
}
function ScrollAreaScrollbar({ className: e, orientation: t = `vertical`, writesOnly = false, ...n }) {
  return (
    <ScrollAreaPrimitive.Scrollbar
      data-slot="scroll-area-scrollbar"
      data-orientation={t}
      orientation={t}
      className={cn(
        `flex touch-none p-px transition-colors select-none data-horizontal:h-2.5 data-horizontal:flex-col data-horizontal:border-t data-horizontal:border-t-transparent data-vertical:h-full data-vertical:w-2.5 data-vertical:border-l data-vertical:border-l-transparent`,
        e,
      )}
      {...n}
    >
      {/* El tirador recibe el clic táctil para que el navegador no lo asigne a la orden contigua. */}
      <ScrollAreaPrimitive.Thumb
        data-slot="scroll-area-thumb"
        onClick={writesOnly ? (event) => event.stopPropagation() : undefined}
        className="relative flex-1 rounded-full bg-border"
      />
    </ScrollAreaPrimitive.Scrollbar>
  )
}
const EmptyLegend = () => null
const seriesDate = resolveDateLocale({
  day: `numeric`,
  month: `short`,
  hour: `2-digit`,
  minute: `2-digit`,
})
const seriesTime = new Intl.DateTimeFormat(locale, {
  hour: `2-digit`,
  minute: `2-digit`,
})
const seriesDateTime = resolveDateLocale({
  day: `numeric`,
  month: `short`,
})
const listFormat = new Intl.ListFormat(locale, {
  type: `unit`,
  style: `short`,
})
const measureLabel = (e) =>
  networkText.visualization.measureLabel.replace(/\{(node|measure)\}/g, (t, n) =>
    n === `node` ? displayIdentity(e) : e.name,
  )
const measureValue = (value, measure) =>
  formattedValue(historyNumber.format(value), historyUnitLabel(measure, interfaceCopy.geo, value))
function HistoryTooltip({ active: e, label: t, coordinate: n, readings: r, color: i }) {
  let a = useChartWidth()
  let o = Number(t)
  let s = e ? r.get(o) : void 0
  if (!s?.length) return null
  let c = (n?.x ?? 0) < (a ?? 0) / 2
  return (
    <ChartTooltipContent
      active
      hideIndicator
      className={cn(
        `max-h-full w-max max-w-full gap-1 overflow-y-auto wrap-anywhere [&>div:last-child]:gap-1`,
        c && `ml-auto`,
      )}
      labelClassName="w-full text-center"
      labelFormatter={() => seriesDate.format(o)}
      payload={s.map(({ measure: e, value: t }) => ({
        graphicalItemId: e.id,
        name: e.id,
        value: t,
      }))}
      formatter={(e, t, n, r) => {
        let { measure: a, value: o, source: c } = s[r]
        return (
          <ChartLineItem
            color={i(a)}
            name={measureLabel(a)}
            value={
              <span className="inline-flex flex-wrap justify-end gap-x-2">
                <span className="whitespace-nowrap">{measureValue(o, a)}</span>
                {c && (
                  <span className="font-normal whitespace-nowrap text-muted-foreground">
                    <span className="sr-only">
                      {networkText.visualization.receivedBy.replace(`{source}`, () => c)}
                    </span>
                    <span aria-hidden="true">{c}</span>
                  </span>
                )}
              </span>
            }
          />
        )
      }}
    />
  )
}
function useHistoryPointer40(layer) {
  React.useLayoutEffect(() => {
    if (!layer?.closest('.history34')) return
    const panel = layer.parentElement
    let tip
    let point
    let frame = 0
    const clamp = (n, lo, hi) => Math.max(lo, Math.min(n, hi))
    const place = () => {
      frame = 0
      if (!point) return
      const box = layer.getBoundingClientRect()
      if (!box.width || !box.height) return
      const content = layer.querySelector('.recharts-tooltip-wrapper > :first-child')
      if (tip !== content) {
        sizes.disconnect()
        sizes.observe(layer)
        tip = content
        if (tip) sizes.observe(tip)
      }
      if (!tip) return
      if (!layer.hasAttribute('data-follow40')) layer.setAttribute('data-follow40', '')
      const { width: w, height: h } = tip.getBoundingClientRect()
      const left = Math.max(0, -box.left) + 3
      const right = Math.min(box.width, innerWidth - box.left) - 3
      const top = Math.max(0, -box.top) + 3
      const bottom = Math.min(box.height, innerHeight - box.top) - 3
      const px = point.x - box.left
      const py = point.y - box.top
      const gap = 12
      const dx =
        px + gap + w <= right
          ? px + gap
          : px - gap - w >= left
            ? px - gap - w
            : clamp(px - w / 2, left, right - w)
      const dy =
        py + gap + h <= bottom
          ? py + gap
          : py - gap - h >= top
            ? py - gap - h
            : clamp(py - h / 2, top, bottom - h)
      layer.style.setProperty('--tip-x40', Math.round(dx) + 'px')
      layer.style.setProperty('--tip-y40', Math.round(dy) + 'px')
    }
    const schedule = () => {
      if (point && !frame) frame = requestAnimationFrame(place)
    }
    const sizes = new ResizeObserver(place)
    const changes = new MutationObserver(place)
    changes.observe(layer, {
      childList: true,
      subtree: true,
    })
    const clear = () => {
      point = null
      cancelAnimationFrame(frame)
      frame = 0
      layer.removeAttribute('data-follow40')
      sizes.disconnect()
      tip = null
    }
    const move = (e) => {
      if (e.pointerType === 'touch') {
        clear()
        return
      }
      if (!e.target.closest?.('[data-unit-panel]')) return
      point = {
        x: e.clientX,
        y: e.clientY,
      }
      schedule()
    }
    const events = [
      [panel, 'pointermove', move],
      [panel, 'pointerover', move],
      [panel, 'pointerleave', clear],
      [panel, 'pointercancel', clear],
      [panel, 'keydown', clear],
      [window, 'scroll', schedule],
      [window, 'resize', schedule],
    ]
    for (const [target, key, fn] of events)
      target.addEventListener(key, fn, {
        capture: true,
        passive: true,
      })
    return () => {
      changes.disconnect()
      clear()
      for (const [target, key, fn] of events) target.removeEventListener(key, fn, true)
    }
  }, [layer])
}
function HistoryPlot({
  selected: e,
  writes: t,
  samples: n,
  period: r,
  colors,
  axisWidth: a,
  independentSources: o = false,
}) {
  let c = React.useId().replaceAll(`:`, ``)
  let l = useSmallViewport()
  let [u, d] = React.useState([])
  let [f, p] = React.useState(null)
  let m = t.length > 0
  let [h, g] = React.useState(null)
  const [chartWidth, setChartWidth] = React.useState(320)
  const millisecondsPerPixel = (r.end - r.start) / Math.max(1, chartWidth)
  let _ = React.useMemo(() => e.filter((e) => !u.includes(e.id)), [e, u])
  let v = new Set(Object.values(n).flatMap((e) => e.filter((e) => e.value !== null).map((e) => e.source)))
  let y = e.length
    ? [
        ...(!o || v.has(`LoRa`) || v.has(`NB-IoT`)
          ? radioLegend()
          : []),
        ...(v.has(`Gateway`)
          ? [
              {
                value: networkText.topology.gateway,
                color: `var(--foreground)`,
                payload: {
                  strokeWidth: 2,
                },
              },
            ]
          : []),
        ...(v.has(serverStatusCatalog.server)
          ? [
              {
                value: serverStatusCatalog.server,
                color: `var(--foreground)`,
                payload: {
                  strokeWidth: 2,
                },
              },
            ]
          : []),
      ]
    : []
  let b = unitPanels(e.map((e) => e.unit))
  const axes = new Map(b.flat().map(unit => {
    const measures = _.some(item => item.unit === unit) ? _ : e
    const props = historyUnitAxis(measures, unit)
    const measure = props === nodeCountAxis ? measures.find(item => item.unit === unit) : { unit }
    return [unit, { props, measure }]
  }))
  const C = (measure) => historySeriesColor(colors.get(measure.id))
  let w = Object.fromEntries(
    e.map((e) => [
      e.id,
      {
        label: measureLabel(e),
        color: C(e),
      },
    ]),
  )
  let {
    rows: T,
    segments: E,
    readings: D,
  } = React.useMemo(() => {
    let e = new Map()
    let t = new Map()
    let r = (t) => {
      if (!e.has(t)) {
        e.set(t, {
          timestamp: t,
        })
      }
      return e.get(t)
    }
    let i = _.flatMap((e) => {
      let i = n[e.id] ?? []
      i.forEach((n) => {
        r(n.timestamp)
        if (n.value !== null && Number.isFinite(n.value)) {
          if (!t.has(n.timestamp)) {
            t.set(n.timestamp, [])
          }
          t.get(n.timestamp).push({
            measure: e,
            value: n.value,
            source: n.source,
          })
        }
      })
      return historySegments(i).map((t, n) => {
        let i = e.id + `-segment-` + n
        t.points.forEach((e) => {
          r(e.timestamp)[i] = e.value
        })
        return {
          ...t,
          key: i,
          curve: historySegmentCurve(e.channel, t.points, millisecondsPerPixel),
          measure: e,
        }
      })
    })
    return {
      rows: [...e.values()].sort((e, t) => Number(e.timestamp) - Number(t.timestamp)),
      segments: i,
      readings: t,
    }
  }, [_, n, millisecondsPerPixel])
  let O = T.length
    ? T
    : [
        {
          timestamp: r.start,
        },
        {
          timestamp: r.end,
        },
      ]
  let k = b.findIndex((e) => E.some((t) => e.includes(t.measure.unit)))
  useHistoryPointer40(h)
  return (
    <WorkspaceCard
      data-review-chart-frame
      data-with-measures={e.length || void 0}
      className={cn(`min-h-0 overflow-hidden`, e.length ? `flex-1 max-lg:flex-[1_0_auto]` : `shrink-0`)}
    >
      <WorkspaceCardHeader className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <WorkspaceCardTitle>{networkText.visualization.chartTitle}</WorkspaceCardTitle>
        {m && r.preset !== `custom` && (
          <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
            <CalendarDaysIcon aria-hidden="true" className="size-3.5 shrink-0" />
            {seriesDate.formatRange(r.start, r.end)}
          </span>
        )}
      </WorkspaceCardHeader>
      <WorkspaceCardContent
        className={cn(
          `relative flex min-h-0 min-w-0 flex-col has-[[data-write-marker][aria-expanded=true]]:[&_[data-history-tooltip-layer]]:hidden`,
          e.length ? `flex-1 max-lg:min-h-[15.5rem]` : `h-24`,
        )}
      >
        <div
          ref={g}
          data-history-tooltip-layer
          className="pointer-events-none absolute inset-x-(--card-spacing) inset-y-0 z-10"
        />
        <ScrollArea className="min-h-0 flex-1" data-writes-only={m && !e.length ? '' : undefined}>
          {m && !e.length && (
            <style>{`
              [data-writes-only] > [data-slot="scroll-area-scrollbar"][data-orientation="vertical"] {
                translate: 8px 0;
              }
              /* Se amplía la zona de arrastre solo hacia el margen exterior para conservar el borde de la orden. */
              [data-writes-only] [data-slot="scroll-area-thumb"] {
                --thumb-extension: 6px;
                margin-right: calc(-1 * var(--thumb-extension));
                background: transparent;
              }
              [data-writes-only] [data-slot="scroll-area-thumb"]::before {
                content: "";
                position: absolute;
                inset: 0 var(--thumb-extension) 0 0;
                pointer-events: none;
                border-radius: inherit;
                background: var(--border);
              }
            `}</style>
          )}
          <div className="flex h-full min-w-0 flex-col gap-1.5 xl:gap-4">
            {b.map((e, n) => {
              let i = n === b.length - 1
              let s = m ? 48 : 30
              let u = m && i && e.length ? 22 : 0
              let d = 44 + u + (i ? s : 0)
              return (
                <React.Fragment key={e.join(`|`)}>
                  {n > 0 && <Separator className="shrink-0" />}
                  <div
                    className="relative flex min-w-0 flex-1 flex-col"
                    data-unit-panel={e.join(`|`)}
                    style={{
                      minHeight: d,
                      flexBasis: d,
                    }}
                  >
                    <MetricTransition motionKey={`${r.start}:${r.end}`}>
                      <Chart
                        config={w}
                        onResize={n === 0 ? setChartWidth : undefined}
                        className="min-h-0 w-full flex-1 aspect-auto"
                        aria-label={e.length ? listFormat.format(e.map(unit => historyUnitLabel(axes.get(unit).measure, interfaceCopy.geo))) : settingsLabels.node.writes}
                      >
                        <ComposedChart
                          data={O}
                          accessibilityLayer
                          syncId={c}
                          syncMethod="value"
                          margin={{
                            top: 12,
                            right: e.length === 2 ? 0 : m ? 24 : 8,
                            bottom: 0,
                            left: e.length ? 0 : 24,
                          }}
                        >
                          <defs>
                            {_.filter((t) => e.includes(t.unit)).map((e) => (
                              <linearGradient id={c + `-` + e.id} x1="0" y1="0" x2="0" y2="1" key={e.id}>
                                <stop offset="0%" stopColor={C(e)} stopOpacity={0.14} />
                                <stop offset="100%" stopColor={C(e)} stopOpacity={0} />
                              </linearGradient>
                            ))}
                          </defs>
                          {e.length > 0 && <CartesianGrid {...gridOptions} />}
                          <XAxis
                            dataKey="timestamp"
                            type="number"
                            height={s}
                            allowDataOverflow={m}
                            domain={[r.start, r.end]}
                            hide={!i}
                            tick={{
                              fill: `var(--muted-foreground)`,
                              fontSize: 12,
                            }}
                            tickFormatter={(e) =>
                              r.end - r.start <= 1728e5 ? seriesTime.format(e) : seriesDateTime.format(e)
                            }
                            interval="preserveStartEnd"
                            minTickGap={l ? 20 : 64}
                            tickLine={false}
                            axisLine={false}
                            tickMargin={m ? 25 : 8}
                          />
                          {!e.length && (
                            <YAxis
                              hide
                              yAxisId="orders"
                              dataKey="timestamp"
                              type="number"
                              domain={[r.start, r.end]}
                              allowDataOverflow
                            />
                          )}
                          {e.map((e, t) => (
                            <YAxis
                              yAxisId={e}
                              orientation={t ? `right` : `left`}
                              width={b.length === 1 ? `auto` : a}
                              padding={{
                                bottom: u,
                              }}
                              tick={{
                                fill: `var(--muted-foreground)`,
                                fontSize: 12,
                              }}
                              tickFormatter={(t) => measureValue(t, axes.get(e).measure)}
                              tickLine={false}
                              tickSize={0}
                              axisLine={false}
                              tickMargin={6}
                              {...axes.get(e).props}
                              key={e}
                            />
                          ))}
                          {n === k && h ? (
                            <RechartsTooltip
                              filterNull={false}
                              isAnimationActive={false}
                              portal={h}
                              wrapperStyle={{
                                position: `absolute`,
                                inset: 0,
                                display: `flex`,
                                alignItems: `flex-start`,
                              }}
                              content={(e) => <HistoryTooltip {...e} readings={D} color={C} />}
                            />
                          ) : (
                            <RechartsTooltip content={EmptyLegend} isAnimationActive={false} />
                          )}
                          {E.filter((t) => e.includes(t.measure.unit)).map((e) => (
                            <Area
                              dataKey={e.key}
                              yAxisId={e.measure.unit}
                              stroke="none"
                              fill={`url(#` + c + `-` + e.measure.id + `)`}
                              tooltipType="none"
                              legendType="none"
                              {...e.curve}
                              isAnimationActive={false}
                              key={e.key + `-fill`}
                            />
                          ))}
                          {E.filter((t) => e.includes(t.measure.unit)).map((e) => (
                            <Line
                              dataKey={e.key}
                              name={e.measure.id}
                              yAxisId={e.measure.unit}
                              {...e.curve}
                              stroke={C(e.measure)}
                              strokeWidth={2}
                              strokeDasharray={
                                e.source === `NB-IoT`
                                  ? radioDashes
                                  : e.source === `LoRa` ||
                                      e.source === `Gateway` ||
                                      e.source === serverStatusCatalog.server
                                    ? void 0
                                    : `6 4`
                              }
                              strokeLinecap="round"
                              dot={
                                e.points.length === 1 && {
                                  r: 2,
                                  fill: C(e.measure),
                                  stroke: `none`,
                                }
                              }
                              activeDot={{
                                r: 3,
                                stroke: `var(--popover)`,
                                strokeWidth: 2,
                              }}
                              isAnimationActive={false}
                              key={e.key}
                            />
                          ))}
                          {m && (
                            <WriteLayer
                              records={t}
                              period={r}
                              yAxisId={e[0] ?? `orders`}
                              layer={i ? f : null}
                            />
                          )}
                        </ComposedChart>
                      </Chart>
                    </MetricTransition>
                    {m && i && (
                      <div ref={p} data-write-layer className="pointer-events-none absolute inset-0 z-20" />
                    )}
                  </div>
                </React.Fragment>
              )
            })}
          </div>
        </ScrollArea>
      </WorkspaceCardContent>
      <CardFooter
        className={`flex shrink-0 flex-col items-stretch gap-1.5 py-3 [&_.recharts-legend-item]:inline-flex! [&_.recharts-legend-item]:items-center [&_.recharts-legend-item-text]:min-w-0 [&_.recharts-surface]:shrink-0`}
      >
        {!!e.length && (
          <div
            className="flex min-w-0 flex-col gap-1.5 lg:max-h-36 lg:overflow-y-auto"
            aria-label={networkText.visualization.measures}
          >
            {deviceLabels(e).map((e) =>
              e.devices.map(({ id: t, device: n, entries: r }) => (
                <div className="flex min-w-0 flex-wrap items-center gap-x-3" data-legend-device={n} key={t}>
                  <div className="inline-flex min-w-0 items-center gap-1 text-[0.8125rem] leading-5 wrap-anywhere max-md:w-full">
                    <span className="font-medium">{e.title}</span>
                    {n && (
                      <React.Fragment>
                        <ChevronRightIcon
                          className="size-3 shrink-0 text-muted-foreground"
                          aria-hidden="true"
                        />
                        <span className="text-muted-foreground">{n}</span>
                      </React.Fragment>
                    )}
                  </div>
                  <div className="flex min-w-0 flex-wrap gap-x-1">
                    {r.map((e) => (
                      <WorkspaceButton
                        variant="ghost"
                        size="sm"
                        aria-label={measureLabel(e)}
                        aria-pressed={!u.includes(e.id)}
                        className={cn(
                          `h-auto min-h-8 max-w-full justify-start px-1 py-1 text-left font-normal whitespace-normal max-md:min-h-11 [&_.recharts-legend-item]:mr-0! [&_svg:not([class*='size-'])]:size-2`,
                          u.includes(e.id) && `opacity-50`,
                        )}
                        onClick={() =>
                          d((t) => (t.includes(e.id) ? t.filter((t) => t !== e.id) : [...t, e.id]))
                        }
                        key={e.id}
                      >
                        <span aria-hidden="true" className="min-w-0 wrap-anywhere">
                          <DefaultLegendContent
                            align="left"
                            iconSize={8}
                            labelStyle={{
                              color: `var(--foreground)`,
                              fontSize: 13,
                              lineHeight: `18px`,
                              fontWeight: 400,
                            }}
                            payload={[
                              {
                                value: e.name,
                                color: C(e),
                                type: `circle`,
                              },
                            ]}
                          />
                        </span>
                      </WorkspaceButton>
                    ))}
                  </div>
                </div>
              )),
            )}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-x-5 gap-y-1">
          <SourceLegend entries={y} />
          {m && <WriteLegend records={t} />}
        </div>
      </CardFooter>
    </WorkspaceCard>
  )
}
export { HistoryPlot, ScrollArea, ScrollAreaScrollbar }
