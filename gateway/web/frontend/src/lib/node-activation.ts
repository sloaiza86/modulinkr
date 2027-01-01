import { accessSession, identityCsrf } from './login-api.ts'
import { operationUuid } from './operation-uuid.ts'
import { gatewayRequest } from './workspace-api.ts'

type Target = { node_id: number; device_uid: string }
type Change = Target & { operation_id: string; active: boolean }
export type ActivationList = {
  inactive: (Target & { name: string | null; can_reactivate: boolean })[]
  pending: Change[]
}
export type NodeChoice = { value: string; label: string; uid?: string }
const valid = (id: number, uid?: string): uid is string =>
  Number.isInteger(id) && id > 0 && id < 255 && !!uid && /^[0-9a-f]{12}$/.test(uid)

type NetworkTransfer = { state: string; hace_s: number; viva: boolean }
type NodeActivity = { origin: number; envio: NetworkTransfer | null; lectura: NetworkTransfer | null }

export function nodeOperationStatus(origin: number, data: NodeActivity | null) {
  const unknown = { key: 'unavailable', blocked: true }
  if (!data || data.origin !== origin) return unknown
  const { envio: sent, lectura: read } = data
  for (const transfer of [sent, read]) {
    if (transfer !== null && (!transfer || typeof transfer.viva !== 'boolean' || !Number.isFinite(transfer.hace_s))) return unknown
  }
  if (sent?.viva) return { key: sent.state === 'committing' ? 'confirming' : 'sending', blocked: true }
  if (read?.viva) return { key: 'reading', blocked: true }
  if (!sent && !read) return { key: 'none', blocked: false }
  const last = !read || (sent && sent.hace_s <= read.hace_s) ? sent : read
  switch (last?.state) {
    case 'done': return { key: last === sent ? 'sendDone' : 'readDone', blocked: false }
    case 'cancelled': return { key: last === sent ? 'sendCancelled' : 'readCancelled', blocked: false }
    case 'failed': case 'timeout': case 'rejected': case 'error':
      return { key: last === sent ? 'sendFailed' : 'readFailed', blocked: false }
    default: return unknown
  }
}

export function activationChoices(choices: NodeChoice[], list: ActivationList, inactiveLabel: string) {
  const active = choices.filter(item => !list.inactive.some(row =>
    row.node_id === Number(item.value) && row.device_uid === item.uid))
  const inactive = list.inactive.map(row => ({
    ...row, value: 'inactive:' + row.node_id + ':' + row.device_uid,
    label: [row.name || row.node_id, inactiveLabel, ...(list.inactive.some(other => other !== row && other.name === row.name) ? [row.device_uid] : [])].join(' · '),
  }))
  return [...active, ...inactive]
}

export function activationTarget(choices: ReturnType<typeof activationChoices>, list: ActivationList, value: string) {
  const item = choices.find(row => row.value === value)
  if (!item) return null
  const active = 'device_uid' in item
  const node_id = active ? item.node_id : Number(item.value)
  const device_uid = active ? item.device_uid : item.uid
  if (!valid(node_id, device_uid)) return null
  const pending = list.pending.find(row => row.node_id === node_id)
  if (pending && (pending.device_uid !== device_uid || pending.active !== active)) return null
  return { node_id, device_uid, active, operation_id: pending?.operation_id,
    label: active ? item.name : item.label, blocked: active && !item.can_reactivate && !pending }
}

export type ActivationTarget = NonNullable<ReturnType<typeof activationTarget>>

export async function changeActivation(target: ActivationTarget, operationId: string) {
  const { node_id, device_uid, active } = target
  if (target.blocked || !valid(node_id, device_uid)) throw new Error('node_activation_invalid')
  const path = '/api/node-backups/' + node_id + '/activation'
  const state = await gatewayRequest<{ node_id: number; device_uid: string | null; inactive: string[]; pending?: Omit<Change, 'node_id'> }>(path)
  const pending = state.pending
  const operation_id = pending?.operation_id ?? target.operation_id ?? operationId
  if (state.node_id !== node_id || (pending
    ? pending.device_uid !== device_uid || pending.active !== active || target.operation_id && target.operation_id !== operation_id
    : active ? state.device_uid !== null || !state.inactive.includes(device_uid) : state.device_uid !== device_uid)) {
    throw new Error('node_activation_conflict')
  }
  if (!identityCsrf()) await accessSession()
  const receipt = await gatewayRequest<Change>(path, {
    method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-Modulinkr-CSRF': identityCsrf() },
    body: JSON.stringify({ device_uid, active, operation_id }),
  })
  if (receipt.node_id !== node_id || receipt.device_uid !== device_uid || receipt.active !== active ||
      receipt.operation_id !== operation_id) throw new Error('node_activation_unconfirmed')
}

export const newActivationId = () => operationUuid().replaceAll('-', '')
