import { accessSession, identityCsrf } from '@/lib/login-api'

export type BackupComponent = 'gateway' | 'server'
export type BackupServer = { host: string; address: string; mode: 'native' | 'compose' | null; source_available: boolean }
export type BackupRecord = { backup_id: string; component: BackupComponent; created_at: string; size_bytes: number; encrypted: boolean; backup_fingerprint?: string }
export type BackupUpload = { upload_id: string; encrypted: boolean }
export type CheckedBackup = { upload_id: string; component: BackupComponent; created_at: string; version: string }
export type BackupAccess = 'session' | 'local' | 'setup'
export type BackupStorageConnection = {
  host: string; port?: number; path: string; username: string; credential: string
} & ({ kind: 'sftp'; host_fingerprint: string } | { kind: 'ftps' | 'smb'; host_fingerprint?: never })
export type DestinationBackup = { filename: string; size_bytes: number; modified_at: string | null }
export type BackupSourceValue = { origin: 'file'; file: File } | {
  origin: 'network'; backup: DestinationBackup; destination: BackupStorageConnection | null
}
export const restoreJobStates = ['running', 'completed', 'failed', 'uncertain', 'equipment_pending'] as const
export type EquipmentRecoveryMethod = 'verify_registry' | 'reenroll'
export type RestoreJob = {
  state: typeof restoreJobStates[number]; job_id: string; error?: string; operation_access?: string
  equipment_confirmation_id?: string; equipment_attempt_id?: string; equipment_attempt_method?: EquipmentRecoveryMethod
}
export type RestoreStatusAccess = { job_id: string; operation_access: string }

export function isRestoreStatusAccess(value: unknown): value is RestoreStatusAccess {
  if (!value || typeof value !== 'object') return false
  const { job_id, operation_access } = value as Partial<RestoreStatusAccess>
  return typeof job_id === 'string' && /^[a-f0-9]{32}$/.test(job_id) &&
    typeof operation_access === 'string' && /^[A-Za-z0-9_-]{43}$/.test(operation_access)
}

export class BackupRequestError extends Error {
  readonly status: number
  constructor(code: string, status: number) {
    super(code)
    this.status = status
  }
}

const restoreStatusAfterRejection = new Set([
  'setup_ssh_check_required', 'backup_restore_running', 'backup_restore_not_pending',
  'backup_session_expired', 'setup_closed',
])

export const backupList = '/api/backups'
const backupPaths: Record<BackupAccess, string> = {
  session: backupList, local: '/api/server-recovery', setup: '/api/setup/backups',
}
export const backupDownload = (id: string) => `${backupList}/${encodeURIComponent(id)}/download`

async function request<T>(access: BackupAccess, path: string, options: RequestInit): Promise<T> {
  const response = await fetch(backupPaths[access] + path, {
    credentials: 'same-origin', cache: 'no-store', redirect: 'error', ...options,
  })
  const result = await response.json().catch(() => null)
  if (!response.ok || result === null) {
    const code = typeof result?.detail === 'string' ? result.detail : result?.error?.code
    throw new BackupRequestError(typeof code === 'string' ? code : 'backup_request_failed', response.status)
  }
  return result as T
}

export function backupGet<T>(access: BackupAccess, path: string, signal: AbortSignal, operationAccess?: string): Promise<T> {
  return request<T>(access, path, {
    signal: AbortSignal.any([signal, AbortSignal.timeout(20_000)]),
    headers: operationAccess ? { 'X-Modulinkr-Backup-Operation': operationAccess } : undefined,
  })
}

export async function backupPost<T>(access: BackupAccess, path: string, body: File | object,
                                    timeout = 900_000, requestHeaders?: HeadersInit, signal?: AbortSignal): Promise<T> {
  const file = body instanceof File
  const headers = new Headers(requestHeaders)
  headers.set('Content-Type', file ? 'application/octet-stream' : 'application/json')
  if (access === 'session') {
    await accessSession()
    headers.set('X-Modulinkr-CSRF', identityCsrf())
  }
  const deadline = AbortSignal.timeout(timeout)
  return request<T>(access, path, {
    method: 'POST', headers, body: file ? body : JSON.stringify(body),
    signal: signal ? AbortSignal.any([signal, deadline]) : deadline,
  })
}

export function listDestinationBackups(access: BackupAccess, component: BackupComponent,
                                       destination: BackupStorageConnection | null, signal?: AbortSignal) {
  return backupPost<{ backups: DestinationBackup[] }>(access, '/destinations/backups', { component, destination },
    undefined, undefined, signal)
}

export function importDestinationBackup(access: BackupAccess, component: BackupComponent,
                                       destination: BackupStorageConnection | null, filename: string, signal?: AbortSignal) {
  return backupPost<BackupUpload>(access, '/destinations/import', { component, destination, filename },
    undefined, undefined, signal)
}

export function uploadBackupSource(access: BackupAccess, component: BackupComponent, source: BackupSourceValue) {
  return source.origin === 'file' ? backupPost<BackupUpload>(access, '/uploads', source.file)
    : importDestinationBackup(access, component, source.destination, source.backup.filename)
}

async function postTrackedRestore(access: BackupAccess, path: string, body: object, receipt: RestoreStatusAccess,
                                  equipment?: { confirmation: string; method: EquipmentRecoveryMethod }): Promise<RestoreJob> {
  function tracked(job: RestoreJob): RestoreJob {
    if (job.job_id !== receipt.job_id || !restoreJobStates.includes(job.state)) throw new Error('backup_request_failed')
    if (equipment && (job.equipment_attempt_id !== equipment.confirmation || job.equipment_attempt_method !== equipment.method)) {
      throw new Error('backup_request_failed')
    }
    return { ...job, operation_access: receipt.operation_access }
  }

  const headers = equipment ? { 'X-Modulinkr-Backup-Confirmation': equipment.confirmation } : undefined
  try {
    return tracked(await backupPost<RestoreJob>(access, path, body, 20_000, headers))
  } catch (failure) {
    // El navegador puede reenviar un POST tras un 408 y recibir el rechazo de la autorización ya consumida.
    if (failure instanceof BackupRequestError && failure.status >= 400 && failure.status < 500 &&
        ![408, 499].includes(failure.status) && !restoreStatusAfterRejection.has(failure.message)) throw failure
    const deadline = AbortSignal.timeout(8_000)
    for (const delay of [0, 250, 750]) {
      if (delay) await new Promise(resolve => setTimeout(resolve, delay))
      if (deadline.aborted) break
      try {
        return tracked(await backupGet<RestoreJob>(access, `/restore/${receipt.job_id}`, deadline, receipt.operation_access))
      } catch {
        // La consulta puede adelantarse a la publicación del recibo. Se vuelve a leer sin repetir la restauración.
      }
    }
    throw failure
  }
}

export function backupRestore(access: BackupAccess, path: '/restore' | '/apply', body: object,
                              receipt: RestoreStatusAccess): Promise<RestoreJob> {
  return postTrackedRestore(access, path, body, receipt)
}

export function backupResolveEquipment(access: BackupAccess, job: RestoreJob, method: EquipmentRecoveryMethod): Promise<RestoreJob> {
  const path = `/restore/${encodeURIComponent(job.job_id)}/equipment`
  const confirmation = job.equipment_confirmation_id
  if (!confirmation || !/^[a-f0-9]{32}$/.test(confirmation)) return backupPost(access, path, { method })
  if (!isRestoreStatusAccess(job)) return backupPost(access, path, { method }, 20_000,
    { 'X-Modulinkr-Backup-Confirmation': confirmation })
  return postTrackedRestore(access, path, { method }, job, { confirmation, method })
}
