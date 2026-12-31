import type { ControlData } from './control-api.ts'

export type PendingReadback = { id: number; key: string; identity: string; fingerprint: string }

export function lateReadbackState(pending: PendingReadback, data: ControlData): 'waiting' | 'verified' | 'different' | 'discard' {
  const operation = data.operations.find((item) => item.id === pending.id)
  const action = data.actions.find((item) => item.key === pending.key)
  if (data.identity !== pending.identity || !operation || operation.key !== pending.key ||
      action?.fingerprint !== pending.fingerprint || operation.action?.fingerprint !== pending.fingerprint ||
      operation.state !== 'confirmed' || ['catalog_changed', 'superseded', 'sample_conflict'].includes(operation.verification)) return 'discard'
  if (operation.verification === 'different') return 'different'
  return operation.verification === 'verified' ? 'verified' : 'waiting'
}
