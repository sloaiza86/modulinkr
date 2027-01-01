import atom from '@/locales/atom-usb.catalog'
import { useRef, useState } from 'react'
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { toast } from '@/components/ui/toast-manager'
import { changeActivation, newActivationId, type ActivationTarget } from '@/lib/node-activation'
import { nodeBackupCopy } from '@/lib/node-backup'
import admin from './admin-copy.catalog'

const copy = nodeBackupCopy.activation

export function NodeActivation({ target, onChange, disabled = false }: { target: ActivationTarget; onChange: () => void; disabled?: boolean }) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const operation = useRef<string | null>(null)
  const action = target.active ? copy.enable : copy.disable
  const submit = async () => {
    if (busy || disabled) return
    setBusy(true)
    setFailed(false)
    try {
      operation.current ??= newActivationId()
      await changeActivation(target, operation.current)
      setOpen(false)
      toast.add({ type: 'success', title: target.active ? copy.started : copy.stopped, timeout: 6000 })
      onChange()
    } catch {
      setFailed(true)
    } finally { setBusy(false) }
  }
  if (target.blocked) return <p className="text-muted-foreground text-sm" role="status">{copy.inUse}</p>
  return <AlertDialog open={open} onOpenChange={value => { if (!busy) setOpen(value) }}>
    <AlertDialogTrigger disabled={disabled} render={<Button variant="outline" />}>{target.operation_id ? copy.resume : action}</AlertDialogTrigger>
    <AlertDialogContent className="w-[calc(100%-2rem)]">
      <AlertDialogHeader>
        <AlertDialogTitle>{action}</AlertDialogTitle>
        <AlertDialogDescription className="wrap-anywhere">
          <strong className="text-foreground block">{target.label}
            <span className="block font-normal">{admin.node.nodeLabel.replace('{number}', String(target.node_id))} · {atom.deviceUid.replace('{uid}', target.device_uid)}</span>
          </strong>
          {target.active ? copy.startDetail : copy.stopDetail}
        </AlertDialogDescription>
      </AlertDialogHeader>
      {failed && <p role="alert" className="text-sm text-destructive">{copy.checkFailed}</p>}
      <AlertDialogFooter>
        <AlertDialogCancel disabled={busy}>{admin.actions.cancel}</AlertDialogCancel>
        <AlertDialogAction className="max-md:min-h-11" disabled={busy || disabled} onClick={submit}>
          {busy && <Spinner data-icon="inline-start" />}{action}
        </AlertDialogAction>
      </AlertDialogFooter>
    </AlertDialogContent>
  </AlertDialog>
}
