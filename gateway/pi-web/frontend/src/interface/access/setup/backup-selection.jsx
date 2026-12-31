import { useEffect, useRef, useState } from 'react';
import { BackupSource } from "@/interface/access/components/backup-source.jsx";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/interface/access/components/ui/select.jsx";
import { Spinner } from "@/components/ui/spinner";
import { backupPost, uploadBackupSource } from "@/lib/backup-api.ts";
import { getBackupCopy } from "@/setup/backup-copy";
function BackupFile({ component, labels, locale, disabled, selected, onChange, onBusy }) {
    const [source, setSource] = useState(null);
    const [upload, setUpload] = useState(null);
    const [passphrase, setPassphrase] = useState('');
    const [error, setError] = useState('');
    const [working, setWorking] = useState(false);
    const fieldId = `setup-backup-${component}`;
    const busy = disabled || working;
    async function check() {
        if (!source)
            return;
        if (upload?.encrypted && !passphrase)
            return;
        setError('');
        setWorking(true);
        onBusy(true);
        try {
            let current = upload;
            if (!current) {
                current = await uploadBackupSource('setup', component, source);
                setUpload(current);
                if (current.encrypted)
                    return;
            }
            const result = await backupPost('setup', '/inspect', {
                upload_id: current.upload_id, component, passphrase: current.encrypted ? passphrase : null,
            });
            setPassphrase('');
            onChange(result);
        }
        catch (failure) {
            if (failure instanceof Error && failure.message === 'backup_unknown') {
                setUpload(null);
                setPassphrase('');
            }
            setError(failure instanceof Error ? failure.message : '');
        }
        finally {
            setWorking(false);
            onBusy(false);
        }
    }
    return <FieldGroup className="gap-2">
    <BackupSource id={fieldId} label={component === 'gateway' ? labels.gatewayBackup : labels.serverBackup} fileAction={labels.chooseFile} access="setup" component={component} locale={locale} value={source} disabled={busy} onChange={value => { setSource(value); setUpload(null); setPassphrase(''); setError(''); onChange(null); }}/>
    {upload?.encrypted && !selected && <Field>
      <FieldLabel htmlFor={`${fieldId}-passphrase`}>{labels.filePassphrase}</FieldLabel>
      <Input id={`${fieldId}-passphrase`} type="password" autoComplete="off" disabled={busy} value={passphrase} onChange={event => { setPassphrase(event.target.value); setError(''); }}/>
    </Field>}
    {selected ? <FieldDescription role="status">{labels.checkedBackup} · <time dateTime={selected.created_at}>{new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(selected.created_at))}</time></FieldDescription> : source && <Button className="justify-self-start self-start" type="button" variant="outline" disabled={busy || (Boolean(upload?.encrypted) && !passphrase)} onClick={() => void check()}>
      {working && <Spinner data-icon="inline-start"/>}{labels.checkBackup}
    </Button>}
    {error && <FieldError role="alert">{labels.errors[error] ?? labels.unknownError}</FieldError>}
  </FieldGroup>;
}
export function BackupSelection({ copy, locale, back, next }) {
    const labels = getBackupCopy(locale);
    const [scope, setScope] = useState('gateway');
    const [gateway, setGateway] = useState(null);
    const [server, setServer] = useState(null);
    const [busyComponent, setBusyComponent] = useState(null);
    const heading = useRef(null);
    const scopes = { gateway: labels.gatewayOnly, both: labels.gatewayAndServer };
    const ready = gateway && (scope === 'gateway' || server);
    useEffect(() => { heading.current?.focus(); }, []);
    return <Card aria-labelledby="setup-backup-title" className="min-w-0 [--card-spacing:--spacing(5)] sm:[--card-spacing:--spacing(8)]">
    <CardHeader>
      <CardTitle><h1 id="setup-backup-title" ref={heading} tabIndex={-1} className="text-2xl font-semibold tracking-tight outline-none">{labels.restoreTitle}</h1></CardTitle>
    </CardHeader>
    <CardContent>
      <FieldGroup className="gap-5">
        <Field>
          <FieldLabel htmlFor="setup-backup-scope">{labels.chooseScope}</FieldLabel>
          <Select items={scopes} value={scope} disabled={Boolean(busyComponent)} onValueChange={value => {
            if (value) {
                setScope(value);
                setServer(null);
            }
        }}>
            <SelectTrigger id="setup-backup-scope" className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent align="start" alignItemWithTrigger={false}>
              <SelectGroup>{Object.entries(scopes).map(([key, label]) => <SelectItem key={key} value={key}>{label}</SelectItem>)}</SelectGroup>
            </SelectContent>
          </Select>
        </Field>
        <BackupFile component="gateway" selected={gateway} onChange={setGateway} labels={labels} locale={locale} disabled={busyComponent === 'server'} onBusy={value => setBusyComponent(value ? 'gateway' : null)}/>
        {scope === 'both' && <BackupFile component="server" selected={server} onChange={setServer} labels={labels} locale={locale} disabled={busyComponent === 'gateway'} onBusy={value => setBusyComponent(value ? 'server' : null)}/>}
      </FieldGroup>
    </CardContent>
    <CardFooter className="flex-wrap justify-end gap-2 py-4 sm:py-5">
      <Button type="button" variant="outline" disabled={Boolean(busyComponent)} onClick={back}>{copy.back}</Button>
      <Button type="button" disabled={!ready || Boolean(busyComponent)} onClick={() => { if (gateway)
        next({ gateway, server: scope === 'both' ? server : null }); }}>{copy.continue}</Button>
    </CardFooter>
  </Card>;
}
