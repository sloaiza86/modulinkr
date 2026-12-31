import { buildNodeExample, importOperation, operationConfig, type Device } from './settings-model.ts'
import type { Values } from './admin-primitives'
import { GatewayRequestError } from '../lib/workspace-api.ts'
import copy from './modbus-assistant.catalog.ts'
import { configurationBytes, configurationLimits } from '../lib/node-configuration.ts'

export const providerOptions = [
  {value: 'openai', label: copy.openai, endpoint: 'https://api.openai.com/v1'},
  {value: 'openrouter', label: copy.openrouter, endpoint: 'https://openrouter.ai/api/v1'},
  {value: 'anthropic', label: copy.anthropic, endpoint: 'https://api.anthropic.com/v1'},
  {value: 'gemini', label: copy.gemini, endpoint: 'https://generativelanguage.googleapis.com/v1beta'},
  {value: 'openai_compatible', label: copy.compatible},
]
export const providerName = (id: string) => providerOptions.find(item => item.value === id)?.label ?? copy.compatible

export type Preview = { draft_id: string; device_key: string; context_revision: string; selection_revision: string
  additions: { candidate_id: string; kind: 'read' | 'write'; operation: Record<string, unknown> }[]
  updates?: { candidate_id: string; id: string; ui: Record<string, unknown> }[]
  device_changes?: { read_mode?: 'individual' | 'grouped'; inter_read_ms?: number }
  skipped_existing: string[]; conflicts: string[]; issues: string[]; warnings: string[]
  capacity_after: { reads_remaining: number; writes_remaining: number; catalog_bytes: number; configuration_bytes: number }
}
export type ProviderState = {provider: string; model: string; available: boolean; base_url?: string; credential_configured?: boolean;
  connection_tested?: boolean}
export type NodeDraft = { devices: Device[]; base: Record<string, unknown> }
const bytes = (text: string) => new TextEncoder().encode(text).length

export function draftSnapshot(values: Values, draft: NodeDraft) {
  const config = buildNodeExample(values, draft.devices, draft.base)
  const transport = values['f-fuente'] === 'lora' ? 'mesh' as const : 'usb' as const
  return { config, transport, identity: JSON.stringify([draft.devices.map(d => d.key), transport, config]) }
}

export function draftContext(draftId: string, deviceKey: string, revision: string, values: Values, draft: NodeDraft) {
  const {config, transport} = draftSnapshot(values, draft)
  const node = config.node as Record<string, unknown>
  const modbus = config.modbus as {devices: {name: string; slave_id: number; read_mode: 'grouped' | 'individual'; inter_read_ms: number;
    reads: Record<string, unknown>[]; writes: Record<string, unknown>[]}[]}
  const allowed = ['id', 'name', 'unit', 'address', 'count', 'function', 'type', 'byte_order', 'scale', 'offset', 'ui']
  const project = (op: Record<string, unknown>) => Object.fromEntries(allowed.filter(key => key in op).map(key => [key, op[key]]))
  return {draft_id: draftId, device_key: deviceKey, revision,
    node_name_bytes: bytes(String(node?.name ?? '')), location_bytes: bytes(JSON.stringify(node?.location ?? null)),
    transport, configuration_bytes: configurationBytes(config, transport),
    mesh_bytes: configurationBytes(config, 'mesh'), devices: modbus.devices.map((d, i) => ({
      key: draft.devices[i].key, name: d.name, slave_id: d.slave_id, read_mode: d.read_mode, inter_read_ms: d.inter_read_ms,
      reads: d.reads.map(project), writes: d.writes.map(project),
    }))}
}

export function applyPreview(draft: NodeDraft, values: Values, snapshot: string, draftId: string, deviceKey: string, rev: string,
                             preview: Preview, descriptions: Record<string, string> = {}) {
  const changes = preview.device_changes ?? {}
  const updates = preview.updates ?? []
  const matches = draft.devices.filter(device => device.key === deviceKey)
  if (preview.draft_id !== draftId || preview.device_key !== deviceKey || preview.context_revision !== rev ||
      preview.conflicts.length || preview.issues.length || preview.skipped_existing.length || matches.length !== 1 ||
      (!preview.additions.length && !updates.length && !Object.keys(changes).length) ||
      Object.keys(changes).some(key => key !== 'read_mode' && key !== 'inter_read_ms') ||
      ('read_mode' in changes && changes.read_mode !== 'grouped' && changes.read_mode !== 'individual') ||
      ('inter_read_ms' in changes && (typeof changes.inter_read_ms !== 'number' || !Number.isInteger(changes.inter_read_ms)
        || changes.inter_read_ms < 0 || changes.inter_read_ms > 5000)) ||
      draftSnapshot(values, draft).identity !== snapshot) return null
  const target = matches[0]
  const byId = new Map(updates.map(update => [update.id, update.ui]))
  if (byId.size !== updates.length || updates.some(({id, ui}) => !ui || typeof ui !== 'object' ||
      target.operations.filter(op => op.kind === 'write' && op.values['operation-id'] === id).length !== 1)) return null
  // Solo se reemplaza la presentación. La clave del editor y el registro siguen siendo los originales.
  const operations = target.operations.map(op => {
    const ui = op.kind === 'write' && byId.get(String(op.values['operation-id']))
    if (!ui) return op
    const next = importOperation('write', {...operationConfig(op), ui})
    return {...next, key: op.key}
  })
  const additions = preview.additions.map(a => {
    const operation = importOperation(a.kind, a.operation)
    if (a.kind === 'read' && descriptions[a.candidate_id]) operation.documentedDescription = descriptions[a.candidate_id]
    return operation
  })
  const fields = {...target.values}
  if (changes.read_mode !== undefined) fields['device-read-mode'] = changes.read_mode
  if (changes.inter_read_ms !== undefined) fields['device-pause'] = String(changes.inter_read_ms)
  const devices = draft.devices.map(d => d.key === deviceKey ? {...d, values: fields, operations: [...operations, ...additions]} : d)
  const updated = { ...draft, devices }
  const {config, transport} = draftSnapshot(values, updated)
  if (configurationBytes(config, transport) > configurationLimits[transport]) return null
  return updated
}

export function message(error: unknown) {
  if (error instanceof GatewayRequestError && error.status === 403) return copy.errors.forbidden
  return (copy.errors as Record<string,string>)[error instanceof Error ? error.message : String(error)] ?? copy.errors.fallback
}
export const format = (template: string, values: Record<string, string | number>) => template.replace(/\{(\w+)\}/g, (_, k) => String(values[k] ?? ''))

export function fileData(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1] ?? '')
    reader.onerror = () => reject(new Error('unreadable_document'))
    reader.readAsDataURL(file)
  })
}

