import copy from '../locales/node-radio.catalog.ts'
import { usbEvent } from './usb-events.ts'

export const nodeBaseVariants = {
  EU868: 'A152-EU868',
  US915: 'A152-US915',
  CN470: 'A152-CN470',
  AS923: 'AS923',
} as const

export type RadioSelection = { region: string; deviceUid: string; variant: string; antenna: boolean }
export type NodeRadioCheck = {
  region: string
  deviceUid: string
  selected: RadioSelection | null
  change: (selection: RadioSelection) => void
  verify: (origin: number) => boolean
}

export function radioIssue(selected: RadioSelection | null, deviceUid: string, region: string) {
  if (!deviceUid || !selected?.variant || selected.deviceUid !== deviceUid || selected.region !== region) {
    return 'radio_variant_unconfirmed'
  }
  if (!Object.hasOwn(nodeBaseVariants, region) || nodeBaseVariants[region as keyof typeof nodeBaseVariants] !== selected.variant) {
    return 'radio_variant_incompatible'
  }
  return selected.antenna === true ? null : 'radio_antenna_unconfirmed'
}

export async function requireNodeRadio(selected: RadioSelection | null, deviceUid: string, region: string, origin: number) {
  const state = radioIssue(selected, deviceUid, region)
  if (!state) return
  const reason = copy.errors[state]
  try {
    await usbEvent('node.config.usb.failed', { device_uid: deviceUid, id: origin }, { state, kind: 'node' })
  } catch {
    throw new Error(reason + ' ' + copy.logFailed)
  }
  throw new Error(reason)
}
