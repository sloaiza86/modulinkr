import { useCallback, useEffect, useRef, useState } from 'react'
import { useOperationAccess } from '@/hooks/use-operation-access'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import { gatewayPost, gatewayRequest, GatewayRequestError } from '@/lib/workspace-api'
import { formatHex, parseHex, rawActive, type RawNode, type RawOperation } from '@/lib/modbus-raw'
import { nodeKey } from '@/lib/modbus-picker'

type Command = { node: RawNode; slave: number; hex: string; modifying: boolean }
type Exchange = { ids: number[]; storageFailed: boolean }
const submissions = new Map<string, Promise<RawOperation>>()

function loadReferences(key: string): Exchange {
  try {
    const ids: unknown = JSON.parse(sessionStorage.getItem(key) || '[]')
    if (Array.isArray(ids)) return { ids: [...new Set(ids.filter(id => Number.isSafeInteger(id) && id > 0))], storageFailed: false }
  } catch {
    return { ids: [], storageFailed: true }
  }
  return { ids: [], storageFailed: false }
}

function formatted(result: RawOperation) {
  function frame(hex: string) {
    try { return formatHex(parseHex(hex)) } catch { return hex }
  }
  return { ...result, request_hex: frame(result.request_hex), response_hex: result.response_hex ? frame(result.response_hex) : null }
}

function sendCommand(scope: string, draft: Command, references: Exchange) {
  const request = gatewayPost<RawOperation>('/api/modbus/raw/nodes/' + draft.node.node_id + '/requests', {
    device_uid: draft.node.device_uid, signature: draft.node.signature, slave_id: draft.slave,
    request_hex: draft.hex, confirm: draft.modifying,
  }, { 'X-Modulinkr-Command': '1', 'X-Modulinkr-Catalog-Revision': draft.node.catalog_revision })
    .then(result => {
      // La orden puede haberse aceptado aunque ya se haya cerrado la vista de la consola.
      references.ids = [result.id, ...references.ids.filter(id => id !== result.id)]
      try { sessionStorage.setItem(scope, JSON.stringify(references.ids)) }
      catch { references.storageFailed = true }
      return result
    })
    .finally(() => submissions.delete(scope))
  submissions.set(scope, request)
  return request
}

export function useModbusConsole(scope: string) {
  const access = useOperationAccess()
  const snapshot = useGatewayResource<{ nodes: RawNode[] }>(access.read ? '/api/modbus/raw/nodes' : null, 5000, undefined, { visibleOnly: true })
  const [references] = useState(() => loadReferences(scope))
  const [history, setHistory] = useState<RawOperation[]>([])
  const [error, setError] = useState<string | null>(null)
  const [resultError, setResultError] = useState(false)
  const [submission, setSubmission] = useState(() => submissions.get(scope))
  const [restoring, setRestoring] = useState(Boolean(references.ids.length))
  const restored = useRef(false)
  const remember = useCallback((result: RawOperation) => {
    const record = formatted(result)
    setHistory(items => {
      const current = items.find(row => row.id === record.id)
      if (current && (current.updated > record.updated || !rawActive(current.state))) return items
      return [record, ...items.filter(row => row.id !== record.id)].sort((a, b) => b.created - a.created || b.id - a.id)
    })
  }, [])

  useEffect(() => {
    if (!submission) return
    let current = true
    submission.then(result => {
      if (!current) return
      if (!references.ids.includes(result.id)) references.ids.unshift(result.id)
      remember(result)
    }, reason => {
      if (current) setError(reason instanceof GatewayRequestError ? reason.code ?? reason.message : 'unknown')
    }).finally(() => { if (current) setSubmission(undefined) })
    return () => { current = false }
  }, [submission, references, remember])

  useEffect(() => {
    if (!access.read || restored.current) return
    const controller = new AbortController()
    const { signal } = controller
    // Se recuperan las tramas desde el Gateway. Solo se guardan referencias por cuenta y por instalación.
    async function restore() {
      const ids = [...references.ids]
      for (let index = 0; index < ids.length && !signal.aborted; index += 4) {
        const batch = await Promise.allSettled(ids.slice(index, index + 4).map(id => query(id, signal)))
        if (signal.aborted) return
        for (const result of batch) {
          if (result.status === 'fulfilled') remember(result.value)
          else if (!(result.reason instanceof GatewayRequestError && result.reason.status === 404)) setResultError(true)
        }
        setRestoring(false)
      }
      if (!signal.aborted) restored.current = true
    }
    void restore()
    return () => controller.abort()
  }, [access.read, references, remember])

  const operation = history[0] ?? null
  const pendingId = operation && rawActive(operation.state) ? operation.id : null
  useEffect(() => {
    if (!access.read || !pendingId) return
    const controller = new AbortController()
    const { signal } = controller
    let timer: ReturnType<typeof setTimeout>
    async function refresh(id: number) {
      try {
        const result = await query(id, signal)
        if (signal.aborted) return
        remember(result)
        setResultError(false)
        if (!rawActive(result.state)) return
      } catch {
        if (signal.aborted) return
        setResultError(true)
      }
      timer = setTimeout(refresh, 1200, id)
    }
    timer = setTimeout(refresh, 1200, pendingId)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [access.read, pendingId, remember])

  function send(draft: Command) {
    if (restoring || submissions.has(scope) || submission || pendingId || !access.read || (draft.modifying && !access.write)) return
    const node = snapshot.data?.nodes.find(item => nodeKey(item) === nodeKey(draft.node))
    if (!node || node.unavailable || snapshot.error) { setError('catalog_changed'); return }
    setError(null)
    setResultError(false)
    setSubmission(sendCommand(scope, draft, references))
  }

  return { snapshot, operation, history, submitting: Boolean(submission), restoring, error, setError, resultError,
    send, canWrite: access.write, storageFailed: references.storageFailed }
}

async function query(id: number, signal: AbortSignal) {
  const result = await gatewayRequest<RawOperation>('/api/modbus/raw/requests/' + id, {
    signal: AbortSignal.any([signal, AbortSignal.timeout(20000)]),
  })
  if (result?.id !== id) throw new Error('invalid_operation')
  return result
}
