import en from '../locales/node-backup.en.json' with { type: 'json' }
import es from '../locales/node-backup.es.json' with { type: 'json' }
import { cloudErrorMessage } from './cloud-errors.ts'
import { accessSession, identityCsrf } from './login-api.ts'
import { activeLocale, workspaceCatalog } from './locale.ts'
import type { Data } from './settings-api.ts'
import { GatewayRequestError, gatewayPost, gatewayRequest } from './workspace-api.ts'

export const nodeBackupCopy = activeLocale === 'en' ? en : workspaceCatalog('node-backup', es)

type NodeBackupReference = { revision: number; device_uid: string; operation_id: string; configuration_hash: string }
export type NodeBackupRevision = NodeBackupReference & { credentials_complete: boolean }
export type ConfirmedNodeRead = { origin: number; device_uid: string; operation_id: string }
export type NodeRecovery = {
  nodeId: number
  deviceUid: string
  state: 'retry' | 'waiting' | 'enrolled' | 'unauthorized'
}

export type NodeBackupState = {
  nodeId: number
  deviceUid: string
  state: 'partial' | 'replacementReady' | 'pending' | 'usbPending' | 'waitingForUsb' | 'waitingForNetwork' | 'conflict' | 'unavailable' | 'match' | 'missing' | 'different' | 'device_mismatch'
  revision?: NodeBackupRevision | null
  canSave?: boolean
  sourceReceipt?: { operation_id: string; config_hash: string }
  replacementOperationId?: string
}

export type NodeBackupControls = {
  value: NodeBackupState | null
  busy: boolean
  save: () => Promise<unknown>
  restore: () => Promise<Data | null>
  resume: () => Promise<Data | null>
}

export function nodeBackupStatus(nodeId: number) {
  return gatewayRequest<{
    pending: { state: string } | null
    revisions: NodeBackupRevision[]
    server_available: boolean
    confirmed?: NodeBackupRevision | null
    recovery_enrollment?: { device_uid: string; state: 'enrolled' } | null
  }>(`/api/node-backups/${nodeId}`)
}

export async function nodeBackupPost<T>(nodeId: number, action: string, data: unknown) {
  if (!identityCsrf()) await accessSession()
  return gatewayPost<T>(`/api/node-backups/${nodeId}/${action}`, data, { 'X-Modulinkr-CSRF': identityCsrf() })
}

export function recordUsbNodeBackup(receipt: ConfirmedNodeRead, configuration: string, expectedBackup?: NodeBackupRevision | null) {
  const explicit = expectedBackup !== undefined
  const result = nodeBackupPost<{ state: 'queued' | 'archived'; operation_id: string }>(
    receipt.origin, explicit ? 'adopt' : 'usb-confirmations', {
      device_uid: receipt.device_uid,
      operation_id: receipt.operation_id,
      configuration,
      ...(explicit ? { expected_backup: expectedBackup ? backupReference(expectedBackup) : null } : {}),
    },
  )
  return explicit ? result.catch(replacementError) : result
}

export type NodeReplacement = {
  nodeId: number
  deviceUid: string
  operationId: string
  writeRequested: boolean
  revision: NodeBackupRevision | null
}

type NodeReplacementReservation = {
  state: 'reserved'
  operation_id: string
  write_requested: boolean
  revision: NodeBackupRevision | null
  server_available: boolean
}

function replacementError(reason: unknown): never {
  if (reason instanceof GatewayRequestError) {
    const code = reason.code ?? reason.message
    if (code === 'node_configuration_revision_conflict') throw new Error(nodeBackupCopy.conflict)
    if (code.startsWith('node_configuration_')) throw new Error(cloudErrorMessage(code))
  }
  throw reason
}

function backupReference({ revision, device_uid, operation_id, configuration_hash }: NodeBackupRevision): NodeBackupReference {
  return { revision, device_uid, operation_id, configuration_hash }
}

export function restoreNodeBackup(nodeId: number, deviceUid: string, revision: NodeBackupRevision) {
  return nodeBackupPost<{ configuration: Data; device_uid: string }>(nodeId, `revisions/${revision.revision}/restore`, {
    device_uid: deviceUid,
    expected_backup: backupReference(revision),
  }).catch(replacementError)
}

export function reserveNodeReplacement(nodeId: number, deviceUid: string, previousUid: string) {
  return nodeBackupPost<NodeReplacementReservation>(nodeId, 'replacements', {
    device_uid: deviceUid,
    previous_device_uid: previousUid,
  }).catch(replacementError)
}

type ReplacementMqttAction = 'mqtt-identity' | 'mqtt-ack' | 'mqtt-prepare-cutover' | 'mqtt-cutover-ack' | 'mqtt-commit'
  | 'mqtt-resume-status' | 'mqtt-resume-prepare' | 'mqtt-resume-commit'
const replacementPost = <T>(replacement: NodeReplacement,
  action: 'restore' | 'prepare' | 'network-permit' | 'commit-network' | ReplacementMqttAction, fields: Data) =>
  nodeBackupPost<T>(replacement.nodeId, `replacements/${replacement.operationId}/${action}`, {
    ...fields,
    device_uid: replacement.deviceUid,
  })

