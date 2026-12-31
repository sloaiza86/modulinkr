import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import {
  backupGet, backupPost, backupRestore, BackupRequestError, restoreJobStates, uploadBackupSource,
  type BackupSourceValue, type BackupUpload, type CheckedBackup, type RestoreJob, type RestoreStatusAccess,
} from '@/lib/backup-api'
import { backupError, labels } from '@/review/backup-settings-copy'
import type { serverDestination } from './access/server-address'

type BackupDestination = ReturnType<typeof serverDestination> & {
  accessId: string
  restoreStatus: RestoreStatusAccess
  mode: 'native' | 'compose'
}

export const backupId = /^[0-9a-f]{32}$/
export const fingerprintFormat = /^[0-9a-f]{64}$/i

export function useServerRestore({ storageVersion, inline = false, onBusy, beforeRestore, access = 'session', onExpired }: {
  access?: 'session' | 'local'; onExpired?: () => void
  inline?: boolean; onBusy?: (busy: boolean) => void; beforeRestore?: () => Promise<void>
  storageVersion?: number
}) {
  const prefix = useId()
  const [source, setSource] = useState<BackupSourceValue | null>(null)
  const [loadedVersion, setLoadedVersion] = useState(storageVersion)
  const [upload, setUpload] = useState<BackupUpload | null>(null)
  const [password, setPassword] = useState('')
  const [checked, setChecked] = useState<CheckedBackup | null>(null)
  const [fingerprint, setFingerprint] = useState('')
  const [destination, setDestination] = useState<BackupDestination | null>(null)
  const serverHost = destination?.host ?? ''
  const [verificationVersion, setVerificationVersion] = useState(0)
  const [operation, setOperation] = useState<'upload' | 'inspect' | 'restore' | null>(null)
  const [job, setJob] = useState<RestoreJob | null>(null)
  const [resolvingEquipment, setResolvingEquipment] = useState(false)
  const [launchUnconfirmed, setLaunchUnconfirmed] = useState(false)
  const [pollAttempt, setPollAttempt] = useState(0)
  const [pollError, setPollError] = useState(false)
  const [alertOpen, setAlertOpen] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef(false)
  const summary = useRef<HTMLDivElement>(null)
  const completedSummary = useRef<HTMLDivElement>(null)
  const jobId = job?.job_id
  const jobRunning = job?.state === 'running'
  const jobCompleted = job?.state === 'completed'
  const operationAccess = job?.operation_access
  const uncertain = launchUnconfirmed || job?.state === 'uncertain'
  const locked = operation !== null || jobRunning || uncertain
  // Una copia abierta se conserva durante la verificación y la restauración en curso.
  if (!locked && !job && !upload && loadedVersion !== storageVersion) {
    setLoadedVersion(storageVersion)
    if (source?.origin === 'network') setSource(null)
  }
  const canReview = Boolean(destination?.accessId && serverHost.trim() && fingerprintFormat.test(fingerprint.trim()))

  useEffect(() => {
    onBusy?.(operation !== null || jobRunning && !pollError)
    return () => onBusy?.(false)
  }, [operation, jobRunning, pollError, onBusy])
  useEffect(() => {
    if (!inline || !alertOpen) return
    const timeout = window.setTimeout(() => setAlertOpen(false), 90000)
    return () => window.clearTimeout(timeout)
  }, [inline, alertOpen])
  useEffect(() => { if (checked) summary.current?.focus() }, [checked])
  useEffect(() => { if (jobCompleted) completedSummary.current?.focus() }, [jobCompleted])
  useEffect(() => {
    if (!jobId || !jobRunning) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    const read = async () => {
      try {
        const result = await backupGet<RestoreJob>(access, '/restore/' + jobId, controller.signal, operationAccess)
        if (controller.signal.aborted) return
        if (result.job_id !== jobId || !restoreJobStates.includes(result.state)) throw new Error()
        if (result.state === 'running') timer = setTimeout(read, 1500)
        else setJob({ ...result, operation_access: result.operation_access ?? operationAccess })
      } catch {
        if (!controller.signal.aborted) setPollError(true)
      }
    }
    timer = setTimeout(read, 750)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [access, jobId, jobRunning, operationAccess, pollAttempt])

  function reportError(value: unknown) {
    if (access === 'local' && value instanceof BackupRequestError && value.status === 401) {
      onExpired?.()
      return
    }
    if (value instanceof BackupRequestError && value.message === 'backup_unknown') {
      setUpload(null)
      setPassword('')
      setChecked(null)
    }
    setError(backupError(value, access))
  }

  async function inspect(event: FormEvent) {
    event.preventDefault()
    if (locked || pending.current || !source) return
    pending.current = true
    setError('')
    try {
      let uploaded = upload
      if (!uploaded) {
        setOperation('upload')
        uploaded = await uploadBackupSource(access, 'server', source)
        if (!backupId.test(uploaded.upload_id) || typeof uploaded.encrypted !== 'boolean') throw new Error()
        setUpload(uploaded)
      }
      if (uploaded.encrypted && !password) return
      setOperation('inspect')
      const result = await backupPost<CheckedBackup>(access, '/inspect', {
        upload_id: uploaded.upload_id, component: 'server', passphrase: uploaded.encrypted ? password : null,
      })
      if (result.upload_id !== uploaded.upload_id || result.component !== 'server' ||
          typeof result.version !== 'string' || typeof result.created_at !== 'string') throw new Error()
      setPassword('')
      setChecked(result)
    } catch (value) {
      reportError(value)
    } finally {
      pending.current = false
      setOperation(null)
    }
  }

  async function restore() {
    if (pending.current || !checked || !destination || !canReview || !alertOpen || locked) return
    pending.current = true
    setAlertOpen(false)
    setOperation('restore')
    setError('')
    setResolvingEquipment(false)
    try {
      if (beforeRestore) {
        try { await beforeRestore() }
        catch { setError(labels.sessionExpired); return }
      }
      const result = await backupRestore(access, '/restore', {
        upload_id: checked.upload_id, component: 'server', access_id: destination.accessId,
        backup_fingerprint: fingerprint.trim().toLowerCase(), server_host: serverHost.trim(),
      }, destination.restoreStatus)
      setPassword('')
      setPollError(false)
      setJob(result)
    } catch (value) {
      if (value instanceof BackupRequestError && value.status >= 400 && value.status < 500) reportError(value)
      else setLaunchUnconfirmed(true)
    } finally {
      setDestination(current => current && { ...current, accessId: '' })
      setVerificationVersion(value => value + 1)
      pending.current = false
      setOperation(null)
    }
  }

  function changeSource(value: BackupSourceValue | null) {
    if (pending.current || locked) return
    setSource(value)
    setUpload(null)
    setPassword('')
    setChecked(null)
    setError('')
    setJob(null)
    setFingerprint('')
    setDestination(null)
    setAlertOpen(false)
  }

  function retry() {
    setPollError(false)
    setPollAttempt(attempt => attempt + 1)
  }

  function update(current: RestoreJob) {
    setPollError(false)
    setResolvingEquipment(current.state === 'running')
    setJob(current)
  }

  function changePassword(value: string) {
    setPassword(value)
    setChecked(null)
    setError('')
  }

  return {
    prefix, source, changeSource, upload, password, setPassword: changePassword, checked, fingerprint, setFingerprint,
    serverHost, destination, setDestination, verificationVersion, operation, job,
    jobCompleted, jobRunning, resolvingEquipment, uncertain, locked, pollError, alertOpen, setAlertOpen,
    error, summary, completedSummary, canReview, inspect, restore, retry, update, loadedVersion,
  }
}
