import { useEffect, useId, useRef, useState } from 'react';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from "@/components/ui/alert-dialog.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { FieldError } from "@/components/ui/field.tsx";
import { backupResolveEquipment, BackupRequestError } from "@/lib/backup-api.ts";
import { backupError } from "@/review/backup-settings-copy";
import { getBackupCopy } from "@/setup/backup-copy";
export function BackupEquipmentRecovery({ access, job, locale, onUpdate, onExpired, statusError, onCheckStatus = false, inline = false }) {
    const labels = getBackupCopy(locale);
    const titleId = useId();
    const heading = useRef(null);
    const pending = useRef(false);
    const [busy, setBusy] = useState(false);
    const [resolution, setResolution] = useState(null);
    const [open, setOpen] = useState(false);
    const [requestError, setRequestError] = useState('');
    const waiting = job.state === 'running';
    const resolving = busy || (waiting && !onCheckStatus);
    const error = statusError || requestError || (job.error ? backupError(new Error(job.error), access, locale) : '');
    const Heading = access === 'setup' ? 'h1' : 'h2';
    useEffect(() => { if (!busy)
        heading.current?.focus(); }, [busy]);
    async function resolve(method) {
        if (pending.current || waiting)
            return;
        pending.current = true;
        setOpen(false);
        setResolution(method);
        setBusy(true);
        setRequestError('');
        try {
            const current = await backupResolveEquipment(access, job, method);
            if (current.job_id !== job.job_id || !['equipment_pending', 'running', 'completed', 'uncertain'].includes(current.state)) {
                throw new Error(current.error);
            }
            onUpdate({ ...current, operation_access: current.operation_access ?? job.operation_access });
        }
        catch (failure) {
            if (failure instanceof BackupRequestError && failure.status === 401 && access === 'local')
                onExpired?.();
            setRequestError(backupError(failure, access, locale));
        }
        finally {
            pending.current = false;
            setBusy(false);
        }
    }
    return <Card className="mx-auto w-full max-w-md [--card-spacing:--spacing(6)]" aria-labelledby={titleId}>
    <CardHeader className="justify-items-center gap-3 text-center">
      <CardTitle><Heading id={titleId} ref={heading} tabIndex={-1} className="text-2xl font-semibold tracking-tight outline-none">
        {labels.equipmentRecoveryTitle}
      </Heading></CardTitle>
      <CardDescription>{labels.equipmentRecoveryDescription}</CardDescription>
    </CardHeader>
    <CardContent className="flex flex-col gap-3">
      <div className="flex flex-wrap justify-center gap-2" aria-busy={resolving}>
        {onCheckStatus ? <Button type="button" onClick={onCheckStatus}>{labels.checkStatus}</Button>
            : <Button type="button" disabled={busy || waiting} busy={resolving && resolution === 'verify_registry'} onClick={() => void resolve('verify_registry')}>{labels.verifyEquipmentRegistry}</Button>}
        {inline ? open ? <div role="group" className="flex flex-col gap-3">
          <h4 className="font-semibold">{labels.confirmEquipmentReenrollment}</h4>
          <p>{labels.equipmentReenrollmentDescription}</p>
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" disabled={busy} variant="outline" onClick={() => setOpen(false)}>{labels.cancel}</Button>
            <Button type="button" variant="destructive" disabled={busy || waiting} onClick={() => { setOpen(false); void resolve('reenroll'); }}>
              {labels.confirmReenrollEquipment}
            </Button>
          </div>
        </div> : <Button type="button" disabled={busy || waiting} variant="outline" busy={resolving && resolution === 'reenroll'} onClick={() => setOpen(true)}>{labels.reenrollEquipment}</Button>
            : <AlertDialog open={open} onOpenChange={setOpen}>
          <AlertDialogTrigger disabled={busy || waiting} render={<Button type="button" variant="outline" busy={resolving && resolution === 'reenroll'}/>}>{labels.reenrollEquipment}</AlertDialogTrigger>
          <AlertDialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
            <AlertDialogHeader>
              <AlertDialogTitle>{labels.confirmEquipmentReenrollment}</AlertDialogTitle>
              <AlertDialogDescription>{labels.equipmentReenrollmentDescription}</AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>{labels.cancel}</AlertDialogCancel>
              <AlertDialogAction type="button" disabled={busy} onClick={() => void resolve('reenroll')}>
                {labels.confirmReenrollEquipment}
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>}
      </div>
      {!busy && error && <FieldError role="alert" className="text-center">{error}</FieldError>}
    </CardContent>
  </Card>;
}
