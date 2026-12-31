import { useSession } from '@/interface/session';
import { LoadingPanel } from '@/components/ui/workspace-loading'
import { AlertDialog, AlertDialogContent, AlertDialogHeader, AlertDialogTitle, AlertDialogDescription, AlertDialogFooter } from "@/interface/controls/components/ui/alert-dialog.jsx";
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Save, Search, Download, Archive, ShieldCheck, HardDriveDownload, KeyRound, RotateCcw, RefreshCw, FileCheck2 } from 'lucide-react';
import { Card, CardTitle } from "@/components/ui/card.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { Field, FieldLabel, FieldError, FieldDescription } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Textarea } from "@/components/ui/textarea.tsx";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/interface/controls/components/ui/select.jsx";
import { Dialog, DialogHeader, DialogContent, DialogTitle, DialogDescription, DialogFooter } from "@/interface/controls/components/ui/dialog.jsx";
import { Tabs, TabsContent, TabsTrigger } from "@/interface/controls/components/ui/tabs.jsx";
import { SettingsCategoryList } from "@/interface/controls/review/settings-category-list.jsx";
import { NumberInput } from "@/interface/controls/components/vibra/number-input.jsx";
import { copy as s, scheduleDraft, validate, canReuseCredential, destinationRequest, destinationDraft, defaultPorts } from "@/interface/controls/review/backup-schedule-settings.jsx";
import { timeZoneOptions } from "@/lib/time-zone-options.ts";
import { backupStorageCatalog } from '@/locales/backup-storage.catalog';
import { ValueSelector44 } from '@/interface/settings/access44Value.jsx';
import { Action43 } from '@/interface/settings/Shared43.jsx';
import { notify } from '@/interface/settings/service-form.js';
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { backupDownload, backupList, backupPost, listDestinationBackups } from '@/lib/backup-api';
import { activeLocale, localizedDateFormat } from '@/lib/locale';
import { workspaceTab } from '@/lib/help-destinations';
import { calendarLocale } from '@/lib/calendar-locale';
import { backupError, copy as a, labels as l } from '@/review/backup-settings-copy';
import { backupId, fingerprintFormat, useServerRestore } from '@/interface/backup-restore';
import { BackupFileInput } from '@/components/backup-file-input';
import { ServerBackupAccess } from '@/interface/access/review/server-backup-access.jsx';
import { destinationRows } from '@/interface/access/server-address';
import { BackupEquipmentRecovery } from '@/interface/access/components/backup-equipment-recovery.jsx';
import operations from '@/locales/operations.catalog';
import messages from '@/locales/interface.catalog';

const b = backupStorageCatalog[activeLocale];
const t = messages.archives;
const weekdays = [1, 2, 3, 4, 5, 6, 0].map(day => calendarLocale.localize.day(day, { width: 'wide' }));
const options = obj => Object.entries(obj).map(([value, label]) => ({ value, label }));
const zones = timeZoneOptions();
const tabNames = { copies: l.copies, schedule: s.title, restore: a.restoreServer };
const dateFormat = localizedDateFormat({ dateStyle: 'medium', timeStyle: 'short' });
function displayDate(value) {
  const date = new Date(value)
  return Number.isNaN(date.valueOf()) ? value : dateFormat.format(date)
}

function displaySize(bytes) {
  const units = ['byte', 'kilobyte', 'megabyte', 'gigabyte']
  const unit = units.findIndex((_, index) => bytes < 1000 ** (index + 1))
  const index = unit < 0 ? units.length - 1 : unit
  return new Intl.NumberFormat(activeLocale, { style: 'unit', unit: units[index], maximumFractionDigits: 1 }).format(bytes / 1000 ** index)
}

