import { TriangleAlertIcon } from 'lucide-react';
import { useServerRestore } from '@/interface/backup-restore';
import { BackupEquipmentRecovery } from "@/interface/access/components/backup-equipment-recovery.jsx";
import { BackupSource } from "@/interface/access/components/backup-source.jsx";
import { Alert, AlertAction, AlertDescription, AlertTitle } from "@/components/ui/alert.tsx";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from "@/components/ui/alert-dialog.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Progress, ProgressLabel } from "@/interface/access/components/ui/progress.jsx";
import { BackupRequestError } from "@/lib/backup-api.ts";
import { activeLocale, localizedDateFormat } from "@/lib/locale.ts";
import { AdminFacts } from "@/interface/access/review/admin-primitives.jsx";
import { backupError, copy, labels } from "@/review/backup-settings-copy";
import { ServerBackupAccess } from "@/interface/access/review/server-backup-access.jsx";
import { destinationRows } from "@/interface/access/server-address";
const dateFormat = localizedDateFormat({ dateStyle: 'medium', timeStyle: 'short' });
function displayDate(value) {
    const date = new Date(value);
    return Number.isNaN(date.valueOf()) ? value : dateFormat.format(date);
}
function BackupProgress({ children }) {
    return <div role="status"><Progress value={null}><ProgressLabel>{children}</ProgressLabel></Progress></div>;
}

export function ServerRestore({ server, onExpired }) {
    const access = 'local';
    const { prefix, source, upload, password, setPassword, checked, fingerprint, setFingerprint,
        serverHost, destination, setDestination, verificationVersion, operation, job, jobCompleted,
        jobRunning, resolvingEquipment, uncertain, locked, pollError, alertOpen, setAlertOpen,
        error, summary, completedSummary, canReview, inspect, restore, retry, update, loadedVersion,
        changeSource } = useServerRestore({ access, onExpired });
    const progressLabels = { upload: labels.uploading, inspect: labels.checking, restore: copy.restoring };
    if (job && (job.state === 'equipment_pending' || resolvingEquipment && jobRunning))
        return <BackupEquipmentRecovery access={access} job={job} locale={activeLocale}
            statusError={jobRunning && pollError ? labels.restoreStatusUnavailable : undefined}
            onCheckStatus={jobRunning && pollError ? retry : undefined} onExpired={onExpired} onUpdate={update}/>;
    return <>
    {jobCompleted ? <Alert ref={completedSummary} role="status" tabIndex={-1}>
      <AlertTitle>{copy.restoreComplete}</AlertTitle>
      {checked && <AdminFacts rows={[[labels.serverHost, serverHost.trim()], [labels.date, displayDate(checked.created_at)]]}/>}
    </Alert> : <>
      <form onSubmit={inspect}>
        <FieldGroup className="max-w-sm">
          <BackupSource id={prefix + '-file'} label={copy.serverBackup} fileAction={copy.chooseFile} access={access} component="server" locale={activeLocale} storageVersion={loadedVersion} value={source} disabled={locked} onError={value => {
                if (value instanceof BackupRequestError && value.status === 401) onExpired?.();
            }} onChange={changeSource}/>
          {upload?.encrypted && !checked && <Field>
            <FieldLabel htmlFor={prefix + '-password'}>{copy.filePassphrase}</FieldLabel>
            <Input id={prefix + '-password'} type="password" autoComplete="off" required value={password} disabled={operation !== null} onChange={event => setPassword(event.currentTarget.value)}/>
          </Field>}
          {!checked && <div><Button type="submit" variant="outline" disabled={operation !== null || !source || upload?.encrypted && !password}>{copy.checkBackup}</Button></div>}
        </FieldGroup>
      </form>
      {checked && <>
        <div ref={summary} tabIndex={-1} className="outline-none">
          <Alert role="status">
            <AlertTitle>{labels.copyChecked}</AlertTitle>
            <AlertDescription className="tabular-nums">{labels.components.server} · {displayDate(checked.created_at)} · {labels.version} {checked.version}</AlertDescription>
          </Alert>
        </div>
        <FieldGroup className="max-w-sm">
          <Field>
            <FieldLabel htmlFor={prefix + '-fingerprint'}>{labels.fingerprint}</FieldLabel>
            <Input id={prefix + '-fingerprint'} value={fingerprint} spellCheck={false} autoCapitalize="none" aria-describedby={prefix + '-fingerprint-help'} disabled={locked} onChange={event => setFingerprint(event.currentTarget.value)}/>
            <FieldDescription id={prefix + '-fingerprint-help'}>{labels.fingerprintInputHelp}</FieldDescription>
          </Field>
        </FieldGroup>
        <ServerBackupAccess access={access} server={destination ?? server} disabled={locked}
          restoreId={prefix + '-server-host'} restoreHelp={labels.serverHostHelp} onExpired={onExpired}
          verificationVersion={verificationVersion} onVerified={setDestination}/>
        <div className="flex justify-end">
          <AlertDialog open={alertOpen} onOpenChange={setAlertOpen}>
            <AlertDialogTrigger disabled={locked || !canReview} render={<Button type="button" variant="outline"/>}>{labels.review}</AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader><AlertDialogTitle>{copy.confirmTitle}</AlertDialogTitle><AlertDialogDescription>{copy.confirmServer}</AlertDialogDescription></AlertDialogHeader>
              <AdminFacts rows={destinationRows(labels, destination)}/>
              <AlertDialogFooter><AlertDialogCancel>{copy.cancel}</AlertDialogCancel><AlertDialogAction variant="destructive" onClick={() => { void restore(); }}>{copy.restoreServer}</AlertDialogAction></AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </div>
      </>}
      {operation && <BackupProgress>{progressLabels[operation]}</BackupProgress>}
      {jobRunning && !pollError && <BackupProgress>{copy.restoring}</BackupProgress>}
      {jobRunning && pollError && <Alert variant="destructive"><TriangleAlertIcon /><AlertTitle>{labels.restoreStatusUnavailable}</AlertTitle><AlertAction><Button type="button" variant="outline" size="sm" onClick={retry}>{labels.retry}</Button></AlertAction></Alert>}
      {uncertain && <Alert role="alert" variant="destructive"><TriangleAlertIcon /><AlertTitle>{labels.restoreUncertain}</AlertTitle></Alert>}
      {job?.state === 'failed' && <FieldError role="alert">{backupError(new Error(job.error ?? ''), access)}</FieldError>}
    </>}
    {error && <FieldError role="alert">{error}</FieldError>}
  </>;
}
