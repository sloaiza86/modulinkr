import { accessSession, identityCsrf } from './login-api.ts'
import { gatewayPost, gatewayRequest } from './workspace-api.ts'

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
  // La consulta al nuevo origen no lleva información de la sesión actual.
  const response = await fetch(target.origin + endpoint + '/check', {
    method: 'GET', mode: 'cors', credentials: 'omit', cache: 'no-store', redirect: 'error',
    referrerPolicy: 'no-referrer', signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]),
  }).catch(() => { throw new Error('checkFailed') })
  if (!response.ok) throw new Error('checkFailed')
  const proof = (await response.json().catch(() => null))?.proof
  if (typeof proof !== 'string' || !/^[a-f0-9]{64}$/i.test(proof)) throw new Error('viewer_address_mismatch')
  const state = await post<ViewerAddress>('verify', { proof }, signal)
  if (state?.pending_origin !== target.origin) throw new Error('viewer_address_mismatch')
  return state
}