function Option({ label, value, choices, set, disabled = false }) {
    const id = useId();
    return <div className="bk45-choice"><FieldLabel htmlFor={id}>{label}</FieldLabel><ValueSelector44 id={id} label={label} value={value} onChange={set} options={options(choices)} disabled={disabled}/></div>;
}
function Tick({ label, checked, set, disabled = false }) {
    const id = useId();
    return <div className="bk45-check"><Checkbox id={id} checked={checked} disabled={disabled} onCheckedChange={value => set(!!value)}/><FieldLabel htmlFor={id}>{label}</FieldLabel></div>;
}
function Entry({ label, value, set, kind = 'text', help = '', error = '', choices = null, max = 65535, ...props }) {
    const id = useId(), shared = { id, value, disabled: !!props.disabled, 'aria-invalid': !!error || undefined, 'aria-describedby': error || help ? id + '-message' : undefined };
    return <Field data-invalid={!!error || undefined}><FieldLabel htmlFor={id}>{label}</FieldLabel>
  {choices ? <Select items={choices} value={value} onValueChange={v => v !== null && set(v)} disabled={props.disabled}><SelectTrigger id={id} aria-invalid={shared['aria-invalid']} aria-describedby={shared['aria-describedby']} data-schedule-zone={choices === zones ? "" : undefined} className="w-full"><SelectValue placeholder={t.choose}/></SelectTrigger>
    <SelectContent><SelectGroup>{choices.map(choice => <SelectItem key={choice.value} value={choice.value}>{choice.label}</SelectItem>)}</SelectGroup></SelectContent></Select>
            : kind === 'fingerprint' ? <Textarea {...shared} {...props} className="bk45-hash" autoComplete="off" rows={2} spellCheck={false} onChange={e => set?.(e.target.value)}/>
                : kind === 'number' ? <NumberInput {...shared} min={1} max={max} step={1} onValueChange={set}/>
                    : <Input {...shared} {...props} type={kind} autoComplete={kind === 'password' ? 'new-password' : 'off'} spellCheck={false} onChange={e => set?.(e.target.value)}/>}
   {error ? <FieldError id={id + '-message'} role="alert">{error}</FieldError> : help ? <FieldDescription id={id + '-message'}>{help}</FieldDescription> : null}
 </Field>;
}
function Fact({ label, children }) { return <div className="bk45-fact"><span>{label}</span><strong>{children}</strong></div>; }
function Prompt({ title, body, ok, danger = false, confirm, close, children = null, disabled = false }) {
    const anchor = useRef(document.activeElement), cancel = useRef(null);
    const [DialogSlot, DialogContentSlot, DialogHeaderSlot, DialogTitleSlot, DialogDescriptionSlot, DialogFooterSlot] = danger ? [AlertDialog, AlertDialogContent, AlertDialogHeader, AlertDialogTitle, AlertDialogDescription, AlertDialogFooter] : [Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter];
    return <DialogSlot open onOpenChange={v => { if (!v)
        close(); }}><DialogContentSlot className="bk45-prompt" initialFocus={() => cancel.current} finalFocus={() => anchor.current}>
   <DialogHeaderSlot><DialogTitleSlot>{title}</DialogTitleSlot><DialogDescriptionSlot>{body}</DialogDescriptionSlot></DialogHeaderSlot>
   {children}
   <DialogFooterSlot className="actions43"><Button ref={cancel} variant="outline" onClick={close}>{a.cancel}</Button><Action43 icon={danger ? RotateCcw : ShieldCheck} disabled={disabled} variant={danger ? 'destructive' : 'default'} onClick={confirm}>{ok}</Action43></DialogFooterSlot>
 </DialogContentSlot></DialogSlot>;
}
function Access({ server, disabled, version, onVerified, inline, restoreId }) {
    return <ServerBackupAccess detectSource={!restoreId} access="session" server={server} disabled={disabled} inline={inline}
      restoreId={restoreId} restoreHelp={l.serverHostHelp} verificationVersion={version} onVerified={onVerified}
      fields={AccessFields}/>;
}
function AccessFields({ fields }) {
    const { setup, mode, setMode, addressFields, allowCheck, user, setUser, key, keyError,
        retry, retryingKey, host, verified, locked, busy, error, check, restoreId } = fields;
    return <div className="bk45-stack">
          <CardTitle>{l.serverAccess}</CardTitle>
          {restoreId && <Option label={l.serverMode} choices={l.serverModes} value={mode} set={setMode} disabled={locked}/>}
          {!restoreId && verified && <Fact label={l.serverMode}>{l.serverModes[mode]}</Fact>}
          {addressFields}
          {key && <Entry label={setup.installSshKey.label} value={key} readOnly help={l.publicKeyHelp}/>}
          {keyError && <FieldError role="alert">{keyError}</FieldError>}
          {(keyError || retryingKey) && <div className="bk45-actions"><Action43 icon={RefreshCw} variant="outline" busy={retryingKey} onClick={retry}>{l.retry}</Action43></div>}
          {host && <Entry label={setup.sshUser} value={user} disabled={locked} set={setUser}/>}
          {verified ? <Badge role="status" variant="success">{setup.flowReview.sshConnected}</Badge>
            : <div className="bk45-actions"><Action43 variant="outline" icon={ShieldCheck} busy={busy || (!key && !keyError && !retryingKey)}
                disabled={!allowCheck}
                onClick={check}>{host ? setup.flowReview.checkSsh : setup.flowReview.checkHost}</Action43></div>}
          {error && <FieldError role="alert">{error}</FieldError>}
    </div>;
}
function Encryption({ draft, update, saved, errors, busy, schedule = false }) {
    return <div className="bk45-stack">
  <Tick label={schedule ? s.encrypt : l.encrypt} checked={draft.encrypted} disabled={!!busy} set={v => update({ encrypted: v, passphrase: '', confirmation: '' })}/>
  {draft.encrypted && <>
   <Entry label={s.passphrase} kind="password" value={draft.passphrase} disabled={!!busy} set={v => update({ passphrase: v })} error={errors.passphrase} help={saved?.passphrase_saved ? s.passphraseSaved : l.passwordHelp}/>
   {(!saved?.passphrase_saved || !!draft.passphrase) && <Entry label={l.confirmPassword} kind="password" value={draft.confirmation} disabled={!!busy} set={v => update({ confirmation: v })} error={errors.confirmation}/>}
  </>}
 </div>;
}

