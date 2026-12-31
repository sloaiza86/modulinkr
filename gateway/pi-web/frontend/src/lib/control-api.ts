import { displayActionName, displayUnit } from './catalog-presentation.ts'

export type ControlValue = number | boolean | boolean[]
export type ActivityState = 'queued' | 'sending' | 'accepted' | 'awaitingReading' | 'different' | 'verified' | 'unverified' | 'rejected' | 'executed' | 'uncertain' | 'error' | 'catalogChanged' | 'superseded' | 'unknown'
export type CatalogAction = {
  key: string; id: string; device: number; label: string; unit: string; kind: 'number' | 'switch' | 'select' | 'action'
  count: number; advanced: boolean; confirm: boolean; options: { value: number; label: string }[]; labels: string[]
  min?: number; max?: number; step?: number; fixed?: number; description?: string
  observed: ControlValue | null; fingerprint: string; definition: Record<string, unknown>
}
export type BackendOperation = { id: number; key: string; label: string; value: ControlValue; created: number; updated: number; state: string; verification: string; transport: string | null; action: CatalogAction | null; detail: string | null }
export type ControlData = { origin: number; actions: CatalogAction[]; operations: BackendOperation[]; unavailable: string | null; unavailableReason: 'identity' | 'catalog' | 'service' | 'delivery' | null; generatedAt: number | null; intervalMs: number | null; identity: string }
export class ControlApiError extends Error {
  status: number | null
  constructor(message: string, status: number | null = null) { super(message); this.status = status }
}
const record = (value: unknown): Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value)
const text = (value: unknown) => typeof value === 'string' && value.trim() ? value : null
export const actionKey = (device: number, id: string) => `${device}:${id}`
function valueOf(value: unknown): ControlValue | null {
  return finite(value) || typeof value === 'boolean' ? value : Array.isArray(value) && value.every((item) => typeof item === 'boolean') ? [...value] : null
}
export function catalogAction(raw: unknown): CatalogAction | null {
  const a = record(raw), ui = record(a.ui)
  const bits = a.function === 'write_single_coil' || a.function === 'write_multiple_coils'
  if (!text(a.id) || !Number.isInteger(a.device) || (a.device as number) < 0 || (a.device as number) > 3 || !Number.isInteger(a.count) || (a.count as number) < 1 || (a.count as number) > 125) return null
  const kind = ui.kind ?? (bits ? 'switch' : 'number')
  if (!['number', 'switch', 'select', 'action'].includes(String(kind)) || bits !== (kind === 'switch')) return null
  if (!['write_single_coil', 'write_multiple_coils', 'write_single_register', 'write_multiple_registers'].includes(String(a.function))) return null
  if (['min', 'max', 'step', 'value'].some((key) => key in ui && !finite(ui[key]))) return null
  if (ui.description != null && typeof ui.description !== 'string') return null
  const options = Array.isArray(ui.options) ? ui.options.flatMap((item) => { const option = record(item); return finite(option.value) && text(option.label) ? [{ value: option.value, label: option.label as string }] : [] }) : []
  if (kind === 'select' && (!options.length || options.length > 8 || options.length !== (ui.options as unknown[]).length || new Set(options.map((option) => option.value)).size !== options.length)) return null
  const observed = valueOf(record(a.observed).value)
  const labels = Array.isArray(ui.labels) ? ui.labels.map((label) => text(label) ?? '') : []
  const definition = { ...a }; delete definition.observed; delete definition.display_name
  return { key: actionKey(a.device as number, a.id as string), id: a.id as string, device: a.device as number, label: displayActionName(text(a.name) ?? text(a.display_name) ?? a.id as string, a.function), unit: displayUnit(text(a.unit) ?? ''), kind: kind as CatalogAction['kind'], count: a.count as number, advanced: ui.advanced === true, confirm: ui.confirm === true || kind === 'action' && ui.confirm !== false, options, labels, min: finite(ui.min) ? ui.min : undefined, max: finite(ui.max) ? ui.max : undefined, step: finite(ui.step) ? ui.step : undefined, fixed: finite(ui.value) ? ui.value : undefined, description: text(ui.description)?.trim(), observed, definition, fingerprint: JSON.stringify(definition) }
}
export function parseControlData(raw: unknown, origin: number): ControlData {
  const data = record(raw)
  if (data.origin !== origin || !Array.isArray(data.actions) || !Array.isArray(data.operations)) throw new ControlApiError('invalidResponse')
  const actions = data.actions.map(catalogAction)
  if (!text(data.unavailable) && actions.some((action) => action === null)) throw new ControlApiError('invalidCatalog')
  const validActions = actions.filter((action) => action !== null)
  if (new Set(validActions.map((action) => action.key)).size !== validActions.length) throw new ControlApiError('invalidCatalog')
  const operations = data.operations.flatMap((rawOperation) => {
    const op = record(rawOperation), a = catalogAction(op.action_info), value = valueOf(op.value)
    if (!Number.isInteger(op.id) || !finite(op.created) || !finite(op.updated) || value === null || !text(op.action) || !Number.isInteger(op.device)) throw new ControlApiError('invalidResponse')
    return [{ id: op.id as number, key: actionKey(op.device as number, op.action as string), label: a?.label ?? op.action as string, value, created: op.created * 1000, updated: op.updated * 1000, state: text(op.state) ?? 'unknown', verification: text(op.verification) ?? 'unavailable', transport: op.transport === 'lora' ? 'LoRa' : op.transport === 'nbiot' ? 'NB-IoT' : null, action: a, detail: text(op.detail) }]
  }).sort((a, b) => b.id - a.id)
  const period = record(data.reading_period), interval = period.interval_ms
  return { origin, actions: validActions, operations, unavailable: text(data.unavailable), unavailableReason: ['identity', 'catalog', 'service', 'delivery'].includes(String(data.unavailable_reason)) ? data.unavailable_reason as ControlData['unavailableReason'] : null, generatedAt: finite(data.generated_at) ? data.generated_at * 1000 : null, intervalMs: Number.isInteger(interval) && (interval as number) >= 100 && (interval as number) <= 4294967295 && finite(period.confirmed_at) && period.source === 'config_read' ? interval as number : null, identity: JSON.stringify(record(data.catalog_identity)) }
}
// Este límite solo libera el control. Una lectura tardía puede confirmar el resultado.
export const readbackTimeout = (period: number | null) => Math.min(30000, Math.max(5000, period ?? 30000))

