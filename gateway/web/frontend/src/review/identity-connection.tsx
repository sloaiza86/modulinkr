import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { accessSession, identityCsrf } from '@/lib/login-api'
import { toast } from '@/components/ui/toast-manager'
import type { AccessPolicy, PreviewAccount, PreviewProfile } from './users-preview-model'
import copy from './users-copy.catalog.ts'

export type IdentitySnapshot = {revision: number; actorId: string; accounts: PreviewAccount[]; profiles: PreviewProfile[]; policy: AccessPolicy; canManage: boolean; permissions: string[]; pendingAccountCleanup?: number; createdAccountId?: string; creationPending?: boolean; lockedPermissions?: string[]}
type Mutation = (operation: string, data: unknown, subject?: string, requestId?: string, onError?: (message: string) => void) => Promise<IdentitySnapshot | undefined>
type Connection = {snapshot: IdentitySnapshot | null; busy: boolean; loading: boolean; error: string; reload: () => Promise<void>; mutate: Mutation}
export const IdentityConnection = createContext<Connection | null>(null)
export const useIdentityConnection = () => useContext(IdentityConnection)

export function identityError(code: string): string {
  if (code === 'user_initial_administrator') return copy.deletion.initial
  if (code === 'user_self_delete_forbidden') return copy.deletion.self
  if (code === 'user_deletion_unavailable') return copy.deletion.unavailable
  if (code === 'user_request_conflict') return copy.apiErrors.user_revision_conflict
  return (copy.apiErrors as Record<string, string>)[code] ?? copy.apiErrors.user_request_failed
}
class RequestRejected extends Error {}

async function request(path: string, body?: unknown, signal?: AbortSignal) {
  if (body !== undefined) await accessSession()
  const response = await fetch('/api/identity/' + path, {signal, method: body === undefined ? 'GET' : 'POST', credentials: 'same-origin', redirect: 'error', cache: 'no-store',
    headers: body === undefined ? {} : {'Content-Type': 'application/json', 'X-Modulinkr-CSRF': identityCsrf()}, ...(body === undefined ? {} : {body: JSON.stringify(body)})})
  const data = await response.json()
  if (!response.ok) {
    if (response.status === 401) window.location.assign('/login')
    const code = typeof data.detail === 'string' ? data.detail : 'user_request_failed'
    if (response.status < 500 && response.status !== 408) throw new RequestRejected(code)
    throw new Error(code)
  }
  return data
}
// Tras una respuesta incompleta solo se consulta el recibo. Nunca se reenvían datos de acceso.
async function confirmCreation(revision: number, requestId: string, data?: unknown) {
  for (const delay of [0, 350, 1100]) {
    if (delay) await new Promise(resolve => window.setTimeout(resolve, delay))
    const create = delay === 0 && data !== undefined
    try {
      const result = await request(create ? 'operations/create' : 'operations/create_status',
        {revision, requestId, data: create ? data : {}}, AbortSignal.timeout(30000))
      if (result.createdAccountId && result.accounts?.some((account: PreviewAccount) => account.id === result.createdAccountId)) return result
    } catch (error) {
      if (create && error instanceof RequestRejected) throw error
    }
  }
  return null
}

async function readIdentity(signal: AbortSignal, directory: boolean): Promise<IdentitySnapshot> {
  const identity: IdentitySnapshot = await request('me', undefined, signal)
  return directory && identity.canManage ? request('users', undefined, signal) : identity
}

export function useLiveIdentity(enabled: boolean, directory = true): Connection {
  const [snapshot, setSnapshot] = useState<IdentitySnapshot | null>(null)
  const [loading, setLoading] = useState(enabled), [busy, setBusy] = useState(false), [error, setError] = useState('')
  const lock = useRef(false), current = useRef(snapshot)
  const pending = useRef<AbortController | null>(null)
  const [active, setActive] = useState(enabled)
  if (active !== enabled) {
    setActive(enabled)
    setSnapshot(null)
    setError('')
    setLoading(enabled)
  }
  const load = useCallback((preserveDraft: boolean) => {
    pending.current?.abort()
    const controller = new AbortController()
    pending.current = controller
    const { signal } = controller
    return readIdentity(signal, directory).then(value => {
      if (signal.aborted) return
      current.current = value
      setSnapshot(value)
      setError('')
    }, error => {
      if (signal.aborted) return
      setError(identityError(error instanceof Error ? error.message : ''))
      if (!preserveDraft) { current.current = null; setSnapshot(null) }
    }).finally(() => {
      if (!signal.aborted) { pending.current = null; setLoading(false) }
    })
  }, [directory])
  useEffect(() => {
    if (!enabled) return
    void load(false)
    return () => { pending.current?.abort(); current.current = null }
  }, [enabled, load])
  const reload = useCallback(async () => {
    if (!enabled) return
    setLoading(true)
    await load(false)
  }, [enabled, load])
  const mutate: Mutation = async (operation, data, subject, requestId, onError) => {
    if (!enabled || loading || lock.current || !current.current) return
    lock.current = true; setBusy(true)
    try {
      const previous = current.current
      const result = (operation === 'create' || operation === 'create_status') && requestId
        ? await confirmCreation(previous.revision, requestId, operation === 'create' ? data : undefined)
        : await request('operations/' + operation, {revision: previous.revision, data, subject, requestId})
      if (!result) return {...previous, creationPending: true}
      if (result.requiresLogin) {setSnapshot(null); setLoading(true); window.setTimeout(() => window.location.assign('/login'), 0); return}
      current.current = result; setSnapshot(result); setError('')
      return result as IdentitySnapshot
    } catch (error) {
      const code = error instanceof Error ? error.message : ''
      if (onError) onError(identityError(code))
      else toast.add({type: 'error', title: identityError(code), timeout: 10000})
      if (['user_revision_conflict', 'user_request_conflict', 'user_username_mismatch'].includes(code)) await load(true)
    } finally {lock.current = false; setBusy(false)}
  }
  return {snapshot, loading, busy, error, reload, mutate}
}