function Copies({ task, listing, active }) {
    const { busy, run } = task;
    const [device, select] = useState('gateway'), [verified, verify] = useState(null);
    const [version, invalidate] = useState(0), [created, setCreated] = useState(null);
    const { data, error, loading, refresh } = listing;
    const records = Array.isArray(data?.backups) ? data.backups : [];
    const files = created && !records.some(item => item.backup_id === created.backup_id) ? [created, ...records] : records;
    const listRef = useRef(null);
    const blank = { encrypted: false, passphrase: '', confirmation: '' };
    const [draft, setDraft] = useState(blank), [errors, mark] = useState({});
    const server = device === 'server';
    const authorized = data?.server?.source_available === true;
    const needsAccess = server && !authorized;
    const probe = useGatewayResource(active && server && authorized ? backupList + '/access/source' : null,
        0, undefined, { clearOnDenied: true, scope: data?.server });
    const detected = authorized ? probe.data?.mode : verified?.mode;
    const matched = !probe.error && probe.data?.host === data?.server?.host && detected === data?.server?.mode;
    const ready = !!data && !error && !loading && (!server ||
        (['native', 'compose'].includes(detected) && (authorized ? matched && !probe.loading : !!verified?.accessId)));
    function create() {
        if (!ready) return;
        const { encrypted, passphrase, confirmation } = draft;
        if (encrypted && (!passphrase || passphrase !== confirmation)) {
            mark(!passphrase ? { passphrase: s.formErrors.passphrase } : { confirmation: l.passwordMismatch });
            focusProblem();
            return;
        }
        run('create', async () => {
            mark({});
            setCreated(null);
            try {
                const backup = await backupPost('session', '/create', {
                    component: device, passphrase: encrypted ? passphrase : null,
                    access_id: needsAccess ? verified?.accessId : null,
                });
                if (!backupId.test(backup.backup_id) || backup.component !== device ||
                    server && !fingerprintFormat.test(backup.backup_fingerprint ?? '')) throw new Error();
                setDraft(blank);
                setCreated(backup);
                refresh();
                notify(l.created);
                if (listRef.current) listRef.current.scrollTop = 0;
            } catch (reason) {
                mark({ request: Object.hasOwn(s.errors, reason.message) ? s.errors[reason.message] : backupError(reason, 'session') });
            } finally {
                if (needsAccess) {
                    verify(null);
                    invalidate(v => v + 1);
                }
            }
        });
    }
    function download(item) {
        if (!backupId.test(item.backup_id)) return;
        const link = document.createElement('a');
        link.href = backupDownload(item.backup_id);
        link.download = '';
        link.click();
    }
    return <div className="bk45-grid">
  <section><CardTitle>{t.create}</CardTitle>
   <Option label={l.component} value={device} set={v => { select(v); setDraft(blank); mark({}); setCreated(null); verify(null); }} choices={l.components} disabled={!!busy}/>
   <p>{l.localCopy}</p>
   {server && authorized && <ResourceRetry resource={probe} message={l.detectionFailed}>
     {probe.loading ? <LoadingPanel label={l.checkingAccessSource}/> : matched && ['native', 'compose'].includes(detected)
      ? <div className="bk45-facts"><Fact label={l.serverHost}>{data.server.host}</Fact>
        <Fact label={l.serverMode}>{l.serverModes[detected]}</Fact></div>
      : <><FieldError role="alert">{l.detectionFailed}</FieldError>
        <Action43 icon={RefreshCw} variant="outline" busy={loading} onClick={refresh}>{l.retry}</Action43></>}
   </ResourceRetry>}
   {needsAccess && data && <Access server={data.server} disabled={!!busy} version={version} onVerified={verify}/>}
   <Encryption draft={draft} update={patch => { setDraft({ ...draft, ...patch }); mark({}); }} errors={errors} busy={busy}/>
   {!draft.encrypted && <p>{server ? l.plainServer : l.plainGateway}</p>}
   {!server && data?.gateway_has_pending_node_configurations && !draft.encrypted && <p>{l.pendingNodeConfigurations}</p>}
   <div className="bk45-actions"><Action43 icon={Archive} onClick={create} busy={busy === 'create' || loading || probe.loading} disabled={!!busy || !ready}>{l.create}</Action43>
     {created && <Action43 variant="outline" icon={Download} onClick={() => download(created)}>{l.download}</Action43>}
   </div>
   {errors.request && <FieldError role="alert">{errors.request}</FieldError>}
   {created?.backup_fingerprint && <Entry kind="fingerprint" label={l.fingerprint} value={created.backup_fingerprint} readOnly help={l.fingerprintSaveHelp}/>}
  </section>
  <section><CardTitle>{l.saved}</CardTitle>
   <div ref={listRef} className="bk45-files" role="list" aria-label={l.saved}>
    <ResourceRetry resource={listing} message={l.listUnavailable}>
      {loading && !data && <LoadingPanel label={l.loading} />}
    </ResourceRetry>
    {!loading && !error && !files.length && <p>{l.empty}</p>}
    {files.map(item => <div key={item.backup_id} role="listitem" className="bk45-file">
      <div><strong>{l.components[item.component]}</strong><span>{displayDate(item.created_at)}</span><span>{displaySize(item.size_bytes)} · {item.encrypted ? l.encrypted : l.notEncrypted}</span></div>
      <Button variant="outline" size="icon" aria-label={l.downloadLabel.replace('{component}', l.components[item.component]).replace('{date}', displayDate(item.created_at))} title={l.download} onClick={() => download(item)}><Download aria-hidden/></Button>
    </div>)}
   </div>
  </section>
 </div>;
}