export function operationState(operation: BackendOperation, intervalMs: number | null, now: number): ActivityState {
  if (operation.state === 'queued') return 'queued'
  if (operation.state === 'sent') return 'sending'
  if (operation.state === 'accepted') return 'accepted'
  if (operation.state === 'rejected') return 'rejected'
  if (operation.state === 'error') return 'error'
  if (['uncertain', 'unconfirmed'].includes(operation.state)) return 'uncertain'
  if (operation.state !== 'confirmed') return 'unknown'
  if (operation.verification === 'verified') return 'verified'
  if (operation.verification === 'catalog_changed') return 'catalogChanged'
  if (operation.verification === 'superseded') return 'superseded'
  if (operation.action?.kind === 'action') return 'executed'
  if (operation.verification === 'different') return 'different'
  if (operation.verification !== 'pending') return 'unverified'
  return now < operation.updated + readbackTimeout(intervalMs) ? 'awaitingReading' : 'unverified'
}
export const pendingActivity = (state: ActivityState) => ['queued', 'sending', 'accepted', 'awaitingReading'].includes(state)
export function validControlValue(action: CatalogAction, value: unknown): value is ControlValue {
  if (action.kind === 'switch') {
    const bits = typeof value === 'boolean' ? [value] : value
    return (action.definition.function !== 'write_single_coil' || action.count === 1) && Array.isArray(bits) && bits.length === action.count && bits.every((bit) => typeof bit === 'boolean')
  }
  if (!finite(value) || action.min !== undefined && value < action.min || action.max !== undefined && value > action.max) return false
  if (action.kind === 'action' && value !== action.fixed || action.kind === 'select' && !action.options.some((option) => option.value === value)) return false
  if (action.step !== undefined) { const ticks = (value - (action.min ?? 0)) / action.step; if (!(action.step > 0) || Math.abs(ticks - Math.round(ticks)) > 1e-5) return false }
  const a = action.definition, scale = a.scale ?? 1, offset = a.offset ?? 0
  const wide = ['uint32', 'int32', 'float32'].includes(String(a.type))
  if (action.count !== (wide ? 2 : 1) || wide && a.function === 'write_single_register') return false
  if (!finite(scale) || scale === 0 || !finite(offset)) return false
  const raw = (value - offset) / scale
  if (!Number.isFinite(raw)) return false
  if (a.type === 'float32') return Number.isFinite(Math.fround(raw))
  const limits: Record<string, [number, number]> = { uint16: [0, 65535], int16: [-32768, 32767], uint32: [0, 4294967295], int32: [-2147483648, 2147483647] }
  const range = limits[String(a.type)]
  return Boolean(range && Math.round(raw) >= range[0] && Math.round(raw) <= range[1] && Math.abs(raw - Math.round(raw)) <= 1e-5)
}
export async function controlFetch(origin: number, signal: AbortSignal, body?: { device: number; action: string; value: ControlValue }, expected?: Record<string, unknown>): Promise<unknown> {
  let response: Response
  const headers: Record<string, string> = { 'Content-Type': 'application/json', 'X-Modulinkr-Command': '1' }
  if (expected) for (const [key, value] of Object.entries(expected)) if (value !== null && value !== undefined) headers[key] = String(value)
  try { response = await fetch(`/api/comandos/nodos/${origin}`, { method: body ? 'POST' : 'GET', credentials: 'same-origin', cache: 'no-store', headers: body ? headers : undefined, body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.any([signal, AbortSignal.timeout(12000)]) }) }
  catch { throw new ControlApiError(body ? 'ambiguous' : 'connection') }
  const payload = await response.json().catch(() => null)
  if (!response.ok) throw new ControlApiError(text(record(payload).detail) ?? 'requestFailed', response.status)
  return payload
}
