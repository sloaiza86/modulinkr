export type AccessStep = 'credentials' | 'update_password' | 'configure_totp' | 'configure_recovery_codes' | 'otp' | 'recovery_code' | 'select_factor' | 'error' | 'expired' | 'authenticated' | 'security_complete' | 'confirm_action' | 'recovery_complete'
const recoveryPurposes = ['verify_email', 'invitation', 'password_reset'] as const
export type RecoveryPurpose = typeof recoveryPurposes[number]
export type AccessState = {
  step: AccessStep
  purpose?: RecoveryPurpose
  csrf_token: string
  errors?: { field: string; code: string }[]
  can_select_factor?: boolean
  factors?: { id: string; label: string }[]
  totp_secret_encoded?: string
  totp_qr?: string
  recovery_codes?: string[]
}

export type AccessView = Omit<AccessState, 'csrf_token'>

let csrfToken = ''
export const identityCsrf = () => csrfToken
export class AccessError extends Error {
  code: string
  constructor(code: string) { super(code); this.code = code }
}

async function request(path: string, fields?: Record<string, string | boolean>): Promise<AccessState> {
  const response = await fetch(`/auth/${path}`, {
    method: fields === undefined ? 'GET' : 'POST', credentials: 'same-origin', redirect: 'error', cache: 'no-store',
    headers: fields === undefined ? {} : { 'Content-Type': 'application/json', 'X-Modulinkr-CSRF': csrfToken },
    ...(fields === undefined ? {} : { body: JSON.stringify({ fields }) }),
  })
  const data = await response.json()
  if (!response.ok) throw new AccessError(typeof data.detail === 'string' ? data.detail : 'identity_request_failed')
  if (typeof data.csrf_token === 'string') csrfToken = data.csrf_token
  return data
}

export const accessSession = () => request('session')
export const accessSubmit = (fields: Record<string, string | boolean>, start = false) => request(start ? 'start' : 'step', fields)
export const accessRestart = () => request('reset', {})
export async function signOut() {
  await accessSession()
  const result = await request('logout', {}) as unknown as { provider_logout_confirmed: boolean }
  csrfToken = ''
  return result.provider_logout_confirmed
}

export function trackActivity() {
  let lastSent = 0
  let pending = false
  const activity = (event: Event) => {
    if (!event.isTrusted || document.visibilityState !== 'visible' || pending || Date.now() - lastSent < 15000) return
    pending = true
    lastSent = Date.now()
    void (async () => {
      try {
        if (!csrfToken) await accessSession()
        await request('activity', {})
      } catch (error) {
        if (error instanceof AccessError && error.code === 'identity_csrf_invalid') {
          try { await accessSession(); await request('activity', {}) } catch { /* La API protegida resolverá la sesión caducada. */ }
        }
      }
      finally { pending = false }
    })()
  }
  const events = ['pointerdown', 'keydown', 'wheel', 'touchstart']
  for (const name of events) window.addEventListener(name, activity, { passive: true })
  return () => { for (const name of events) window.removeEventListener(name, activity) }
}

export async function securityStep(value: {action?: string; fields?: Record<string, string | boolean>; cancel?: boolean}): Promise<AccessState> {
  await accessSession()
  const response = await fetch('/auth/security/step', {method: 'POST', credentials: 'same-origin', redirect: 'error', cache: 'no-store', headers: {'Content-Type': 'application/json', 'X-Modulinkr-CSRF': csrfToken}, body: JSON.stringify(value)})
  const data = await response.json()
  if (!response.ok) throw new AccessError(typeof data.detail === 'string' ? data.detail : 'identity_request_failed')
  return data
}

let recoveryCsrf = ''
export async function recoverySession(): Promise<{emailDelivery: 'available' | 'unavailable'}> {
  const response = await fetch('/auth/recovery/session', {credentials: 'same-origin', cache: 'no-store', redirect: 'error'})
  const data = await response.json()
  if (!response.ok) throw new AccessError('identity_request_failed')
  recoveryCsrf = data.csrf_token
  return data
}
export async function recoveryRequest(action: 'request' | 'step', value: unknown): Promise<AccessState> {
  if (!recoveryCsrf) await recoverySession()
  const response = await fetch('/auth/recovery/' + action, {method: 'POST', credentials: 'same-origin', cache: 'no-store', redirect: 'error', headers: {'Content-Type': 'application/json', 'X-Modulinkr-CSRF': recoveryCsrf}, body: JSON.stringify(value)})
  const data = await response.json()
  if (!response.ok) {
    if (action === 'step' && data?.detail === 'identity_recovery_token_invalid') {
      throw new AccessError('identity_recovery_token_invalid')
    }
    throw new AccessError('identity_request_failed')
  }
  const purpose = data?.purpose
  if (action === 'step' && purpose !== undefined && !recoveryPurposes.includes(purpose)) {
    throw new AccessError('identity_recovery_purpose_invalid')
  }
  return data
}
