import { localizedDateFormat } from './locale.ts'
import copy from '../locales/mqtt-identity.catalog.ts'

export { copy as mqttIdentityCopy }
export function mqttIdentityMessage(code: string) {
  return (copy.errors as Record<string, string>)[code] ?? copy.errors.fallback
}
export function mqttIdentityRows(identity: Record<string, unknown>, includeIdentity = true): [string, string][] {
  const expiry = typeof identity.expires_at === 'number' ? new Date(identity.expires_at * 1000)
    : typeof identity.expires_at === 'string' ? new Date(identity.expires_at) : null
  const current = expiry && Number.isFinite(expiry.getTime())
  const state = current && expiry.getTime() <= Date.now() ? 'expired' : String(identity.state ?? 'missing')
  return [
    ...(includeIdentity ? [[copy.fields.identity, typeof identity.device_uid === 'string' ? identity.device_uid : copy.states.unknown] as [string, string]] : []),
    [copy.fields.certificate, (copy.states as Record<string, string>)[state] ?? copy.states.unknown],
    [copy.fields.expiry, current ? localizedDateFormat({ dateStyle: 'medium', timeStyle: 'short' }).format(expiry) : copy.states.unknown],
  ]
}
