import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { Clock, LockKeyhole, TriangleAlert } from 'lucide-react';
import { Alert, AlertDescription } from "@/components/ui/alert.tsx";
import { AccountPasswordInput } from "@/interface/controls/components/identity/account-password-input.jsx";
import { newPasswordIssue } from "@/lib/account-password.ts";
import users from "@/review/users-copy.catalog.ts";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { Field, FieldDescription, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select.tsx";
import { displayUnit } from "@/lib/catalog-presentation.ts";
import integrations from "@/locales/integrations.catalog.ts";
import messages from "@/locales/messages.catalog";
import admin from "@/review/admin-copy.catalog";
import { format } from "@/review/modbus-assistant-model";
import { ActionIcon, Facts } from "@/interface/controls/review/lirki-facts.jsx";
import { labels as backupLabels } from "@/review/backup-settings-copy";
import { actionTitle, codeLabel, labelOf, notice } from "@/review/lirki-labels";
import { measurement, time } from "@/review/lirki-model";
import t from "@/review/lirki.catalog.ts";
const copy = t.tasks;
const n = messages.network;
const live = messages.liveControls;
const common = messages.common;
const actionSize = 'h-auto min-h-8 max-w-full py-1.5 whitespace-normal max-md:min-h-11';
export function Warning({ children }) {
    return <Alert className="gap-y-0 bg-muted/40 py-2.5">
    <TriangleAlert aria-hidden/><AlertDescription className="text-foreground">{children}</AlertDescription>
  </Alert>;
}
function DetailsField({ field, value, change }) {
    const id = useId();
    const { key, type, optional, unit, options = [], limit } = field;
    const question = !field.initial || (Array.isArray(field.initial) && !field.initial.length)
        ? Object.hasOwn(copy.questions, key) && copy.questions[key] : undefined;
    const label = (question || labelOf(key)) + (unit ? ' (' + displayUnit(unit) + ')' : '');
    const suggested = field.suggestion && options.find(option => option.value === field.suggestion?.value);
    const hint = suggested && field.suggestion && <FieldDescription id={id + '-reason'} className="text-sm leading-5 wrap-anywhere">
    {format(copy.suggest[field.suggestion.reason], { option: suggested.label })}
  </FieldDescription>;
    const numeric = type === 'integer' || type === 'number';
    if (type === 'boolean')
        return <Field orientation="horizontal">
    <Checkbox id={id} checked={value === true} onCheckedChange={change}/>
    <FieldLabel htmlFor={id} className="min-h-8 flex-1 max-md:min-h-11">{label}</FieldLabel>
  </Field>;
    if (type === 'multi') {
        const current = Array.isArray(value) ? value : [];
        const points = key.endsWith('_points');
        const all = current.length === options.length;
        return <FieldSet className="min-w-0 gap-1">
      <FieldLegend variant="label" className="mb-1">{label}</FieldLegend>
      {hint}
      {points && options.length <= limit && <Field orientation="horizontal">
        <Checkbox id={id} checked={all} indeterminate={!!current.length && !all} onCheckedChange={checked => change(checked ? options.map(o => o.value) : [])}/>
        <FieldLabel htmlFor={id} className="min-h-9 flex-1 max-md:min-h-11">{integrations.selectAll}<span className="sr-only"> {label}</span></FieldLabel>
      </Field>}
      <FieldGroup className="max-h-52 gap-0 overflow-y-auto rounded-lg border px-3 py-1">
        {options.map((option, index) => {
                const selected = current.includes(option.value);
                return <Field key={option.value} orientation="horizontal">
            <Checkbox id={id + index} checked={selected} disabled={!selected && current.length >= limit} onCheckedChange={checked => change(checked ? [...current, option.value] : current.filter(k => k !== option.value))}/>
            <FieldLabel htmlFor={id + index} className="min-h-10 flex-1 py-1 font-normal wrap-anywhere max-md:min-h-11">
              {option.label || codeLabel(option.value)}
            </FieldLabel>
          </Field>;
            })}
      </FieldGroup>
      {points && options.length > limit && <FieldDescription>{integrations.pointLimit}</FieldDescription>}
    </FieldSet>;
    }
    return <Field className="min-w-0 gap-1.5">
    <FieldLabel htmlFor={id}>{label}</FieldLabel>
    {type === 'select' ? <NativeSelect id={id} className="w-full min-w-0 max-md:[&_select]:min-h-11" aria-describedby={hint ? id + '-reason' : undefined} required={!optional} value={String(value)} onChange={event => change(event.target.value)}>
      <NativeSelectOption value="" disabled={!optional}>{copy.ui.choose}</NativeSelectOption>
      {options.map(option => <NativeSelectOption key={option.value} value={option.value}>
        {[option.label || codeLabel(option.value, key), option.code && codeLabel(option.code), time(option.at)].filter(Boolean).join(' · ')}
      </NativeSelectOption>)}
    </NativeSelect> : <Input id={id} autoComplete="off" type={numeric ? 'text' : type} inputMode={type === 'integer' ? 'numeric' : numeric ? 'decimal' : undefined} required={!optional} value={String(value)} maxLength={limit} onChange={event => change(event.target.value)}/>}
    {hint}
  </Field>;
}
export function TaskForm({ answer, fields, busy, finish }) {
    const id = useId();
    const [values, setValues] = useState(() => Object.fromEntries(fields.map(f => [f.key, f.initial])));
    const missing = fields.some(field => {
        const value = values[field.key];
        return !field.optional && (typeof value === 'string' ? !value.trim() : Array.isArray(value) && !value.length);
    });
    const creating = answer.action === 'access_create';
    return <form data-lirki-step="" tabIndex={-1} aria-labelledby={id} onSubmit={event => { event.preventDefault(); if (!busy && !missing)
        finish(values); }}>
    <Card size="sm">
      <CardHeader><CardTitle id={id} className="flex items-center gap-2"><ActionIcon action={answer.action}/>{actionTitle(answer.action)}</CardTitle></CardHeader>
      <CardContent className="flex min-w-0 flex-col gap-3">
        <Facts items={answer.facts}/>
        <FieldSet disabled={busy} className="min-w-0 gap-3">
          {fields.map(field => <DetailsField key={field.key} field={field} value={values[field.key]} change={next => setValues(prev => ({ ...prev, [field.key]: next }))}/>)}
        </FieldSet>
        {creating && fields.some(f => f.key === 'allow_history') && <FieldDescription>{integrations.mcp.networkHelp}</FieldDescription>}
      </CardContent>
      <CardFooter className="flex-wrap justify-end gap-2">
        <Button type="button" disabled={busy} variant="outline" className={actionSize} onClick={() => finish()}>{common.cancel}</Button>
        <Button type="submit" className={actionSize} busy={busy} disabled={missing}>{admin.actions.next}</Button>
      </CardFooter>
    </Card>
  </form>;
}
function Expiry({ deadline }) {
    const [seconds, setSeconds] = useState(() => Math.ceil((deadline - Date.now()) / 1000));
    useEffect(() => {
        const timer = window.setInterval(() => setSeconds(Math.max(0, Math.ceil((deadline - Date.now()) / 1000))), 1000);
        return () => window.clearInterval(timer);
    }, [deadline]);
    return <span aria-live="off" className="inline-flex items-center gap-1.5 text-xs text-muted-foreground tabular-nums">
    <Clock aria-hidden className="size-3.5"/>{format(copy.ui.expires, { time: Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0') })}
  </span>;
}
export function Confirmation({ answer, decide, busy, deadline }) {
    const id = useId();
    const cancel = useRef(null);
    const [credentials, setCredentials] = useState({});
    const [repeat, setRepeat] = useState('');
    const { action, control, requested, facts = [] } = answer;
    const secrets = (answer.secrets ?? []).filter(key => key !== 'access_id');
    const temporary = action === 'user_create' && secrets.includes('password');
    const repeatKey = temporary ? 'password' : secrets.includes('passphrase') ? 'passphrase' : undefined;
    const mismatch = !!repeat && repeatKey !== undefined && repeat !== credentials[repeatKey];
    const incomplete = secrets.some(key => !credentials[key]) || (temporary
        ? !!newPasswordIssue(credentials.password ?? '', repeat) : !!repeatKey && repeat !== credentials[repeatKey]);
    const kind = facts.find(item => item.key === 'kind')?.code;
    const threshold = kind === 'measurement_high' ? copy.notice.strictHigh : kind === 'measurement_low' ? copy.notice.strictLow : '';
    const warning = notice(answer.notice);
    const confirm = action ? ['alarm_high', 'alarm_low', 'alarm_create'].includes(action) ? copy.actions.alarm_create
        : action === 'alarm_remove' || action === 'report_remove' ? admin.actions.remove : action === 'restart' ? admin.maintenance.restart
            : action === 'access_revoke' ? integrations.revoke : admin.actions.confirm : control?.mode === 'action' ? n.run : n.apply;
    useLayoutEffect(() => {
        if (!busy)
            cancel.current?.focus({ preventScroll: true });
    }, [busy]);
    return <Card data-lirki-step="" data-lirki-confirm="" size="sm" role="group" aria-labelledby={id} aria-busy={busy} className="gap-3 ring-foreground/15">
    <CardHeader className="gap-1">
      <CardTitle id={id} className="flex items-center gap-2 leading-5 font-semibold">
        <ActionIcon action={answer.action}/>{actionTitle(action)}
      </CardTitle>
      {control && <CardDescription>{[format(n.nodeLabel, { id: control.origin }), control.node, control.device].filter(Boolean).join(' · ')}</CardDescription>}
    </CardHeader>
    <CardContent className="flex min-w-0 flex-col gap-3">
      {control && <div className="rounded-lg bg-muted/60 p-3">
        <p className="font-medium">{control.name}</p>
        <p className="mt-1 text-xs text-muted-foreground">{t.requested}</p>
        {Array.isArray(requested) ? <ol className="mt-1 grid list-decimal grid-cols-2 gap-x-4 pl-6 tabular-nums">
          {requested.map((bit, index) => <li key={index}>{measurement(bit)}</li>)}
        </ol> : <p className="mt-0.5 text-xl leading-7 font-semibold tabular-nums">{measurement(requested, control.unit, control)}</p>}
        <p className="mt-1 text-xs leading-5 text-muted-foreground">{control.observed == null ? live.noObservedState :
                [n.lastReading, measurement(control.observed, control.unit, control), time(control.captured)].filter(Boolean).join(' · ')}</p>
      </div>}
      <Facts items={facts}/>
      {threshold && !['alarm_disable', 'alarm_remove'].includes(action ?? '') && <p className="text-sm text-muted-foreground">{threshold}</p>}
      {warning && <Warning>{warning}</Warning>}
      {secrets.map(key => <Field key={key} className="gap-1.5">
        <FieldLabel htmlFor={id + key}><LockKeyhole aria-hidden className="size-3.5"/>{temporary ? users.fields.password : labelOf(key)}</FieldLabel>
        {temporary ? <>
          <AccountPasswordInput id={id + key} required disabled={busy} helpId={id + '-requirements'} confirmation={repeat} value={credentials.password ?? ''} onChange={event => setCredentials({ password: event.target.value })}/>
          <FieldDescription>{users.wizard.manualHelp}</FieldDescription>
        </> : <Input type="password" id={id + key} required disabled={busy} maxLength={4096} autoComplete="new-password" value={credentials[key] ?? ''} onChange={event => setCredentials({ ...credentials, [key]: event.target.value })}/>}
        <FieldDescription>{copy.ui.secret}</FieldDescription>
      </Field>)}
      {repeatKey && <Field className="gap-1.5">
        <FieldLabel htmlFor={id + '-repeat'}>{temporary ? users.fields.confirmation : backupLabels.confirmPassword}</FieldLabel>
        <Input type="password" id={id + '-repeat'} required disabled={busy} maxLength={4096} autoComplete="new-password" aria-invalid={mismatch || undefined} aria-describedby={mismatch ? id + '-mismatch' : undefined} value={repeat} onChange={event => setRepeat(event.target.value)}/>
        {mismatch && <FieldDescription className="text-destructive" id={id + '-mismatch'}>{backupLabels.passwordMismatch}</FieldDescription>}
      </Field>}
      <Expiry deadline={deadline}/>
    </CardContent>
    <CardFooter className="flex-wrap justify-end gap-2">
      <Button ref={cancel} type="button" variant="outline" disabled={busy} className={actionSize} onClick={() => decide(false)}>{common.cancel}</Button>
      <Button type="button" variant={answer.danger ? 'destructive' : 'default'} className={actionSize} busy={busy} disabled={incomplete} onClick={() => decide(true, credentials)}>{confirm}</Button>
    </CardFooter>
  </Card>;
}
