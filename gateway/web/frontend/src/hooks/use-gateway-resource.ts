import { useCallback, useEffect, useState } from 'react'
import { SessionExpired } from '../lib/api-session.ts'
import { gatewayFailureText, gatewayRequest, GatewayRequestError } from '../lib/workspace-api.ts'

type GatewayResult<T> = {
  scope?: object
  path: string
  revision: number
  receivedAt: number
  data: T | null
  error: string | null
  errorStatus?: number
}

export function gatewayResourceState<T>(path: string | null, revision: number, result: GatewayResult<T> | null) {
  const snapshot = result?.path === path ? result : null
  const loading = !!path && snapshot?.revision !== revision
  // Si se conserva la lectura, se conserva también el fallo hasta recibir una respuesta nueva.
  const failure = loading && snapshot?.data == null ? null : snapshot
  return {
    data: snapshot?.data ?? null,
    receivedAt: snapshot?.receivedAt ?? 0,
    error: failure?.error ?? null,
    errorStatus: failure?.errorStatus,
    loading,
  }
}

export function useGatewayResource<T>(path: string | null, interval = 0, loader?: (path: string, signal: AbortSignal) => Promise<T>, options?: { clearOnDenied?: boolean; scope?: object; visibleOnly?: boolean }) {
  const [result, setResult] = useState<GatewayResult<T> | null>(null)
  const { clearOnDenied, scope, visibleOnly } = options ?? {}
  if (clearOnDenied && !path && result) setResult(null)
  const [revision, setRevision] = useState(0)
  const refresh = useCallback(() => setRevision(value => value + 1), [])
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    let deferred = false
    const load = async () => {
      if (visibleOnly && document.hidden) { deferred = true; return }
      deferred = false
      try {
        const data = loader ? await loader(path, controller.signal) : await gatewayRequest<T>(path, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]) })
        if (!controller.signal.aborted) setResult({ path, scope, revision, receivedAt: Date.now(), data, error: null })
      } catch (reason) {
        const errorStatus = reason instanceof GatewayRequestError ? reason.status : undefined
        if (!controller.signal.aborted) setResult(previous => ({
          path, scope, revision, receivedAt: Date.now(),
          data: previous?.path === path && previous.scope === scope && !(clearOnDenied && (errorStatus === 403 || reason instanceof SessionExpired)) ? previous.data : null,
          error: gatewayFailureText(reason, 'read'), errorStatus,
        }))
      } finally { if (interval && !controller.signal.aborted) timer = setTimeout(load, interval) }
    }
    if (visibleOnly) document.addEventListener('visibilitychange', () => {
      if (deferred && !document.hidden) void load()
    }, { signal: controller.signal })
    void load()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [path, interval, revision, loader, clearOnDenied, scope, visibleOnly])
  return { ...gatewayResourceState(path, revision, result?.scope === scope ? result : null), refresh }
}