export const nodeReplacementPost = <T>(replacement: NodeReplacement, action: 'restore' | 'prepare', fields: Data) =>
  replacementPost<T>(replacement, action, {
    ...fields,
    expected_backup: replacement.revision ? backupReference(replacement.revision) : null,
  }).catch(replacementError)

export type ReplacementMqttScope = { configuration: string; boot_id: number; request_id: string }
type ReplacementMqttResumeScope = ReplacementMqttScope & { catalog_tag: string; nonce: string }
type ReplacementMqttOffer = { replacement_state: 'cutover_pending' } | {
  replacement_state: 'pending_probe'; public_key: string; ticket: string; identity: Data; probe_policy_applied: boolean
}
type ReplacementMqttCommit = { state: 'waiting_for_policy' } | { state: 'transfer_recorded'; ticket: string }

async function replacementMqttPost<T>(replacement: NodeReplacement, action: ReplacementMqttAction, fields: Data) {
  const result = await replacementPost<T & { operation_id: string }>(replacement, action, fields)
  if (result.operation_id !== replacement.operationId) throw new Error(nodeBackupCopy.identityChanged)
  return result
}

export function nodeReplacementMqttIdentity(replacement: NodeReplacement, scope: ReplacementMqttScope,
  request: { csr: string; catalog_tag: string }) {
  return replacementMqttPost<ReplacementMqttOffer>(replacement, 'mqtt-identity', { ...scope, ...request }).catch(replacementError)
}

export async function nodeReplacementMqttAck(replacement: NodeReplacement, scope: ReplacementMqttScope,
  phase: 'probe' | 'cutover', signature: string) {
  try {
    const result = await replacementMqttPost<{ state: string }>(replacement,
      phase === 'probe' ? 'mqtt-ack' : 'mqtt-cutover-ack', { ...scope, signature })
    if (result.state !== `${phase}_acknowledged`) throw new Error(nodeBackupCopy.unconfirmed)
    return true
  } catch (reason) {
    if (reason instanceof GatewayRequestError && reason.status === 409
        && (reason.code ?? reason.message) === 'node_configuration_replacement_network_confirmation_required') return false
    replacementError(reason)
  }
}

export function nodeReplacementMqttPrepare(replacement: NodeReplacement, scope: ReplacementMqttScope) {
  return replacementMqttPost<{ state: 'cutover_prepared'; ticket: string; cutover_challenge: string }>(
    replacement, 'mqtt-prepare-cutover', scope,
  ).catch(replacementError)
}

export function nodeReplacementMqttCommit(replacement: NodeReplacement, scope: ReplacementMqttScope) {
  return replacementMqttPost<ReplacementMqttCommit>(replacement, 'mqtt-commit', scope).catch(replacementError)
}

export function nodeReplacementMqttResumeStatus(replacement: NodeReplacement, bootId: number, configuration: string) {
  return replacementMqttPost<{ state: 'initial' | 'waiting_for_expiry' | 'resume_ready' }>(replacement,
    'mqtt-resume-status', { boot_id: bootId, configuration }).catch(replacementError)
}

export function nodeReplacementMqttResumePrepare(replacement: NodeReplacement, scope: ReplacementMqttResumeScope) {
  return replacementMqttPost<{ state: 'resume_prepared'; ticket: string; fingerprint: string }>(replacement,
    'mqtt-resume-prepare', scope).catch(replacementError)
}

export function nodeReplacementMqttResumeCommit(replacement: NodeReplacement, scope: ReplacementMqttResumeScope,
  signature: string) {
  return replacementMqttPost<ReplacementMqttCommit>(replacement, 'mqtt-resume-commit',
    { ...scope, signature }).catch(replacementError)
}

export async function nodeReplacementPermit(replacement: NodeReplacement, bootId: number, configuration: string) {
  const result = await replacementPost<{ operation_id: string; public_key: string; ticket: string }>(
    replacement, 'network-permit', { boot_id: bootId, configuration },
  ).catch(replacementError)
  if (result.operation_id !== replacement.operationId) throw new Error(nodeBackupCopy.identityChanged)
  return result
}

export async function commitSignedNodeReplacement(replacement: NodeReplacement, bootId: number,
  configuration: string, network: { catalog_tag: string; nonce: string }) {
  try {
    const result = await replacementPost<{ state: string; operation_id: string }>(
      replacement, 'commit-network', { boot_id: bootId, configuration, ...network },
    )
    if (result.state !== 'transfer_recorded' || result.operation_id !== replacement.operationId) {
      throw new Error(nodeBackupCopy.unconfirmed)
    }
    return true
  } catch (reason) {
    if (reason instanceof GatewayRequestError && reason.status === 409
        && (reason.code ?? reason.message) === 'node_configuration_replacement_network_confirmation_required') return false
    replacementError(reason)
  }
}

