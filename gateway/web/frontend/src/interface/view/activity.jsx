import { configurationHistory } from '@/lib/node-operations'
import { LoadingPanel } from '@/components/ui/workspace-loading';
import { Collapsible as CollapsiblePrimitive } from '@base-ui/react/collapsible'
import {
  Check as CheckIcon,
  ChevronDown as ChevronDownIcon,
  Copy as CopyIcon,
  Download as DownloadIcon,
  Hourglass as HourglassIcon,
  Info as InfoIcon,
  TriangleAlert as TriangleAlertIcon,
} from 'lucide-react'
import workspaceOperations from '@/locales/workspace-operations.catalog'
import updatesLabels from '@/review/updates-copy.catalog'
import mqttLabels from '@/locales/mqtt-identity.catalog'
import cloudMessagesEs from '../../../../static/locales/cloud-api.es.json'
import networkMessagesEs from '@/locales/network-errors.es.json'
import firmwareLabels from '@/review/firmware-copy.catalog'
import usbConfigurationLabels from '@/locales/usb-configuration.catalog'
import { workspaceCatalog as resolveWorkspaceCopy } from '@/lib/locale'
import * as React from 'react'
import { cn } from 'cn'
import { cva } from 'class-variance-authority'
import { WorkspaceButton } from './controls.jsx'
import {
  numericLocale,
  download,
  formattedValue,
  messages,
  normalizeUnits,
  resolveDateLocale,
} from './formatting.js'
import {
  Alert,
  AlertDescription,
  Empty,
  EmptyHeader,
  EmptyTitle,
  Item,
  ItemContent,
  ItemDescription,
  ItemMedia,
  ItemSeparator,
  ItemTitle,
  WorkspaceItemGroup,
} from './feedback.jsx'
import { useCurrentNode } from './context.js'
function responseCode(e) {
  let t = isRecord(e)
  let n = isRecord(t.detail).code ?? isRecord(t.error).code
  return typeof n == `string` ? n : null
}
function errorLabel(e, t = cloudMessagesForViewer.errors.fallback) {
  return Object.hasOwn(mqttMessages.errors, e)
    ? mqttMessages.errors[e]
    : Object.hasOwn(cloudMessagesForViewer.errors, e)
      ? cloudMessagesForViewer.errors[e]
      : t
}
function errorTextForCode(e, t) {
  return typeof e == `string` && Object.hasOwn(operationErrors, e) ? operationErrors[e] : t
}
function requestError(e, t) {
  if (!(e instanceof NetworkRequestError)) return t
  let n = e.status === 403 ? errorMessages.gateway_permission_denied : t
  return e.code ? errorTextForCode(e.code, errorLabel(e.code, n)) : n
}
function operationMessage(e, t) {
  let n =
    t === `read`
      ? errorMessages.gateway_load_failed
      : t === `network`
        ? errorMessages.network_operation_failed
        : errorMessages.gateway_request_failed
  return e instanceof NetworkRequestError
    ? requestError(e, n)
    : e instanceof SessionRequiredError
      ? workspaceMessages.sessionRequired
      : t === `write` &&
          e instanceof Error &&
          !(e instanceof TypeError || e instanceof DOMException || e instanceof SyntaxError)
        ? e.message
        : n
}
async function fetchActivityData(e, t = {}) {
  let n = await fetch(e, {
    ...t,
    credentials: `same-origin`,
    cache: `no-store`,
    signal: t.signal ?? AbortSignal.timeout(2e4),
  })
  if (n.status === 401) throw (window.location.assign(`/login`), new SessionRequiredError())
  let r = await n.json().catch(() => null)
  if (!n.ok) {
    let t = responseCode(r)
    let i = typeof r?.error == `string` && Object.hasOwn(operationErrors, r.error) ? r.error : void 0
    let a = t ?? (typeof r?.code == `string` ? r.code : i)
    let o = typeof r?.field == `string` ? r.field : void 0
    let s = /^\/api\/conexiones\/red(?:[/?]|$)/.test(e)
    let c =
      n.status === 403 ? errorMessages.gateway_permission_denied : errorMessages.network_operation_failed
    let l =
      typeof r?.detail == `string` ? r.detail : typeof r?.error == `string` ? r.error : `HTTP ` + n.status
    let u = s ? c : t ? errorLabel(t) : l
    throw new NetworkRequestError(errorTextForCode(a, u), n.status, o, a)
  }
  return r
}
function responseSnapshot(e, t, n) {
  let r = n?.path === e ? n : null
  let i = !!e && r?.revision !== t
  let a = i && r?.data == null ? null : r
  return {
    data: r?.data ?? null,
    receivedAt: r?.receivedAt ?? 0,
    error: a?.error ?? null,
    errorStatus: a?.errorStatus,
    loading: i,
  }
}
function useResource(e, t = 0, n) {
  let [r, i] = React.useState(null)
  let [a, o] = React.useState(0)
  let s = React.useCallback(() => o((e) => e + 1), [])
  React.useEffect(() => {
    if (!e) return
    let r = new AbortController()
    let o
    let s = async () => {
      try {
        let t = n
          ? await n(e, r.signal)
          : await fetchActivityData(e, {
              signal: AbortSignal.any([r.signal, AbortSignal.timeout(2e4)]),
            })
        if (!r.signal.aborted) {
          i({
            path: e,
            revision: a,
            receivedAt: Date.now(),
            data: t,
            error: null,
          })
        }
      } catch (t) {
        if (!r.signal.aborted) {
          i((n) => ({
            path: e,
            revision: a,
            receivedAt: Date.now(),
            data: n?.path === e ? n.data : null,
            error: operationMessage(t, `read`),
            errorStatus: t instanceof NetworkRequestError ? t.status : void 0,
          }))
        }
      } finally {
        if (t && !r.signal.aborted) {
          o = setTimeout(s, t)
        }
      }
    }
    s()
    return () => {
      r.abort()
      clearTimeout(o)
    }
  }, [e, t, a, n])
  return {
    ...responseSnapshot(e, a, r),
    refresh: s,
  }
}
const workspaceMessages = workspaceOperations
const updateMessages = updatesLabels
const SessionRequiredError = class extends Error {}
const mqttMessages = mqttLabels
const cloudMessagesForViewer = resolveWorkspaceCopy(`cloud-api`, cloudMessagesEs)
const isRecord = (e) => (e && typeof e == `object` && !Array.isArray(e) ? e : {})
const errorMessages = resolveWorkspaceCopy(`network-errors`, networkMessagesEs)
const operationErrors = {
  ...errorMessages,
  radio_update_busy: errorMessages.gateway_operation_busy,
  update_gateway_busy: updateMessages.errors.update_gateway_busy,
}
const NetworkRequestError = class extends Error {
  status
  field
  code
  constructor(e, t, n, r) {
    super(e)
    this.status = t
    this.field = n
    this.code = r
  }
}
const codeBlockVariants = cva(
  `group/code-block relative flex w-full min-w-0 flex-col overflow-hidden rounded-lg text-sm has-[>[data-slot=code-block-content]:focus-visible]:ring-3 has-[>[data-slot=code-block-content]:focus-visible]:ring-ring/50 data-[size=sm]:text-xs`,
  {
    variants: {
      variant: {
        default: `border border-input text-foreground has-[>[data-slot=code-block-content]:focus-visible]:border-ring dark:bg-input/30`,
        destructive: `border border-destructive/30 text-destructive dark:border-destructive/40`,
      },
    },
    defaultVariants: {
      variant: `default`,
    },
  },
)
function CodeBlock({ className: e, variant: t = `default`, size: n = `default`, ...r }) {
  return (
    <div
      data-slot="code-block"
      data-variant={t}
      data-size={n}
      className={cn(
        codeBlockVariants({
          variant: t,
        }),
        e,
      )}
      {...r}
    />
  )
}
function CodeBlockHeader({ className: e, ...t }) {
  return (
    <div
      data-slot="code-block-header"
      className={cn(
        `flex min-w-0 shrink-0 items-center gap-2 px-3 pt-3 text-muted-foreground group-data-[size=sm]/code-block:px-2.5 group-data-[size=sm]/code-block:pt-2.5 group-data-[variant=destructive]/code-block:text-destructive *:has-[>[data-slot=code-block-title]]:min-w-0`,
        e,
      )}
      {...t}
    />
  )
}
function CodeBlockTitle({ className: e, ...t }) {
  return (
    <div
      data-slot="code-block-title"
      className={cn(
        `min-w-0 truncate font-sans text-sm font-medium text-foreground group-data-[size=sm]/code-block:text-xs group-data-[variant=destructive]/code-block:text-destructive [&_svg]:pointer-events-none [&_svg]:inline-block [&_svg]:align-middle [&_svg:not([class*='size-'])]:size-3.5 *:[svg]:me-1.5`,
        e,
      )}
      {...t}
    />
  )
}
function CodeBlockActions({ className: e, ...t }) {
  return (
    <div
      data-slot="code-block-actions"
      className={cn(
        `-my-1 ms-auto -me-1.5 flex shrink-0 items-center gap-1 [[data-slot=code-block]>&]:absolute [[data-slot=code-block]>&]:end-2 [[data-slot=code-block]>&]:top-2 [[data-slot=code-block]>&]:z-10 [[data-slot=code-block]>&]:m-0 [[data-slot=code-block]>&]:opacity-0 [[data-slot=code-block]>&]:transition-opacity [[data-slot=code-block]>&]:group-focus-within/code-block:opacity-100 [[data-slot=code-block]>&]:group-hover/code-block:opacity-100 group-data-[size=sm]/code-block:[[data-slot=code-block]>&]:end-1.5 group-data-[size=sm]/code-block:[[data-slot=code-block]>&]:top-1.5 [[data-slot=code-block]>&]:pointer-coarse:opacity-100 [[data-slot=code-block]>&]:*:[button]:bg-background [[data-slot=code-block]>&]:*:[button]:ring-1 [[data-slot=code-block]>&]:*:[button]:ring-foreground/10`,
        e,
      )}
      {...t}
    />
  )
}
function CopyButton({
  value: e,
  variant: t = `ghost`,
  size: n = `icon-xs`,
  className: r,
  onClick: i,
  copyLabel: a = messages.common.copy,
  copiedLabel: o = messages.common.copied,
  onCopyError: s,
  ...c
}) {
  let [l, u] = React.useState(false)
  React.useEffect(() => {
    if (!l) return
    let e = setTimeout(() => u(false), 2e3)
    return () => clearTimeout(e)
  }, [l])
  return (
    <React.Fragment>
      <WorkspaceButton
        data-slot="code-block-copy-button"
        data-copied={l || void 0}
        variant={t}
        size={n}
        aria-label={l ? o : a}
        className={cn(r)}
        onClick={async (t) => {
          if ((i?.(t), !t.defaultPrevented))
            try {
              await navigator.clipboard.writeText(e)
              u(true)
            } catch {
              u(false)
              s?.()
            }
        }}
        {...c}
      >
        {l ? <CheckIcon /> : <CopyIcon />}
      </WorkspaceButton>
      <span aria-live="polite" className="sr-only">
        {l ? o : ``}
      </span>
    </React.Fragment>
  )
}
function CodeBlockContent({
  className: e,
  children: t,
  style: n,
  wrap: r = false,
  lineNumbers: i = false,
  startLine: a = 1,
  ...o
}) {
  return (
    <pre
      data-slot="code-block-content"
      data-wrap={r || void 0}
      data-numbered={i || void 0}
      dir="ltr"
      tabIndex={0}
      style={{
        counterReset: `line ${a - 1}`,
        ...n,
      }}
      className={cn(
        `min-h-0 min-w-0 scroll-fade-x scrollbar-thin overflow-auto px-3 py-3 text-start font-mono leading-relaxed outline-none group-has-data-[slot=code-block-footer]/code-block:pb-2 group-has-data-[slot=code-block-header]/code-block:pt-2 group-data-[size=sm]/code-block:px-2.5 group-data-[size=sm]/code-block:py-2.5 group-data-[size=sm]/code-block:group-has-data-[slot=code-block-header]/code-block:pt-1.5 data-wrap:scroll-fade-y data-wrap:wrap-break-word data-wrap:whitespace-pre-wrap`,
        e,
      )}
      {...o}
    >
      <code
        data-slot="code-block-code"
        className="grid min-h-lh min-w-max content-start in-data-numbered:grid-cols-[auto_1fr] in-data-wrap:min-w-0"
      >
        {i && typeof t == `string`
          ? t
              .replace(/\n$/, ``)
              .split(
                `
`,
              )
              .map((e, t) => <CodeBlockLine key={t}>{e}</CodeBlockLine>)
          : t}
      </code>
    </pre>
  )
}
const codeLineVariants = cva(
  `relative -mx-3 block min-h-lh px-3 group-data-[size=sm]/code-block:-mx-2.5 group-data-[size=sm]/code-block:px-2.5 before:min-w-6 before:text-end before:text-muted-foreground after:absolute after:start-1 after:top-0 after:text-muted-foreground after:select-none in-data-numbered:col-span-2 in-data-numbered:grid in-data-numbered:grid-cols-subgrid in-data-numbered:gap-x-3 in-data-numbered:[counter-increment:line] in-data-numbered:before:content-[counter(line)] in-data-numbered:before:select-none in-data-numbered:supports-[content:counter(line)_/_'']:before:content-[counter(line)_/_'']`,
  {
    variants: {
      variant: {
        default: ``,
        added: `bg-muted after:content-['+']`,
        removed: `bg-destructive/10 after:text-destructive after:content-['−']`,
        highlighted: `bg-muted`,
      },
    },
    defaultVariants: {
      variant: `default`,
    },
  },
)
function CodeBlockLine({ className: e, variant: t = `default`, children: n, ...r }) {
  let i = n == null || n === `` || (Array.isArray(n) && n.length === 0)
  return (
    <span
      data-slot="code-block-line"
      data-variant={t}
      className={cn(
        codeLineVariants({
          variant: t,
        }),
        e,
      )}
      {...r}
    >
      <span data-slot="code-block-line-content" className="min-w-0">
        {i
          ? `
`
          : n}
      </span>
    </span>
  )
}
function CodeBlockFooter({ className: e, ...t }) {
  return (
    <div
      data-slot="code-block-footer"
      className={cn(
        `flex min-w-0 shrink-0 items-center gap-2 px-3 pb-3 text-muted-foreground group-data-[size=sm]/code-block:px-2.5 group-data-[size=sm]/code-block:pb-2.5`,
        e,
      )}
      {...t}
    />
  )
}
function WorkspaceCollapsible({ ...e }) {
  return <CollapsiblePrimitive.Root data-slot="collapsible" {...e} />
}
function WorkspaceCollapsibleTrigger({ ...e }) {
  return <CollapsiblePrimitive.Trigger data-slot="collapsible-trigger" {...e} />
}
function WorkspaceCollapsibleContent({ ...e }) {
  return <CollapsiblePrimitive.Panel data-slot="collapsible-content" {...e} />
}
const firmwareMessages = firmwareLabels
const usbMessages = usbConfigurationLabels
const logLabels = messages.operationalLog
const logDateFormat = resolveDateLocale({
  dateStyle: `medium`,
  timeStyle: `medium`,
})
const logNumberFormat = new Intl.NumberFormat(numericLocale, {
  maximumFractionDigits: 6,
})
const asString = (e) => (typeof e == `string` ? e : ``)
const {
  saved: savedLabel,
  confirmed: confirmedLabel,
  reverted: revertedLabel,
  failed: failedLabel,
  unconfirmed: unconfirmedLabel,
} = usbMessages
const configurationStates = {
  saved: savedLabel,
  confirmed: confirmedLabel,
  reverted: revertedLabel,
  failed: failedLabel,
  unconfirmed: unconfirmedLabel,
}
function ExecutionHistory({
  origin: e,
  uid: t,
  action: n,
  device: r,
  fingerprint: i,
  family: a,
  enabled: o = true,
  downloadLabel: s,
}) {
  let c = new URLSearchParams({
    limit: `50`,
  })
  if (a) {
    c.set(`family`, a)
  }
  if (e !== void 0) {
    c.set(`origin`, String(e))
  }
  if (t) {
    c.set(`uid`, t)
  }
  if (n !== void 0) {
    c.set(`action`, n)
  }
  if (r !== void 0) {
    c.set(`device`, String(r))
  }
  if (i) {
    c.set(`fingerprint`, i)
  }
  let l = `/api/logs?${c}`
  return <ActivityFeed path={l} enabled={o} downloadLabel={s} key={l} />
}
function eventText(e) {
  let t = e.data
  const operation = configurationHistory(e.code, t)
  if (operation) return operation
  if (e.code === `node.config.usb.applied`) return usbMessages.legacySaved
  let n = asString(t.state)
  if (e.code.startsWith(`node.config.usb.`) && Object.hasOwn(configurationStates, n)) {
    let e = asString(t.reason)
    let r = usbMessages.errors
    return [configurationStates[n], Object.hasOwn(r, e) ? r[e] : ``].filter(Boolean).join(` `)
  }
  if (e.code === `firmware.reported` && t.current && typeof t.current == `object`) {
    let e = t.current
    let n = firmwareMessages.phases[String(e.phase)]
    let r = firmwareMessages.causes[String(e.cause)]
    if (n || r) return [n, r].filter(Boolean).join(` · `)
  }
  if (e.code === `communications.state`)
    return t.current === true ? logLabels.serviceUp : logLabels.serviceDown
  if (e.code === `gateway.radio.state`) return t.current === true ? logLabels.radioUp : logLabels.radioDown
  if (e.code.endsWith(`.state`) && typeof t.current == `boolean`)
    return t.current ? logLabels.connected : logLabels.disconnected
  if (
    e.code === `gateway.boot.observed` ||
    e.code === `node.boot.reported` ||
    e.code === `node.boot.observed` ||
    e.code.endsWith(`.started`)
  ) {
    let n = logLabels.resetReasons[String(t.reason)]
    return [
      n
        ? logLabels.reportedCause.replace(`{cause}`, n)
        : e.code.endsWith(`.boot.observed`)
          ? logLabels.unknownCause
          : ``,
      t.planned === true ? logLabels.planned : t.planned === false ? logLabels.unplanned : ``,
    ]
      .filter(Boolean)
      .join(`. `)
  }
  if (e.code.startsWith(`node.route.`)) {
    let e = Array.isArray(t.path)
      ? t.path
          .map((e) => (e === 255 ? logLabels.gateway : logLabels.node.replace(`{id}`, String(e))))
          .join(` · `)
      : ``
    return `${t.transport === `nbiot` ? logLabels.nbiot : logLabels.lora} · ${logLabels.route.replace(`{path}`, e)}`
  }
  let r = logLabels.states[asString(t.state)] ?? logLabels.observed
  return t.reason === `imported_existing_record` && e.code.endsWith(`.observed`)
    ? `${r}. ${logLabels.importedObservation}`
    : r
}
function ActivityFeed({ path: e, enabled: t, downloadLabel: n }) {
  let r = useResource(t ? e : null, 5e3)
  let [i, a] = React.useState([])
  let [o, s] = React.useState()
  let [c, l] = React.useState(false)
  let [u, d] = React.useState(false)
  let f = React.useMemo(
    () =>
      [...new Map([...i, ...(r.data?.events ?? [])].map((e) => [e.event_id, e])).values()].sort(
        (e, t) => t.occurred_at - e.occurred_at || t.event_id.localeCompare(e.event_id),
      ),
    [i, r.data],
  )
  let p = o === void 0 ? r.data?.next_cursor : o
  let m = async () => {
    if (p && !c) {
      l(true)
      d(false)
      try {
        let t = await fetchActivityData(`${e}&before=${encodeURIComponent(p)}`)
        a((e) => [...new Map([...e, ...f, ...t.events].map((e) => [e.event_id, e])).values()])
        s(t.next_cursor)
      } catch {
        d(true)
      } finally {
        l(false)
      }
    }
  }
  return r.loading && !r.data ? (
    <LoadingPanel label={logLabels.loading} />
  ) : (
    <section className="flex min-w-0 flex-col gap-3" aria-label={logLabels.label}>
      {n && (
        <WorkspaceButton
          type="button"
          variant="outline"
          className="self-end"
          disabled={!f.length}
          onClick={() =>
            download(
              `modulinkr-network-events.json`,
              JSON.stringify(f, null, 2),
              `application/json;charset=utf-8`,
            )
          }
        >
          <DownloadIcon data-icon="inline-start" />
          {n}
        </WorkspaceButton>
      )}
      {r.error && (
        <Alert variant="destructive">
          <AlertDescription>{logLabels.error}</AlertDescription>
        </Alert>
      )}
      {r.data?.cloud_available === false && (
        <Alert>
          <AlertDescription>{logLabels.localOnly}</AlertDescription>
        </Alert>
      )}
      {f.length ? (
        <WorkspaceItemGroup className="gap-0">
          {f.map((e, t) => {
            let n = e.data
            let r = e.level === `error` || e.level === `warning`
            let i = e.code.endsWith(`.requested`)
            let a =
              e.code.endsWith(`.confirmed`) ||
              e.code.endsWith(`.verified`) ||
              n.state === `confirmed` ||
              n.state === `done`
            let Element = r ? TriangleAlertIcon : i ? HourglassIcon : a ? CheckIcon : InfoIcon
            let s = e.code.startsWith(`node.maintenance.`)
              ? logLabels.maintenanceActions[String(n.action_key)]
              : void 0
            let c = asString(n.name) || s || logLabels.titles[e.code] || logLabels.event
            let l =
              n.kind === `node` && !e.device_uid
                ? logLabels.usbNode
                : n.kind === `radio`
                  ? logLabels.usbRadio
                  : asString(n.node_name) ||
                    (e.origin === 255 ? logLabels.gateway : logLabels.node.replace(`{id}`, String(e.origin)))
            let u =
              typeof n.value == `number`
                ? logNumberFormat.format(n.value)
                : typeof n.value == `boolean`
                  ? n.value
                    ? messages.network.on
                    : messages.network.off
                  : Array.isArray(n.value)
                    ? n.value.map((e) => (e ? messages.network.on : messages.network.off)).join(`, `)
                    : ``
            return (
              <React.Fragment key={e.event_id}>
                {t > 0 && <ItemSeparator />}
                <Item role="listitem" className="flex-nowrap items-start px-0 py-4" data-event-code={e.code}>
                  <ItemMedia
                    variant="icon"
                    className={
                      r
                        ? e.level === `error`
                          ? `text-destructive`
                          : `text-status-warning`
                        : a
                          ? `text-status-success`
                          : `text-muted-foreground`
                    }
                  >
                    <Element />
                  </ItemMedia>
                  <ItemContent className="min-w-0 gap-2">
                    <ItemTitle className="line-clamp-none wrap-anywhere">{c}</ItemTitle>
                    <ItemDescription className="line-clamp-none wrap-anywhere">
                      {l}
                      {` · `}
                      {eventText(e)}
                    </ItemDescription>
                    {u && n.kind !== `action` && (
                      <ItemDescription className="line-clamp-none">
                        {(e.code === `write.verified`
                          ? logLabels.observedValue
                          : logLabels.requestedValue
                        ).replace(`{value}`, () => formattedValue(u, normalizeUnits(asString(n.unit))))}
                      </ItemDescription>
                    )}
                    <ItemDescription>
                      <time dateTime={new Date(e.occurred_at * 1e3).toISOString()}>
                        {logDateFormat.format(e.occurred_at * 1e3)}
                      </time>
                    </ItemDescription>
                    <WorkspaceCollapsible>
                      <WorkspaceCollapsibleTrigger render={<WorkspaceButton variant="ghost" size="sm" />}>
                        <ChevronDownIcon data-icon="inline-start" />
                        {logLabels.technical}
                      </WorkspaceCollapsibleTrigger>
                      <WorkspaceCollapsibleContent className="pt-2">
                        <CodeBlock size="sm">
                          <CodeBlockContent wrap className="max-h-64">
                            {JSON.stringify(e, null, 2)}
                          </CodeBlockContent>
                        </CodeBlock>
                      </WorkspaceCollapsibleContent>
                    </WorkspaceCollapsible>
                  </ItemContent>
                </Item>
              </React.Fragment>
            )
          })}
        </WorkspaceItemGroup>
      ) : (
        !r.error && (
          <Empty>
            <EmptyHeader>
              <EmptyTitle>
                {r.data?.cloud_available === false ? logLabels.emptyLocal : logLabels.empty}
              </EmptyTitle>
            </EmptyHeader>
          </Empty>
        )
      )}
      {u && (
        <Alert variant="destructive">
          <AlertDescription>{logLabels.olderError}</AlertDescription>
        </Alert>
      )}
      {p && (
        <WorkspaceButton
          variant="outline"
          size="sm"
          className="self-start"
          disabled={c}
          onClick={() => {
            m()
          }}
        >
          {logLabels.older}
        </WorkspaceButton>
      )}
    </section>
  )
}
function ExecutionRecord({ actionKey: e, actionId: t, device: n, actionFingerprint: r } = {}) {
  let i = useCurrentNode()
  let a = i.snapshot.data?.actions.find((t) => t.key === e)
  if (e && t === void 0 && !a)
    return (
      <Alert variant="destructive">
        <AlertDescription>{messages.liveControls.loadError}</AlertDescription>
      </Alert>
    )
  let o
  try {
    let e = JSON.parse(i.snapshot.data?.identity ?? `{}`)
    if (typeof e.device_uid == `string`) {
      o = e.device_uid
    }
  } catch {}
  return (
    <ExecutionHistory
      family="writes"
      origin={i.store.origin}
      uid={o}
      action={t ?? a?.id}
      device={n ?? a?.device}
      fingerprint={r}
    />
  )
}
export {
  CodeBlock,
  CodeBlockActions,
  CodeBlockContent,
  CodeBlockFooter,
  CodeBlockHeader,
  CodeBlockTitle,
  CopyButton,
  ExecutionRecord,
  WorkspaceCollapsible,
  WorkspaceCollapsibleContent,
  WorkspaceCollapsibleTrigger,
}
