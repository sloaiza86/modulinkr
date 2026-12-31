import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from '@/interface/controls/components/ui/dialog.jsx'
import { localizedDateFormat } from '@/lib/locale'
import { accessSession, identityCsrf } from '@/lib/login-api'
import { gatewayPost } from '@/lib/workspace-api'
import { operationUuid } from '@/lib/operation-uuid'
import { versionWithoutBuild } from '@/lib/firmware-version'
import { DateField, TimeField } from './ScheduleFields';
import admin from '@/review/admin-copy.catalog'
import copy from '@/review/updates-copy.catalog'
import { scheduledMinute, schedulePending } from '@/lib/update-schedule'

const format = localizedDateFormat({ dateStyle: 'medium', timeStyle: 'short' })
const zone = Intl.DateTimeFormat().resolvedOptions().timeZone
const describe = (item) => copy.targets[item.component] + ' · ' + versionWithoutBuild(item.version)


export function ScheduleAction({ item, cancel, disabled, refresh, onSaved }) {
  const [open, setOpen] = useState(false)
  const [date, setDate] = useState('')
  const [time, setTime] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [requestId, setRequestId] = useState('')
  const label = cancel ? copy.cancelSchedule : copy.schedule
  const submit = async () => {
    if (busy || disabled) return
    const scheduled_at = cancel?.scheduled_at ?? scheduledMinute(date, time, Date.now())
    if (!scheduled_at) { setError(copy.futureRequired); return }
    setBusy(true)
    setError('')
    const operation_id = cancel?.operation_id ?? (requestId || operationUuid().replaceAll('-', ''))
    setRequestId(operation_id)
    try {
      await accessSession()
      const response = await gatewayPost('/api/updates/schedules', {
        action: cancel ? 'cancel' : 'reserve', component: item.component, sha256: item.sha256, operation_id, scheduled_at,
      }, { 'X-Modulinkr-CSRF': identityCsrf() })
      const saved = response.schedule
      if (saved?.operation_id !== operation_id || saved.component !== item.component || saved.sha256 !== item.sha256 ||
          saved.scheduled_at !== scheduled_at || saved.state !== (cancel ? 'cancelled' : 'scheduled')) {
        throw new Error('schedule_unconfirmed')
      }
      setOpen(false)
      onSaved?.()
    } catch { setError(copy.scheduleFailed) }
    finally { setBusy(false); refresh() }
  }
  return <Dialog open={open} onOpenChange={(value, event) => {
    if (busy) { event.cancel(); return }
    if (value) { setError(''); setDate(''); setTime(''); setRequestId('') }
    setOpen(value)
  }}>
    <DialogTrigger render={<Button className="action43" disabled={disabled} variant="outline" />}>{label}</DialogTrigger>
    <DialogContent showCloseButton={!busy} className="health45-dialog schedule45 max-h-[calc(100dvh-2rem)] overflow-auto">
      <DialogHeader>
        <DialogTitle className="pe-8 wrap-anywhere">{label} · {describe(item)}</DialogTitle>
        <DialogDescription>{cancel ? format.format(cancel.scheduled_at * 1000) + ' · ' + zone :
          item.component === 'server' ? copy.serverImpact : copy.gatewayImpact}</DialogDescription>
      </DialogHeader>
      {!cancel && <fieldset className="grid min-w-0 gap-4 sm:grid-cols-2" disabled={busy}>
        <DateField id="schedule-date" label={copy.scheduleDate} value={date} onChange={value => { setDate(value); setError(''); setRequestId('') }} />
        <TimeField id="schedule-time" label={copy.localTime + ' · ' + zone} value={time} onChange={value => { setTime(value); setError(''); setRequestId('') }} />
      </fieldset>}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <DialogFooter className="flex-wrap">
        <Button className="action43" variant="outline" disabled={busy} onClick={() => setOpen(false)}>{cancel ? copy.close : admin.actions.cancel}</Button>
        <Button className="action43" busy={busy} disabled={disabled || !cancel && (!date || !time)} onClick={submit}>
          {busy ? cancel ? copy.cancelling : copy.reserving : cancel ? copy.cancelSchedule : copy.confirmSchedule}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
}

export function ScheduleStatus({ schedule, manage, disabled, refresh }) {
  return <div className="flex flex-wrap items-center justify-between gap-3">
    <div role="status">
      <p className="font-medium">{describe(schedule)} · {copy[schedule.state]}</p>
      <p className="text-muted-foreground text-sm">{format.format(schedule.scheduled_at * 1000)} · {zone}</p>
    </div>
    {manage && schedulePending(schedule) && schedule.state === 'scheduled' &&
      <ScheduleAction item={schedule} cancel={schedule} disabled={disabled} refresh={refresh} />}
  </div>
}