function Destination({ draft: d, saved, update, errors, busy, allowNone = true }) {
    const edit = (key, label, settings = {}) => <Entry label={label} value={d[key]} set={v => update({ ...d, [key]: v })} disabled={!!busy} error={errors[key === 'host_fingerprint' ? 'fingerprint' : key === 'path' ? 'folder' : key]} {...settings}/>;
    const reusable = canReuseCredential(destinationRequest(d), saved);
    return <div className="bk45-stack">
  <Entry label={s.protocol} value={d.kind} choices={options(s.protocols).filter(o => allowNone || o.value !== 'none')} set={kind => update({ ...destinationDraft(null), kind, port: defaultPorts[kind] ?? '' })} disabled={!!busy} error={errors.protocol}/>
  {d.kind !== 'none' && <>
   <div className="bk45-pair bk45-address">{edit('host', s.host, { placeholder: messages.connectionExamples.backupServer })}{edit('port', s.port, { kind: 'number' })}</div>
   {edit('path', s.folder, { help: d.kind === 'smb' ? s.smbFolderHelp : s.folderHelp })}
   {d.kind === 'sftp' && edit('host_fingerprint', s.fingerprint, { help: s.fingerprintHelp })}
   <div className="bk45-pair">{edit('username', s.username)}{edit('credential', s.credential, { kind: 'password', help: reusable ? s.credentialSaved : '' })}</div>
  </>}
 </div>;
}
function focusProblem() { requestAnimationFrame(() => document.querySelector('.backups45 [role=tabpanel]:not([hidden]) [aria-invalid=true]')?.focus()); }
function Plan({ task, device, select, saved, changes, change, commit, pendingConfigurations }) {
    const { busy, run } = task;
    const draft = { ...scheduleDraft(saved), ...changes };
    const [attempted, mark] = useState(false), [failure, fail] = useState('');
    const errors = attempted ? validate(draft, saved) : {};
    const missingDestination = draft.destination.kind === 'none';
    const required = !saved.source_available || missingDestination;
    function update(patch) { change({ ...changes, ...patch }); fail(''); }
    function reset() { change({}); fail(''); mark(false); }
    function save(e) {
        e.preventDefault();
        mark(true);
        if (busy || (draft.enabled && required)) return;
        if (Object.keys(validate(draft, saved)).length) {
            focusProblem();
            return;
        }
        const dest = destinationRequest(draft.destination);
        run('save', async () => {
            fail('');
            try {
                const { enabled, frequency, time, timezone, encrypted } = draft;
                const result = await backupPost('session', '/schedule/' + device, {
                    enabled, frequency, time, timezone, encrypted, retention: Number(draft.retention),
                    weekday: frequency === 'weekly' ? Number(draft.weekday) : null,
                    destination: dest ? { ...dest, credential: draft.destination.credential || null } : null,
                    passphrase: encrypted ? draft.passphrase || null : null,
                });
                commit(result);
                reset();
                notify(s.saved);
            } catch (reason) {
                fail(Object.hasOwn(s.errors, reason.message) ? s.errors[reason.message] : backupError(reason, 'session'));
            }
        });
    }
    const dirty = Object.keys(changes).length > 0;
    const localTime = value => {
        const date = new Date(value);
        if (Number.isNaN(date.valueOf())) return value;
        try {
            return localizedDateFormat({ dateStyle: 'medium', timeStyle: 'short', timeZone: saved.timezone }).format(date);
        } catch { return displayDate(value); }
    };
    return <form className="bk45-grid" noValidate onSubmit={save}>
  <section>
   <div className="bk45-title"><CardTitle>{s.title}</CardTitle><Badge variant={saved.enabled ? 'success' : 'secondary'}>{saved.enabled ? t.active : t.inactive}</Badge></div>
   <Option label={l.component} value={device} set={select} choices={l.components} disabled={!!busy}/>
   {!saved.source_available && <div className="bk45-notice"><strong>{s.pendingSource}</strong><p>{s.pendingSourceDetail}</p></div>}
   <CardTitle>{b.network}</CardTitle>
   {missingDestination && <p>{draft.enabled ? t.blocked : l.configureStorage}</p>}
   <Destination draft={draft.destination} saved={saved} update={destination => update({ destination })} errors={errors} busy={busy}/>
  </section>
  <section>
   <CardTitle>{s.schedule}</CardTitle>
   <Tick label={s.enable} set={v => update({ enabled: v })} checked={draft.enabled} disabled={!!busy || (required && !draft.enabled)}/>
    <Option label={s.frequency} choices={messages.backupFrequency} set={v => update({ frequency: v })} value={draft.frequency} disabled={!!busy}/>
    {draft.frequency === 'weekly' && <Entry label={s.weekday} value={draft.weekday} choices={options(weekdays)} set={v => update({ weekday: v })} disabled={!!busy}/>}
    <div className="bk45-pair">
     <Entry label={t.hour} value={draft.time} placeholder={'03:00'} maxLength={5} set={v => update({ time: v })} error={errors.time} disabled={!!busy}/>
     <Entry label={s.retention} kind="number" max={365} value={draft.retention} set={v => update({ retention: v })} error={errors.retention} disabled={!!busy}/>
    </div>
    <Entry label={s.timezone} choices={zones} value={draft.timezone} set={v => update({ timezone: v })} disabled={!!busy}/>
    <Encryption draft={draft} update={update} saved={saved} errors={errors} busy={busy} schedule/>
    {!draft.encrypted && <p>{device === 'server' ? l.plainServer : l.plainGateway}</p>}
    {pendingConfigurations && device === 'gateway' && !draft.encrypted && <p>{l.pendingNodeConfigurations}</p>}
   <div className="bk45-facts">
    {saved.enabled && saved.next_run_at && <Fact label={l.nextRun}>{localTime(saved.next_run_at)} · {saved.timezone}</Fact>}
    <Fact label={s.lastCreated}>{saved.last_created_at ? localTime(saved.last_created_at) : s.noCreated}</Fact>
    <Fact label={s.lastDelivered}>{saved.last_delivered_at ? localTime(saved.last_delivered_at) : s.noDelivered}</Fact>
    {saved.error && <Fact label={s.lastError}>{Object.hasOwn(s.errors, saved.error) ? s.errors[saved.error] : s.errors.backup_schedule_failed}</Fact>}
    {saved.retry_at && <Fact label={l.nextRetry}>{localTime(saved.retry_at)} · {saved.timezone}</Fact>}
   </div>
   {failure && <FieldError role="alert">{failure}</FieldError>}
   <div className="bk45-actions"><Action43 variant="ghost" icon={RotateCcw} onClick={reset} disabled={!!busy || !dirty}>{t.reset}</Action43>
     <Action43 icon={Save} type="submit" busy={busy === 'save'} disabled={!!busy || !dirty || (draft.enabled && required)}>{draft.enabled && !saved.enabled ? l.saveAndEnable : t.save}</Action43></div>
  </section>
 </form>;
}

