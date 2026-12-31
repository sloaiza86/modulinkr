import { operationUuid } from './operation-uuid.ts'
import { SessionExpired } from './api-session.ts'
import type { Data } from './settings-api.ts'
import { GatewayRequestError, gatewayPost } from './workspace-api.ts'

export type UsbFirmwarePhase = 'preparation' | 'installation' | 'boot'
export type UsbFirmwareReason =
  | 'usb_disconnected' | 'firmware_unavailable' | 'firmware_version_changed' | 'downgrade_blocked'
  | 'image_unavailable' | 'image_invalid' | 'device_changed' | 'bootloader_unavailable'
  | 'chip_mismatch' | 'flash_write_failed' | 'boot_confirmation_failed' | 'unknown_failure'

export class UsbFirmwareFailure extends Error {
  readonly phase: UsbFirmwarePhase
  readonly reason: UsbFirmwareReason

  constructor(phase: UsbFirmwarePhase, reason: UsbFirmwareReason, cause: unknown) {
    super(cause instanceof Error ? cause.message : String(cause), { cause })
    this.phase = phase
    this.reason = reason
  }
}

type AttemptStage = { state: 'requested' | 'confirmed' } | { state: 'failed'; phase: UsbFirmwarePhase; reason: UsbFirmwareReason }

export function recognizedFirmwareUid(uid: unknown): string | null {
  return typeof uid === 'string' && /^[0-9a-f]{12}$/.test(uid) && uid !== '000000000000' ? uid : null
}

export function usbFirmwareAttempt(identity: Data | null, expectedVersion: string) {
  const device_uid = recognizedFirmwareUid(identity?.device_uid)
  const node = Number(identity?.id ?? identity?.node_id)
  const origin = device_uid && Number.isInteger(node) && node > 0 && node < 255 ? node : 255
  const operation_id = operationUuid().replaceAll('-', '')

  return async (stage: AttemptStage, discoveredVersion = '') => {
    const version = expectedVersion || discoveredVersion
    const body = { operation_id, origin, device_uid, ...stage, ...(version ? { version } : {}) }
    for (let attempt = 1; ; attempt++) {
      try {
        const receipt = await gatewayPost<{ event_id: string; state: 'recorded' }>('/api/firmware/attempts/usb', body, { 'X-Modulinkr-Events': '1' }, AbortSignal.timeout(5000))
        if (receipt?.state !== 'recorded' || typeof receipt.event_id !== 'string' || !receipt.event_id) throw new Error('Invalid firmware attempt receipt')
        return
      } catch (error) {
        if (attempt === 3 || error instanceof SessionExpired || error instanceof GatewayRequestError && error.status < 500) throw error
      }
    }
  }
}
