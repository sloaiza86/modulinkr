import { gatewayCertificateHost } from '../setup/setup-client.ts'
import { SessionExpired } from './api-session.ts'
import { accessSession, identityCsrf } from './login-api.ts'
import { gatewayPost, gatewayRequest, GatewayRequestError } from './workspace-api.ts'

const endpoint = '/api/server-address'

type Pending = {
  request_id: string
  host: string
  nodes: number[]
  clients: string[]
  incomplete: boolean
}

export type ServerAddress = { host: string; can_change: boolean; pending: Pending | null }
type Action = 'prepare' | 'confirm' | 'cancel'

export function serverHost(value: string) {
  // La dirección común debe ser explícita. No se hereda la IP de instalación.
  return gatewayCertificateHost(value, '')
}

function validState(data: ServerAddress) {
  const item = data?.pending
  if (typeof data?.host !== 'string' || typeof data.can_change !== 'boolean' ||
    (item !== null && !(typeof item?.request_id === 'string' && item.request_id &&
      typeof item.host === 'string' && serverHost(item.host) && typeof item.incomplete === 'boolean' &&
      Array.isArray(item.nodes) && item.nodes.every(Number.isInteger) &&
      Array.isArray(item.clients) && item.clients.every(value => typeof value === 'string')))) {
    throw new Error('server_address_unavailable')
  }
  return data
}

function failure(reason: unknown) {
  if (reason instanceof SessionExpired) throw reason
  if (reason instanceof GatewayRequestError) {
    if (reason.status === 403) return 'server_address_forbidden'
    if (reason.code?.startsWith('server_address_')) return reason.code
  }
  return 'server_address_unavailable'
}

export async function readServerAddress(signal: AbortSignal) {
  try {
    const data = await gatewayRequest<ServerAddress>(endpoint, { signal: AbortSignal.any([signal, AbortSignal.timeout(20000)]) })
    return { data: validState(data), error: '' }
  } catch (reason) {
    signal.throwIfAborted()
    const legacy = reason instanceof GatewayRequestError && reason.status === 404
    return { data: null, error: legacy ? 'server_address_unsupported' : failure(reason) }
  }
}

export async function changeServerAddress(action: Action, state: ServerAddress, host: string, signal: AbortSignal) {
  const pending = state.pending
  if (!state.can_change || (action === 'prepare' ? pending : !pending)) return { data: state, error: 'server_address_forbidden' }
  const target = action === 'prepare' ? serverHost(host) : pending?.host
  if (!target) return { data: state, error: 'server_address_invalid' }
  const body = pending ? { request_id: pending.request_id } : { host: target }
  try {
    const session = await accessSession()
    signal.throwIfAborted()
    const csrf = identityCsrf()
    if (session.step !== 'authenticated' || !csrf || csrf !== session.csrf_token) return { data: state, error: 'server_address_forbidden' }
    const data = validState(await gatewayPost<ServerAddress>(endpoint + '/' + action, body,
      { 'X-Modulinkr-CSRF': csrf }, AbortSignal.any([signal, AbortSignal.timeout(60000)])))
    if (action === 'prepare') {
      if (data.can_change && data.host === state.host && data.pending?.host === body.host) return { data, error: '' }
    } else if (!data.pending && data.host === (action === 'confirm' ? pending?.host : state.host)) {
      return { data, error: '' }
    }
    throw new Error('server_address_unavailable')
  } catch (reason) {
    signal.throwIfAborted()
    const error = failure(reason)
    // Una respuesta perdida no justifica volver a enviar la orden.
    const current = await readServerAddress(signal)
    if (!current.data) return current
    if (!current.data.can_change) return { data: current.data, error: 'server_address_forbidden' }
    if (error === 'server_address_unavailable' && !current.data.pending && action === 'confirm' &&
        current.data.host === pending?.host) return current
    return { data: current.data, error }
  }
}

export function apiPort(url: string) {
  try { return new URL(url).port || '443' } catch { return '' }
}

export function apiWithPort(url: string, port: string) {
  const target = new URL(url)
  target.port = port
  return target.href
}
