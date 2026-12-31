import { validUnitLabel } from '../lib/catalog-presentation.ts'
import { configurationBytes, configurationLimits } from '../lib/node-configuration.ts'
import copy from './admin-copy.catalog.ts'
import catalog from './admin-fields.catalog.ts'
import type { Values } from './admin-primitives'
import assistant from './modbus-assistant.catalog.ts'
import { validateReviewFields } from './review-validation.ts'
import { duplicateReadId, operationConfig, type Device } from './settings-model.ts'

const bytes = (value: string) => new TextEncoder().encode(value).length
const limits = { 'f-name': 32, 'f-mbroker': 48, 'f-apn': 32, 'device-name': 16, 'operation-id': 8, 'operation-name': 32 }
const invalid = assistant.errors.invalid_input
type Errors = Record<string, string>

export function nodeFieldErrors(values: Values, names: string[]): Errors {
  const errors = validateReviewFields(values, catalog.fields, names, copy.validation)
  for (const name of names) {
    const field = catalog.fields[name as keyof typeof catalog.fields]
    if (!field) continue
    const value = String(values[name] ?? '')
    const limit = limits[name as keyof typeof limits]
    if ((limit || (field.type === 'number' && !name.startsWith('operation-'))) && !value.trim()) {
      errors[name] = copy.validation.required
    } else if ((limit && bytes(value) > limit) || value.includes('\0') ||
      (['f-apnuser', 'f-apnpass'].includes(name) && bytes(value) > 16)) {
      errors[name] = invalid
    } else if (field.type === 'number' && (!('step' in field) || field.step !== 'any') && value && !Number.isInteger(Number(value))) {
      errors[name] = copy.validation.number
    } else if (field.type === 'select' && name !== 'f-lora-nodo' &&
      !field.options.some(option => option.value === value)) errors[name] = invalid
  }
  return errors
}

export function deviceErrors(devices: Device[]): Errors {
  if (!devices.length) return { devices: copy.node.noDevices }
  if (devices.length > 4) return { devices: assistant.errors.device_capacity }
  const addresses = new Set<number>()
  let reads = 0
  for (const device of devices) {
    const fields = nodeFieldErrors(device.values, ['device-name', 'device-address', 'device-read-mode', 'device-pause'])
    if (Object.keys(fields).length) return fields
    const address = Number(device.values['device-address'])
    if (addresses.has(address)) return { 'device-address': assistant.errors.device_capacity }
    addresses.add(address)
    const ids = new Set<string>()
    let writes = 0
    for (const op of device.operations) {
      const { values } = op
      const errors = nodeFieldErrors(values, ['operation-id', 'operation-name', 'operation-address', 'operation-count',
        'operation-scale', 'operation-offset'])
      if (Object.keys(errors).length) return errors
      const id = String(values['operation-id'])
      if (op.kind === 'write' && !/^[a-z0-9_]{2,8}$/.test(id)) return { 'operation-id': assistant.errors.invalid_existing_id }
      if (ids.has(id)) return { 'operation-id': assistant.errors.device_capacity }
      ids.add(id)
      if (op.kind === 'read') reads++
      else writes++
      const raw = operationConfig(op)
      const count = Number(raw.count)
      if (Number(raw.address) + count > 65536) return { 'operation-address': invalid }
      const wide = ['uint32', 'int32', 'float32'].includes(String(raw.type))
      if ((raw.function !== 'write_multiple_coils' && count !== (wide ? 2 : 1)) ||
          (raw.function === 'write_single_register' && wide)) return { 'operation-count': invalid }
      if (wide && !raw.byte_order) return { 'operation-order': copy.validation.required }
      if (op.kind === 'write' && raw.scale === 0) return { 'operation-scale': invalid }
      if (!validUnitLabel(String(raw.unit ?? ''))) return { 'operation-unit': copy.node.unitInvalid }
      if (raw.ui && bytes(JSON.stringify(raw.ui)) > 320) return { 'operation-description': assistant.errors.description_too_long }
    }
    if (writes > 4) return { devices: assistant.errors.device_capacity }
  }
  if (reads > 8 || duplicateReadId(devices) !== undefined) return { devices: assistant.errors.node_capacity }
  return {}
}

export function nodeDraftErrors(values: Values, devices: Device[], config: Record<string, unknown>): Errors {
  const transport = values['f-fuente'] === 'lora' ? 'mesh' : 'usb'
  const errors = deviceErrors(devices)
  if (configurationBytes(config, transport) > configurationLimits[transport])
    errors.configuration = assistant.errors.configuration_size
  return errors
}