function ResourceRetry({ resource, children, message }) {
    const [retrying, setRetrying] = useState(false);
    if (retrying && !resource.loading) setRetrying(false);
    if (!resource.error && !retrying) return children;
    return <div className="bk45-stack">
      {resource.error && <FieldError role="alert">{message || resource.error}</FieldError>}
      <div className="bk45-actions"><Action43 variant="outline" icon={RefreshCw} busy={resource.loading}
        onClick={() => { setRetrying(true); resource.refresh(); }}>{l.retry}</Action43></div>
    </div>;
}

function RecoveryCredential() {
    const status = useGatewayResource(backupList + '/recovery-code');
    const [confirm, setConfirm] = useState(false), [busy, setBusy] = useState(false);
    const [error, setError] = useState(false), [code, setCode] = useState('');
    const rotate = status.data?.configured === true;
    async function issue() {
        if (busy || !status.data) return;
        setConfirm(false);
        setBusy(true);
        setError(false);
        try {
            const result = await backupPost('session', '/recovery-code', { rotate });
            if (!result?.recovery_code) throw new Error();
            setCode(result.recovery_code);
        } catch { setError(true); }
        finally { setBusy(false); status.refresh(); }
    }
    return <div className="bk45-stack bk45-recovery">
      <CardTitle>{operations.codeTitle}</CardTitle>
      {code ? <>
        <p>{operations.codeHelp}</p>
        <code className="select-all rounded-lg bg-muted p-3 break-all" dir="ltr">{code}</code>
        <div className="bk45-actions"><Action43 icon={ShieldCheck} onClick={() => setCode('')}>{operations.codeSaved}</Action43></div>
      </> : <ResourceRetry resource={status}>{status.data ? <>
        <p>{rotate ? operations.configured : operations.notConfigured}</p>
        <div className="bk45-actions"><Action43 variant="outline" busy={busy} icon={KeyRound} disabled={busy || status.loading}
          onClick={() => rotate ? setConfirm(true) : issue()}>{rotate ? operations.replace : operations.generate}</Action43></div>
        {confirm && <Prompt danger title={operations.replace} body={operations.replaceHelp} ok={operations.replace}
          close={() => setConfirm(false)} confirm={issue}/>}
      </> : <LoadingPanel label={l.loading}/>}</ResourceRetry>}
      {error && <FieldError role="alert">{operations.codeError}</FieldError>}
    </div>;
}

