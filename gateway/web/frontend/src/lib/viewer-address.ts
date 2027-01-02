import { accessSession, identityCsrf } from './login-api.ts'
import { gatewayPost, gatewayRequest } from './workspace-api.ts'
import type { McpStatus } from '../review/mcp-model.ts'

export const addressFragment = '#viewer-address'
export const addressPath = '/?screen=settings&section=system&equipment=gateway' + addressFragment
const endpoint = '/api/viewer-address'

export type ViewerAddress = {
  current_origin: string
  configured_origin: string
  pending_origin: string | null
  can_change: boolean
  can_confirm: boolean
}

export function secureOrigin(value: unknown): value is string {
  if (typeof value !== 'string' || !value.startsWith('https://')) return false
  try { return new URL(value).origin === value } catch { return false }
}

export function readAddress(signal: AbortSignal) {
  return gatewayRequest<ViewerAddress>(endpoint, { signal: AbortSignal.any([signal, AbortSignal.timeout(20000)]) })
}

export function viewerDomain(origin: string) {
  if (!secureOrigin(origin)) return false
  const host = new URL(origin).hostname
  return host.includes('.') && /[a-z]/.test(host) && !host.startsWith('[')
}

// La URL del servicio MCP identifica al Servidor. Solo se compara el destino del visor.
export function viewerWarning(configured: string, browser: string, remote?: string | null) {
  if (!secureOrigin(configured) || remote === null) return 'unverified'
  if (remote !== undefined && remote !== configured) return 'mismatch'
  const host = new URL(configured).hostname
  if (viewerDomain(browser) && /^[0-9.]+$/.test(host)
      && /^(?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))\./.test(host)) return 'privateAddress'
  return ''
}

export async function checkMcpViewer(configured: string, signal: AbortSignal) {
  const status = await gatewayRequest<McpStatus>('/api/integrations/mcp', {
    signal: AbortSignal.any([signal, AbortSignal.timeout(25000)]),
  })
  return status.configured ? viewerWarning(configured, location.origin, status.viewer_origin) : ''
}

async function post<T>(action: string, body: object, signal: AbortSignal) {
  signal.throwIfAborted()
  await accessSession()
  const token = identityCsrf()
  if (!token) throw new Error('viewer_address_forbidden')
  return gatewayPost<T>(endpoint + '/' + action, body, { 'X-Modulinkr-CSRF': token }, signal)
}

export async function changeAddress(action: 'prepare' | 'confirm' | 'cancel', origin: string, controller: AbortSignal) {
  const signal = AbortSignal.any([controller, AbortSignal.timeout(30000)])
  if (action !== 'prepare') return post<ViewerAddress>(action, {}, signal)
  const target = await post<{ origin: string }>('prepare', { origin }, signal)
  if (!secureOrigin(target?.origin)) throw new Error('viewer_address_invalid')
  const local = target.origin === globalThis.location?.origin
  // La consulta al nuevo origen no lleva información de la sesión actual.
  const response = await fetch(target.origin + endpoint + '/check', {
    method: 'GET', mode: local ? 'same-origin' : 'cors', credentials: 'omit', cache: 'no-store', redirect: 'error',
    ...(local ? { headers: { 'X-Modulinkr-Viewer-Check': '1' } } : {}),
    referrerPolicy: 'no-referrer', signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]),
  }).catch(() => { throw new Error('checkFailed') })
  if (!response.ok) throw new Error('checkFailed')
  const proof = (await response.json().catch(() => null))?.proof
  if (typeof proof !== 'string' || !/^[a-f0-9]{64}$/i.test(proof)) throw new Error('viewer_address_mismatch')
  const state = await post<ViewerAddress>('verify', { proof }, signal)
  if (state?.pending_origin !== target.origin) throw new Error('viewer_address_mismatch')
  return state
}
