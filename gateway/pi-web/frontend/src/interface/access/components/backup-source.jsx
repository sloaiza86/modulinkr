import { useEffect, useRef, useState } from 'react';
import { BackupFileInput } from "@/components/backup-file-input.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/interface/access/components/ui/select.jsx";
import { Spinner } from "@/components/ui/spinner";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group.tsx";
import { BackupRequestError, listDestinationBackups } from "@/lib/backup-api.ts";
import { backupStorageCatalog } from "@/locales/backup-storage.catalog.ts";
const touchTarget = 'max-md:min-h-11 pointer-coarse:min-h-11';
export function BackupSource(props) {
    const { id, label, fileAction, locale, value, disabled, onChange } = props;
    const [origin, setOrigin] = useState('file');
    const copy = backupStorageCatalog[locale];
    return <FieldSet className="min-w-0 gap-3">
    <FieldLegend variant="label" className="mb-0">{label}</FieldLegend>
    <Field>
      <FieldLabel id={`${id}-source`}>{copy.source}</FieldLabel>
      <ToggleGroup aria-labelledby={`${id}-source`} className="max-w-full flex-wrap" variant="outline" value={[origin]} disabled={disabled} onValueChange={([next]) => {
            if ((next === 'file' || next === 'network') && next !== origin) {
                setOrigin(next);
                onChange(null);
            }
        }}>
        <ToggleGroupItem value="file" className={touchTarget}>{copy.file}</ToggleGroupItem>
        <ToggleGroupItem value="network" className={touchTarget}>{copy.network}</ToggleGroupItem>
      </ToggleGroup>
    </Field>
    {origin === 'file' ? <BackupFileInput id={id} label={label} action={fileAction} hideLabel file={value?.origin === 'file' ? value.file : null} accept=".mlbackup,.tar.gz,application/gzip" disabled={disabled} onChange={file => onChange(file ? { origin: 'file', file } : null)}/> : <NetworkSource key={props.storageVersion} {...props}/>}
  </FieldSet>;
}
const protocols = { sftp: 'SFTP', ftps: 'FTPS', smb: 'SMB' };
const ports = { sftp: '22', ftps: '21', smb: '445' };
const emptyDraft = { kind: 'sftp', host: '', port: ports.sftp, path: '', username: '', credential: '', fingerprint: '' };
function connection(draft) {
    const host = draft.host.trim(), port = Number(draft.port), path = draft.path.trim(), username = draft.username.trim();
    if (!host || !Number.isInteger(port) || port < 1 || port > 65535 || !path.startsWith('/') || !username || !draft.credential
        || (draft.kind === 'smb' && path === '/'))
        return null;
    const fields = { host, port, path, username, credential: draft.credential };
    if (draft.kind !== 'sftp')
        return { ...fields, kind: draft.kind };
    const host_fingerprint = draft.fingerprint.trim();
    return /^SHA256:[A-Za-z0-9+/]{43}$/.test(host_fingerprint) ? { ...fields, kind: 'sftp', host_fingerprint } : null;
}
function StorageInput({ id, label, help, ...props }) {
    return <Field className="min-w-0">
    <FieldLabel htmlFor={id}>{label}</FieldLabel>
    <Input {...props} id={id} className={touchTarget} aria-describedby={help ? `${id}-help` : undefined}/>
    {help && <FieldDescription id={`${id}-help`}>{help}</FieldDescription>}
  </Field>;
}
function NetworkSource({ id, access, component, locale, disabled, value, onChange, onError }) {
    const copy = backupStorageCatalog[locale];
    const [draft, setDraft] = useState(emptyDraft);
    const [manual, setManual] = useState(false);
    const [result, setResult] = useState(null);
    const [busy, setBusy] = useState(true);
    const [failed, setFailed] = useState(false);
    const [retry, setRetry] = useState(0);
    const pending = useRef(null);
    const reportError = useRef(onError);
    useEffect(() => { reportError.current = onError; }, [onError]);
    useEffect(() => {
        const controller = new AbortController();
        pending.current = controller;
        async function readSaved() {
            try {
                const { backups } = await listDestinationBackups(access, component, null, controller.signal);
                if (!controller.signal.aborted)
                    setResult({ backups, destination: null });
            }
            catch (error) {
                if (controller.signal.aborted)
                    return;
                if (error instanceof BackupRequestError && error.message === 'backup_destination_invalid')
                    setManual(true);
                else {
                    setFailed(true);
                    reportError.current?.(error);
                }
            }
            finally {
                if (!controller.signal.aborted)
                    setBusy(false);
            }
        }
        void readSaved();
        return () => { controller.abort(); pending.current?.abort(); };
    }, [access, component, retry]);
    function update(fields) {
        setDraft(current => ({ ...current, ...fields }));
        setFailed(false);
        setResult(null);
        onChange(null);
    }
    async function find() {
        const destination = connection(draft);
        if (!destination || busy || disabled)
            return;
        const controller = new AbortController();
        pending.current = controller;
        setBusy(true);
        setFailed(false);
        setResult(null);
        onChange(null);
        try {
            const { backups } = await listDestinationBackups(access, component, destination, controller.signal);
            if (!controller.signal.aborted)
                setResult({ backups, destination });
        }
        catch (error) {
            if (!controller.signal.aborted) {
                setFailed(true);
                reportError.current?.(error);
            }
        }
        finally {
            if (!controller.signal.aborted)
                setBusy(false);
        }
    }
    const time = new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'medium' });
    const format = (backup) => {
        const date = backup.modified_at ? new Date(backup.modified_at) : null;
        return date && !Number.isNaN(date.valueOf()) ? time.format(date) : '';
    };
    const options = result?.backups.map(backup => ({ value: backup.filename, label: format(backup) })) ?? [];
    const counts = new Map();
    for (const option of options)
        counts.set(option.label, (counts.get(option.label) ?? 0) + 1);
    const items = options.map(({ value, label }) => {
        const filename = label && (counts.get(label) ?? 0) > 1 ? value : null;
        return { value, primary: label || value, filename, label: filename ? `${label} · ${filename}` : label || value };
    });
    const hasDates = options.some(option => option.label);
    const locked = disabled || busy;
    return <FieldGroup className="min-w-0 gap-3">
    {manual && <>
      <Field className="max-w-xs">
        <FieldLabel htmlFor={`${id}-protocol`}>{copy.protocol}</FieldLabel>
        <Select items={protocols} value={draft.kind} disabled={locked} onValueChange={kind => {
                if (kind)
                    update({ kind, port: ports[kind], fingerprint: '' });
            }}>
          <SelectTrigger id={`${id}-protocol`} className={`w-full ${touchTarget}`}><SelectValue /></SelectTrigger>
          <SelectContent>{Object.entries(protocols).map(([key, text]) => <SelectItem value={key} key={key} className={touchTarget}>{text}</SelectItem>)}</SelectContent>
        </Select>
      </Field>
      <FieldGroup className="grid min-w-0 gap-3 sm:grid-cols-[minmax(0,1fr)_6rem]">
        <StorageInput id={`${id}-host`} label={copy.host} disabled={locked} value={draft.host} autoCapitalize="none" spellCheck={false} onChange={event => update({ host: event.currentTarget.value })}/>
        <StorageInput id={`${id}-port`} label={copy.port} disabled={locked} value={draft.port} inputMode="numeric" onChange={event => update({ port: event.currentTarget.value })}/>
      </FieldGroup>
      <StorageInput id={`${id}-folder`} label={copy.folder} help={draft.kind === 'smb' ? copy.shareHelp : undefined} disabled={locked} value={draft.path} spellCheck={false} onChange={event => update({ path: event.currentTarget.value })}/>
      <FieldGroup className="grid min-w-0 gap-3 sm:grid-cols-2">
        <StorageInput id={`${id}-user`} label={copy.username} disabled={locked} value={draft.username} onChange={event => update({ username: event.currentTarget.value })}/>
        <StorageInput id={`${id}-credential`} label={copy.password} disabled={locked} value={draft.credential} type="password" autoComplete="off" onChange={event => update({ credential: event.currentTarget.value })}/>
      </FieldGroup>
      {draft.kind === 'sftp' && <StorageInput id={`${id}-host-fingerprint`} label={copy.fingerprint} disabled={locked} value={draft.fingerprint} autoCapitalize="none" spellCheck={false} onChange={event => update({ fingerprint: event.currentTarget.value })}/>}
      <Button type="button" className={`self-start ${touchTarget}`} variant="outline" onClick={() => void find()} disabled={locked || !connection(draft)}>
        {busy && <Spinner data-icon="inline-start"/>}{copy.find}
      </Button>
    </>}
    {busy && <FieldDescription role="status">{copy.loading}</FieldDescription>}
    {failed && <>
      <FieldError role="alert">{copy.failed}</FieldError>
      {!manual && <Button type="button" className={`self-start ${touchTarget}`} variant="outline" disabled={locked} onClick={() => {
                    setBusy(true);
                    setFailed(false);
                    setRetry(current => current + 1);
                }}>{copy.retry}</Button>}
    </>}
    {result && (items.length ? <Field className="min-w-0">
      <FieldLabel htmlFor={`${id}-remote`} className={hasDates ? undefined : 'sr-only'}>{hasDates ? copy.fileDate : copy.choose}</FieldLabel>
      <Select items={items} disabled={locked} value={value?.origin === 'network' ? value.backup.filename : null} onValueChange={filename => {
                const backup = result.backups.find(entry => entry.filename === filename);
                onChange(backup ? { origin: 'network', backup, destination: result.destination } : null);
            }}>
        <SelectTrigger id={`${id}-remote`} className={`w-full min-w-0 ${touchTarget}`}>
          <SelectValue className="min-w-0 truncate" placeholder={copy.choose}/>
        </SelectTrigger>
        <SelectContent>{items.map(item => <SelectItem key={item.value} value={item.value} className={`[&>:first-child]:min-w-0 [&>:first-child]:shrink ${touchTarget}`}>
          <span className="flex min-w-0 flex-col whitespace-normal wrap-anywhere">
            <span>{item.primary}</span>
            {item.filename && <span className="text-xs text-muted-foreground">{item.filename}</span>}
          </span>
        </SelectItem>)}</SelectContent>
      </Select>
    </Field> : <FieldDescription role="status">{copy.empty}</FieldDescription>)}
  </FieldGroup>;
}