function NetworkFile({ value, saved, disabled, changeSource }) {
    const [manual, edit] = useState(false);
    const [remote, change] = useState(() => ({ ...destinationDraft(null), kind: 'ftps', port: defaultPorts.ftps }));
    const [result, list] = useState(null), [busy, lock] = useState(false);
    const [errors, mark] = useState({});
    const pending = useRef(null);
    const manualSource = !saved?.destination || manual;
    useEffect(() => () => pending.current?.abort(), []);
    function clear() {
        mark({});
        list(null);
        changeSource(null);
    }
    async function find() {
        if (pending.current || disabled) return;
        clear();
        const destination = manualSource ? { ...destinationRequest(remote), credential: remote.credential } : null;
        if (manualSource) {
            const issues = validate({ destination: remote, retention: '1', time: '00:00' }, { destination: null });
            if (Object.keys(issues).length) {
                mark(issues);
                focusProblem();
                return;
            }
        }
        const controller = new AbortController();
        pending.current = controller;
        lock(true);
        try {
            const { backups } = await listDestinationBackups('session', 'server', destination, controller.signal);
            if (!controller.signal.aborted) list({ backups, destination });
        } catch (reason) {
            if (!controller.signal.aborted) mark({ file: backupError(reason, 'session') });
        } finally {
            pending.current = null;
            if (!controller.signal.aborted) lock(false);
        }
    }
    const blocked = disabled || busy;
    return <>
      {saved?.destination && <><Fact label={b.network}>{s.protocols[saved.destination.kind]} · {saved.destination.host}{saved.destination.path}</Fact>
        <Tick label={t.manual} checked={manual} set={v => { edit(v); clear(); }} disabled={blocked}/></>}
      {manualSource && <Destination draft={remote} saved={{ destination: null }} update={d => { change(d); clear(); }}
        errors={errors} busy={blocked} allowNone={false}/>}
      <div className="bk45-actions"><Action43 icon={Search} variant="outline" onClick={find} busy={busy} disabled={blocked}>{b.find}</Action43></div>
      {busy && <span className="sr-only" role="status">{b.loading}</span>}
      {errors.file && <FieldError role="alert">{errors.file}</FieldError>}
      {result && (result.backups.length ? <Entry label={b.choose} value={value?.backup?.filename ?? null}
        set={name => {
          const backup = result.backups.find(row => row.filename === name);
          changeSource(backup ? { origin: 'network', backup, destination: result.destination } : null);
        }} disabled={blocked} choices={result.backups.map(row => ({ value: row.filename,
          label: row.modified_at ? displayDate(row.modified_at) + ' · ' + row.filename : row.filename }))}/> : <p role="status">{b.empty}</p>)}
    </>;
}

