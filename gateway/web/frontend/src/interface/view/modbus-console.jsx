import { ArrowDownLeft as ArrowDownLeftIcon, ArrowUpRight as ArrowUpRightIcon } from 'lucide-react'
import { toast } from '@/components/ui/toast-manager'
import { useModbusConsole } from '../modbus'
import modbusConsoleText from '@/locales/modbus-console.catalog'
import { workspaceTab } from '@/lib/help-destinations'
import {
  rawActive,
  rawFunctions,
  RawValidationError,
  formatHex,
  parseHex,
  rawInteger,
  calculateCrc,
  validateFrame,
  buildGuided,
  decodeResponse,
} from '@/lib/modbus-raw'
import { syncErrorToasts } from '@/lib/modbus-notices'
import { nodeKey } from '@/lib/modbus-picker'
import operationLabels from '@/locales/operations.catalog'
import * as React from 'react'
import { cn } from 'cn'
import { settingsViews } from './settings-registry.js'
import {
  CardDescription,
  CardFooter,
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  FieldTitle,
  Textarea,
  WorkspaceButton,
  WorkspaceCard,
  WorkspaceCardContent,
  WorkspaceCardHeader,
  WorkspaceCardTitle,
  WorkspaceInput,
} from './controls.jsx'
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  WorkspaceAlertDialog,
  WorkspaceAlertDialogCancel,
  WorkspaceAlertDialogContent,
  WorkspaceAlertDialogDescription,
  WorkspaceAlertDialogFooter,
  WorkspaceAlertDialogHeader,
  WorkspaceAlertDialogTitle,
  WorkspaceAlertDialogTrigger,
} from './feedback.jsx'
import { Spinner } from '@/components/ui/spinner'
import {
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  SelectRoot,
  WorkspaceBadge,
} from './forms.jsx'
import {
  ComboboxContent,
  ComboboxEmpty,
  ComboboxItem,
  ComboboxList,
  OptionPicker,
  PickerToggle,
} from './combobox.jsx'
import { RawFrame } from './write-history.jsx'
import { ModbusDestination } from './command.jsx'
import { notificationTime } from './protocols.js'
import * as navigationViews from './navigation-index.js'
const modbusError = (e) => modbusConsoleText.errors[e] ?? modbusConsoleText.errors.unknown
function ModbusConsole({ dark: t, scope }) {
  const {
    snapshot: r,
    operation: C,
    submitting: T,
    error: D,
    setError: O,
    resultError: j,
    history,
    send,
    storageFailed,
    canWrite,
    restoring,
  } = useModbusConsole(scope)
  let n = r.data?.nodes ?? []
  let [i, a] = React.useState(null)
  let [o, s] = React.useState(`manual`)
  let [c, l] = React.useState(`1`)
  let [u, d] = React.useState(() => (workspaceTab('modbus') === 'manual' ? 'manual' : 'guided'))
  let [f, p] = React.useState(3)
  let [m, h] = React.useState(`0`)
  let [g, _] = React.useState(`1`)
  let [v, y] = React.useState(`0`)
  let [b, S] = React.useState(``)
  let [k, A] = React.useState(null)
  let [N, P] = React.useState(false)
  let F = () => {
    if (N) {
      p(3)
      h(`0`)
      _(`1`)
      y(`0`)
      P(false)
    }
    O(null)
  }
  let [I, L] = React.useState(false)
  let V = n.find((e) => nodeKey(e) === i)
  let H = n.map((e) => ({
    ...e,
    label: modbusConsoleText.nodeOption
      .replace(`{name}`, e.name || modbusConsoleText.nodeFallback)
      .replace(`{id}`, String(e.node_id)),
  }))
  let ee = (e) => H.find((t) => nodeKey(t) === e)?.label ?? ``
  let te = React.useMemo(() => {
    try {
      let e = rawInteger(c, 247, `slave`, 1)
      let t = u === `guided` ? buildGuided(e, f, m, g, v) : parseHex(b)
      let { modifying: n } = validateFrame(t, e)
      return {
        hex: formatHex(t),
        slave: e,
        modifying: n,
        error: null,
        issue: null,
      }
    } catch (e) {
      return {
        hex: ``,
        slave: 0,
        modifying: false,
        error: e instanceof RawValidationError ? e.code : `invalid_request`,
        issue: e instanceof RawValidationError ? e : null,
      }
    }
  }, [c, u, f, m, g, v, b])
  let ne = T || (!!C && rawActive(C.state))
  let re = u === `manual` && !!b && !!te.error && !te.issue?.field
  const loadingNodes = r.loading && !n.length
  let ie = !V || !!V.unavailable || !!r.error || r.loading || restoring || ne || !!te.error
  let ae = () =>
    V && !ie
      ? {
          node: structuredClone(V),
          slave: te.slave,
          hex: te.hex,
          modifying: te.modifying,
        }
      : null
  const [prior37, keep37] = React.useState(null)
  const space37 = (hex) => {
    const frame = (hex || '').split(' ')
    const command = parseInt(frame[1], 16)
    const count = parseInt((frame[4] || '') + (frame[5] || ''), 16)
    const bits = command === 1 || command === 2
    const words = command === 3 || command === 4
    const lines = bits
      ? count <= 8
        ? 0
        : count <= 32
          ? 1
          : 4
      : words
        ? count === 1
          ? 0
          : count <= 3
            ? 2
            : count <= 10
              ? 3
              : 4
        : 0
    return {
      lines,
      extended: frame.length > 8,
    }
  }
  const draft37 = space37(te.hex)
  const display37 = space37(C?.request_hex)
  const layout37 =
    prior37 && (prior37.hex === te.hex || ne)
      ? prior37
      : {
          hex: te.hex,
          lines: Math.max(draft37.lines, display37.lines),
          extended: draft37.extended || display37.extended,
        }
  function oe(e) {
    keep37(layout37)
    send(e)
  }
  let se = React.useMemo(() => {
    if (!C?.response_hex) return null
    try {
      return decodeResponse(parseHex(C.request_hex), parseHex(C.response_hex))
    } catch {
      return {
        kind: `invalid_response`,
      }
    }
  }, [C])
  let ce = se
    ? modbusConsoleText.interpretation[se.kind].replace(
        `{value}`,
        se.exception === void 0
          ? (se.values?.join(`, `) ?? ``)
          : `0x` + se.exception.toString(16).padStart(2, `0`).toUpperCase(),
      )
    : ``
  let le = f === 5 || f === 6
  let ue =
    f < 5
      ? modbusConsoleText.valueReadOnlyHelp
      : f === 5
        ? modbusConsoleText.coilHelp
        : f === 6
          ? modbusConsoleText.registerHelp
          : f === 15
            ? modbusConsoleText.coilsHelp
            : modbusConsoleText.registersHelp
  let de =
    f === 2
      ? modbusConsoleText.quantityInputs
      : f === 1 || f === 5 || f === 15
        ? modbusConsoleText.quantityBits
        : modbusConsoleText.quantityRegisters
  let fe = f === 15 || f === 16 ? modbusConsoleText.values : modbusConsoleText.value
  let pe = {
    slave: modbusConsoleText.slave,
    address: modbusConsoleText.address,
    count: de,
    values: fe,
  }
  let me = te.issue?.limits
  let he = te.error
    ? te.issue?.field
      ? me?.expected === void 0
        ? (te.error === `invalid_address`
            ? modbusConsoleText.fieldErrors.addressRange
            : modbusConsoleText.fieldErrors.range
          )
            .replace(`{field}`, pe[te.issue.field])
            .replace(`{minimum}`, String(me?.minimum ?? 0))
            .replace(`{maximum}`, String(me?.maximum ?? 65535))
        : modbusConsoleText.fieldErrors.valuesCount
            .replace(`{field}`, pe[te.issue.field])
            .replace(`{count}`, String(me.expected))
      : u === `guided` || b
        ? modbusError(te.error)
        : null
    : null
  let ge = React.useRef(new Map())
  let _e = i && !V && r.data ? `catalog_changed` : V?.unavailable
  let ve = !ie && k && nodeKey(k.node) === i && k.hex === te.hex
  let ye = C?.error
  React.useEffect(() => {
    syncErrorToasts(
      ge.current,
      {
        availability: r.error ? modbusConsoleText.queryError : null,
        destination: _e ? modbusError(_e) : null,
        validation: he,
        request: D ? modbusError(D) : null,
        result: j ? modbusConsoleText.resultQueryError : ye ? modbusError(ye) : null,
      },
      toast,
    )
  }, [r.error, _e, he, D, j, ye])
  React.useEffect(() => {
    let e = ge.current
    return () => syncErrorToasts(e, {}, toast)
  }, [])
  let be = (e, t, n, r, i = modbusConsoleText.numberHelp, a = false, o = false) => {
    let s = !o && !!te.issue?.field && e === `raw-` + te.issue.field
    let c = i
      ? [e + `-help`]
      : [
          `raw-number-help`,
          e === `raw-values` && `raw-values-help`,
          e === `raw-count` && le && `raw-count-help`,
        ]
    return (
      <Field
        data-invalid={s || void 0}
        data-disabled={o || void 0}
        className={cn(`min-w-0`, a && `@md/command:col-span-2 @3xl/command:col-span-1`)}
      >
        <FieldLabel htmlFor={e}>{t}</FieldLabel>
        <WorkspaceInput
          id={e}
          value={n}
          disabled={o}
          onChange={(e) => {
            r(e.target.value)
            O(null)
          }}
          autoComplete="off"
          aria-invalid={s || void 0}
          aria-describedby={[...c, s && e + `-error`].filter(Boolean).join(` `)}
        />
        {i && <FieldDescription id={e + `-help`}>{i}</FieldDescription>}
        {s && (
          <FieldDescription id={e + `-error`} className="sr-only">
            {he}
          </FieldDescription>
        )}
      </Field>
    )
  }
  let xe = C
    ? (modbusConsoleText.states[C.state] ?? modbusConsoleText.states.uncertain)
    : te.hex
      ? modbusConsoleText.prepared
      : ``
  return (
    <section
      hidden={false}
      className="console34"
      data-tone={t ? `dark` : `light`}
      aria-label={modbusConsoleText.title}
    >
      <div className="intro34">
        <p className="text-sm text-muted-foreground">{modbusConsoleText.description}</p>
        <ModbusDestination
          nodes={n}
          selected={V ? i : null}
          device={o}
          slaveText={c}
          disabled={r.loading || !!r.error || !n.length}
          apply={(e) => {
            d(`guided`)
            a(e.key)
            s(e.device)
            l(e.slave)
            p(e.fn)
            h(e.address)
            _(e.count)
            y(e.words)
            O(null)
            P(true)
          }}
        />
      </div>
      {!r.loading && !r.error && !n.length && (
        <Empty>
          <EmptyHeader>
            <EmptyTitle>{modbusConsoleText.noNodes}</EmptyTitle>
            <EmptyDescription>{modbusConsoleText.noNodesHelp}</EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}
      <div className="rack34">
        <WorkspaceCard className="target34">
          <WorkspaceCardHeader>
            <WorkspaceCardTitle>
              <h2>{modbusConsoleText.destination}</h2>
            </WorkspaceCardTitle>
            <CardDescription>{modbusConsoleText.destinationHelp}</CardDescription>
          </WorkspaceCardHeader>
          <WorkspaceCardContent>
            <FieldGroup className="address34">
              <Field className="min-w-0">
                <FieldLabel htmlFor="raw-node">{modbusConsoleText.node}</FieldLabel>
                <OptionPicker
                  items={H.map(nodeKey)}
                  value={i}
                  itemToStringLabel={ee}
                  itemToStringValue={(e) => e}
                  dismissLabel={modbusConsoleText.dismissNodes}
                  onValueChange={(e) => {
                    if (i !== e) {
                      F()
                      a(e)
                      s(`manual`)
                    }
                  }}
                >
                  <PickerToggle
                    id="raw-node"
                    placeholder={loadingNodes ? modbusConsoleText.loading : modbusConsoleText.search}
                    showTrigger={!loadingNodes}
                    aria-busy={loadingNodes}
                    triggerLabel={modbusConsoleText.openNodes}
                    disabled={!H.length}
                  >
                    {loadingNodes && <Spinner aria-label={modbusConsoleText.loading} />}
                  </PickerToggle>
                  <ComboboxContent className="motion-reduce:animate-none">
                    <ComboboxEmpty>{modbusConsoleText.noMatches}</ComboboxEmpty>
                    <ComboboxList>
                      {(e) => (
                        <ComboboxItem value={e} className="max-md:min-h-11 pointer-coarse:min-h-11" key={e}>
                          {ee(e)}
                        </ComboboxItem>
                      )}
                    </ComboboxList>
                  </ComboboxContent>
                </OptionPicker>
              </Field>
              <Field className="min-w-0">
                <FieldLabel htmlFor="raw-device">{modbusConsoleText.device}</FieldLabel>
                <SelectRoot
                  value={o}
                  onValueChange={(e) => {
                    if (e === null || e === o) return
                    F()
                    s(e)
                    let t = V?.devices[Number(e)]
                    if (t) {
                      l(String(t.slave_id))
                    }
                    O(null)
                  }}
                >
                  <SelectTrigger id="raw-device" className="w-full">
                    <SelectValue>
                      {o === `manual` ? modbusConsoleText.manualAddress : V?.devices[Number(o)]?.name}
                    </SelectValue>
                  </SelectTrigger>
                  <SelectContent alignItemWithTrigger={false}>
                    <SelectGroup>
                      <SelectItem value="manual">{modbusConsoleText.manualAddress}</SelectItem>
                      {V?.devices.map((e, t) => (
                        <SelectItem value={String(t)} key={t}>
                          {e.name}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </SelectRoot>
              </Field>
              {be(
                `raw-slave`,
                modbusConsoleText.slave,
                c,
                (e) => {
                  F()
                  l(e)
                  s(`manual`)
                },
                modbusConsoleText.slaveHelp,
              )}
            </FieldGroup>
          </WorkspaceCardContent>
        </WorkspaceCard>
        <div className="editor34">
          <WorkspaceCard className="command34">
            <WorkspaceCardHeader className="flex flex-wrap items-center justify-between gap-3">
              <WorkspaceCardTitle>
                <h2>{modbusConsoleText.command}</h2>
              </WorkspaceCardTitle>
              <settingsViews.ValueSelector44
                id="command-mode47"
                label={modbusConsoleText.command}
                value={u}
                options={[
                  {
                    label: modbusConsoleText.guided,
                    value: 'guided',
                  },
                  {
                    label: modbusConsoleText.manual,
                    value: 'manual',
                  },
                ]}
                onChange={(e) => {
                  d(e)
                  O(null)
                }}
              />
            </WorkspaceCardHeader>
            <WorkspaceCardContent>
              <div data-mode41="guided" hidden={u !== 'guided'} inert={u !== 'guided'}>
                <FieldGroup className="params34">
                  <Field className="min-w-0 @md/command:col-span-2 @3xl/command:col-span-3">
                    <FieldLabel htmlFor="raw-function">{modbusConsoleText.function}</FieldLabel>
                    <SelectRoot
                      value={String(f)}
                      onValueChange={(e) => {
                        if (e !== null) {
                          p(Number(e))
                        }
                        O(null)
                      }}
                    >
                      <SelectTrigger
                        id="raw-function"
                        className="w-full min-w-0 data-[size=default]:h-auto min-h-8 py-1"
                      >
                        <SelectValue className="min-w-0 whitespace-normal wrap-anywhere">
                          {modbusConsoleText.functions[String(f)]}
                        </SelectValue>
                      </SelectTrigger>
                      <SelectContent alignItemWithTrigger={false}>
                        <SelectGroup>
                          {rawFunctions.map((e) => (
                            <SelectItem
                              className={`[&>:first-child]:min-w-0 [&>:first-child]:whitespace-normal`}
                              value={String(e)}
                              key={e}
                            >
                              {modbusConsoleText.functions[String(e)]}
                            </SelectItem>
                          ))}
                        </SelectGroup>
                      </SelectContent>
                    </SelectRoot>
                  </Field>
                  {be(`raw-address`, modbusConsoleText.address, m, h, null)}
                  {be(`raw-count`, de, le ? `1` : g, _, null, false, le)}
                  {be(`raw-values`, fe, v, y, null, true, f < 5)}
                  <FieldDescription className="@md/command:col-span-2 @3xl/command:col-span-3">
                    <span id="raw-values-help">{ue}</span>
                    {` `}
                    <span id="raw-number-help">{modbusConsoleText.numberHelp}</span>
                    {le && (
                      <React.Fragment>
                        {` `}
                        <span id="raw-count-help">{modbusConsoleText.singleQuantityHelp}</span>
                      </React.Fragment>
                    )}
                  </FieldDescription>
                </FieldGroup>
              </div>
              <div data-mode41="manual" hidden={u !== 'manual'} inert={u !== 'manual'}>
                <FieldGroup>
                  <Field data-invalid={re || void 0}>
                    <FieldLabel htmlFor="raw-frame">{modbusConsoleText.rawInput}</FieldLabel>
                    <Textarea
                      id="raw-frame"
                      value={b}
                      onChange={(e) => {
                        S(e.target.value)
                        O(null)
                      }}
                      aria-invalid={re || void 0}
                      aria-describedby={re ? `raw-frame-help raw-validation` : `raw-frame-help`}
                      spellCheck={false}
                      autoComplete="off"
                      className="min-h-28 font-mono"
                    />
                    <FieldDescription id="raw-frame-help">{modbusConsoleText.rawHelp}</FieldDescription>
                  </Field>
                  <Field orientation="horizontal">
                    <WorkspaceButton
                      variant="outline"
                      disabled={!b.trim()}
                      onClick={() => {
                        try {
                          S(calculateCrc(b))
                          O(null)
                        } catch (e) {
                          O(e instanceof RawValidationError ? e.code : `invalid_request`)
                        }
                      }}
                    >
                      {modbusConsoleText.calculateCrc}
                    </WorkspaceButton>
                  </Field>
                </FieldGroup>
              </div>
            </WorkspaceCardContent>
            <CardFooter>
              <FieldGroup className="footer34">
                <Field data-invalid={(!!te.error && !te.issue?.field && (u === `guided` || !!b)) || void 0}>
                  <FieldTitle id="raw-prepared-title">{modbusConsoleText.preparedDraft}</FieldTitle>
                  {te.hex ? (
                    <code
                      dir="ltr"
                      aria-labelledby="raw-prepared-title"
                      className="break-words font-mono leading-relaxed"
                    >
                      {te.hex}
                    </code>
                  ) : (
                    <FieldDescription>{modbusConsoleText.noRequest}</FieldDescription>
                  )}
                  {te.error && !te.issue?.field && (u === `guided` || b) && (
                    <FieldDescription id="raw-validation" className="sr-only">
                      {he}
                    </FieldDescription>
                  )}
                </Field>
                {!V && <FieldDescription>{modbusConsoleText.chooseNode}</FieldDescription>}
                <Field orientation="horizontal" className="justify-start">
                  <WorkspaceAlertDialog
                    open={I}
                    onOpenChange={(e) => {
                      if (!e) {
                        L(false)
                      }
                    }}
                  >
                    <WorkspaceAlertDialogTrigger
                      render={
                        <WorkspaceButton
                          className="transmit34"
                          aria-label={T ? modbusConsoleText.sending : modbusConsoleText.send}
                          aria-busy={ne}
                          disabled={ie}
                          onClick={(e) => {
                            let t = ae()
                            if (t) {
                              if (t.modifying) {
                                A(t)
                                L(true)
                              } else {
                                e.preventDefault()
                                oe(t)
                              }
                            } else {
                              e.preventDefault()
                            }
                          }}
                        />
                      }
                    >
                      {ne && (
                        <Spinner
                          data-icon="inline-start"
                          aria-hidden="true"
                          className="motion-reduce:animate-none"
                        />
                      )}
                      <span>{modbusConsoleText.send}</span>
                    </WorkspaceAlertDialogTrigger>
                    <WorkspaceAlertDialogContent className="max-h-[calc(100svh-2rem)] overflow-y-auto [--ring:var(--foreground)]">
                      {!canWrite
                        ? [
                            <WorkspaceAlertDialogHeader key="WorkspaceAlertDialogHeader-1">
                              <WorkspaceAlertDialogTitle>
                                {operationLabels.permissionTitle}
                              </WorkspaceAlertDialogTitle>
                              <WorkspaceAlertDialogDescription>
                                {operationLabels.modbusDenied}
                              </WorkspaceAlertDialogDescription>
                            </WorkspaceAlertDialogHeader>,
                            <WorkspaceAlertDialogFooter key="WorkspaceAlertDialogFooter-2">
                              <WorkspaceAlertDialogCancel>
                                {operationLabels.understood}
                              </WorkspaceAlertDialogCancel>
                            </WorkspaceAlertDialogFooter>,
                          ]
                        : [
                            <WorkspaceAlertDialogHeader key="WorkspaceAlertDialogHeader-1">
                              <WorkspaceAlertDialogTitle>
                                {modbusConsoleText.confirmTitle}
                              </WorkspaceAlertDialogTitle>
                              <WorkspaceAlertDialogDescription>
                                {modbusConsoleText.confirmDescription
                                  .replace(`{slave}`, String(k?.slave ?? ``))
                                  .replace(`{id}`, String(k?.node.node_id ?? ``))}
                              </WorkspaceAlertDialogDescription>
                            </WorkspaceAlertDialogHeader>,
                            <RawFrame
                              title={modbusConsoleText.request}
                              text={k?.hex ?? ``}
                              placeholder={modbusConsoleText.noRequest}
                              copyable={false}
                              key="RawFrame-2"
                            />,
                            <WorkspaceAlertDialogFooter key="WorkspaceAlertDialogFooter-3">
                              <WorkspaceAlertDialogCancel>
                                {modbusConsoleText.cancel}
                              </WorkspaceAlertDialogCancel>
                              <WorkspaceButton
                                disabled={!ve}
                                onClick={() => {
                                  let e = k
                                  L(false)
                                  if (ve && e) {
                                    oe(e)
                                  }
                                }}
                              >
                                {modbusConsoleText.send}
                              </WorkspaceButton>
                            </WorkspaceAlertDialogFooter>,
                          ]}
                    </WorkspaceAlertDialogContent>
                  </WorkspaceAlertDialog>
                </Field>
              </FieldGroup>
            </CardFooter>
          </WorkspaceCard>
        </div>
        <WorkspaceCard
          className="exchange34"
          aria-live="polite"
          data-step={C?.state ?? `draft`}
          data-space37={['single', 'bits', 'few', 'several', 'long'][layout37.lines]}
          data-extended37={layout37.extended || undefined}
        >
          <WorkspaceCardHeader className="exchangeHead34">
            <div className="flex w-full min-w-0 flex-wrap items-center justify-between gap-3">
              <WorkspaceCardTitle>
                <h2>{modbusConsoleText.exchangeTitle}</h2>
              </WorkspaceCardTitle>
              {xe && (
                <WorkspaceBadge variant="outline" className="h-auto min-h-5 max-w-full whitespace-normal">
                  {xe}
                </WorkspaceBadge>
              )}
            </div>
          </WorkspaceCardHeader>
          <WorkspaceCardContent className="flex min-w-0 flex-col gap-4">
            <div className="frames34">
              <div className="packet34 tx34">
                <ArrowUpRightIcon aria-hidden="true" />
                <RawFrame
                  title={modbusConsoleText.request}
                  text={C ? formatHex(parseHex(C.request_hex)) : te.hex}
                  placeholder={modbusConsoleText.noRequest}
                  copyLabel={modbusConsoleText.copyRequest}
                  showLength
                />
              </div>
              <div className="packet34 rx34">
                <ArrowDownLeftIcon aria-hidden="true" />
                <RawFrame
                  title={modbusConsoleText.response}
                  text={C?.response_hex ? formatHex(parseHex(C.response_hex)) : ``}
                  placeholder={
                    C && !rawActive(C.state)
                      ? modbusConsoleText.interpretation.empty
                      : modbusConsoleText.noResponse
                  }
                  copyLabel={modbusConsoleText.copyResponse}
                  showLength
                />
              </div>
              {ce && <p className="result34">{ce}</p>}
            </div>
          </WorkspaceCardContent>
          <CardFooter className="foot34">
            {C ? (
              <CardDescription className="meta34">
                <span className="min-w-0 break-words">
                  <span>
                    {modbusConsoleText.exchange
                      .replace(`{name}`, C.node_name || modbusConsoleText.nodeFallback)
                      .replace(`{id}`, String(C.node_id))
                      .replace(`{slave}`, String(C.slave_id))}
                  </span>
                  <br />
                  <time dateTime={new Date(C.created * 1e3).toISOString()}>
                    {notificationTime.format(new Date(C.created * 1e3))}
                  </time>
                </span>
                {C.duration_ms !== null && C.duration_ms !== void 0 && (
                  <span>{modbusConsoleText.duration.replace(`{value}`, String(C.duration_ms))}</span>
                )}
              </CardDescription>
            ) : (
              <span>{null}</span>
            )}
          </CardFooter>
        </WorkspaceCard>
        <navigationViews.Exchange36 history={history} storageFailed={storageFailed} />
      </div>
    </section>
  )
}
export { ModbusConsole }
