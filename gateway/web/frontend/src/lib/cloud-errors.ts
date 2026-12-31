import { localizedDateFormat, workspaceCatalog } from './locale.ts'
import es from '../../../static/locales/cloud-api.es.json' with { type: 'json' }
import { mqttIdentityCopy } from './mqtt-identity.ts'

const cloudCopy = workspaceCatalog('cloud-api', es)

export { cloudCopy }
const object = (value: unknown): Record<string, unknown> => value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}

export function cloudErrorCode(payload: unknown): string | null {
  const body = object(payload)
  const code = object(body.detail).code ?? object(body.error).code
  return typeof code === 'string' ? code : null
}

export function cloudErrorMessage(code: string, fallback = cloudCopy.errors.fallback): string {
  if (Object.hasOwn(mqttIdentityCopy.errors, code)) return mqttIdentityCopy.errors[code as keyof typeof mqttIdentityCopy.errors]
  if (Object.hasOwn(cloudCopy.errors, code)) return cloudCopy.errors[code as keyof typeof cloudCopy.errors]
  return fallback
}

export function cloudIdentityRows(identity: Record<string, unknown>): [string, string][] {
  const expiry = typeof identity.expires_at === 'string' ? new Date(identity.expires_at) : null
  return [
    [cloudCopy.fields.gatewayIdentity, typeof identity.device_uid === 'string' ? identity.device_uid : cloudCopy.states.unknown],
    [cloudCopy.fields.certificateExpiry, expiry && Number.isFinite(expiry.getTime()) ? localizedDateFormat({ dateStyle: 'medium', timeStyle: 'short' }).format(expiry) : cloudCopy.states.unknown],
  ]
}

export function cloudObservationCurrent(configuration: Record<string, unknown>, observation: Record<string, unknown>, now = Date.now() / 1000): boolean {
  if (configuration.configured === false) return true
  return typeof configuration.connection_id === 'string' && observation.target === configuration.connection_id &&
    typeof observation.checked_at === 'number' && now >= observation.checked_at && now - observation.checked_at <= 90
}
