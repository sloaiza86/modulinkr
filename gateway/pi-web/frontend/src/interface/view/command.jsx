import { Check as CheckIcon, ListChecks as ListChecksIcon } from 'lucide-react'
import { toast } from '@/components/ui/toast-manager'
import modbusConsoleText from '@/locales/modbus-console.catalog'
import { rawFunctions, RawValidationError } from '@/lib/modbus-raw'
import pickerMessages from '@/locales/modbus-picker.catalog'
import { syncErrorToasts } from '@/lib/modbus-notices'
import { nodeKey, pickerItems, registerWords, previewGuided } from '@/lib/modbus-picker'
import * as React from 'react'
import { numericLocale, formattedValue, messages, parseNumber } from './formatting.js'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  Field,
  FieldDescription,
  FieldLabel,
  FieldTitle,
  NumberFieldWithUnit,
  ResponsiveOptions,
  Separator,
  ToggleGroupItem,
  WorkspaceButton,
  WorkspaceInput,
} from './controls.jsx'
import {
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  SelectRoot,
  WorkspaceBadge,
  WorkspaceTabs,
  WorkspaceTabsContent,
  WorkspaceTabsList,
  WorkspaceTabsTrigger,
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
const modbusLabels = messages.liveControls
const decimalSeparator = new Intl.NumberFormat(numericLocale).format(1.1).slice(1, 2)
const commandFormatter = new Intl.NumberFormat(numericLocale, {
  maximumSignificantDigits: 15,
})
const functionLabel = (e) => modbusConsoleText.functions[String(e)]
const commandError = (e) => modbusConsoleText.errors[e] ?? modbusConsoleText.errors.unknown
const padTime = (e) => String(e).padStart(2, `0`)
const focusField = (e) => () => document.getElementById(e)
function describeRange({ min: e, max: t, step: n, unit: r }) {
  let i = (e) => formattedValue(commandFormatter.format(e), r)
  return e !== void 0 && t !== void 0 && n !== void 0
    ? pickerMessages.rangeHelp
        .replace(`{min}`, () => i(e))
        .replace(`{max}`, () => i(t))
        .replace(`{step}`, () => i(n))
    : [
        e !== void 0 && t !== void 0
          ? modbusLabels.range.replace(`{min}`, () => i(e)).replace(`{max}`, () => i(t))
          : e === void 0
            ? t === void 0
              ? ``
              : modbusLabels.maximum.replace(`{value}`, () => i(t))
            : modbusLabels.minimum.replace(`{value}`, () => i(e)),
        n === void 0 ? `` : modbusLabels.step.replace(`{value}`, () => i(n)),
      ]
        .filter(Boolean)
        .join(` `)
}
function CommandOptions({
  id: e,
  label: t,
  options: n,
  selected: r,
  change: i,
  placeholder: a,
  disabled: o = false,
}) {
  let s = n.map((e, t) => ({
    label: e,
    value: String(t),
  }))
  return (
    <Field className="min-w-0" data-disabled={o || void 0}>
      <FieldLabel htmlFor={e}>{t}</FieldLabel>
      <SelectRoot
        items={s}
        disabled={o}
        value={r}
        onValueChange={(e) => {
          if (e !== null) {
            i(e)
          }
        }}
      >
        <SelectTrigger id={e} className="w-full min-w-0 data-[size=default]:h-auto min-h-8 py-1">
          <SelectValue className="min-w-0 whitespace-normal wrap-anywhere" placeholder={a} />
        </SelectTrigger>
        <SelectContent alignItemWithTrigger={false}>
          <SelectGroup>
            {s.map((e) => (
              <SelectItem
                value={e.value}
                className={`[&>:first-child]:min-w-0 [&>:first-child]:whitespace-normal [&>:first-child]:wrap-anywhere`}
                key={e.value}
              >
                {e.label}
              </SelectItem>
            ))}
          </SelectGroup>
        </SelectContent>
      </SelectRoot>
    </Field>
  )
}
function CommandValue({ action: e, value: t, bits: n, invalid: r, setValue: i, setBits: a }) {
  let o = describeRange(e)
  if (e.kind === `switch`)
    return Array.from(
      {
        length: e.count,
      },
      (t, r) => {
        let i =
          e.labels[r] ||
          (e.count === 1
            ? pickerMessages.newValue
            : modbusLabels.outputIndex.replace(`{index}`, String(r + 1)))
        let o = `picker-bit-` + r
        let s = n[r] == null ? [] : [String(Number(n[r]))]
        return (
          <Field className="min-w-0" key={o}>
            <FieldTitle id={o}>{i}</FieldTitle>
            <ResponsiveOptions
              aria-labelledby={o}
              value={s}
              variant="outline"
              spacing={0}
              onValueChange={(e) => {
                if (e[0] !== void 0) {
                  a(n.map((t, n) => (n === r ? e[0] === `1` : t)))
                }
              }}
            >
              <ToggleGroupItem value="0">{messages.network.off}</ToggleGroupItem>
              <ToggleGroupItem value="1">{messages.network.on}</ToggleGroupItem>
            </ResponsiveOptions>
          </Field>
        )
      },
    )
  if (e.kind === `select`) {
    if (e.options.length >= 2 && e.options.length <= 3)
      return (
        <Field className="min-w-0 sm:col-span-2">
          <FieldTitle id="picker-value">{pickerMessages.newValue}</FieldTitle>
          <ResponsiveOptions
            aria-labelledby="picker-value"
            variant="outline"
            spacing={0}
            value={t === `` ? [] : [t]}
            onValueChange={(e) => {
              if (e[0] !== void 0) {
                i(e[0])
              }
            }}
          >
            {e.options.map((e) => (
              <ToggleGroupItem value={String(e.value)} key={e.value}>
                {e.label}
              </ToggleGroupItem>
            ))}
          </ResponsiveOptions>
        </Field>
      )
    let n = e.options.findIndex((e) => String(e.value) === t)
    return (
      <div className="min-w-0 sm:col-span-2">
        <CommandOptions
          id="picker-value"
          label={pickerMessages.newValue}
          options={e.options.map((e) => e.label)}
          selected={n < 0 ? null : String(n)}
          placeholder={modbusLabels.chooseOption}
          change={(t) => i(String(e.options[Number(t)].value))}
        />
      </div>
    )
  }
  return (
    <Field className="min-w-0 sm:col-span-2" data-invalid={r || void 0}>
      <FieldLabel htmlFor="picker-value">{pickerMessages.newValue}</FieldLabel>
      {e.kind === `action` ? (
        <WorkspaceInput
          id="picker-value"
          readOnly
          value={e.fixed === void 0 ? `` : formattedValue(commandFormatter.format(e.fixed), e.unit)}
        />
      ) : (
        <NumberFieldWithUnit
          id="picker-value"
          min={e.min}
          max={e.max}
          step={e.step}
          unit={e.unit}
          value={t.replace(`.`, decimalSeparator)}
          aria-invalid={r || void 0}
          aria-describedby={o ? `range-help` : void 0}
          onValueChange={i}
        />
      )}
      {o && <FieldDescription id="range-help">{o}</FieldDescription>}
    </Field>
  )
}
function ModbusDestination({ nodes: e, selected: t, device: n, slaveText: r, apply: i, disabled: a }) {
  let [o, s] = React.useState(false)
  let [c, l] = React.useState(`catalog`)
  let [u, d] = React.useState(`read`)
  let [f, p] = React.useState(null)
  let [m, h] = React.useState(null)
  let [g, _] = React.useState(null)
  let [v, y] = React.useState(null)
  let [b, S] = React.useState(``)
  let [C, w] = React.useState(``)
  let [T, E] = React.useState(`1`)
  let [D, O] = React.useState(``)
  let [k, A] = React.useState([])
  let j = u === `write`
  let M = c === `direct`
  let N = e.find((e) => nodeKey(e) === f)
  let P = (t) => {
    let n = e.find((e) => nodeKey(e) === t)
    return n
      ? modbusConsoleText.nodeOption
          .replace(`{name}`, () => n.name || modbusConsoleText.nodeFallback)
          .replace(`{id}`, String(n.node_id))
      : ``
  }
  let F = m === null ? void 0 : N?.devices[Number(m)]
  let I = pickerItems(F, j)
  let L = M || g === null ? void 0 : I[Number(g)]
  let R = L?.action
  let z = rawFunctions.filter((e) => (j ? e > 4 : e <= 4))
  let B = M ? (v === null ? void 0 : z[Number(v)]) : L?.fn
  let V = B === 5 || B === 6
  let H = M ? (V ? `1` : T) : String(L?.count ?? ``)
  let ee = M ? b : String(L?.address ?? ``)
  let te = M ? C : String(F?.slave_id ?? ``)
  let ne =
    R?.kind === `switch`
      ? k.length === R.count && k.every((e) => e !== null)
      : R?.kind === `action` || D.trim() !== ``
  let re = f && !N ? `catalog_changed` : N?.unavailable
  let ie = null
  let ae = null
  if (N && !a && !re && B && te && ee && H && (!j || ne))
    try {
      let e = R?.kind === `switch` ? k : R?.kind === `action` ? R.fixed : parseNumber(D)
      ie = previewGuided({
        slave: te,
        fn: B,
        address: ee,
        count: H,
        words: j ? (R ? registerWords(R, e) : D) : `0`,
      })
    } catch (e) {
      ae = e instanceof RawValidationError ? e : new RawValidationError(`invalid_request`)
    }
  let oe = re ? commandError(re) : ae ? (R ? modbusLabels.invalidNumber : commandError(ae.code)) : null
  let se = React.useRef(new Map())
  React.useEffect(() => {
    let e = se.current
    if (!o || !oe) {
      syncErrorToasts(e, {}, toast)
      return
    }
    let t = setTimeout(
      () =>
        syncErrorToasts(
          e,
          {
            validation: oe,
          },
          toast,
        ),
      re ? 0 : 450,
    )
    return () => clearTimeout(t)
  }, [o, oe, re])
  React.useEffect(() => {
    let e = se.current
    return () => syncErrorToasts(e, {}, toast)
  }, [])
  let ce = () => {
    y(null)
    _(null)
    O(``)
    A([])
    S(``)
    E(`1`)
  }
  let le = (e) => {
    p(e)
    h(null)
    w(``)
    ce()
  }
  let ue = (e) => {
    s(e)
    if (e) {
      d(`read`)
      l(`catalog`)
      le(t)
      if (t) {
        h(n === `manual` ? null : n)
        w(r)
      }
    }
  }
  let de = () => {
    if (ie && f && (M || m !== null)) {
      i({
        key: f,
        device: M ? `manual` : String(m),
        ...ie.values,
      })
      s(false)
    }
  }
  let fe = (e, t, n, r, i, a = false) => {
    let o = ae?.field === i
    return (
      <Field className="min-w-0" data-invalid={o || void 0} data-disabled={a || void 0}>
        <FieldLabel htmlFor={e}>{t}</FieldLabel>
        <WorkspaceInput
          id={e}
          autoComplete="off"
          disabled={a}
          value={n}
          onChange={(e) => r(e.target.value)}
          aria-invalid={o || void 0}
          aria-describedby={
            i === `values` && B ? `picker-values-help picker-number-help` : `picker-number-help`
          }
        />
      </Field>
    )
  }
  let pe = (
    <div className="grid min-w-0 grid-cols-1 gap-3 sm:grid-cols-2 sm:gap-4">
      <Field className="min-w-0">
        <FieldLabel htmlFor="picker-node">{modbusConsoleText.node}</FieldLabel>
        <OptionPicker
          items={e.map(nodeKey)}
          value={N ? f : null}
          itemToStringLabel={P}
          itemToStringValue={(e) => e}
          dismissLabel={modbusConsoleText.dismissNodes}
          onValueChange={le}
        >
          <PickerToggle
            id="picker-node"
            placeholder={modbusConsoleText.search}
            triggerLabel={modbusConsoleText.openNodes}
          />
          <ComboboxContent className="motion-reduce:animate-none">
            <ComboboxEmpty>{modbusConsoleText.noMatches}</ComboboxEmpty>
            <ComboboxList>
              {(e) => (
                <ComboboxItem value={e} className="max-md:min-h-11 pointer-coarse:min-h-11" key={e}>
                  {P(e)}
                </ComboboxItem>
              )}
            </ComboboxList>
          </ComboboxContent>
        </OptionPicker>
      </Field>
      {M ? (
        fe(`picker-slave`, modbusConsoleText.slave, C, w, `slave`, !N)
      ) : (
        <CommandOptions
          id="picker-device"
          label={modbusConsoleText.device}
          selected={F ? m : null}
          placeholder={pickerMessages.exampleDevice}
          options={(N?.devices ?? []).map((e) => [e.name, padTime(e.slave_id)].filter(Boolean).join(` · `))}
          change={(e) => {
            ce()
            h(e)
            w(String(N?.devices[Number(e)].slave_id ?? ``))
          }}
          disabled={!N?.devices.length}
        />
      )}
      <Field className="min-w-0">
        <FieldTitle id="picker-op">{pickerMessages.operation}</FieldTitle>
        <ResponsiveOptions
          aria-labelledby="picker-op"
          value={[u]}
          variant="outline"
          spacing={0}
          onValueChange={(e) => {
            if (e[0] && e[0] !== u) {
              ce()
              d(e[0])
            }
          }}
        >
          <ToggleGroupItem id="picker-read" value="read">
            {!j && <CheckIcon aria-hidden="true" />}
            {pickerMessages.read}
          </ToggleGroupItem>
          <ToggleGroupItem id="picker-write" value="write">
            {j && <CheckIcon aria-hidden="true" />}
            {pickerMessages.write}
          </ToggleGroupItem>
        </ResponsiveOptions>
      </Field>
      {M ? (
        <CommandOptions
          id="picker-fn"
          label={modbusConsoleText.function}
          options={z.map(functionLabel)}
          selected={v}
          change={(e) => {
            y(e)
            O(``)
            E(`1`)
          }}
          placeholder={modbusLabels.chooseOption}
        />
      ) : (
        <CommandOptions
          id="picker-item"
          label={j ? pickerMessages.parameter : pickerMessages.measure}
          options={I.map((e) => e.label)}
          selected={L ? g : null}
          placeholder={j ? pickerMessages.selectParameter : pickerMessages.selectMeasure}
          disabled={!I.length}
          change={(e) => {
            _(e)
            O(``)
            A(Array(I[Number(e)].action?.count ?? 0).fill(null))
          }}
        />
      )}
      {M && (
        <React.Fragment>
          {fe(`picker-start`, modbusConsoleText.address, b, S, `address`)}
          {fe(
            `picker-qty`,
            B === 2
              ? modbusConsoleText.quantityInputs
              : B === 1 || B === 5 || B === 15
                ? modbusConsoleText.quantityBits
                : modbusConsoleText.quantityRegisters,
            H,
            E,
            `count`,
            V,
          )}
          {j && (
            <div className="flex flex-col gap-2 sm:col-span-2">
              {fe(
                `picker-words`,
                B === 15 || B === 16 ? modbusConsoleText.values : modbusConsoleText.value,
                D,
                O,
                `values`,
              )}
              {B && (
                <FieldDescription id="picker-values-help">
                  {B === 5
                    ? modbusConsoleText.coilHelp
                    : B === 6
                      ? modbusConsoleText.registerHelp
                      : B === 15
                        ? modbusConsoleText.coilsHelp
                        : modbusConsoleText.registersHelp}
                </FieldDescription>
              )}
            </div>
          )}
          <FieldDescription id="picker-number-help" className="sm:col-span-2">
            {modbusConsoleText.numberHelp}
          </FieldDescription>
        </React.Fragment>
      )}
      {!M && N && !re && !N.devices.length && (
        <FieldDescription className="sm:col-span-2">{pickerMessages.emptyDevice}</FieldDescription>
      )}
      {!M && F && !I.length && (
        <FieldDescription className="sm:col-span-2">
          {j ? pickerMessages.emptyWrite : pickerMessages.emptyRead}
        </FieldDescription>
      )}
      {R && <CommandValue action={R} value={D} bits={k} setValue={O} setBits={A} invalid={!!ae} />}
    </div>
  )
  let me = ie
    ? [
        [modbusConsoleText.slave, padTime(Number(ie.values.slave))],
        [modbusConsoleText.address, ee],
        ...(V ? [] : [[modbusConsoleText.quantity, H]]),
        ...(j ? [[pickerMessages.rawWord, ie.values.words]] : []),
      ]
    : []
  return (
    <Dialog open={o} onOpenChange={ue}>
      <DialogTrigger render={<WorkspaceButton id="prepare-draft" variant="outline" disabled={a} />}>
        <ListChecksIcon data-icon="inline-start" />
        {pickerMessages.launchPicker}
      </DialogTrigger>
      <DialogContent
        className="commandPicker47 max-h-[calc(100dvh-2rem)] grid-cols-[minmax(0,1fr)] grid-rows-[auto_minmax(0,1fr)_auto] overflow-y-auto sm:max-w-2xl"
        finalFocus={focusField(`prepare-draft`)}
        initialFocus={focusField(`picker-catalog`)}
      >
        <DialogHeader className="pr-8">
          <DialogTitle>
            <React.Fragment>
              <ListChecksIcon aria-hidden />
              {pickerMessages.titlePicker}
            </React.Fragment>
          </DialogTitle>
          <DialogDescription className="hidden sm:block">{pickerMessages.reviewPicker}</DialogDescription>
        </DialogHeader>
        <div data-picker-body="" className="-m-1 min-w-0 overflow-y-auto p-1">
          <WorkspaceTabs
            value={c}
            className="min-w-0 gap-3 sm:gap-5"
            onValueChange={(e) => {
              if (e !== c) {
                ce()
                l(e)
                if (F) {
                  w(padTime(F.slave_id))
                }
              }
            }}
          >
            <WorkspaceTabsList className="w-full max-w-full group-data-horizontal/tabs:h-auto">
              <WorkspaceTabsTrigger
                id="picker-catalog"
                className="h-auto min-h-6 whitespace-normal"
                value="catalog"
              >
                {pickerMessages.catalog}
              </WorkspaceTabsTrigger>
              <WorkspaceTabsTrigger
                id="picker-direct"
                className="h-auto min-h-6 whitespace-normal"
                value="direct"
              >
                {pickerMessages.direct}
              </WorkspaceTabsTrigger>
            </WorkspaceTabsList>
            <WorkspaceTabsContent value="catalog">{!M && pe}</WorkspaceTabsContent>
            <WorkspaceTabsContent value="direct">{M && pe}</WorkspaceTabsContent>
          </WorkspaceTabs>
          <div className="preview47">
            <Separator />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <FieldTitle>{pickerMessages.preview}</FieldTitle>
              {ie && !M && (
                <WorkspaceBadge wrap variant="secondary">
                  {functionLabel(ie.values.fn)}
                </WorkspaceBadge>
              )}
            </div>
            {ie ? (
              <React.Fragment>
                {!M && (
                  <div className="facts47">
                    {me.map(([e, t]) => (
                      <div className="flex min-w-0 flex-wrap items-baseline gap-2" key={e}>
                        <span className="text-muted-foreground">{e}</span>
                        <span className="font-medium tabular-nums">{t}</span>
                      </div>
                    ))}
                  </div>
                )}
                <RawFrame
                  title={modbusConsoleText.preparedDraft}
                  text={ie.frame}
                  placeholder=""
                  copyable={false}
                />
              </React.Fragment>
            ) : (
              <FieldDescription>
                {R && !ne ? pickerMessages.valueHint : pickerMessages.emptyPicker}
              </FieldDescription>
            )}
          </div>
        </div>
        <DialogFooter>
          <DialogClose render={<WorkspaceButton variant="outline" />}>{modbusConsoleText.cancel}</DialogClose>
          <WorkspaceButton id="picker-fill" disabled={!ie} onClick={de}>
            {pickerMessages.fill}
          </WorkspaceButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
export { ModbusDestination }