function Restore({ active, server, saved, storageVersion, inline, beforeRestore, onBusy }) {
    const state = useServerRestore({ storageVersion, inline, onBusy, beforeRestore });
    const { prefix, source, upload, password, setPassword, checked, fingerprint, setFingerprint, serverHost, destination, summary, completedSummary,
        operation, job, jobCompleted, jobRunning, pollError, locked, alertOpen, setAlertOpen, error, canReview, changeSource } = state;
    const [origin, select] = useState('file');
    const groupFile = !inline && origin === 'file' && !checked && !upload?.encrypted;
    const [retryingStatus, retryStatus] = useState(false);
    if (retryingStatus && (pollError || !jobRunning)) retryStatus(false);
    const progress = { upload: l.uploading, inspect: l.checking, restore: a.restoring }[operation];
    const review = checked && destination && <>
        <Fact label={l.date}>{displayDate(checked.created_at)}</Fact>
        <Fact label={l.version}>{checked.version}</Fact>
        {destinationRows(l, destination).map(([label, value]) => <Fact key={label} label={label}>{value}</Fact>)}
        <Fact label={l.serverMode}>{l.serverModes[destination.mode]}</Fact>
        <Fact label={l.fingerprint}>{fingerprint.trim()}</Fact>
    </>;
    if (job && (job.state === 'equipment_pending' || state.resolvingEquipment && jobRunning))
        return <BackupEquipmentRecovery inline={inline} access="session" job={job} locale={activeLocale}
            statusError={jobRunning && pollError ? l.restoreStatusUnavailable : undefined}
            onCheckStatus={jobRunning && pollError ? state.retry : undefined} onUpdate={state.update}/>;
    if (jobCompleted) return <div className="bk45-grid" data-stage52="complete">
      <section ref={completedSummary} role="status" tabIndex={-1}>
        <CardTitle>{a.restoreComplete}</CardTitle>
        <Fact label={l.serverHost}>{serverHost}</Fact>
        <Fact label={l.date}>{displayDate(checked.created_at)}</Fact>
      </section>
      {!inline && <section><div className="bk45-actions"><Action43 icon={RefreshCw} variant="outline"
        onClick={() => changeSource(null)}>{t.again}</Action43></div></section>}
    </div>;
    return <div className="bk45-grid" data-stage52={checked ? 'checked' : 'source'}>
      <section>
        <CardTitle>{a.restoreServer}</CardTitle>
        <Option label={b.source} choices={{ file: b.file, network: b.network }} value={origin}
            set={value => { if (value !== origin) { select(value); changeSource(null); } }} disabled={locked}/>
        <div className={groupFile ? 'bk45-import' : 'contents'} role={groupFile ? 'group' : undefined}>
          {origin === 'network' ? <NetworkFile key={state.loadedVersion} value={source} saved={saved} disabled={locked} changeSource={changeSource}/>
            : <BackupFileInput id={prefix + '-file'} label={a.serverBackup} action={a.chooseFile}
              file={source?.origin === 'file' ? source.file : null} accept=".mlbackup,.tar.gz,application/gzip"
              disabled={locked} onChange={file => changeSource(file ? { origin: 'file', file } : null)}/>}
          {upload?.encrypted && !checked && <Entry label={a.filePassphrase} kind="password" disabled={locked} value={password} set={setPassword}/>}
          {!checked && <div className="bk45-actions"><Action43 icon={FileCheck2}
             disabled={locked || !source || upload?.encrypted && !password} busy={operation === 'upload' || operation === 'inspect'}
             onClick={state.inspect}>{a.checkBackup}</Action43></div>}
        </div>
        {checked && <div className="bk45-facts" ref={summary} tabIndex={-1}>
          <Badge role="status" variant="success">{l.copyChecked}</Badge>
          <Fact label={l.date}>{displayDate(checked.created_at)}</Fact><Fact label={l.version}>{checked.version}</Fact>
        </div>}
        {active && !checked && !inline && <RecoveryCredential/>}
        {!checked && error && <FieldError role="alert">{error}</FieldError>}
        {!checked && progress && <p role="status">{progress}</p>}
      </section>
      <section>
        {checked ? <>
           <Access server={destination ?? server} disabled={locked} inline={inline} restoreId={prefix + '-server-host'}
             version={state.verificationVersion} onVerified={state.setDestination}/>
           <Entry kind="fingerprint" label={l.fingerprint} help={l.fingerprintInputHelp} value={fingerprint} maxLength={64}
             disabled={locked} error={fingerprint.length === 64 && !fingerprintFormat.test(fingerprint) ? l.errors.backup_fingerprint_invalid : ''}
             set={v => setFingerprint(v.trim())}/>
           <div className="bk45-actions"><Action43 icon={HardDriveDownload} disabled={locked || !canReview}
             onClick={() => setAlertOpen(true)} busy={operation === 'restore' || jobRunning && !pollError && !retryingStatus}>{l.review}</Action43></div>
           {alertOpen && review && <Prompt danger title={a.confirmTitle} body={a.confirmServer} ok={a.restoreServer}
             disabled={locked || !canReview} close={() => setAlertOpen(false)} confirm={state.restore}>{review}</Prompt>}
           {(progress || jobRunning && !pollError) && <p role="status">{progress || a.restoring}</p>}
           {jobRunning && (pollError || retryingStatus) && <>
             {pollError && <FieldError role="alert">{l.restoreStatusUnavailable}</FieldError>}
             <div className="bk45-actions"><Action43 icon={RefreshCw} variant="outline" busy={retryingStatus}
               onClick={() => { retryStatus(true); state.retry(); }}>{l.retry}</Action43></div></>}
           {state.uncertain && <FieldError role="alert">{l.restoreUncertain}</FieldError>}
           {job?.state === 'failed' && <FieldError role="alert">{backupError(new Error(job.error ?? ''), 'session')}</FieldError>}
           {error && <FieldError role="alert">{error}</FieldError>}
        </> : <>
           <CardTitle>{l.serverAccess}</CardTitle><p>{a.confirmServer}</p>
           <p>{l.fingerprintInputHelp}</p>
        </>}
      </section>
    </div>;
}

