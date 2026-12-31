import es from '../../../firmware-attempts.es.json' with { type: 'json' }
import { workspaceCatalog } from './locale.ts'

const copy = workspaceCatalog('firmware-attempts', es)

export type FirmwareAttemptChannel = 'usb' | 'campaign'
export type FirmwareAttempt = {
  attempt_id: string
  at: number
  origin: number
  node_name: string | null
  channel: FirmwareAttemptChannel
  phase: string
  reason: string
  version: string | null
}

export const attemptCopy = copy
const reasons: Record<string, { title: string; detail: string }> = copy.reasons
const phases: Record<string, string> = copy.phases

export function attemptReason(code: string) { return reasons[code] }
export function attemptPhase(phase: string) { return phases[phase] ?? phases.unknown }

export function firmwareAttemptBlocked(reason: string, phase: string) {
  return reason.startsWith('campaign_') || reason === 'chip_mismatch' ||
    phase === 'preparation' && ['firmware_unavailable', 'firmware_version_changed', 'downgrade_blocked', 'image_invalid', 'device_changed'].includes(reason)
}

export function attemptTarget(attempt: FirmwareAttempt) {
  if (attempt.channel === 'campaign') return copy.campaign
  return attempt.node_name || (attempt.origin < 255 ? copy.nodeNumber.replace('{origin}', String(attempt.origin)) : copy.usbNode)
}

export function firmwareAttemptDestination(value: string) {
  const match = /^firmware:(usb|campaign):([0-9a-f]{32})$/.exec(value)
  return match ? { channel: match[1] as FirmwareAttemptChannel, id: match[2] } : null
}
