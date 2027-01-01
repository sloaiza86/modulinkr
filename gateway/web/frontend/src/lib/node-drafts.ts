import type { Device } from '../review/settings-model'
export type NodeDraft = { devices: Device[]; base: Record<string, unknown> }
export type NodeDraftSnapshot = { values: Record<string, string | boolean>; baseline: Record<string, string | boolean>; draft: NodeDraft; baselineDraft: NodeDraft; dirty: boolean; step: number; errors: Record<string, string> }
export const nodeValues = (values: Record<string, string | boolean>) => Object.fromEntries(Object.entries(values).filter(([key]) => key.startsWith('f-')))
export const newNodeTransportDefaults = {
  'f-txpow': '14',
  'f-interval': '5000',
  'f-ack': true,
  'f-acktimeout': '3000',
  'f-retries': '2',
  'f-relay': true,
  'f-beacon': '90000',
  'f-minrssi': '-100',
  'f-hyst': '6',
  'f-missed': '3',
  'f-snwait': '1000',
  'f-gatewaywait': '90000',
  'f-nbrelay': true,
}

export function emptyNodeValues(defaults: Record<string, string | boolean>, current: Record<string, string | boolean>) {
  const next = nodeValues(defaults)
  for (const key of ['f-region','f-freq','f-sf','f-netid','f-bw','f-ttl','f-sec','f-seckey','f-mbroker','f-mport','f-mtls','f-muser','f-mpass']) if (key in current) next[key] = current[key]
  return { ...next, ...newNodeTransportDefaults, 'f-id': '', 'f-name': '', 'f-desc': '', 'f-class-enabled': false, 'f-fuente': 'local', 'f-lora-nodo': '' }
}
export function occupiedNodeId(value: unknown, occupied: string[], ownId?: unknown) {
  const id = Number(value)
  return Number.isInteger(id) && occupied.some(item => Number(item) === id) && id !== Number(ownId)
}
