import { LoadingPanel } from '@/components/ui/workspace-loading';
import {
  ChevronRight as ChevronRightIcon,
  TriangleAlert as TriangleAlertIcon,
  X as XIcon,
} from 'lucide-react'
import { NodeOperations } from '../settings/NodeOperations.jsx'
import { openNodeVisualization, workspaceNavigationEvent } from '@/lib/workspace-navigation'
import {
  readingLabel,
  readingValue,
  getPreviewHistoryBatch,
  historySeries,
  SessionExpired,
} from '@/lib/network-api'
import { nodeHistoryCache } from '@/lib/node-history-cache'
import { minMaxHistory } from '@/lib/history-downsampling'
import * as React from 'react'
import { Dot, Area, XAxis, YAxis, AreaChart } from 'recharts'
import { cn } from 'cn'
import {
  numericLocale,
  formattedValue,
  humidityLabel,
  locale,
  messages,
  resolveDateLocale,
} from './formatting.js'
import { UnknownStatusIcon } from './status-icons.jsx'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  NoticeLabel,
  ProtocolIndicator,
  Separator,
  WorkspaceButton,
  WorkspaceCardContent,
} from './controls.jsx'
import { useCurrentNode } from './context.js'
import { floorMinute, lastReadingAge, periodRange } from './periods.js'
import {
  Alert,
  AlertDescription,
  Empty,
  EmptyHeader,
  EmptyTitle,
  Item,
  ItemContent,
  ItemDescription,
  ItemTitle,
  WorkspaceItemGroup,
} from './feedback.jsx'
import {
  AccordionContent,
  AccordionTrigger,
  WorkspaceBadge,
  WorkspaceTabs,
  WorkspaceTabsContent,
  WorkspaceTabsList,
  WorkspaceTabsTrigger,
} from './forms.jsx'
import {
  Chart,
  ChartTooltipContent,
  MetricTransition,
  ModuleGrid,
  PeriodSelector,
  Quantity,
  RechartsTooltip,
  TransitionProvider,
} from './trends.jsx'
import { Spinner } from '@/components/ui/spinner'
import { ExecutionRecord } from './activity.jsx'
import { Accordion, AccordionItem, ReadingGroup, ReadingPreview } from './readings.jsx'
import { ControlledWrites } from './writes.jsx'
function ConnectionStatus({ online: e, name: t, notice: n }) {
  let r = useCurrentNode()
  let i = e === false || (r?.snapshot.phase === `ready` && r.snapshot.data?.unavailableReason === `delivery`)
  if (!n && !i) return null
  let a = n?.description ?? messages.network.nodeDisconnected
  let Element = n?.kind === `unconfirmed` ? UnknownStatusIcon : TriangleAlertIcon
  return (
    <NoticeLabel
      label={`${t}: ${a}`}
      notice
      size={n?.kind === `unconfirmed` ? `icon-xs` : `icon-sm`}
      className={n?.kind === `unconfirmed` ? `text-muted-foreground` : `text-destructive`}
    >
      <Element aria-hidden="true" />
    </NoticeLabel>
  )
}
function modemStatus(e) {
  let { modemFlags: t, diagnosticSeconds: n } = e
  return t === null || n === void 0 || !Number.isFinite(n) || n < 0
    ? `missing`
    : n >= 135
      ? `stale`
      : !Number.isInteger(t) || t < 0 || t > 15 || t & 8
        ? `unknown`
        : t & 1
          ? `registered`
          : `unregistered`
}
function signalFromCsq(e) {
  return e !== null && Number.isInteger(e) && e >= 0 && e <= 31 ? -113 + 2 * e : null
}
function firmwareVersion(e) {
  let t = e?.trim().match(/^(\d+)\.(\d+)\.(\d+)(?:[-+][0-9A-Za-z.+-]+)?$/)
  return t ? t.slice(1).map(Number).join(`.`) : null
}
const diagnosticLabels = messages.network.nodeDetail
const diagnosticNumber = new Intl.NumberFormat(numericLocale, {
  maximumFractionDigits: 1,
})
const diagnosticDate = resolveDateLocale({
  dateStyle: `medium`,
  timeStyle: `short`,
})
const formatDiagnosticValue = (e, t = ``) =>
  e === null || !Number.isFinite(e) ? diagnosticLabels.noData : formattedValue(diagnosticNumber.format(e), t)