export function Backups45({ onDirty, inline52, onBusy52, beforeRestore, server }) {
    const { access } = useSession();
    const [tab, setTab] = useState(() => {
        if (!access.admin) return 'copies';
        if (inline52) return 'restore';
        const initial = workspaceTab('backups');
        if (initial === 'storage') return 'schedule';
        return Object.hasOwn(tabNames, initial) ? initial : 'copies';
    });
    const [device, select] = useState('gateway');
    const listing = useGatewayResource(inline52 ? null : backupList);
    const [saved, persist] = useState({}), [storageVersion, bump] = useState(0);
    const [drafts, setDrafts] = useState({}), [busy, lock] = useState('');
    const pending = useRef(false);
    const needsPlan = tab === 'schedule';
    const target = needsPlan ? device : 'server';
    const schedule = useGatewayResource(access.admin && !saved[target] && (needsPlan || tab === 'restore')
        ? backupList + '/schedule/' + target : null);
    if (!saved[target] && schedule.data) {
        persist({ ...saved, [target]: schedule.data });
    }
    const dirty = Object.values(drafts).some(v => Object.keys(v).length > 0);
    useEffect(() => { onDirty?.(dirty); }, [dirty, onDirty]);
    const onRestoreBusy = useCallback(active => {
        lock(value => active ? 'restore' : value === 'restore' ? '' : value);
        onBusy52?.(active);
    }, [onBusy52]);
    const task = { busy, async run(type, fn) {
        if (busy || pending.current) return;
        pending.current = true;
        lock(type);
        try { await fn(); }
        finally { pending.current = false; lock(''); }
    }};
    const plan = () => {
        if (!saved[device]) return <ResourceRetry resource={schedule} message={s.loadFailed}>
            <LoadingPanel label={s.loading}/>
        </ResourceRetry>;
        const key = device;
        return <Plan key={key} task={task} device={device} select={select} saved={saved[device]}
            pendingConfigurations={listing.data?.gateway_has_pending_node_configurations}
            changes={drafts[key] || {}} change={v => setDrafts(old => ({ ...old, [key]: v }))}
            commit={v => {
                persist(old => ({ ...old, [device]: v }));
                if (device === 'server' && drafts[key]?.destination) bump(n => n + 1);
            }}/>;
    };
    const restore = <Restore active={tab === 'restore'} server={server ?? listing.data?.server} saved={saved.server} storageVersion={storageVersion}
        inline={inline52} beforeRestore={beforeRestore} onBusy={onRestoreBusy}/>;
    if (!access.admin) return inline52 ? null : <Card className="backups45"><Copies active task={task} listing={listing}/></Card>;
    if (inline52) return <Card className="backups45">{restore}</Card>;
    return <Card className="backups45" data-lock44={busy ? "busy" : undefined}>
  <span role="status" className="sr-only">{{ create: l.creating, inspect: l.checking, save: s.saving, list: b.loading }[busy]}</span>
  <Tabs value={tab} onValueChange={v => { if (!busy)
        setTab(v); }}>
   <div className="tabs44-head"><SettingsCategoryList aria-label={a.backups}>{Object.entries(tabNames).map(([key, title]) => <TabsTrigger key={key} value={key} disabled={!!busy && tab !== key} aria-label={title}>{title}</TabsTrigger>)}</SettingsCategoryList></div>
   <TabsContent value="copies" keepMounted><Copies active={tab === 'copies'} task={task} listing={listing}/></TabsContent>
   <TabsContent value="schedule" keepMounted>{plan()}</TabsContent>
   <TabsContent value="restore" keepMounted>{restore}</TabsContent>
  </Tabs>
 </Card>;
}
