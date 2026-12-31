import { Accordion as AccordionPrimitive } from '@base-ui/react/accordion'
import {
  ChartNoAxesCombined as ChartNoAxesCombinedIcon,
  Info as InfoIcon,
  RotateCcwClock as RotateCcwClockIcon,
} from 'lucide-react'
import interfaceCopy from '@/locales/interface.catalog'
import { openChannelVisualization } from '@/lib/workspace-navigation'
import interfaceMessages from '@/locales/messages.catalog'
import * as React from 'react'
import { cn } from 'cn'
import { messages } from './formatting.js'
import { ChannelHistory, HistoryStatus, ModuleCard, ReadingPreviewDialog } from './trends.jsx'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  FieldLegend,
  FieldNotice,
  FieldSet,
  WorkspaceButton,
  WorkspaceCardContent,
  WorkspaceCardHeader,
  WorkspaceCardTitle,
} from './controls.jsx'
import { floorMinute, lastReadingAge, periodRange } from './periods.js'
import { useCurrentNode } from './context.js'
import { ExecutionRecord } from './activity.jsx'
const readingMessages = messages.network
var ChartErrorBoundary = class extends React.Component {
  state = {
    failed: false,
  }
  static getDerivedStateFromError() {
    return {
      failed: true,
    }
  }
  render() {
    return this.state.failed ? <HistoryStatus state="error" /> : this.props.children
  }
}
function ReadingPreview({
  children: e,
  label: t,
  name: n,
  unit: i,
  capturedAt: a,
  lastReadingSeconds: o,
  editing: s,
  trigger: c,
  descriptionId: l,
  channelId: d,
  value: f,
  historyCatalogStatus: p = `ready`,
}) {
  let [m, h] = React.useState(false)
  let g = floorMinute(a)
  let [_, v] = React.useState(() => periodRange(`now-24h`, g))
  let y = f
  let S = lastReadingAge(o, a)
  return s ? (
    <ModuleCard kind="reading" size="sm">
      {e}
    </ModuleCard>
  ) : (
    <Dialog
      open={m}
      onOpenChange={(e) => {
        if (e) {
          v(periodRange(`now-24h`, g))
        }
        h(e)
      }}
    >
      <DialogTrigger
        render={c ?? <ModuleCard kind="reading" size="sm" />}
        nativeButton={!!c}
        aria-label={readingMessages.openReadingHistory.replace(`{metric}`, t).replace(`{name}`, n)}
        className="cursor-pointer text-start outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
        data-no-drag="true"
        aria-describedby={l}
      >
        {e}
      </DialogTrigger>
      <ReadingPreviewDialog
        label={t}
        name={n}
        value={y}
        unit={i}
        emptyValueText={messages.bench.noData}
        lastReading={S}
        period={_}
        reference={g}
        onPeriodChange={v}
        onViewMore={
          Number.isSafeInteger(d) && d > 0
            ? () => {
                h(false)
                openChannelVisualization(d, _)
              }
            : undefined
        }
      >
        {m && (
          <ChartErrorBoundary key={`${_.start}-${_.end}`}>
            <React.Suspense fallback={<HistoryStatus state="loading" />}>
              {p === `ready` ? (
                <ChannelHistory channel={d ?? null} label={t} unit={i} period={_} />
              ) : (
                <HistoryStatus state={p} />
              )}
            </React.Suspense>
          </ChartErrorBoundary>
        )}
      </ReadingPreviewDialog>
    </Dialog>
  )
}
function ControlHistoryButton({ action: e, name: t, index: n = 0, disabled: r }) {
  let i = useCurrentNode()
  if (r)
    return (
      <WorkspaceButton
        type="button"
        variant="ghost"
        size="icon-sm"
        data-control-history
        disabled
        aria-label={e.label}
      >
        <ChartNoAxesCombinedIcon />
      </WorkspaceButton>
    )
  let a = Array.isArray(e.definition.read_channels) ? e.definition.read_channels : []
  let o = i.readings?.[Number(a[n])]
  let s = messages.network
  return e.kind === `action` ? (
    <Dialog>
      <DialogTrigger
        render={
          <WorkspaceButton
            type="button"
            variant="ghost"
            size="icon-sm"
            data-control-history
            disabled={r}
            aria-label={s.openExecutionHistory.replace(`{action}`, e.label)}
          />
        }
      >
        <RotateCcwClockIcon />
      </DialogTrigger>
      <DialogContent
        className="flex max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-4xl flex-col p-0 sm:max-w-4xl"
        data-execution-history={e.key}
      >
        <DialogHeader className="px-4 pt-4 pr-12 sm:px-6 sm:pt-6">
          <DialogTitle>{s.executionHistory}</DialogTitle>
          <DialogDescription>
            <span key="node">
              {interfaceMessages.network.node}
              <strong>{t}</strong>
            </span>
            <span key="action">
              {interfaceCopy.execution.action}
              <strong>{e.label}</strong>
            </span>
          </DialogDescription>
        </DialogHeader>
        <div
          className="h-60 min-h-0 overflow-y-auto px-4 pb-4 sm:h-80 sm:px-6"
          role="log"
          aria-label={s.executionHistory}
        >
          <ExecutionRecord
            actionKey={e.key}
            actionId={e.id}
            device={e.device}
            actionFingerprint={
              Number.isInteger(e.definition.signature)
                ? `${e.definition.signature}:${e.definition.read_signature ?? 0}`
                : void 0
            }
          />
        </div>
      </DialogContent>
    </Dialog>
  ) : (
    <ReadingPreview
      label={o?.label ?? e.label}
      name={t}
      unit={o?.unit ?? e.unit}
      value={o?.value}
      capturedAt={i.snapshot.now}
      editing={r}
      channelId={o?.channelId}
      historyCatalogStatus={o?.historyCatalogStatus}
      trigger={
        <WorkspaceButton
          type="button"
          variant="ghost"
          size="icon-sm"
          data-control-history
          aria-label={s.openReadingHistory.replace(`{metric}`, o?.label ?? e.label).replace(`{name}`, t)}
        />
      }
    >
      <ChartNoAxesCombinedIcon />
    </ReadingPreview>
  )
}
function ReadingGroup({ title: e, mark: t, children: n, compact: r = false }) {
  return (
    <WorkspaceCardHeader>
      <WorkspaceCardTitle
        data-control-slot="heading"
        className={cn(`module-heading flex items-start gap-0`, r ? `min-h-5` : `min-h-10`)}
      >
        <span className="min-w-0 hyphens-auto wrap-anywhere">{e}</span>
        {t && <span className="ms-auto inline-flex h-5 shrink-0 items-center ps-2">{t}</span>}
      </WorkspaceCardTitle>
      {n}
    </WorkspaceCardHeader>
  )
}
function ControlGroup({ variant: e, kind: t, title: n, mark: r, children: i }) {
  return e === `detail` ? (
    <FieldSet className="node-control-detail-section min-w-0 gap-3">
      <FieldLegend variant="label" className="mb-2 flex items-start gap-0 font-normal">
        {n}
      </FieldLegend>
      {i}
    </FieldSet>
  ) : (
    <ModuleCard kind={t} size="sm" className="node-control-module">
      <ReadingGroup compact title={n} mark={r} />
      <WorkspaceCardContent>{i}</WorkspaceCardContent>
    </ModuleCard>
  )
}
function ControlTip({ label: e, description: t, size: n = `icon-xs` }) {
  return t?.trim() ? (
    <span data-control-description className="inline-flex h-lh shrink-0 items-center align-top">
      <FieldNotice
        label={messages.network.controlDescription.replace(`{control}`, e)}
        description={t}
        trigger={
          <WorkspaceButton
            type="button"
            variant="status"
            size={n}
            className="cursor-default text-muted-foreground pointer-coarse:cursor-pointer"
          />
        }
      >
        <InfoIcon aria-hidden="true" />
      </FieldNotice>
    </span>
  ) : null
}
function Accordion({ className: e, ...t }) {
  return <AccordionPrimitive.Root data-slot="accordion" className={cn(`flex w-full flex-col`, e)} {...t} />
}
function AccordionItem({ className: e, ...t }) {
  return <AccordionPrimitive.Item data-slot="accordion-item" className={cn(`not-last:border-b`, e)} {...t} />
}
export {
  Accordion,
  AccordionItem,
  ChartErrorBoundary,
  ControlGroup,
  ControlHistoryButton,
  ControlTip,
  ReadingGroup,
  ReadingPreview,
}
