import { useEffect, useRef, useState } from 'react';
import { CheckIcon } from 'lucide-react';
import { BackupEquipmentRecovery } from "@/interface/access/components/backup-equipment-recovery.jsx";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from "@/components/ui/alert-dialog.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Progress } from "@/interface/access/components/ui/progress.jsx";
import { backupGet, backupRestore } from "@/lib/backup-api.ts";
import { AdminFacts } from "@/interface/access/review/admin-primitives.jsx";
import { ServerBackupAccess } from "@/interface/access/review/server-backup-access.jsx";
import { backupError, backupSettingsLabels } from "@/review/backup-settings-copy";
import { getBackupCopy } from "@/setup/backup-copy";
import { destinationRows as addressRows } from "@/interface/access/server-address";
export function SetupBackupApply({ selection, locale, copy, back }) {
    const labels = getBackupCopy(locale);
    const [destination, setDestination] = useState(null);
    const [fingerprint, setFingerprint] = useState('');
    const [job, setJob] = useState(null);
    const [confirmationOpen, setConfirmationOpen] = useState(false);
    const [error, setError] = useState('');
    const [starting, setStarting] = useState(false);
    const [resolvingEquipment, setResolvingEquipment] = useState(false);
    const [pollRevision, retry] = useState(0);
    const capability = useRef(undefined);
    const heading = useRef(null);
    const busy = starting || job?.state === 'running';
    const ready = destination?.accessId && destination.host
        && (!selection.server || /^[a-f0-9]{64}$/i.test(fingerprint.trim()));
    const description = selection.server ? labels.confirmBoth : labels.confirmGateway;
    const destinationRows = addressRows(backupSettingsLabels(locale), destination);
    const backupDate = new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' });
    destinationRows.push([labels.gatewayBackup, backupDate.format(new Date(selection.gateway.created_at))]);
    if (selection.server) {
        destinationRows.push([labels.serverBackup, backupDate.format(new Date(selection.server.created_at))]);
    }
    const jobId = job?.job_id;
    const state = job?.state;
    useEffect(() => { heading.current?.focus(); }, [state]);
    useEffect(() => {
        if (!jobId || state !== 'running')
            return;
        const controller = new AbortController();
        let timer;
        async function refresh() {
            try {
                const current = await backupGet('setup', `/restore/${encodeURIComponent(jobId)}`, controller.signal, capability.current);
                if (controller.signal.aborted)
                    return;
                capability.current = current.operation_access ?? capability.current;
                setJob({ ...current, operation_access: capability.current });
                setError(current.error ? backupError(new Error(current.error), 'setup', locale) : '');
                if (current.state === 'running')
                    timer = window.setTimeout(refresh, 1500);
            }
            catch {
                if (!controller.signal.aborted)
                    setError(labels.statusUnknown);
            }
        }
        timer = window.setTimeout(refresh, 1100);
        return () => { controller.abort(); window.clearTimeout(timer); };
    }, [jobId, labels.statusUnknown, locale, pollRevision, state]);
    async function apply() {
        setConfirmationOpen(false);
        setError('');
        setResolvingEquipment(false);
        if (!destination)
            return;
        setStarting(true);
        try {
            const current = await backupRestore('setup', '/apply', {
                gateway: selection.gateway.upload_id, server: selection.server?.upload_id ?? null,
                access_id: destination.accessId, backup_fingerprint: selection.server ? fingerprint.trim().toLowerCase() : null,
                server_host: destination.host,
            }, destination.restoreStatus);
            capability.current = current.operation_access;
            setJob(current);
            setError(current.error ? backupError(new Error(current.error), 'setup', locale) : '');
            setDestination(null);
        }
        catch (failure) {
            setError(backupError(failure, 'setup', locale));
        }
        finally {
            setStarting(false);
        }
    }
    if (job && (job.state === 'equipment_pending' || resolvingEquipment && job.state === 'running'))
        return <BackupEquipmentRecovery access="setup" job={job} locale={locale} statusError={job.state === 'running' ? error : undefined} onCheckStatus={job.state === 'running' && error ? () => {
                setError('');
                retry(value => value + 1);
            } : undefined} onUpdate={current => {
                capability.current = current.operation_access ?? capability.current;
                setResolvingEquipment(current.state === 'running');
                setJob(current);
                setError(current.error ? backupError(new Error(current.error), 'setup', locale) : '');
            }}/>;
    if (state === 'completed')
        return <Card className="mx-auto w-full max-w-md [--card-spacing:--spacing(6)]" aria-labelledby="setup-backup-ready">
    <CardHeader className="justify-items-center gap-3 text-center">
      <CheckIcon aria-hidden className="size-7 text-status-success"/>
      <CardTitle><h1 id="setup-backup-ready" ref={heading} tabIndex={-1} className="text-2xl font-semibold tracking-tight outline-none">{labels.restoreComplete}</h1></CardTitle>
      <CardDescription>{copy.flowReview.signInToGateway}</CardDescription>
    </CardHeader>
    <CardContent className="flex justify-center">
      <Button nativeButton={false} render={<a href="/login"/>}>{copy.flowReview.goToGateway}</Button>
    </CardContent>
  </Card>;
    return <Card aria-labelledby="setup-backup-confirm" className="min-w-0 [--card-spacing:--spacing(5)] sm:[--card-spacing:--spacing(8)]">
    <CardHeader>
      <CardTitle><h1 id="setup-backup-confirm" ref={heading} tabIndex={-1} className="text-2xl font-semibold tracking-tight outline-none">{labels.restoreTitle}</h1></CardTitle>
      <CardDescription>{description}</CardDescription>
    </CardHeader>
    <CardContent>
      <FieldGroup className="gap-5">
        {state === 'running' ? <div role="status" className="grid gap-2">
          <p id="setup-backup-progress" className="text-sm font-medium">{labels.restoring}</p>
          <Progress aria-labelledby="setup-backup-progress" value={null} className="[&[data-indeterminate]_[data-slot=progress-indicator]]:w-full [&[data-indeterminate]_[data-slot=progress-indicator]]:motion-safe:animate-pulse"/>
        </div> : <>
          <ServerBackupAccess key={state} access="setup" locale={locale} disabled={busy} onVerified={setDestination}
            restoreId="setup-backup-host" restoreHelp={selection.server ? labels.serverHostHelp : undefined}/>
          {selection.server && <Field>
            <FieldLabel htmlFor="setup-backup-fingerprint">{labels.backupFingerprint}</FieldLabel>
            <Input id="setup-backup-fingerprint" value={fingerprint} disabled={busy} spellCheck={false} maxLength={64} onChange={event => setFingerprint(event.currentTarget.value)} aria-describedby="setup-backup-fingerprint-help"/>
            <FieldDescription id="setup-backup-fingerprint-help">{labels.backupFingerprintHelp}</FieldDescription>
          </Field>}
        </>}
        {error && <FieldError role="alert">{error}</FieldError>}
      </FieldGroup>
    </CardContent>
    <CardFooter className="flex-wrap justify-end gap-2 py-4 sm:py-5">
      {state === 'running' ? error && <Button type="button" variant="outline" onClick={() => retry(value => value + 1)}>{labels.checkStatus}</Button> : <>
        <Button type="button" variant="outline" disabled={busy} onClick={back}>{copy.back}</Button>
        <AlertDialog open={confirmationOpen} onOpenChange={setConfirmationOpen}>
          <AlertDialogTrigger render={<Button type="button" disabled={!ready || busy || state === 'uncertain'} busy={starting}/>}>{labels.restore}</AlertDialogTrigger>
          <AlertDialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
            <AlertDialogHeader>
              <AlertDialogTitle>{labels.confirmTitle}</AlertDialogTitle>
              <AlertDialogDescription>
                {description}
                {selection.server && <span className="mt-2 block">{labels.confirmServer}</span>}
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AdminFacts rows={destinationRows}/>
            <AlertDialogFooter>
              <AlertDialogCancel>{labels.cancel}</AlertDialogCancel>
              <AlertDialogAction variant={selection.server ? 'destructive' : 'default'} disabled={busy} onClick={() => void apply()}>{labels.restore}</AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </>}
    </CardFooter>
  </Card>;
}
