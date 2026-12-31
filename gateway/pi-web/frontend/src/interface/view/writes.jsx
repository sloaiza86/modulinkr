import { Spinner } from '@/components/ui/spinner'
import {
  ArrowRightToLine as ArrowRightToLineIcon,
  Check as CheckIcon,
  Play as PlayIcon,
} from 'lucide-react'
import { operationState, validControlValue } from '@/lib/control-api'
import { useOperationAccess } from '@/hooks/use-operation-access'
import { InformationTip } from '@/components/information-tip'
import operationLabels from '@/locales/operations.catalog'
import * as React from 'react'
import { numericLocale, formattedValue, messages } from './formatting.js'
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
  NumberFieldWithUnit,
  ResponsiveField,
  ResponsiveOptions,
  Separator,
  ToggleGroupItem,
  TooltipContent,
  TooltipTrigger,
  WorkspaceButton,
  WorkspaceTooltip,
} from './controls.jsx'
import {
  Alert,
  AlertDescription,
  ControlHelp,
  Switch,
  WorkspaceAlertDialog,
  WorkspaceAlertDialogCancel,
  WorkspaceAlertDialogContent,
  WorkspaceAlertDialogDescription,
  WorkspaceAlertDialogFooter,
  WorkspaceAlertDialogHeader,
  WorkspaceAlertDialogTitle,
} from './feedback.jsx'
import { useCurrentNode } from './context.js'
import { booleanText, sameValue, formatAge } from './periods.js'
import { Accordion, AccordionItem, ControlGroup, ControlHistoryButton, ControlTip } from './readings.jsx'
import {
  AccordionContent,
  AccordionTrigger,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  SelectRoot,
} from './forms.jsx'
import { LoadingPanel } from '@/components/ui/workspace-loading'
function ApplyAction({ run, pending, result, pressed = false }) {
  const [last, setLast] = React.useState(result)
  const [confirmation, setConfirmation] = React.useState(null)
  if (result !== last) {
    setLast(result)
    setConfirmation(pending ? null : result)
  } else if (pending && confirmation != null) {
    setConfirmation(null)
  }
  React.useEffect(() => {
    if (confirmation == null) return
    const timeout = setTimeout(() => setConfirmation(null), 1050)
    return () => clearTimeout(timeout)
  }, [confirmation])
  const stage = pending ? 'busy' : confirmation != null ? 'done' : 'idle'
  return (
    <span className="operation30" data-stage={stage} data-press={pressed || undefined} aria-hidden="true">
      <span className="idle30">{run ? <PlayIcon /> : <ArrowRightToLineIcon />}</span>
      <span className="wait30">
        <Spinner aria-hidden="true" />
      </span>
      <span className="done30">
        <CheckIcon />
      </span>
    </span>
  )
}
const controlLabels = messages.network
const liveControlLabels = messages.liveControls
function numberLimits({ min: e, max: t, step: n, unit: r }) {
  let i = (e) =>
    formattedValue(
      new Intl.NumberFormat(numericLocale, {
        maximumFractionDigits: 6,
      }).format(e),
      r,
    )
  return [
    e !== void 0 && t !== void 0
      ? liveControlLabels.range.replace(`{min}`, () => i(e)).replace(`{max}`, () => i(t))
      : e === void 0
        ? t === void 0
          ? ``
          : liveControlLabels.maximum.replace(`{value}`, () => i(t))
        : liveControlLabels.minimum.replace(`{value}`, () => i(e)),
    n === void 0 ? `` : liveControlLabels.step.replace(`{value}`, () => i(n)),
  ]
    .filter(Boolean)
    .join(` `)
}
function OperationControl({ action: e, variant: t, editing: n, name: r }) {
  const access = useOperationAccess()
  let i = useCurrentNode()
  let { store: a, snapshot: o, submit: s } = i
  let c = React.useId()
  let l = React.useRef(null)
  let [u, d] = React.useState(false)
  let [f, p] = React.useState(false)
  let [m, h] = React.useState(null)
  let g = t === `detail`
  let _ = !access.write || n || a.isBusy() || o.phase !== `ready` || !!o.data?.unavailable
  let v = o.drafts[e.key] ?? ``
  let y = o.data?.operations.find((t) => t.key === e.key)
  let b = y ? operationState(y, o.data?.intervalMs ?? null, o.now) : null
  let S =
    o.submitting === e.key || a.awaitingStatus(e.key)
      ? controlLabels.sending
      : b && [`queued`, `sending`, `accepted`, `awaitingReading`].includes(b)
        ? controlLabels.nodeDetail.activityStates[b]
        : ``
  let explain = (children, className = '') =>
    access.write ? (
      children
    ) : (
      <InformationTip
        label={e.label}
        description={o.data?.unavailable || operationLabels.writeDenied}
        trigger={<span className={'write-help ' + className} role="button" tabIndex={0} />}
      >
        {children}
      </InformationTip>
    )
  let w =
    y?.action?.fingerprint === e.fingerprint && b === (e.kind === `action` ? `executed` : `verified`)
      ? y.id
      : null
  let T = a.actionIssue(e)
  let E = <ControlTip label={e.label} description={e.description} />
  let D = (
    <ControlHelp
      issue={T ?? void 0}
      label={e.label}
      description={T ? controlLabels.nodeDetail.activityStates[T] : void 0}
    />
  )
  let O = g ? (
    <React.Fragment>
      {e.label}
      {E}
      {D}
    </React.Fragment>
  ) : (
    e.label
  )
  let k = (t) => {
    if (!_) {
      if (e.confirm) {
        h(t)
      } else {
        s(e, t)
      }
    }
  }
  let A = numberLimits(e)
  let j = o.data?.operations
    .filter((t) => t.key === e.key && t.state === `confirmed` && t.action?.fingerprint === e.fingerprint)
    .sort((e, t) => t.updated - e.updated)[0]
  let M = j
    ? controlLabels.lastExecution.replace(
        `{time}`,
        formatAge(Math.max(0, (o.now - j.updated) / 1e3)) ?? messages.bench.noData,
      )
    : controlLabels.noExecution
  let N = (t = 0) => <ControlHistoryButton action={e} name={r} index={t} disabled={n} />
  let P = `flex min-w-0 items-center justify-between gap-2`
  let F = `min-w-0 flex-1 text-xs leading-4 nth-last-2:mt-0`
  let I = S || controlLabels.readValue.replace(`{value}`, booleanText(e, e.observed))
  let L = (
    <FieldContent data-control-slot="feedback" className={g ? `col-span-full` : void 0}>
      <div className={P}>
        {[
          u ? (
            <FieldError id={`${c}-status`} key="FieldError-1">
              {e.kind === `select`
                ? liveControlLabels.chooseOption
                : `${liveControlLabels.invalidNumber}${A ? ` ${A}` : ``}`}
            </FieldError>
          ) : (
            <FieldDescription className={F} id={`${c}-status`} key="FieldDescription-2">
              {I}
            </FieldDescription>
          ),
        ]}
      </div>
    </FieldContent>
  )
  let R =
    e.kind === `action` ? `action` : e.kind === `switch` ? (e.count > 1 ? `group` : `boolean`) : `control`
  return (
    <ControlGroup
      variant={t}
      kind={R}
      title={O}
      mark={
        g ? (
          void 0
        ) : (
          <React.Fragment>
            {D}
            {E}
          </React.Fragment>
        )
      }
    >
      {e.kind === `switch` ? (
        <FieldGroup className="gap-3">
          {Array.from(
            {
              length: e.count,
            },
            (t, n) => {
              let r =
                typeof e.observed == `boolean` ? [e.observed] : Array.isArray(e.observed) ? e.observed : []
              let i = r[n]
              let a =
                e.labels[n] ||
                (e.count === 1 ? e.label : liveControlLabels.outputIndex.replace(`{index}`, String(n + 1)))
              return (
                <Field
                  orientation="horizontal"
                  className={`has-[>[data-slot=field-content]]:items-center`}
                  data-disabled={_ || !validControlValue(e, e.observed)}
                  key={n}
                >
                  <FieldContent>
                    <FieldLabel
                      htmlFor={typeof i == `boolean` ? `${c}-${n}` : void 0}
                      className={e.count === 1 ? `sr-only w-px` : void 0}
                    >
                      {a}
                    </FieldLabel>
                    <div className={P}>
                      <FieldDescription className={F} id={`${c}-${n}-status`}>
                        {S ||
                          (typeof i == `boolean`
                            ? i
                              ? controlLabels.on
                              : controlLabels.off
                            : liveControlLabels.noObservedState)}
                      </FieldDescription>
                      {N(n)}
                    </div>
                  </FieldContent>
                  {typeof i == `boolean` &&
                    explain(
                      <Switch
                        data-wait={(!!S && (!Array.isArray(y?.value) || y?.value[n] !== i)) || void 0}
                        id={`${c}-${n}`}
                        aria-describedby={`${c}-${n}-status`}
                        checked={i}
                        disabled={_ || !validControlValue(e, e.observed)}
                        onCheckedChange={(t) => {
                          let i = [...r]
                          i[n] = t
                          k(e.count === 1 ? t : i)
                        }}
                      />,
                      'write-switch',
                    )}
                </Field>
              )
            },
          )}
        </FieldGroup>
      ) : e.kind === `action` ? (
        <Field className="gap-1">
          <FieldContent data-control-slot="editor">
            {explain(
              <WorkspaceTooltip disabled={!access.write}>
                <TooltipTrigger
                  render={
                    <WorkspaceButton
                      aria-label={controlLabels.run + ` · ` + e.label}
                      data-run30
                      aria-busy={!!S || void 0}
                      variant="outline"
                      disabled={_ || e.fixed === void 0}
                      className="w-full"
                      onClick={() => {
                        if (e.fixed !== void 0) {
                          k(e.fixed)
                        }
                      }}
                    >
                      <React.Fragment>
                        <ApplyAction
                          run
                          label={controlLabels.run}
                          pressed={m !== null}
                          pending={!!S}
                          result={w}
                        />
                      </React.Fragment>
                    </WorkspaceButton>
                  }
                />
                <TooltipContent>{controlLabels.run}</TooltipContent>
              </WorkspaceTooltip>,
              'write-action',
            )}
          </FieldContent>
          <FieldContent data-control-slot="feedback">
            <div className={P}>
              <FieldDescription aria-live="polite" className={F}>
                {S || M}
              </FieldDescription>
              {N()}
            </div>
          </FieldContent>
        </Field>
      ) : (
        <form
          noValidate
          onSubmit={(t) => {
            t.preventDefault()
            let n = Number(v)
            if (!v.trim() || !validControlValue(e, n)) {
              d(true)
              p(false)
              l.current?.focus()
            } else {
              k(n)
            }
          }}
        >
          <FieldGroup
            className={g ? `node-control-editor gap-1` : `gap-3`}
            data-control={e.kind === `select` && e.options.length <= 3 ? `mode` : void 0}
          >
            <Field
              data-invalid={u}
              data-disabled={_}
              className={g ? `node-control-editor-field min-w-0 gap-1` : `gap-1`}
            >
              <FieldLabel htmlFor={c} className="sr-only w-px">
                {e.label}
              </FieldLabel>
              <FieldContent data-control-slot="editor">
                {explain(
                  e.kind === `select` ? (
                    e.options.length >= 2 && e.options.length <= 3 ? (
                      <ResponsiveOptions
                        aria-label={e.label}
                        aria-describedby={`${c}-status`}
                        value={v === `` ? [] : [v]}
                        variant="outline"
                        spacing={0}
                        disabled={_}
                        onValueChange={(t) => {
                          if (t[0] !== void 0) {
                            a.setDraft(e.key, t[0])
                            d(false)
                          }
                        }}
                      >
                        {e.options.map((e) => (
                          <ToggleGroupItem value={String(e.value)} key={e.value}>
                            {e.label}
                          </ToggleGroupItem>
                        ))}
                      </ResponsiveOptions>
                    ) : (
                      <SelectRoot
                        items={e.options.map((e) => ({
                          value: String(e.value),
                          label: e.label,
                        }))}
                        value={v || null}
                        onValueChange={(t) => {
                          if (t !== null) {
                            a.setDraft(e.key, String(t))
                            d(false)
                          }
                        }}
                        disabled={_}
                      >
                        <SelectTrigger
                          id={c}
                          aria-label={e.label}
                          aria-invalid={u}
                          aria-describedby={`${c}-status`}
                          className="w-full min-w-0"
                        >
                          <SelectValue placeholder={liveControlLabels.chooseOption} />
                        </SelectTrigger>
                        <SelectContent
                          side="bottom"
                          align="start"
                          alignItemWithTrigger={false}
                          sideOffset={6}
                          className="anchored6 min-w-0"
                        >
                          <SelectGroup>
                            {e.options.map((e) => (
                              <SelectItem value={String(e.value)} key={e.value}>
                                {e.label}
                              </SelectItem>
                            ))}
                          </SelectGroup>
                        </SelectContent>
                      </SelectRoot>
                    )
                  ) : (
                    <WorkspaceTooltip open={f && !u && !_ && !!A} onOpenChange={p}>
                      <TooltipTrigger
                        closeOnClick={false}
                        render={
                          <NumberFieldWithUnit
                            unit={e.unit}
                            className="min-w-0"
                            ref={l}
                            id={c}
                            min={e.min}
                            max={e.max}
                            step={e.step}
                            value={v}
                            disabled={_}
                            aria-invalid={u}
                            aria-describedby={`${c}-status`}
                            onFocus={() => p(true)}
                            onBlur={() => p(false)}
                            onValueChange={(t) => {
                              a.setDraft(e.key, t)
                              d(false)
                            }}
                          />
                        }
                      />
                      <TooltipContent>{A}</TooltipContent>
                    </WorkspaceTooltip>
                  ),
                  'write-value',
                )}
              </FieldContent>
              {!g && L}
            </Field>
            {explain(
              <WorkspaceTooltip disabled={!access.write}>
                <TooltipTrigger
                  render={
                    <WorkspaceButton
                      data-apply34
                      aria-label={controlLabels.apply}
                      aria-busy={!!S || void 0}
                      type="submit"
                      variant="outline"
                      className={g ? `node-control-editor-submit` : void 0}
                      disabled={_ || v === `` || sameValue(Number(v), e.observed)}
                    >
                      <ApplyAction
                        label={controlLabels.apply}
                        pressed={m !== null}
                        pending={!!S}
                        result={w}
                      />
                    </WorkspaceButton>
                  }
                />
                <TooltipContent>{controlLabels.apply}</TooltipContent>
              </WorkspaceTooltip>,
              'write-apply',
            )}
            {N()}
            {g && L}
          </FieldGroup>
        </form>
      )}
      <WorkspaceAlertDialog
        open={m !== null}
        onOpenChange={(e) => {
          if (!e) {
            h(null)
          }
        }}
      >
        <WorkspaceAlertDialogContent>
          <WorkspaceAlertDialogHeader>
            <WorkspaceAlertDialogTitle>
              {liveControlLabels.confirmTitle.replace(`{action}`, e.label)}
            </WorkspaceAlertDialogTitle>
            <WorkspaceAlertDialogDescription>
              {(e.kind === `action`
                ? liveControlLabels.confirmActionDescription
                : liveControlLabels.confirmDescription
              )
                .replace(`{name}`, r)
                .replace(`{action}`, e.label)
                .replace(`{value}`, booleanText(e, m))}
            </WorkspaceAlertDialogDescription>
          </WorkspaceAlertDialogHeader>
          <WorkspaceAlertDialogFooter>
            <WorkspaceAlertDialogCancel>{messages.common.cancel}</WorkspaceAlertDialogCancel>
            <WorkspaceButton
              disabled={_}
              onClick={() => {
                let t = m
                h(null)
                if (t !== null) {
                  s(e, t)
                }
              }}
            >
              {e.kind === `action` ? controlLabels.run : controlLabels.apply}
            </WorkspaceButton>
          </WorkspaceAlertDialogFooter>
        </WorkspaceAlertDialogContent>
      </WorkspaceAlertDialog>
    </ControlGroup>
  )
}
function ControlledWrites({ name: e, editing: t, variant: n = `card` }) {
  let { snapshot: r } = useCurrentNode()
  let i = r.data
  let a = i?.actions ?? []
  let o = a.filter((e) => !e.advanced)
  let s = a.filter((e) => e.advanced)
  let c = i?.unavailableReason === `delivery` ? void 0 : i?.unavailable
  if (r.phase === `ready` && a.length === 0 && !c) return null
  let l = (r) => (
    <ResponsiveField variant={n}>
      {r.map((r, i) => (
        <React.Fragment key={`${r.key}:${r.fingerprint}`}>
          {n === `detail` && i > 0 && <Separator role="presentation" />}
          <OperationControl action={r} name={e} editing={t} variant={n} />
        </React.Fragment>
      ))}
    </ResponsiveField>
  )
  return (
    <section
      aria-label={`${controlLabels.controls}: ${e}`}
      data-variant={n}
      aria-busy={r.phase === `loading`}
      className="node-controls flex min-w-0 flex-col gap-3"
    >
      <h3 className="min-h-6 text-sm font-medium">{controlLabels.controls}</h3>
      {r.phase === `loading` ? (
        <LoadingPanel label={liveControlLabels.loading} />
      ) : (
        <React.Fragment>
          {(r.phase === `error` || c) && (
            <Alert variant={r.phase === `error` ? `destructive` : `default`}>
              <AlertDescription>{r.phase === `error` ? liveControlLabels.loadError : c}</AlertDescription>
            </Alert>
          )}
          {o.length > 0 && l(o)}
          {s.length > 0 && (
            <Accordion>
              <AccordionItem value="advanced">
                <AccordionTrigger>{controlLabels.nodeDetail.advanced}</AccordionTrigger>
                <AccordionContent>{l(s)}</AccordionContent>
              </AccordionItem>
            </Accordion>
          )}
        </React.Fragment>
      )}
    </section>
  )
}
export { ControlledWrites }
