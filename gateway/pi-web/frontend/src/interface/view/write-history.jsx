import { useOperationAccess } from '@/hooks/use-operation-access'
import {
  ArrowLeft as ArrowLeftIcon,
  ArrowRight as ArrowRightIcon,
  CircleCheck as CircleCheckIcon,
  CircleQuestionMark as CircleQuestionMarkIcon,
  CircleX as CircleXIcon,
  Download as DownloadIcon,
} from 'lucide-react'
import { toast } from '@/components/ui/toast-manager'
import modbusConsoleText from '@/locales/modbus-console.catalog'
import * as React from 'react'
import { useXAxisScale, usePlotArea, ReferenceLine } from 'recharts'
import {
  numericLocale,
  settingsLabels,
  displayValue,
  download,
  formatTimestamp,
  formattedValue,
  locale,
  messages,
  normalizeUnits,
  resolveDateLocale,
} from './formatting.js'
import {
  CodeBlock,
  CodeBlockActions,
  CodeBlockContent,
  CodeBlockFooter,
  CodeBlockHeader,
  CodeBlockTitle,
  CopyButton,
} from './activity.jsx'
import { visualLabels, networkText } from './labels.js'
import { WorkspaceBadge } from './forms.jsx'
import {
  CardAction,
  CardFooter,
  Popover,
  PopoverContent,
  PopoverTitle,
  PopoverTrigger,
  Separator,
  WorkspaceButton,
  WorkspaceCard,
  WorkspaceCardContent,
  WorkspaceCardHeader,
  WorkspaceCardTitle,
} from './controls.jsx'
import { Empty, EmptyHeader, EmptyTitle } from './feedback.jsx'
import { DataTable, FailurePanel, LoadingPanel } from './settings-tools.jsx'
import { domRenderer } from './context.js'
function RawFrame({
  title: e,
  text: t,
  placeholder: n,
  copyable: r = true,
  showLength: i = false,
  copyLabel: a = modbusConsoleText.copy,
}) {
  let o = t.replaceAll(` `, ``).length / 2
  return (
    <CodeBlock className="min-w-0">
      <CodeBlockHeader>
        <CodeBlockTitle>{e}</CodeBlockTitle>
        <CodeBlockActions>
          {t && r && (
            <CopyButton
              value={t}
              copyLabel={a}
              copiedLabel={modbusConsoleText.copied}
              onCopyError={() =>
                toast.add({
                  type: `error`,
                  title: modbusConsoleText.copyError,
                  description: modbusConsoleText.copyErrorHelp,
                })
              }
            />
          )}
        </CodeBlockActions>
      </CodeBlockHeader>
      <CodeBlockContent wrap className="max-h-[30svh]">
        {t || n}
      </CodeBlockContent>
      {i && t && (
        <CodeBlockFooter>
          {modbusConsoleText.byteCount[formatTimestamp(o) ? `one` : `other`].replace(`{count}`, String(o))}
        </CodeBlockFooter>
      )}
    </CodeBlock>
  )
}
const writeHistoryLabels = networkText.visualization.writeHistory
const [timeColumn, nodeColumn, deviceColumn] = networkText.visualization.csvColumns
const writeDateFormat = resolveDateLocale({
  dateStyle: `medium`,
  timeStyle: `medium`,
})
const writeNumberFormat = new Intl.NumberFormat(numericLocale, {
  maximumSignificantDigits: 15,
  useGrouping: false,
})
const writeColumns = [
  timeColumn,
  nodeColumn,
  deviceColumn,
  writeHistoryLabels.order,
  writeHistoryLabels.requested,
  writeHistoryLabels.result,
]
function requestedValue(e) {
  return e.kind === `action`
    ? writeHistoryLabels.notApplicable
    : e.value == null
      ? settingsLabels.unknown
      : formattedValue(
          (Array.isArray(e.value) ? e.value : [e.value])
            .map((e) =>
              typeof e == `boolean`
                ? e
                  ? writeHistoryLabels.yes
                  : writeHistoryLabels.no
                : typeof e == `number`
                  ? writeNumberFormat.format(e)
                  : e,
            )
            .join(` · `),
          normalizeUnits(e.unit ?? ``),
        )
}
function writeTarget(e) {
  let t = messages.operationalLog.node.replace(`{id}`, String(e.origin))
  let n = messages.operationalLog.states
  return [
    writeDateFormat.format(new Date(e.requested_at)),
    e.node_name ? e.node_name + ` · ` + t : t,
    displayValue(e.device_name, e.device) || settingsLabels.unknown,
    e.name || e.action_key || settingsLabels.unknown,
    requestedValue(e),
    Object.hasOwn(n, e.state) ? n[e.state] : settingsLabels.unknown,
  ]
}
function csvRow(e) {
  return (
    e
      .map(
        (e) =>
          `"` +
          (/^\s*[=+@-]|^[\t\r\n]/.test(e) && !/^-\d+([.,]\d+)?([ \u00a0\u202f][\p{L}\d%°/²³]+)*$/u.test(e)
            ? `'` + e
            : e
          ).replaceAll(`"`, `""`) +
          `"`,
      )
      .join(`,`) +
    `\r
`
  )
}
function writeCsv(e) {
  return (
    `﻿` +
    csvRow(writeColumns) +
    e
      .map((e) => {
        let t = writeTarget(e)
        t[0] = e.requested_at
        return csvRow(t)
      })
      .join(``)
  )
}
function failedWrite(e) {
  return [`failed`, `error`, `rejected`, `expired`, `timeout`].includes(e)
    ? `failed`
    : [`confirmed`, `completed`, `done`, `applied`, `verified`].includes(e)
      ? `confirmed`
      : `unconfirmed`
}
function groupWrites(e, t, n, r = 45) {
  let i = t.end - t.start
  if (n <= 0 || i <= 0 || !Number.isFinite(n)) return []
  let a = (i * r) / n
  let o = e
    .map((e) => ({
      record: e,
      timestamp: Date.parse(e.requested_at),
    }))
    .filter(({ timestamp: e }) => e >= t.start && e <= t.end)
    .sort((e, t) => e.timestamp - t.timestamp)
  let s = []
  for (let { record: e, timestamp: t } of o) {
    let n = s.at(-1)
    let r = failedWrite(e.state)
    if (!n || t - n.timestamp >= a) {
      s.push({
        timestamp: t,
        records: [e],
        outcome: r,
      })
    } else {
      n.records.push(e)
      if (r === `failed` || n.outcome === `confirmed`) {
        n.outcome = r
      }
    }
  }
  for (let e = s.length - 1; e >= 0; e--) {
    let t = s[e]
    if (t.records.length === 1) continue
    let n = Date.parse(t.records.at(-1).requested_at)
    let r = (t.timestamp + n) / 2
    t.timestamp = Math.min(r, (s[e + 1]?.timestamp ?? 1 / 0) - a)
    t.records.reverse()
  }
  return s
}
const writeKeys = [`requested_at`, `node`, `device`, `order`, `value`, `result`]
function WriteStatus({ record: e, label: t }) {
  let n = failedWrite(e.state)
  return (
    <WorkspaceBadge
      variant={n === `failed` ? `destructive` : n === `confirmed` ? `success` : `warning`}
      wrap
      className="text-center"
    >
      {e.state === `confirmed` ? messages.operationalLog.states.completed : t}
    </WorkspaceBadge>
  )
}
function WriteDetails({ record: e, values: t }) {
  let [n, r, i, a, o, s] = t
  return (
    <div data-write-row={e.event_id} className="flex flex-col gap-1 wrap-anywhere">
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <span className="min-w-0 text-sm font-medium">
          {a}
          {e.kind !== `action` && (
            <React.Fragment>
              <span aria-hidden="true">{` · `}</span>
              <span className="sr-only">
                {` `}
                {visualLabels.writeHistory.requested}
                {` `}
              </span>
              {o}
            </React.Fragment>
          )}
        </span>
        <WriteStatus record={e} label={s} />
      </div>
      <div className="flex flex-wrap items-start justify-between gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
        <span className="min-w-0 flex-[1_1_8rem]">
          {e.node_name || r}
          {` · `}
          {i}
        </span>
        <time dateTime={e.requested_at} className="tabular-nums">
          {n}
        </time>
      </div>
    </div>
  )
}
function WriteTable({ page: e }) {
  const { exportData } = useOperationAccess()
  let [t, n] = React.useState(0)
  let [r, i] = React.useState(false)
  let a = e.data ?? []
  let o = a.slice(t, t + 50).map((e) => ({
    record: e,
    values: writeTarget(e),
  }))
  let s = t + 50 < a.length
  function c() {
    try {
      download(`modulinkr-writes.csv`, writeCsv(a), `text/csv;charset=utf-8`)
      i(false)
    } catch {
      i(true)
    }
  }
  return (
    <WorkspaceCard size="sm" className="shrink-0 gap-3" aria-label={settingsLabels.node.writes}>
      <WorkspaceCardHeader className="flex flex-wrap items-center justify-between gap-2">
        <WorkspaceCardTitle>{settingsLabels.node.writes}</WorkspaceCardTitle>
        {exportData && <CardAction className="self-center">
          <WorkspaceButton size="sm" variant="outline" disabled={!o.length} onClick={c}>
            <DownloadIcon data-icon="inline-start" />
            {visualLabels.writesCsv}
          </WorkspaceButton>
        </CardAction>}
      </WorkspaceCardHeader>
      <WorkspaceCardContent className="flex min-w-0 flex-col gap-3">
        {r && (
          <FailurePanel
            title={visualLabels.writeHistory.exportError}
            description={visualLabels.writeHistory.retryHelp}
            onRetry={c}
          />
        )}
        {e.error && (
          <FailurePanel
            title={visualLabels.writeHistory.error}
            description={visualLabels.writeHistory.retryHelp}
            onRetry={e.refresh}
          />
        )}
        {e.loading && !o.length ? (
          <LoadingPanel label={messages.operationalLog.loading} />
        ) : o.length ? (
          <DataTable
            label={settingsLabels.node.writes}
            rows={o}
            rowKey={(e) => e.record.event_id}
            compactRow={(e) => <WriteDetails {...e} />}
            columns={writeColumns.map((e, t) => ({
              key: writeKeys[t],
              label: e,
              primary: writeKeys[t] === `order`,
              className: `whitespace-normal wrap-anywhere`,
              render: (e) =>
                writeKeys[t] === `result` ? (
                  <WriteStatus record={e.record} label={e.values[t]} />
                ) : (
                  e.values[t]
                ),
            }))}
          />
        ) : (
          !e.error && (
            <Empty>
              <EmptyHeader>
                <EmptyTitle>{visualLabels.writeHistory.empty}</EmptyTitle>
              </EmptyHeader>
            </Empty>
          )
        )}
      </WorkspaceCardContent>
      {(t > 0 || s) && (
        <CardFooter className="flex-wrap justify-end gap-2">
          <WorkspaceButton size="sm" variant="outline" disabled={!t} onClick={() => n(t - 50)}>
            {[
              <ArrowLeftIcon data-icon="inline-start" aria-hidden key="ArrowLeftIcon-1" />,
              settingsLabels.actions.previous,
            ]}
          </WorkspaceButton>
          <WorkspaceButton size="sm" variant="outline" disabled={!s} onClick={() => n(t + 50)}>
            {[
              settingsLabels.actions.next,
              <ArrowRightIcon data-icon="inline-end" aria-hidden key="ArrowRightIcon-1" />,
            ]}
          </WorkspaceButton>
        </CardFooter>
      )}
    </WorkspaceCard>
  )
}
const writeTimeFormat = resolveDateLocale({
  dateStyle: `short`,
  timeStyle: `medium`,
})
const countFormatter = new Intl.NumberFormat(locale)
const logStates = messages.operationalLog.states
const writeStates = {
  confirmed: {
    icon: CircleCheckIcon,
    tone: `success`,
    color: `var(--status-success)`,
    label: logStates.completed,
  },
  failed: {
    icon: CircleXIcon,
    tone: `destructive`,
    color: `var(--destructive)`,
    label: logStates.failed,
  },
  unconfirmed: {
    icon: CircleQuestionMarkIcon,
    tone: `warning`,
    color: `var(--status-warning)`,
    label: logStates.unconfirmed,
  },
}
function writeDateLabel(e) {
  return (
    formatTimestamp(e) ? settingsLabels.node.deviceWriteCountOne : settingsLabels.node.deviceWriteCountMany
  ).replace(`{count}`, countFormatter.format(e))
}
function WriteSummary({ record: e }) {
  let [, t, n, r, i, a] = writeTarget(e)
  return (
    <div
      data-write-event={e.event_id}
      className="flex min-w-0 flex-col gap-1.5 text-[0.8125rem] wrap-anywhere"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5">
        <span className="font-semibold">{r}</span>
        <time dateTime={e.requested_at} className="text-xs text-muted-foreground tabular-nums">
          {writeTimeFormat.format(Date.parse(e.requested_at))}
        </time>
      </div>
      <div className="text-xs text-muted-foreground">
        {t}
        {` · `}
        {n}
      </div>
      {e.kind !== `action` && (
        <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
          <span>{networkText.visualization.writeHistory.requested}</span>
          <strong className="font-semibold tabular-nums">{i}</strong>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <span>{networkText.visualization.writeHistory.result}</span>
        <WriteStatus record={e} label={a} />
      </div>
    </div>
  )
}
function WriteMarker({ group: e, left: t, open: n, onOpenChange: r }) {
  const markerAnchor = React.useRef(null)
  let { records: i, outcome: a } = e
  let { icon: Element, tone: s, color: c, label: l } = writeStates[a]
  let u = i.length > 1
  let d = writeDateLabel(i.length)
  let f = u
    ? [
        d,
        writeTimeFormat.formatRange(Date.parse(i.at(-1).requested_at), Date.parse(i[0].requested_at)),
        ...new Set(i.map((e) => writeStates[failedWrite(e.state)].label)),
      ].join(` · `)
    : writeTarget(i[0]).join(` · `)
  return (
    <Popover open={n} onOpenChange={r}>
      <PopoverTrigger
        openOnHover
        delay={90}
        closeDelay={100}
        aria-label={f}
        data-write-marker={a}
        data-count={i.length}
        data-timestamp={e.timestamp}
        render={
          <WorkspaceButton
            size="icon"
            variant="status"
            style={{
              left: t,
              width: 44,
              height: 44,
              marginLeft: -22,
              marginTop: -22,
              color: c,
            }}
            className="pointer-events-auto absolute top-0 rounded-full p-0 transition-colors"
          />
        }
      >
        <span
          ref={markerAnchor}
          className="absolute inline-flex size-11 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-transparent"
          style={{ left: '50%', top: '50%' }}
        >
          {u ? (
            <WorkspaceBadge
              variant={s}
              aria-hidden="true"
              className="h-5.5 gap-0.5 bg-card px-1 tabular-nums ring-1 ring-current group-hover/button:ring-2 group-aria-expanded/button:ring-2"
            >
              <Element />
              {countFormatter.format(i.length)}
            </WorkspaceBadge>
          ) : (
            <Element
              aria-hidden="true"
              className="size-4.5 rounded-full bg-card ring-2 ring-card group-hover/button:ring-current/20 group-aria-expanded/button:ring-current/20"
            />
          )}
        </span>
      </PopoverTrigger>
      <PopoverContent
        side="top"
        anchor={markerAnchor}
        sideOffset={1}
        initialFocus={false}
        className="w-80 max-h-[min(60dvh,26rem,var(--available-height))] max-w-[calc(100vw-2rem)] gap-2 p-3"
        data-write-details={a}
      >
        <PopoverTitle className={u ? `flex items-center gap-1.5 text-sm` : `sr-only`}>
          {u && (
            <Element
              aria-hidden="true"
              className="size-4"
              style={{
                color: c,
              }}
            />
          )}
          {u ? d : l}
        </PopoverTitle>
        <div
          className="flex min-h-0 min-w-0 flex-col gap-3 overflow-y-auto overscroll-contain focus-visible:outline-ring"
          tabIndex={u ? 0 : void 0}
        >
          {i.map((e, t) => (
            <div key={e.event_id}>
              {t > 0 && <Separator className="mb-3" />}
              <WriteSummary record={e} />
            </div>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  )
}
function WriteLayer({ records: e, period: t, yAxisId: n, layer: r }) {
  let i = usePlotArea()
  let a = useXAxisScale()
  let o = i?.width ?? 0
  let s = React.useMemo(
    () => groupWrites(e, t, o, e.length >= 1e3 ? 64 : e.length >= 100 ? 52 : 45),
    [e, t, o],
  )
  let [c, l] = React.useState(null)
  return !i || !a || !s.length ? null : (
    <React.Fragment>
      {s.map((e) => (
        <ReferenceLine
          yAxisId={n}
          x={e.timestamp}
          stroke={writeStates[e.outcome].color}
          strokeDasharray="3 4"
          strokeOpacity={0.85}
          pointerEvents="none"
          key={e.records[0].event_id}
        />
      ))}
      {r &&
        domRenderer.createPortal(
          <div
            className="absolute inset-x-0 h-0"
            style={{
              top: i.y + i.height,
            }}
          >
            <style>{`
              [data-write-layer] [data-write-marker]:focus-visible {
                border-color: transparent;
                outline: none !important;
                box-shadow: none;
              }
              [data-write-layer] [data-write-marker]:focus-visible > span {
                outline: 3px solid var(--aqua);
                outline-offset: 1px;
                border-color: var(--ring);
                box-shadow: 0 0 0 3px color-mix(in oklab, var(--ring) 50%, transparent);
              }
            `}</style>
            {s.map((e) => {
              let t = e.records[0].event_id
              let n = a(e.timestamp)
              return n == null ? null : (
                <WriteMarker
                  group={e}
                  left={n}
                  open={c === t}
                  onOpenChange={(e) => l((n) => (e ? t : n === t ? null : n))}
                  key={t}
                />
              )
            })}
          </div>,
          r,
        )}
    </React.Fragment>
  )
}
function WriteLegend({ records: e }) {
  let t = new Set(e.map((e) => failedWrite(e.state)))
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[0.8125rem]">
      <span className="text-muted-foreground">{settingsLabels.node.writes}</span>
      {Object.keys(writeStates).map((e) => {
        let { icon: Element, label: r, color: i } = writeStates[e]
        return (
          t.has(e) && (
            <span className="inline-flex items-center gap-1" key={e}>
              <Element
                className="size-3.5"
                style={{
                  color: i,
                }}
                aria-hidden="true"
              />
              {r}
            </span>
          )
        )
      })}
    </div>
  )
}
export { RawFrame, WriteLayer, WriteLegend, WriteTable }
