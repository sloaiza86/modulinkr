import { catalogAction, validControlValue, type CatalogAction } from './control-api.ts'
import { displayUnit } from './catalog-presentation.ts'
import { buildGuided, formatHex, rawInteger, RawValidationError, type RawDevice, type RawNode } from './modbus-raw.ts'

export const nodeKey = (node: RawNode) => [node.node_id, node.device_uid, node.signature, node.catalog_revision].join(':')

export type PickerItem = { label: string; fn: number; address: number; count: number; action?: CatalogAction }
export type GuidedValues = { slave: string; fn: number; address: string; count: string; words: string }
export type PickerDraft = GuidedValues & { key: string; device: string }

const writeFunctions = new Map([
  ['write_single_coil', 5], ['write_single_register', 6], ['write_multiple_coils', 15], ['write_multiple_registers', 16],
])

export function pickerItems(device: RawDevice | undefined, write: boolean): PickerItem[] {
  if (!device) return []
  if (!write) return (device.reads ?? []).flatMap(read => {
    if (![1, 2, 3, 4].includes(read.function)) return []
    const unit = displayUnit(read.unit || '')
    return [{ label: (read.name || read.id) + (unit ? ' (' + unit + ')' : ''), fn: read.function, address: read.address, count: read.count }]
  })
  return (device.writes ?? []).flatMap(write => {
    const action = catalogAction(write)
    const fn = writeFunctions.get(write.function)
    if (!action || !fn) return []
    return [{ label: action.label, fn, address: write.address, count: action.count, action }]
  })
}

// Se reproduce el orden de los bytes del nodo después de validar el valor físico con el mismo contrato que Controles.
export function registerWords(action: CatalogAction, value: unknown): string {
  if (!validControlValue(action, value)) throw new RawValidationError('invalid_value', 'values')
  if (typeof value !== 'number') return (Array.isArray(value) ? value : [value]).map(Number).join(' ')
  const { type, scale = 1, offset = 0, byte_order: order } = action.definition
  const raw = (value - Number(offset)) / Number(scale)
  if (action.count === 1) return String(Math.round(raw) & 0xffff)
  if (typeof order !== 'string' || !['ABCD', 'BADC', 'CDAB', 'DCBA'].includes(order)) throw new RawValidationError('invalid_request')
  const view = new DataView(new ArrayBuffer(4))
  if (type === 'float32') view.setFloat32(0, raw)
  else view.setUint32(0, Math.round(raw))
  const bytes = Array.from(order, letter => view.getUint8('ABCD'.indexOf(letter)))
  return [bytes[0] * 256 + bytes[1], bytes[2] * 256 + bytes[3]].join(' ')
}

export function previewGuided(values: GuidedValues) {
  const { slave, fn, address, count, words } = values
  const target = rawInteger(slave, 247, 'slave', 1)
  const frame = formatHex(buildGuided(target, fn, address, count, words))
  return { values: { ...values, slave: String(target) }, frame }
}