function readingAgeText(e) {
  return lastReadingAge(e) ?? diagnosticLabels.noData
}
function dateFromSecondsAgo(e) {
  if (e === void 0 || !Number.isFinite(e) || e <= 0) return null
  let t = new Date(e * 1e3)
  return Number.isFinite(t.getTime()) ? diagnosticDate.format(t) : null
}
function optionLabel(e, t) {
  return t !== void 0 && Object.hasOwn(e, t) ? e[t] : void 0
}
const detailColumnClasses = {
  2: `@min-[621px]/node-detail:grid-cols-2`,
  3: `@min-[621px]/node-detail:grid-cols-3`,
  4: `@min-[621px]/node-detail:grid-cols-4`,
}
function DiagnosticSection({ title: e, rows: t, columns: n, separated: r = false, children: i }) {
  return (
    <section className="node-diagnostic-group flex min-w-0 flex-col gap-3" aria-label={e}>
      {r && <Separator className="mb-2" />}
      <h3 className="text-sm font-medium">{e}</h3>
      {t.length > 0 && (
        <WorkspaceItemGroup
          data-columns={n}
          className={cn(
            `node-diagnostic-properties grid grid-cols-1 has-data-[size=xs]:gap-x-6 has-data-[size=xs]:gap-y-4 @min-[341px]/node-detail:grid-cols-2`,
            detailColumnClasses[n],
          )}
        >
          {t.map(([e, t]) => (
            <Item
              role="listitem"
              size="xs"
              className="node-diagnostic-property min-w-0 items-start p-0"
              key={e}
            >
              <ItemContent className="min-w-0 group-data-[size=xs]/item:gap-1">
                <ItemDescription className="line-clamp-none wrap-anywhere">{e}</ItemDescription>
                <ItemTitle className="node-diagnostic-value block w-full max-w-full line-clamp-none font-normal wrap-anywhere tabular-nums">
                  {t}
                </ItemTitle>
              </ItemContent>
            </Item>
          ))}
        </WorkspaceItemGroup>
      )}
      {i}
    </section>
  )
}
function DiagnosticContent({ equipment: e, data: t }) {
  let n = (t) => {
    let n = e.technologies.find((e) => e.technology === t)
    let r = n?.state ?? `unknown`
    let i = {
      unknown: `secondary`,
      connected: `success`,
      warning: `warning`,
      offline: `destructive`,
    }
    let a = {
      unknown: messages.bench.noData,
      connected: messages.network.statusConnected,
      warning: messages.network.statusWarning,
      offline: messages.network.statusOffline,
    }
    return (
      <WorkspaceBadge wrap variant={i[r]}>
        {n ? a[r] : diagnosticLabels.noData}
      </WorkspaceBadge>
    )
  }
  let r = modemStatus(t)
  let i =
    r === `missing` ? (
      diagnosticLabels.noData
    ) : r === `stale` ? (
      diagnosticLabels.noRecentReport
    ) : (
      <WorkspaceBadge
        wrap
        variant={r === `registered` ? `success` : r === `unregistered` ? `destructive` : `secondary`}
      >
        {diagnosticLabels.registrationStates[r]}
      </WorkspaceBadge>
    )
  let a = signalFromCsq(t.cellularSignalCsq)
  let o = t.health
  let s = diagnosticLabels.faultNames
  let c = diagnosticLabels.resetNames
  let l = dateFromSecondsAgo(o?.radioBootsSinceSeconds)
  let u = o?.radioRecovery
  let d =
    u?.cause === void 0
      ? void 0
      : (optionLabel(diagnosticLabels.radioRecoveryCauses, u.cause) ??
        diagnosticLabels.radioRecoveryCauses.unspecified)
  return (
    <div className="node-diagnostics flex min-w-0 flex-col gap-6">
      <DiagnosticSection
        title={diagnosticLabels.information}
        columns={2}
        rows={[
          [diagnosticLabels.firmware, firmwareVersion(t.firmware) ?? diagnosticLabels.noData],
          [
            diagnosticLabels.delivery,
            t.delivery ? diagnosticLabels.deliveryRoutes[t.delivery] : diagnosticLabels.noData,
          ],
        ]}
      />
      <DiagnosticSection
        title={diagnosticLabels.lora}
        columns={4}
        separated
        rows={[
          [diagnosticLabels.rssi, formatDiagnosticValue(t.rssi, `dBm`)],
          [diagnosticLabels.snr, formatDiagnosticValue(t.snr, `dB`)],
          [diagnosticLabels.hops, formatDiagnosticValue(t.hops)],
          [diagnosticLabels.dutyCycle, formatDiagnosticValue(t.dutyCycle, `%`)],
        ]}
      />
      {e.kind === `supernode` && (
        <DiagnosticSection
          title={diagnosticLabels.nbiot}
          columns={3}
          separated
          rows={[
            [diagnosticLabels.cellular, n(`nbiot`)],
            [diagnosticLabels.mqtt, n(`mqtt`)],
            [diagnosticLabels.registration, i],
            [
              r === `stale` ? diagnosticLabels.lastSignal : diagnosticLabels.signal,
              a === null
                ? diagnosticLabels.noData
                : `${formatDiagnosticValue(a, `dBm`)} · CSQ ${t.cellularSignalCsq}`,
            ],
            [diagnosticLabels.lastDiagnostic, readingAgeText(t.diagnosticSeconds)],
            [diagnosticLabels.lastPublication, readingAgeText(t.publicationSeconds)],
          ]}
        />
      )}
      <DiagnosticSection
        title={diagnosticLabels.health}
        columns={3}
        separated
        rows={
          o
            ? [
                [
                  diagnosticLabels.fault,
                  o.fault === null ? diagnosticLabels.noData : (s[o.fault] ?? diagnosticLabels.unknownValue),
                ],
                [
                  diagnosticLabels.resetReason,
                  o.resetReason === null
                    ? diagnosticLabels.noData
                    : (c[o.resetReason] ?? diagnosticLabels.unknownValue),
                ],
                [diagnosticLabels.reportReceived, readingAgeText(o.ageSeconds)],
                [diagnosticLabels.boots, formatDiagnosticValue(o.boots)],
                [diagnosticLabels.probes, formatDiagnosticValue(o.probes)],
                [diagnosticLabels.reinits, formatDiagnosticValue(o.reinits)],
                [diagnosticLabels.resets, formatDiagnosticValue(o.resets)],
                [
                  diagnosticLabels.radioBootsObserved,
                  o.radioBootsObserved === void 0 ? (
                    diagnosticLabels.noData
                  ) : (
                    <React.Fragment key="Fragment-1">
                      {formatDiagnosticValue(o.radioBootsObserved)}
                      {l && (
                        <span className="block text-muted-foreground">
                          {diagnosticLabels.radioBootsSince.replace(`{date}`, l)}
                        </span>
                      )}
                    </React.Fragment>
                  ),
                ],
                [
                  diagnosticLabels.lastRadioResetAttempt,
                  u ? (
                    <React.Fragment key="Fragment-1">
                      {optionLabel(diagnosticLabels.radioRecoveryOutcomes, u.outcome) ??
                        diagnosticLabels.unknownRadioAttemptOutcome}
                      {d && <span className="block text-muted-foreground">{d}</span>}
                      <span className="block text-muted-foreground">
                        {dateFromSecondsAgo(u.attemptedAtSeconds) ?? diagnosticLabels.unknownRadioAttemptTime}
                      </span>
                    </React.Fragment>
                  ) : (
                    diagnosticLabels.noData
                  ),
                ],
                [
                  diagnosticLabels.lastRadioLinkRecovery,
                  dateFromSecondsAgo(o.radioLinkRecoveredAtSeconds) ?? diagnosticLabels.noData,
                ],
                [diagnosticLabels.reboots, formatDiagnosticValue(o.reboots)],
                [
                  diagnosticLabels.countersSince,
                  dateFromSecondsAgo(o.countersSinceSeconds) ?? diagnosticLabels.noData,
                ],
              ]
            : []
        }
      >
        {!o && <p className="text-sm text-muted-foreground">{diagnosticLabels.noHealth}</p>}
      </DiagnosticSection>
    </div>
  )
}
function LoadReadingTrend(e, t) {
  let [n, r] = React.useState(`now-24h`)
  let i = floorMinute(t)
  let a = React.useMemo(() => periodRange(n, i), [n, i])
  let o = e
    .filter((e) => e.live && e.channelId != null)
    .map((e) => e.channelId)
    .join(`,`)
  React.useSyncExternalStore(nodeHistoryCache.subscribe, nodeHistoryCache.snapshot)
  let s = o ? o.split(`,`).map(Number) : []
  let c = nodeHistoryCache.read(s, n, i, `preview`)
  React.useEffect(() => {
    if (!o) return
    let e = true
    nodeHistoryCache
      .load(o.split(`,`).map(Number), n, i, getPreviewHistoryBatch, false, `preview`)
      .catch((t) => {
        if (e && t instanceof SessionExpired) {
          location.assign(`/login`)
        }
      })
    return () => {
      e = false
    }
  }, [o, n, i])
  return {
    period: a,
    loading: c.loading || e.some((e) => e.historyCatalogStatus === `loading`),
    setPeriod: (e) => r(e.preset),
    failed: c.failed || e.some((e) => e.historyCatalogStatus === `error`),
    readings: e.map((e) => {
      const raw = e.channelId == null ? [] : historySeries(c.data, e.channelId).points
      const r = raw.length > 250 ? minMaxHistory(raw, 240) : raw
      return {
        ...e,
        points: r
          .filter((e) => e.timestamp >= a.start && e.timestamp <= a.end)
          .map((e) => ({
            hour: (e.timestamp - a.end) / 36e5,
            value: e.value,
          })),
      }
    }),
  }
}
function HostHistoryChart({
  label: e,
  points: t,
  unit: n = `%`,
  color: r = `var(--network-resource)`,
  interactive: i = true,
  compact: a = false,
  periodHours: o = 24,
}) {
  let s = messages.network
  let c = t.findLastIndex(({ value: e }) => e !== null && Number.isFinite(e))
  let l = `metric-fill-${React.useId().replace(/:/g, ``)}`
  let u = (e) =>
    Math.abs(e) < 1 / 60
      ? relativeTime.format(Math.min(0, Math.round(e * 3600)), `second`)
      : s.hoursAgo.replace(`{hours}`, resourceNumber.format(Math.abs(e)))
  return (
    <React.Fragment>
      <MetricTransition motionKey={o} compact>
        <Chart
          config={{
            value: {
              label: e,
              color: r,
            },
          }}
          initialDimension={{
            width: 240,
            height: a ? 32 : 64,
          }}
          className={cn(`w-full min-w-0 aspect-auto`, a ? `h-8` : `h-16`)}
        >
          <AreaChart
            accessibilityLayer={false}
            aria-label={`${e}: ${messages.network.historyPeriod.label}`}
            data={t}
            margin={{
              top: 8,
              right: 6,
              bottom: 4,
              left: 6,
            }}
          >
            <defs>
              <linearGradient id={l} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="var(--color-value)" stopOpacity={0.18} />
                <stop offset="100%" stopColor="var(--color-value)" stopOpacity={0} />
              </linearGradient>
            </defs>
            <XAxis dataKey="hour" type="number" domain={[-o, 0]} hide />
            <YAxis domain={[`dataMin - 1`, `dataMax + 1`]} hide />
            {i && (
              <RechartsTooltip
                position={{
                  y: -64,
                }}
                allowEscapeViewBox={{
                  x: false,
                  y: true,
                }}
                offset={0}
                isAnimationActive={false}
                content={
                  <ChartTooltipContent
                    className="min-w-0"
                    hideIndicator
                    labelFormatter={(e, t) =>
                      typeof t[0]?.payload?.hour == `number` ? u(t[0].payload.hour) : s.unknown
                    }
                    formatter={(e) => formattedValue(resourceNumber.format(Number(e)), n)}
                  />
                }
              />
            )}
            <Area
              dataKey="value"
              type="monotoneX"
              stroke="var(--color-value)"
              fill={`url(#${l})`}
              strokeWidth={2}
              dot={({ cx: e, cy: t, index: n }) =>
                n === c ? (
                  <Dot
                    cx={e}
                    cy={t}
                    r={3.5}
                    fill="var(--color-value)"
                    stroke="var(--card)"
                    strokeWidth={2}
                    key={n}
                  />
                ) : (
                  <React.Fragment key={n} />
                )
              }
              activeDot={
                i
                  ? {
                      r: 4,
                      stroke: `var(--card)`,
                      strokeWidth: 2,
                    }
                  : false
              }
              isAnimationActive={false}
              connectNulls={false}
            />
          </AreaChart>
        </Chart>
      </MetricTransition>
      <div className="sr-only">
        <table>
          <caption>
            {e}
            {`: `}
            {o.toLocaleString(locale, {
              style: `unit`,
              unit: `hour`,
              unitDisplay: `long`,
            })}
          </caption>
          <thead>
            <tr>
              <th scope="col">{s.time}</th>
              <th scope="col">
                {e}
                {n && ` (${humidityLabel(n)})`}
              </th>
            </tr>
          </thead>
          <tbody>
            {t.map(({ hour: e, value: t }) => (
              <tr key={e}>
                <th scope="row">{u(e)}</th>
                <td>{t === null ? s.noHistory : resourceNumber.format(t)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </React.Fragment>
  )
}
const LazyIndicatorHistoryChart = React.lazy(() =>
  Promise.resolve().then(() => ({
    default: IndicatorHistoryChart,
  })),
)
const detailMessages = messages.network
const nodeDetailMessages = detailMessages.nodeDetail
const readingNumberFormat = new Intl.NumberFormat(numericLocale, {
  maximumFractionDigits: 1,
})
function ReadingValues({ readings: e, name: t, capturedAt: n }) {
  let r = LoadReadingTrend(e, n)
  return (
    <section
      className="node-detail-readings flex min-w-0 flex-col gap-3"
      aria-label={`${detailMessages.readings}: ${t}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-sm font-medium">{detailMessages.readings}</h3>
        <PeriodSelector period={r.period} reference={n} onChange={r.setPeriod} />
      </div>
      {r.failed && (
        <p role="alert" className="text-sm text-destructive">
          {detailMessages.historyLoadError}
        </p>
      )}
      {e.length ? (
        <TransitionProvider>
          <WorkspaceItemGroup
            className="gap-0"
            aria-label={nodeDetailMessages.readingsCaption.replace(`{name}`, t)}
          >
            {r.readings.map((e, t) => {
              let { id: n, unit: i, points: a } = e
              let o = readingLabel(e, detailMessages)
              let s = readingValue(e)
              let c = a.some((e) => e.value !== null && Number.isFinite(e.value))
              return (
                <React.Fragment key={n}>
                  {t > 0 && <Separator role="presentation" />}
                  <Item role="listitem" className="node-detail-reading min-w-0 px-0 py-3">
                    <ItemContent className="min-w-0 gap-1">
                      <h4 className="text-sm font-normal wrap-anywhere">{o}</h4>
                      <p className="text-xl font-normal tabular-nums">
                        <span className="sr-only">
                          {nodeDetailMessages.currentValue}
                          {`: `}
                        </span>
                        {s == null || !Number.isFinite(s) ? (
                          <span className="text-sm text-muted-foreground">{nodeDetailMessages.noData}</span>
                        ) : (
                          <Quantity
                            value={readingNumberFormat.format(s)}
                            unit={i}
                            unitClassName="text-xs text-muted-foreground"
                          />
                        )}
                      </p>
                    </ItemContent>
                    <div className="node-detail-spark min-w-0">
                      {r.loading ? (
                        <div className="flex h-8 items-center justify-center"><Spinner /></div>
                      ) : c ? (
                        <React.Suspense fallback={<div className="flex h-8 items-center justify-center"><Spinner /></div>}>
                          <LazyIndicatorHistoryChart
                            label={o}
                            points={a}
                            unit={i}
                            color="var(--chart-1)"
                            interactive={false}
                            compact
                            periodHours={(r.period.end - r.period.start) / 36e5}
                          />
                        </React.Suspense>
                      ) : (
                        <p className="text-xs text-muted-foreground">{detailMessages.noHistory}</p>
                      )}
                    </div>
                  </Item>
                </React.Fragment>
              )
            })}
          </WorkspaceItemGroup>
        </TransitionProvider>
      ) : (
        <Empty>
          <EmptyHeader>
            <EmptyTitle>{nodeDetailMessages.noReadings}</EmptyTitle>
          </EmptyHeader>
        </Empty>
      )}
    </section>
  )
}
const equipmentLabels = messages.network
const equipmentDetail = equipmentLabels.nodeDetail
function EquipmentDetail({
  equipment: e,
  readings: t,
  diagnostics: n,
  editing: r,
  advancedControls: i,
  loadState: a = `ready`,
  capturedAt: o,
}) {
  let [s] = React.useState(Date.now)
  let [c, l] = React.useState(false)
  React.useEffect(() => {
    if (!c) return
    let e = () => l(false)
    window.addEventListener(workspaceNavigationEvent, e)
    return () => window.removeEventListener(workspaceNavigationEvent, e)
  }, [c])
  let [u, d] = React.useState(`summary`)
  React.useEffect(() => {
    let t = () => {
      let t = new URLSearchParams(location.search)
      if (t.get(`detailNode`) === String(e.origin)) {
        d(t.get(`detailTab`) === `diagnostics` ? `diagnostics` : `summary`)
        l(true)
      }
    }
    t()
    window.addEventListener(workspaceNavigationEvent, t)
    return () => window.removeEventListener(workspaceNavigationEvent, t)
  }, [e.origin])
  let f = React.useRef(null)
  let p = (e) => lastReadingAge(e) ?? equipmentLabels.unknown
  return (
    <Dialog
      open={c}
      onOpenChange={(t) => {
        if (t) d(`summary`)
        else {
          let t = new URL(location.href)
          if (t.searchParams.get(`detailNode`) === String(e.origin)) {
            t.searchParams.delete(`detailNode`)
            t.searchParams.delete(`detailTab`)
            t.searchParams.delete('configuration')
            history.replaceState(null, ``, t)
          }
        }
        l(t)
      }}
    >
      <DialogTrigger
        render={
          <WorkspaceButton
            variant="ghost"
            size="sm"
            className="ml-auto"
            aria-label={equipmentLabels.details.replace(`{name}`, e.name)}
          />
        }
      >
        {equipmentLabels.viewDetail}
        <ChevronRightIcon data-icon="inline-end" />
      </DialogTrigger>
      <DialogContent
        showCloseButton={false}
        data-node-detail="true"
        className="node-detail flex h-[min(48rem,calc(100dvh-2rem))] w-[calc(100%-2rem)] min-w-0 max-w-[44rem] flex-col gap-0 overflow-clip p-0 sm:max-w-[44rem]"
      >
        <DialogHeader className="node-detail-header shrink-0">
          <div className="equipment-identity flex min-w-0 grow items-center gap-3">
            <span aria-hidden="true" className="detailRadio">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <path d="M6 8V2.4" stroke="var(--gold)" strokeWidth="2.4" />
                {e.kind === `supernode` && <path d="M18 8V2.4" stroke="var(--gold)" strokeWidth="2.4" />}
                <rect x="5.6" y="7.9" width="12.8" height="13.5" rx="2.6" />
                <path d="M9.3 12.1h5.4M9.3 16.8h.1" />
                {e.kind === `supernode` && <path d="M13.0 16.8h.1" stroke="var(--gold)" />}
              </svg>
            </span>
            <div className="flex min-w-0 flex-col gap-1">
              <div className="flex min-h-6 items-center gap-1">
                <DialogTitle className="min-w-0 wrap-anywhere">{e.name}</DialogTitle>
                <ConnectionStatus online={e.online} name={e.name} notice={e.communicationNotice} />
              </div>
              <DialogDescription>{e.subtitle}</DialogDescription>
            </div>
          </div>
          <dl className="equipment-times ml-auto flex shrink-0 flex-col items-end gap-1 text-xs text-muted-foreground">
            <div className="flex gap-1">
              <dt>
                {equipmentLabels.lastReading}
                {`:`}
              </dt>
              <dd>{p(e.lastReadingSeconds)}</dd>
            </div>
            <div className="flex gap-1">
              <dt>
                {equipmentLabels.lastSeen}
                {`:`}
              </dt>
              <dd>{e.lastSeenSeconds === void 0 ? equipmentLabels.notSeen : p(e.lastSeenSeconds)}</dd>
            </div>
          </dl>
        </DialogHeader>
        <WorkspaceTabs
          value={u}
          onValueChange={(e) => {
            d(String(e))
            if (f.current) {
              f.current.scrollTop = 0
            }
          }}
          className="min-h-0 flex-1 gap-0"
        >
          <div className="node-detail-tabs shrink-0">
            <WorkspaceTabsList
              variant="line"
              aria-label={equipmentDetail.tabsLabel}
              className={`min-h-11 gap-6 p-0 [&_button:focus-visible]:border-transparent [&_button:focus-visible]:ring-0 [&_button:focus-visible]:outline-2 [&_button:focus-visible]:-outline-offset-2`}
            >
              <WorkspaceTabsTrigger value="summary" className="min-h-11 flex-none px-0">
                {equipmentDetail.summary}
              </WorkspaceTabsTrigger>
              <WorkspaceTabsTrigger value="activity" className="min-h-11 flex-none px-0">
                {equipmentDetail.activity}
              </WorkspaceTabsTrigger>
              <WorkspaceTabsTrigger value="diagnostics" className="min-h-11 flex-none px-0">
                {equipmentDetail.diagnostics}
              </WorkspaceTabsTrigger>
            </WorkspaceTabsList>
          </div>
          <Separator />
          <div
            ref={f}
            className="node-detail-body min-h-0 flex-1 overflow-y-auto"
            data-node-detail-scroll="true"
          >
            {a === `loading` ? (
              <LoadingPanel label={equipmentDetail.loading} />
            ) : a === `error` ? (
              <Alert variant="destructive" role="alert">
                <AlertDescription>{equipmentDetail.loadError}</AlertDescription>
              </Alert>
            ) : (
              <React.Fragment>
                <WorkspaceTabsContent value="summary">
                  {c && <NodeOperations origin={e.origin} />}
                  <div className="node-detail-summary min-w-0">
                    <ReadingValues readings={t} name={e.name} capturedAt={o ?? s} />
                    <Separator role="presentation" className="node-detail-summary-divider" />
                    <div className="node-detail-controls min-w-0">
                      <ControlledWrites name={e.name} editing={r} variant="detail" />
                      {i && (
                        <Accordion className="mt-6">
                          <AccordionItem value="advanced">
                            <AccordionTrigger>{equipmentDetail.advanced}</AccordionTrigger>
                            <AccordionContent>{i}</AccordionContent>
                          </AccordionItem>
                        </Accordion>
                      )}
                    </div>
                  </div>
                </WorkspaceTabsContent>
                <WorkspaceTabsContent value="activity">
                  <ExecutionRecord />
                </WorkspaceTabsContent>
                <WorkspaceTabsContent value="diagnostics">
                  <DiagnosticContent equipment={e} data={n} />
                </WorkspaceTabsContent>
              </React.Fragment>
            )}
          </div>
        </WorkspaceTabs>
        <DialogFooter className="node-detail-footer mx-0 mt-0 mb-0 shrink-0 flex-row flex-wrap items-center justify-start gap-3 sm:justify-start">
          <div
            className="flex min-h-10 flex-wrap items-center gap-1"
            aria-label={equipmentLabels.detailsDescription}
          >
            {e.technologies.map((e) => (
              <ProtocolIndicator {...e} key={e.technology} />
            ))}
          </div>
          <WorkspaceButton
            variant="ghost"
            size="sm"
            className="ml-auto"
            render={
              <a
                href={`/?screen=visualization&node=${e.origin ?? e.id}`}
                onClick={(t) => {
                  t.preventDefault()
                  l(false)
                  openNodeVisualization(e.origin ?? e.id)
                }}
              />
            }
          >
            {equipmentLabels.viewMoreData}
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
    </Dialog>
  )
}
const IndicatorHistoryView = React.lazy(() =>
  Promise.resolve().then(() => ({
    default: IndicatorHistoryChart,
  })),
)
const equipmentNumberFormat = new Intl.NumberFormat(numericLocale, {
  maximumFractionDigits: 1,
})
function DeviceReadings({ readings: e, name: t, capturedAt: n, lastReadingSeconds: r, editing: i }) {
  let a = LoadReadingTrend(e, n)
  let o = messages.network
  return (
    <section className="flex min-w-0 flex-col gap-3" aria-label={`${o.readings}: ${t}`}>
      <div className="flex min-h-6 flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium">{o.readings}</h3>
        <PeriodSelector period={a.period} reference={n} onChange={a.setPeriod} />
      </div>
      {!e.length && (
        <Empty>
          <EmptyHeader>
            <EmptyTitle>{messages.bench.noData}</EmptyTitle>
          </EmptyHeader>
        </Empty>
      )}
      {a.failed && (
        <p role="alert" className="text-sm text-destructive">
          {messages.network.historyLoadError}
        </p>
      )}
      <TransitionProvider>
        <ModuleGrid className="node-readings">
          {a.readings.map((e) => {
            let { id: s, unit: c, points: l } = e
            let u = readingLabel(e, o)
            let d = readingValue(e)
            return (
              <ReadingPreview
                label={u}
                name={t}
                unit={c}
                capturedAt={n}
                lastReadingSeconds={r}
                editing={i}
                channelId={e.channelId}
                value={d}
                historyCatalogStatus={e.historyCatalogStatus}
                key={s}
              >
                <ReadingGroup compact title={u}>
                  <div className="@container/module">
                    <p className="reading-value font-medium tracking-tight tabular-nums">
                      {d == null ? (
                        messages.bench.noData
                      ) : (
                        <Quantity
                          value={equipmentNumberFormat.format(d)}
                          unit={c}
                          unitClassName="text-sm font-normal text-muted-foreground"
                        />
                      )}
                    </p>
                  </div>
                </ReadingGroup>
                <WorkspaceCardContent>
                  {a.loading ? (
                    <ReadingChartLoading />
                  ) : l.length ? (
                    <React.Suspense fallback={<ReadingChartLoading />}>
                      <IndicatorHistoryView
                        label={u}
                        points={l}
                        unit={c}
                        periodHours={(a.period.end - a.period.start) / 36e5}
                      />
                    </React.Suspense>
                  ) : (
                    <p className="flex h-16 items-center text-sm text-muted-foreground">
                      {messages.bench.noData}
                    </p>
                  )}
                </WorkspaceCardContent>
              </ReadingPreview>
            )
          })}
        </ModuleGrid>
      </TransitionProvider>
    </section>
  )
}
function ReadingChartLoading() {
  return (
    <div data-slot="chart" className="flex h-16 w-full items-center justify-center">
      <Spinner className="size-6" aria-label={messages.network.readingHistoryLoading} />
    </div>
  )
}
const resourceNumber = new Intl.NumberFormat(numericLocale, {
  maximumFractionDigits: 1,
})
const relativeTime = new Intl.RelativeTimeFormat(locale, {
  numeric: `auto`,
  style: `short`,
})
const IndicatorHistoryChart = React.memo(
  HostHistoryChart,
  (e, t) =>
    e.label === t.label &&
    e.unit === t.unit &&
    e.color === t.color &&
    e.interactive === t.interactive &&
    e.compact === t.compact &&
    e.periodHours === t.periodHours &&
    e.points.length === t.points.length &&
    e.points.every(({ hour: e, value: n }, r) => e === t.points[r].hour && Object.is(n, t.points[r].value)),
)
export { DeviceReadings, EquipmentDetail }
