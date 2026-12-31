import { Dialog as DialogPrimitive } from '@base-ui/react/dialog'
import { Checkbox as CheckboxPrimitive } from '@base-ui/react/checkbox'
import { Check as CheckIcon, Minus as MinusIcon, TriangleAlert as TriangleAlertIcon } from 'lucide-react'
import * as React from 'react'
import * as ReactDOMModule from 'react-dom'
import { cn } from 'cn'
import { settingsLabels, encodedValue } from './formatting.js'
import {
  Field,
  FieldDescription,
  FieldError,
  FieldLabel,
  Label,
  NumberField,
  Textarea,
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
  WorkspaceTabsList,
} from './forms.jsx'
import { normalizeProgress } from './series.js'
import { networkText, fieldMessages } from './labels.js'
import { LoadingPanel } from '@/components/ui/workspace-loading'
import {
  Alert,
  AlertAction,
  AlertDescription,
  AlertTitle,
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemSeparator,
  ItemTitle,
  WorkspaceItemGroup,
} from './feedback.jsx'
function Checkbox({ className: e, ...t }) {
  return (
    <CheckboxPrimitive.Root
      data-slot="checkbox"
      className={cn(
        `peer relative flex size-4 shrink-0 items-center justify-center rounded-[4px] border border-input transition-colors outline-none group-has-disabled/field:opacity-50 group-has-[:focus-visible]/field-label:ring-0 group-has-[:focus-visible]/field-label:not-data-checked:border-input after:absolute after:-inset-x-3 after:-inset-y-2 focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 aria-invalid:aria-checked:border-primary dark:bg-input/30 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40 data-checked:border-primary data-checked:bg-primary data-checked:text-primary-foreground group-has-[:focus-visible]/field-label:data-checked:border-primary dark:data-checked:bg-primary`,
        e,
      )}
      {...t}
    >
      <CheckboxPrimitive.Indicator
        data-slot="checkbox-indicator"
        className={`grid place-content-center text-current transition-none [&>svg]:size-3.5`}
      >
        {t.indeterminate ? <MinusIcon /> : <CheckIcon />}
      </CheckboxPrimitive.Indicator>
    </CheckboxPrimitive.Root>
  )
}
function AdminField({
  name: e,
  label: t,
  idPrefix: n = `admin-`,
  values: r,
  set: i,
  readonly: a = false,
  disabled: o = false,
  options: s,
  description: c,
}) {
  o =
    o ||
    (e === `f-relayqueue` && !r[`f-nbrelay`]) ||
    (e === `r-seckey` && !r[`r-sec`])
  let l = React.useContext(FieldHelpContext)
  let u = React.useContext(FieldOptionsContext)
  let d = fieldDefinitions[e]
  if (!d) return null
  let f = n + e
  let p =
    s ??
    u[e] ??
    (e === `tz-select`
      ? [
          {
            value: `auto`,
            label: settingsLabels.timezone.automatic,
          },
          ...normalizeProgress(),
        ]
      : d.options)
  let m = String(r[e] ?? d.value)
  let h = l[e] || (e === `operation-unit` && !encodedValue(m) ? settingsLabels.node.unitInvalid : void 0)
  let g = `__review_all__`
  let _ = p.map((e) => ({
    ...e,
    value: e.value || g,
  }))
  let v = c ?? (d.type === `password` ? settingsLabels.savedSecret : void 0)
  return d.type === `checkbox` ? (
    <Field
      orientation="horizontal"
      className={[`f-sec`, `f-mtls`].includes(e) ? `min-h-8` : void 0}
      data-disabled={a || o || void 0}
    >
      <Checkbox id={f} checked={!!(r[e] ?? d.checked)} onCheckedChange={(t) => i(e, t)} disabled={a || o} />
      <FieldLabel htmlFor={f}>{t ?? d.label}</FieldLabel>
    </Field>
  ) : (
    <Field data-disabled={a || o || void 0} data-invalid={!!h || void 0}>
      <FieldLabel htmlFor={f}>
        {t ?? d.label}
        {d.required ? ` *` : ``}
      </FieldLabel>
      {d.type === `number` ? (
        <NumberField
          id={f}
          value={m}
          onValueChange={(t) => i(e, t)}
          disabled={o}
          readOnly={a}
          min={d.min == null ? void 0 : Number(d.min)}
          max={d.max == null ? void 0 : Number(d.max)}
          step={Number(d.step || 1)}
          aria-invalid={!!h || void 0}
          aria-describedby={v ? f + `-help` : void 0}
          aria-errormessage={h ? f + `-error` : void 0}
        />
      ) : d.type === `select` ? (
        <SelectRoot
          value={_.some((e) => e.value === (m || g)) ? m || g : null}
          onValueChange={(t) => {
            if (t !== null) {
              i(e, t === g ? `` : String(t))
            }
          }}
          items={_}
          disabled={a || o}
        >
          <SelectTrigger
            id={f}
            className="w-full"
            aria-describedby={v ? `${f}-help` : void 0}
            aria-invalid={!!h || void 0}
            aria-errormessage={h ? `${f}-error` : void 0}
          >
            <SelectValue placeholder={t ?? d.label} />
          </SelectTrigger>
          <SelectContent
            side="bottom"
            align="start"
            alignItemWithTrigger={false}
            sideOffset={6}
            className="anchored6 min-w-0"
          >
            <SelectGroup>
              {_.map((e) => (
                <SelectItem value={e.value} key={e.value}>
                  {e.label}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </SelectRoot>
      ) : d.type === `textarea` ? (
        <Textarea
          id={f}
          value={m}
          onChange={(t) => i(e, t.target.value)}
          readOnly={a}
          disabled={o}
          aria-describedby={v ? `${f}-help` : void 0}
          aria-invalid={!!h || void 0}
          aria-errormessage={h ? `${f}-error` : void 0}
        />
      ) : (
        <WorkspaceInput
          id={f}
          type={
            e === 'r-seckey' || d.type === `password`
              ? `password`
              : d.type === `number`
                ? `number`
                : d.type === `search`
                  ? `search`
                  : d.type === `url`
                    ? `url`
                    : `text`
          }
          value={m}
          onChange={(t) => i(e, t.target.value)}
          readOnly={a}
          disabled={o}
          min={d.min}
          max={d.max}
          step={d.step ?? `1`}
          maxLength={d.maxlength ? Number(d.maxlength) : void 0}
          required={d.required}
          placeholder={d.placeholder}
          autoComplete={d.type === `password` ? `new-password` : `off`}
          aria-describedby={v ? `${f}-help` : void 0}
          aria-invalid={!!h || void 0}
          aria-errormessage={h ? `${f}-error` : void 0}
        />
      )}
      {v && <FieldDescription id={`${f}-help`}>{v}</FieldDescription>}
      {h && <FieldError id={`${f}-error`}>{h}</FieldError>}
    </Field>
  )
}
function ScrollableTabs({ className: e, ...t }) {
  return (
    <div className="w-fit max-w-full overflow-x-auto p-1">
      <WorkspaceTabsList
        {...t}
        variant="default"
        className={cn(`min-h-8 w-max [&_[data-slot=tabs-trigger]]:flex-none`, e)}
      />
    </div>
  )
}
function PositionedTabList(e) {
  let t = React.useContext(TabPositionContext)
  let n = <ScrollableTabs {...e} />
  return t ? ReactDOMModule.createPortal(n, t) : n
}
const FieldOptionsContext = React.createContext({})
const FieldHelpContext = React.createContext({})
const fieldDefinitions = fieldMessages.fields
const TabPositionContext = React.createContext(null)
function FailurePanel({ title: e, description: t, onRetry: n, icon: r = <TriangleAlertIcon /> }) {
  return (
    <Alert>
      {r}
      <AlertTitle>{e}</AlertTitle>
      <AlertDescription>{t}</AlertDescription>
      {n && (
        <AlertAction>
          <WorkspaceButton type="button" variant="outline" size="sm" onClick={n}>
            {networkText.common.retry}
          </WorkspaceButton>
        </AlertAction>
      )}
    </Alert>
  )
}
function TableContainer({ className: e, ...t }) {
  return (
    <div data-slot="table-container" className="relative w-full overflow-x-auto">
      <table data-slot="table" className={cn(`w-full caption-bottom text-sm`, e)} {...t} />
    </div>
  )
}
function TableHeader({ className: e, ...t }) {
  return <thead data-slot="table-header" className={cn(`[&_tr]:border-b`, e)} {...t} />
}
function TableBody({ className: e, ...t }) {
  return <tbody data-slot="table-body" className={cn(`[&_tr:last-child]:border-0`, e)} {...t} />
}
function TableRow({ className: e, ...t }) {
  return (
    <tr
      data-slot="table-row"
      className={cn(
        `border-b transition-colors hover:bg-muted/50 has-aria-expanded:bg-muted/50 data-[state=selected]:bg-muted`,
        e,
      )}
      {...t}
    />
  )
}
function TableHead({ className: e, ...t }) {
  return (
    <th
      data-slot="table-head"
      className={cn(
        `h-10 px-2 text-left align-middle font-medium whitespace-nowrap text-foreground [&:has([role=checkbox])]:pr-0`,
        e,
      )}
      {...t}
    />
  )
}
function TableCell({ className: e, ...t }) {
  return (
    <td
      data-slot="table-cell"
      className={cn(
        `px-2 py-[calc(--spacing(2)_+_var(--style-spacing-adjustment,0rem))] align-middle whitespace-nowrap [&:has([role=checkbox])]:pr-0`,
        e,
      )}
      {...t}
    />
  )
}
function SelectionLabel({ children: e, name: t }) {
  return (
    <Label className="review-selection w-fit max-w-full leading-snug">
      {e}
      <span className="min-w-0 wrap-anywhere">{t}</span>
    </Label>
  )
}
function DataTable({ rows: e, columns: t, rowKey: n, label: r, fixedLayout: i = false, compactRow: a }) {
  let o = t.find((e) => e.primary) ?? t[0]
  let s = t.find((e) => e.selection)
  let c = t.filter((e) => e !== o && !e.selection && !e.action && e.compact !== false)
  let l = t.filter((e) => e.action)
  return (
    <div className="review-table">
      <div className="review-table-desktop">
        <TableContainer aria-label={r} className={i ? `table-fixed` : void 0}>
          <TableHeader>
            <TableRow>
              {t.map((e) => (
                <TableHead className={e.className} key={e.key}>
                  {e.label}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {e.map((e, r) => (
              <TableRow key={n(e)}>
                {t.map((t) => (
                  <TableCell className={`whitespace-normal break-words ${t.className ?? ``}`} key={t.key}>
                    {t.render(e, r, `table`)}
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </TableContainer>
      </div>
      <WorkspaceItemGroup className="review-table-compact" aria-label={r}>
        {e.map((e, t) => (
          <div key={n(e)}>
            {t > 0 && <ItemSeparator />}
            <Item role="listitem" className="flex-col flex-nowrap items-stretch px-0">
              <ItemContent className="min-w-0 flex-none">
                {a ? (
                  a(e)
                ) : s ? (
                  <SelectionLabel name={o.render(e, t, `list`)}>{s.render(e, t, `list`)}</SelectionLabel>
                ) : (
                  <div className="flex min-w-0 items-center gap-3">
                    <ItemTitle className="min-w-0 line-clamp-none">{o.render(e, t, `list`)}</ItemTitle>
                  </div>
                )}
                {!a && c.length > 0 && (
                  <dl className="review-table-facts">
                    {c.map((n) => (
                      <div className="min-w-0" key={n.key}>
                        <dt>
                          <ItemDescription>{n.label}</ItemDescription>
                        </dt>
                        <dd className="break-words text-sm">{n.render(e, t, `list`)}</dd>
                      </div>
                    ))}
                  </dl>
                )}
              </ItemContent>
              {l.length > 0 && (
                <ItemActions className="flex-wrap">
                  {l.map((n) => (
                    <div key={n.key}>{n.render(e, t, `list`)}</div>
                  ))}
                </ItemActions>
              )}
            </Item>
          </div>
        ))}
      </WorkspaceItemGroup>
    </div>
  )
}
function Sheet({ ...e }) {
  return <DialogPrimitive.Root data-slot="sheet" {...e} />
}
export {
  AdminField,
  Checkbox,
  DataTable,
  FailurePanel,
  LoadingPanel,
  PositionedTabList,
  FieldHelpContext,
  Sheet,
}
