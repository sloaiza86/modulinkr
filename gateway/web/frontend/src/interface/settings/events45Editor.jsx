import { LoadingPanel } from '@/components/ui/workspace-loading'
import { measurementLocale, formatMeasurement, unitLabel } from "@/lib/measurement";
import { activeLocale } from "@/lib/locale.ts";
import { useEffect, useId, useRef, useState } from 'react';
import { ArrowLeftIcon, Plus, Mail, Save, UserRoundPlus, InfoIcon, TriangleAlertIcon, XIcon } from 'lucide-react';
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { Field, FieldDescription, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from "@/interface/controls/components/ui/popover.jsx";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/interface/controls/components/ui/select.jsx";
import { Tabs, TabsContent, TabsTrigger } from "@/interface/controls/components/ui/tabs.jsx";
import { displayUnit } from "@/lib/catalog-presentation.ts";
import { AdminConfirmation } from "@/interface/controls/review/admin-primitives.jsx";
import { ReviewSearch } from "@/review/review-search.tsx";
import { SettingsCategoryList } from "@/interface/controls/review/settings-category-list.jsx";
import copy from "@/review/alarms-copy.catalog";
import operations from "@/locales/operations.catalog";
import { previewRule, useAlarmWorkspace, writeAlarm } from "@/interface/alarms";
import certificatesCopy from "@/review/certificates-copy.catalog.ts";
import { alarmRuleName, channelFor, draftFields, makeRule, MAX_ALARM_NAME_LENGTH, needsNode, nodeLabel, usesInactivity, usesReading, usesThreshold } from "@/review/alarms-model";
const tabs = Object.keys(copy.tabs);
const formatter = new Intl.NumberFormat(measurementLocale, { maximumFractionDigits: 8 });
const plural = new Intl.PluralRules(activeLocale);
function label(labels, key, fallback) {
    return key && Object.hasOwn(labels, key) ? labels[key] : fallback;
}
function certificateLabel(id, options) {
    const [kind, uid] = id.split(':', 2);
    const title = label(certificatesCopy.purposes, kind, copy.unknownOption);
    return uid ? [title, nodeLabel(options.nodes.find(node => node.device_uid === uid))].join(' · ') : title;
}
function conditionText(condition, options) {
    const title = label(copy.conditions, condition.kind, copy.unknownCondition);
    const channel = channelFor(condition, options);
  const resource = condition.kind === 'resource_high'
  const reading = resource ? label(copy.components, condition.component ?? '', copy.unknownOption) : channel?.name || channel?.read_id
  const unit = resource ? '%' : channel?.unit ? displayUnit(channel.unit) : ''
  const threshold = condition.threshold == null ? '' : formatMeasurement(formatter.format(condition.threshold), unit)
  const kind = resource ? 'measurement_high' : condition.kind
    if (reading && (kind === 'measurement_missing' || (kind === 'measurement_high' || kind === 'measurement_low') && threshold)) {
        return copy.readingConditions[kind].replace(/\{(reading|threshold)\}/g, (_, token) => token === 'reading' ? reading : threshold);
    }
    const target = condition.channel_id
        ? reading || copy.inactiveTarget
        : condition.device_uid ? nodeLabel(options.nodes.find(item => item.device_uid === condition.device_uid))
            : condition.component ? label(copy.components, condition.component, copy.unknownOption)
                : condition.certificate_id ? certificateLabel(condition.certificate_id, options)
                    : condition.kind === 'gateway_offline' ? copy.gateway : '';
    return [title, threshold, target].filter(Boolean).join(' · ');
}
function accountLabel(recipient) {
    return recipient?.name || recipient?.username || copy.unknownRecipient;
}
function reasonText(reason) {
    return label(copy.reasons, reason, copy.unknownReason);
}
function DeliveryBadge({ state }) {
    const style = state === 'accepted' ? 'success' : state === 'failed' ? 'destructive'
        : ['retry', 'unconfirmed', 'unconfigured'].includes(state) ? 'warning' : 'secondary';
    return <Badge className="h-auto max-w-full min-h-5 whitespace-normal" variant={style}>{label(copy.delivery, state, copy.unknownStatus)}</Badge>;
}
function deliverySummary(counts) {
    if (!counts)
        return copy.unknownStatus;
    const totals = { ...counts, skipped: (counts.skipped ?? 0) + (counts.unconfigured ?? 0) };
    const parts = Object.entries(copy.deliveryCounts).flatMap(([state, messages]) => {
        const count = totals[state];
        if (!count)
            return [];
        const form = plural.select(count) === 'one' ? messages.one : messages.other;
        return [form.replace('{count}', formatter.format(count))];
    });
    return parts.length ? parts.join('\u00a0· ') : copy.unknownDelivery;
}
function episodeState(episode) {
    if (episode.closed_at == null)
        return 'active';
    return episode.close_reason === 'recovered' || episode.close_reason === 'condition_cleared' ? 'recovered' : 'closed';
}
function EpisodeBadge({ episode }) {
    const state = episodeState(episode);
    return <Badge variant={state === 'active' ? 'warning' : state === 'recovered' ? 'success' : 'secondary'}>
    {copy[state]}
  </Badge>;
}
import { Card } from "@/components/ui/card.tsx";
import { Table, TableHeader, TableHead, TableRow, TableBody, TableCell } from "@/components/ui/table.tsx";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/interface/controls/components/ui/dialog.jsx";
import { Spinner } from "@/components/ui/spinner";
import { NumberInput } from "@/interface/controls/components/vibra/number-input.jsx";
import { makeAlarmPreview } from "@/review/alarms-model";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { notify } from "@/interface/settings/service-form.js";
const conditionChoices = Object.entries(copy.conditions).map(([value, title]) => ({ value, label: title }));
function RuleRecipients({ accounts, selectedIds, enabled, busy, onChange }) {
    const id = useId();
    const [search, setSearch] = useState('');
    const addButton = useRef(null);
    const fieldset = useRef(null);
    const accountsById = new Map(accounts.map(account => [account.id, account]));
    const unavailable = selectedIds.some(recipientId => !accountsById.has(recipientId));
    const fold = (value) => value.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase();
    const query = fold(search.trim());
    const results = accounts.filter(account => fold([account.name, account.username].join(' ')).includes(query));
    function setRecipient(recipientId, checked) {
        onChange(checked ? [...selectedIds, recipientId] : selectedIds.filter(selected => selected !== recipientId));
    }
    return <FieldSet ref={fieldset} tabIndex={-1} className="gap-3">
    <FieldLegend className="sr-only">{copy.fields.recipients}</FieldLegend>
    <div className="flex min-w-0 flex-wrap items-start gap-2">
      {accounts.length > 0 ? <Popover onOpenChange={open => { if (!open)
            setSearch(''); }}>
        <PopoverTrigger disabled={busy} render={<Button ref={addButton} type="button" variant="outline" className="max-md:min-h-11 pointer-coarse:min-h-11"/>}>
          <UserRoundPlus data-icon="inline-start"/>{copy.addRecipients}
        </PopoverTrigger>
        <PopoverContent align="start" className="ev45-pop w-80 max-w-[calc(100vw-2rem)] max-h-[min(24rem,var(--available-height))]" aria-describedby={undefined}>
          <PopoverTitle className="sr-only">{copy.addRecipients}</PopoverTitle>
          <ReviewSearch id={id + '-search'} label={copy.searchRecipients} value={search} onValueChange={setSearch}/>
          {results.length ? <FieldGroup className="min-h-0 gap-0 overflow-y-auto overscroll-contain">
            {results.map(account => {
                    const optionId = id + '-option-' + account.id;
                    return <Field key={account.id} orientation="horizontal" className="min-h-11 px-1.5">
                <Checkbox id={optionId} checked={selectedIds.includes(account.id)} disabled={busy} onCheckedChange={checked => setRecipient(account.id, checked)}/>
                <FieldLabel htmlFor={optionId} className="min-w-0 break-words py-2">{accountLabel(account)}</FieldLabel>
              </Field>;
                })}
          </FieldGroup> : <FieldDescription role="status">{copy.noRecipientMatches}</FieldDescription>}
        </PopoverContent>
      </Popover> : <FieldDescription className="w-full">{copy.noRecipients}</FieldDescription>}
      {selectedIds.length > 0 && <ul role="list" className="flex min-w-0 max-w-full flex-[1_1_9rem] flex-wrap items-center gap-2 pt-1 max-md:pt-0 pointer-coarse:pt-0">
        {selectedIds.map(recipientId => {
                const name = accountLabel(accountsById.get(recipientId));
                return <li key={recipientId} className="min-w-0 max-w-full">
            <Button type="button" variant="ghost" size="xs" className="group/recipient h-auto min-h-6 max-w-full rounded-full border-0 px-0 hover:bg-transparent dark:hover:bg-transparent max-md:min-h-11 pointer-coarse:min-h-11" aria-label={copy.removeRecipient.replace('{name}', () => name)} disabled={busy} onClick={() => {
                        setRecipient(recipientId, false);
                        const focusTarget = addButton.current ?? fieldset.current;
                        focusTarget?.focus();
                    }}>
              <Badge variant="secondary" className="h-auto min-h-6 min-w-0 max-w-full group-hover/recipient:bg-[color-mix(in_oklch,var(--secondary),var(--foreground)_5%)]">
                <span className="min-w-0 whitespace-normal break-words text-left">{name}</span>
                <XIcon data-icon="inline-end" className="shrink-0"/>
              </Badge>
            </Button>
          </li>;
            })}
      </ul>}
    </div>
    {enabled && unavailable && <FieldDescription>{copy.unavailableRecipientHelp}</FieldDescription>}
  </FieldSet>;
}
function RuleEditor({ draft, options, busy, error, title, editing, dirty, change, save, cancel, remove }) {
    const { kind } = draft;
    const nodes = options.nodes.map(node => ({ value: node.device_uid, label: nodeLabel(node) }));
    const channels = options.channels.filter(channel => channel.device_uid === draft.device_uid);
    const selectedChannel = channels.find(channel => String(channel.channel_id) === draft.channel_id);
  const resource = kind === 'resource_high'
  const components = resource ? options.resources : options.components
  const unit = resource ? '%' : selectedChannel?.unit ? displayUnit(selectedChannel.unit) : ''
    const numberField = (key, params = {}) => {
        const id = 'alarm-' + key;
        const { unit: suffix, help, ...input } = params;
        const fieldLabel = key === 'after_seconds' && usesInactivity(kind) ? copy.inactivityLabels[kind] : copy.fields[key];
        return <Field>
      <FieldLabel htmlFor={id}>{suffix ? fieldLabel + ' (' + unitLabel(suffix) + ')' : fieldLabel}</FieldLabel>
      <NumberInput {...input} step={input.step === 'any' ? 0.1 : 1} id={id} value={draft[key]} disabled={busy} aria-describedby={help ? id + '-help' : undefined} onValueChange={value => change(key, value)}/>
      {help && <FieldDescription id={id + '-help'}>{help}</FieldDescription>}
    </Field>;
    };
    const choice = (key, items, optional = false) => {
        const id = 'alarm-' + key;
        const selectedValue = draft[key] || (optional ? 'all' : '');
        const entries = selectedValue && !items.some(item => item.value === selectedValue)
            ? [...items, { value: selectedValue, label: copy.inactiveTarget, disabled: true }] : items;
        const emptyHelp = key === 'channel_id' && !draft.device_uid ? copy.chooseNodeFirst : copy.missingTarget;
        return <Field className={key === 'kind' ? 'ev45-full' : undefined}>
      <FieldLabel htmlFor={id}>{copy.fields[key]}</FieldLabel>
      <Select value={selectedValue || null} items={entries} onValueChange={value => {
                if (key === 'kind') {
                    if (value)
                        change(key, value);
                }
                else
                    change(key, value ?? '');
            }} disabled={busy || entries.length === 0} required={!optional}>
        <SelectTrigger id={id} className="w-full min-w-0" aria-describedby={!items.length ? id + '-help' : undefined}>
          <SelectValue placeholder={copy.choose}/>
        </SelectTrigger>
        <SelectContent>{entries.map(item => <SelectItem key={item.value} value={item.value} disabled={'disabled' in item && item.disabled === true}>{item.label}</SelectItem>)}</SelectContent>
      </Select>
      {!items.length && <FieldDescription id={id + '-help'}>{emptyHelp}</FieldDescription>}
    </Field>;
    };
    const inactivityDefault = kind === 'gateway_offline' ? '90' : kind === 'node_offline' ? '60' : '300';
    return <form className="ev45-form" noValidate onSubmit={save} aria-busy={busy}>
    <header className="ev45-head">
      <h2 ref={title} tabIndex={-1}>{editing ? copy.editTitle : copy.create}</h2>
    </header>
    <Check id="alarm-enabled" checked={draft.enabled} disabled={busy} onChange={v => change('enabled', v)}>{copy.fields.enabled}</Check>
    <div className="ev45-pair">
      <section className="ev45-fields">
      {choice('kind', conditionChoices)}
      {needsNode(kind) && choice('device_uid', nodes)}
      {kind === 'firmware_failure' && choice('device_uid', [{ value: 'all', label: copy.allNodes }, ...nodes], true)}
      {usesReading(kind) && choice('channel_id', channels.map(channel => ({ value: String(channel.channel_id), label: channel.name || channel.read_id })))}
      {(resource || kind === 'infrastructure_failure') && choice('component', components.map(value => ({ value, label: label(copy.components, value, copy.unknownOption) })))}
      {kind === 'certificate_expiring' && choice('certificate_id', options.certificates.map(value => ({ value, label: certificateLabel(value, options) })))}
      {usesThreshold(kind) && numberField('threshold', {step: 'any', min: resource ? 0 : undefined, unit, required: true})}
      {usesThreshold(kind) && numberField('hysteresis', {step: 'any', min: 0,
        max: resource && draft.threshold ? Number(draft.threshold) : undefined, unit: resource ? copy.percentagePoints : unit,
        help: copy.recoveryHelp[kind], placeholder: '0'})}
      {usesInactivity(kind) && numberField('after_seconds', { step: 1, min: 1, max: 604800, placeholder: inactivityDefault, help: copy.afterHelp.replace('{seconds}', inactivityDefault) })}
      {numberField('pending_seconds', { step: 1, min: 0, max: 86400, required: true })}
      <Field className="sm:col-span-2">
        <FieldLabel htmlFor="alarm-name">{copy.fields.name}</FieldLabel>
        <Input id="alarm-name" maxLength={MAX_ALARM_NAME_LENGTH} value={alarmRuleName(draft, options)} disabled={busy} required aria-describedby={!editing ? 'alarm-name-help' : undefined} onChange={event => change('name', event.target.value)}/>
        {!editing && <FieldDescription id="alarm-name-help">{copy.automaticName}</FieldDescription>}
      </Field>

      </section>
      <section className="ev45-recipients">
        <h3>{copy.notifications}</h3>
        <RuleRecipients accounts={options.recipients} selectedIds={draft.recipient_ids} enabled={draft.enabled} busy={busy} onChange={value => change('recipient_ids', value)}/>
        <Check id="alarm-notify_recovery" checked={draft.notify_recovery} disabled={busy} onChange={v => change('notify_recovery', v)}>{copy.fields.notify_recovery}</Check>
        <Preview draft={draft} options={options} disabled={busy}/>
      </section>
    </div>
    {error && <Alert variant="destructive" tabIndex={-1} id="ev45-error"><TriangleAlertIcon /><AlertTitle>{error}</AlertTitle></Alert>}
    <div className="actions43 ev45-footer flex-wrap">
      {editing && <Action43 className="me-auto" variant="destructive" disabled={busy} onClick={remove}>{operations.removeRule}</Action43>}
      <Action43 variant="outline" disabled={busy} onClick={cancel}>{copy.cancel}</Action43>
      <Action43 type="submit" disabled={(editing && !dirty) || (!options.recipients.length && (!editing || draft.enabled))} busy={busy} icon={Save} aria-label={busy ? copy.saving : undefined}>{copy.save}</Action43>
    </div>
  </form>;
}
function Check({ id, checked, disabled, onChange, children }) {
    return <Field orientation="horizontal" className="ev45-check">
   <Checkbox id={id} checked={checked} disabled={disabled} onCheckedChange={onChange}/>
   <FieldLabel htmlFor={id}>{children}</FieldLabel>
 </Field>;
}
function Preview({ draft, options, disabled }) {
    const [open, setOpen] = useState(false);
    const [preview, setPreview] = useState(null);
    const request = useRef(null);
    const [mode, setMode] = useState('opened');
    const target = useRef(null);
    const input = makeAlarmPreview(draft, options);
    const p = copy.preview;
    useEffect(() => () => request.current?.abort(), []);
    async function toggle(value) {
        request.current?.abort();
        setOpen(value);
        setPreview(null);
        setMode('opened');
        if (!value || 'error' in input) return;
        const controller = new AbortController();
        request.current = controller;
        try {
            const response = await previewRule(input.message, AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]));
            if (!controller.signal.aborted) setPreview(response);
        } catch {
            if (controller.signal.aborted) return;
            setOpen(false);
            notify(p.failed + ' ' + p.retry, 'error');
        }
    }
    const content = preview?.[mode];
    return <Dialog open={open} onOpenChange={toggle}>
   <DialogTrigger render={<Button type="button" disabled={disabled} variant="outline"/>}><Mail data-icon="inline-start"/>{p.open}</DialogTrigger>
   <DialogContent className="ev45-preview" initialFocus={target} showCloseButton={false}>
     <DialogHeader><DialogTitle tabIndex={-1} ref={target}>{p.title}</DialogTitle><DialogDescription>{'error' in input ? p.incomplete : p.example}</DialogDescription></DialogHeader>
     {'error' in input ? <Alert><InfoIcon /><AlertDescription>{p[input.error]}</AlertDescription></Alert> :
            <div className="ev45-mail">{!content ? <div role="status"><Spinner />{p.loading}</div> : <>
         {draft.notify_recovery && <Tabs value={mode} onValueChange={setMode}><div className="tabs44-head"><SettingsCategoryList aria-label={p.kind}>
           <TabsTrigger value="opened">{p.opened}</TabsTrigger><TabsTrigger value="recovered">{p.recovered}</TabsTrigger>
         </SettingsCategoryList></div></Tabs>}
         <section key={mode}><small>{p.subject}</small><strong>{content.subject}</strong><p>{content.body}</p></section>
       </>}</div>}
     <DialogFooter showCloseButton/>
   </DialogContent>
 </Dialog>;
}
function Facts({ items }) {
    return <dl className="ev45-data">{items.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>;
}
function Detail({ episode: e, options, title, back, time, manage }) {
    const unit = e.condition.kind === 'resource_high' ? '%' : channelFor(e.condition, options)?.unit;
    const cert = e.kind === 'certificate_expiring', d = copy.detail, c = copy.columns;
    return <>
   <header className="ev45-head">
     <h2 ref={title} tabIndex={-1}>{e.name}</h2><Action43 variant="outline" icon={ArrowLeftIcon} onClick={back}>{copy.back}</Action43>
   </header>
   <Facts items={[[c.condition, conditionText(e.condition, options)], [c.state, <EpisodeBadge key="state" episode={e}/>], [c.time, time(e.opened_at)],
            [d.openedBy, reasonText(e.opening_reason)], [d.observed, time(e.observed_at)], [c.reason, reasonText(e.reason)],
            ...(e.value == null ? [] : [[cert ? certificatesCopy.fields.expiry : d.value, cert ? time(e.value) : formatMeasurement(formatter.format(e.value), unit || '')]]),
            ...(e.closed_at == null ? [] : [[d.ended, time(e.closed_at)], [d.closedBy, reasonText(e.close_reason)]])]}/>
   {manage && <><h3>{d.deliveries}</h3>
   {e.deliveries.length ? <Table aria-label={d.deliveries} className="ev45-table ev45-ship">
     <TableHeader><TableRow>{[c.recipient, c.transition, c.state, c.reason, c.attempts, c.updated].map(item => <TableHead key={item}>{item}</TableHead>)}</TableRow></TableHeader>
     <TableBody>{e.deliveries.map(row => <TableRow key={row.recipient_id + row.transition}>
       <TableCell>{accountLabel(options.recipients.find(account => account.id === row.recipient_id))}</TableCell>
       <TableCell data-label={c.transition}>{copy.transitions[row.transition]}</TableCell>
       <TableCell data-label={c.state}><DeliveryBadge state={row.state}/></TableCell>
       <TableCell data-label={c.reason}>{row.reason ? reasonText(row.reason) : '—'}</TableCell>
       <TableCell data-label={c.attempts}>{row.attempts}</TableCell>
       <TableCell data-label={c.updated}>{time(row.updated_at)}</TableCell>
     </TableRow>)}</TableBody>
   </Table> : <p>{copy.emptyDeliveries}</p>}</>}
 </>;
}
export function Alarms({ onDirty }) {
    const [selectedTab, setTab] = useState('active');
    const [episode, setEpisode] = useState(null);
    const { manage, snapshot, choices: options, options: directory, detail, time } = useAlarmWorkspace(episode?.id);
    const tab = !manage && selectedTab === 'rules' ? 'active' : selectedTab;
    const state = snapshot.data;
    const [editing, setEditing] = useState(null);
    const [draft, setDraft] = useState(() => draftFields(null));
    const [error, setError] = useState('');
    const [confirm, setConfirm] = useState(null);
    const [busy, setBusy] = useState(false);
    const title = useRef(null), sending = useRef(false), previous = useRef(null), source = useRef(null);
    const rules = tab === 'rules';
    const dirty = !!editing && JSON.stringify(draft) !== JSON.stringify(draftFields(editing.rule));
    useEffect(() => onDirty(dirty), [dirty, onDirty]);
    function change(key, value) {
        setError('');
        setDraft(old => key === 'kind' ? { ...draftFields(null), kind: value, name: old.name, recipient_ids: old.recipient_ids, enabled: old.enabled, notify_recovery: old.notify_recovery, pending_seconds: old.pending_seconds } :
            key === 'device_uid' ? { ...old, device_uid: value === 'all' ? '' : value, channel_id: '' } : { ...old, [key]: value });
    }
    function start(rule, key) {
        previous.current = key;
        if (rules || !rule) {
            setTab('rules');
            setEditing({ rule });
            setDraft(draftFields(rule));
            setError('');
        }
        else
            setEpisode(rule);
        requestAnimationFrame(() => { title.current?.focus({ preventScroll: true }); title.current?.scrollIntoView({ block: 'nearest' }); });
    }
    function back() {
        setEpisode(null);
        setEditing(null);
        requestAnimationFrame(() => (document.querySelector('[data-alarm-return="' + CSS.escape(previous.current) + '"]') ??
            document.querySelector('[data-alarm-return="create-rule"]'))?.focus());
    }
    function protect(callback) {
        if (busy)
            return;
        if (!dirty) {
            callback();
            return;
        }
        source.current = document.activeElement;
        setConfirm({ title: copy.discardTitle, detail: copy.discardHelp, confirm: copy.discard, danger: true, execute: callback });
    }
    async function persist(rule, remove) {
        if (sending.current) return;
        sending.current = true;
        setBusy(true);
        setError('');
        try {
            await writeAlarm(rule, remove);
            snapshot.refresh();
            back();
            notify(remove ? operations.removedRule : copy.saved);
        } catch (failure) {
            const reason = failure.code ?? failure.message;
            setError(label(copy.saveErrors, reason, remove ? operations.removeError : copy.saveFailed));
            if (reason === 'alarm_rule_revision_conflict') snapshot.refresh();
            if (reason === 'alarm_source_unavailable' || reason === 'alarm_recipient_unavailable') directory.refresh();
            requestAnimationFrame(() => document.getElementById('ev45-error')?.focus());
        } finally {
            sending.current = false;
            setBusy(false);
        }
    }
    function remove() {
        const rule = editing?.rule;
        if (!rule || busy) return;
        source.current = document.activeElement;
        setConfirm({title: operations.removeTitle.replace('{name}', () => rule.name), detail: operations.removeDetail,
            confirm: operations.removeRule, danger: true, execute: () => persist(rule, true)});
    }
    function save(e) {
        e.preventDefault();
        if (busy || (editing.rule && !dirty) || !directory.data) return;
        const result = makeRule(draft, editing.rule, options);
        if ('error' in result) {
            setError(copy[result.error]);
            requestAnimationFrame(() => document.getElementById('ev45-error')?.focus());
            return;
        }
        void persist(result.rule, false);
    }
    const c = copy.columns;
    if (snapshot.errorStatus === 403 || directory.errorStatus === 403)
        return <Alert><InfoIcon /><AlertTitle>{copy.notAllowed}</AlertTitle></Alert>;
    if (!state && snapshot.loading) return <LoadingPanel label={copy.loading} />;
    if (!state || !Array.isArray(state[tab]) || !Array.isArray(state.rules))
        return <Alert><AlertTitle>{copy.loadFailed}</AlertTitle><AlertDescription>{copy.unavailable}</AlertDescription></Alert>;
    const rows = state[tab];
    const canCreate = !!directory.data && !directory.error && !snapshot.error;
    function showTab(next) {
        setTab(next);
        setEpisode(null);
        setEditing(null);
        requestAnimationFrame(() => document.querySelector('.ev45 [role=tab][aria-selected=true]')?.focus());
    }
    const createAction = <Action43 icon={Plus} busy={!directory.data && directory.loading} disabled={!canCreate}
        data-alarm-return="create-rule" onClick={() => start(null, 'create-rule')}>{copy.create}</Action43>;
    function emptyState() {
        if (snapshot.error) return null;
        if (!manage && tab === 'active') return <p role="status">{copy.emptyActive}</p>;
        if (rules || tab === 'history') return <p role="status">{rules ? copy.emptyRules : copy.emptyHistory}</p>;
        if (!state.rules.length) return <div className="ev45-head">
          <p role="status">{copy.emptyRules}</p>{!directory.error && createAction}
        </div>;
        if (state.rules.every(rule => rule.enabled === false)) return <div className="ev45-head">
          <p role="status">{copy.allDisabled}</p>
          <Action43 variant="outline" onClick={() => showTab('rules')}>{copy.viewRules}</Action43>
        </div>;
        return <p role="status">{copy.emptyActive}</p>;
    }
    return <Card className="ev45 ev45-alarm" data-lock44={busy ? 'busy' : undefined}>
  <Tabs value={tab} onValueChange={next => { if (next !== tab)
        protect(() => showTab(next)); }}>
   <div className="tabs44-head"><SettingsCategoryList aria-label={copy.title}>{tabs.filter(key => manage || key !== 'rules').map(key => <TabsTrigger key={key} value={key}>{copy.tabs[key]}</TabsTrigger>)}</SettingsCategoryList></div>
   <TabsContent key={tab} value={tab} className="ev45-body">
     {snapshot.error && <Alert><AlertTitle>{copy.loadFailed}</AlertTitle><AlertDescription>{copy.staleData}</AlertDescription></Alert>}
     {directory.error && <Alert><AlertTitle>{copy.loadOptionsFailed}</AlertTitle><AlertDescription>{directory.data ? copy.staleData : copy.unavailable}</AlertDescription></Alert>}
     {manage && state.smtp_state === 'unconfigured' && <Alert><InfoIcon /><AlertTitle>{copy.missingSmtp}</AlertTitle><AlertDescription>{copy.missingSmtpHelp}</AlertDescription></Alert>}
     {manage && state.smtp_state === 'unavailable' && <Alert><InfoIcon /><AlertTitle>{copy.smtpUnknown}</AlertTitle></Alert>}
     {episode ? detail.data && detail.data.id === episode.id ? <Detail manage={manage} episode={detail.data} options={options} title={title} back={back} time={time}/> :
         <div className="ev45-head">{detail.error ? <p role="alert">{copy.loadFailed}</p> : <LoadingPanel label={copy.loading}/>}<Action43 icon={ArrowLeftIcon} variant="outline" onClick={back}>{copy.back}</Action43></div> : manage && editing ?
            <RuleEditor remove={remove} dirty={dirty} draft={draft} options={options} busy={busy} error={error} title={title} editing={!!editing.rule} change={change} save={save} cancel={() => protect(back)}/> : <>
       {rules && <header className="ev45-head"><h2>{copy.tabs.rules}</h2>
         {createAction}</header>}
       {rows.length ? <Table aria-label={copy.tabs[tab]} className="ev45-table ev45-rules">
         <TableHeader><TableRow>{[rules ? c.rule : c.name, rules ? c.recipients : c.mail, rules ? c.state : c.time, c.actions].map(x => <TableHead key={x}>{x}</TableHead>)}</TableRow></TableHeader>
         <TableBody>{rows.map(r => <TableRow key={r.id}>
           <TableCell><strong>{r.name}</strong><span className="ev45-sub">{conditionText(r.condition, options)}</span></TableCell>
           <TableCell data-label={rules ? c.recipients : c.mail}>{rules ? r.recipient_ids.map(id => accountLabel(options.recipients.find(a => a.id === id))).join(', ') : deliverySummary(r.delivery_counts)}</TableCell>
           <TableCell data-label={c.state}>{rules ? <Badge variant="secondary">{r.enabled ? copy.enabled : copy.disabled}</Badge> : <><EpisodeBadge episode={r}/><span className="ev45-sub">{time(r.opened_at)}</span></>}</TableCell>
           <TableCell><Action43 variant="outline" data-alarm-return={r.id} aria-label={(rules ? copy.editNamed : copy.viewNamed).replace('{name}', r.name)} onClick={() => start(r, r.id)}>{rules ? copy.edit : copy.view}</Action43></TableCell>
         </TableRow>)}</TableBody>
       </Table> : emptyState()}
     </>}
   </TabsContent>
  </Tabs>
  <AdminConfirmation confirmation={confirm} close={() => setConfirm(null)} finalFocus={() => source.current?.isConnected ? source.current : null}/>
 </Card>;
}
