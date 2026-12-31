export type RawMode = 'guided' | 'manual'
type RawEntry = { name: string; id: string; unit: string; address: number; count: number }
export type RawDevice = {
  name: string; slave_id: number
  reads: (RawEntry & { function: number })[]
  writes: (RawEntry & { function: string } & Record<string, unknown>)[]
}
export type RawNode = { node_id: number; device_uid: string; name: string; signature: number; catalog_revision: string; devices: RawDevice[]; unavailable: string | null }
export type RawOperation = { id: number; node_id: number; node_name: string; slave_id: number; request_hex: string; response_hex: string | null; state: string; modbus_status: number | null; duration_ms: number | null; created: number; updated: number; sent_at: number; transport: string; error: string | null }
export const rawActive = (state: string) => ['queued', 'sending', 'sent', 'accepted'].includes(state)
export const rawFunctions = [1, 2, 3, 4, 5, 6, 15, 16] as const
export type RawField = 'slave' | 'address' | 'count' | 'values'
type RawLimits = { minimum?: number; maximum?: number; expected?: number }
export class RawValidationError extends Error {
  readonly code: string
  readonly field: RawField | null
  readonly limits: RawLimits
  constructor(code: string, field: RawField | null = null, limits: RawLimits = {}) { super(code); this.code = code; this.field = field; this.limits = limits }
}
const fail = (code: string, field: RawField | null = null, limits: RawLimits = {}): never => { throw new RawValidationError(code, field, limits) }

export function crc16(bytes: number[]): number {
  let crc = 0xffff
  for (const byte of bytes) {
    crc ^= byte
    for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ (crc & 1 ? 0xa001 : 0)
  }
  return crc
}
export const formatHex = (bytes: number[]) => bytes.map(value => value.toString(16).padStart(2, '0').toUpperCase()).join(' ')
export function parseHex(text: string): number[] {
  const compact = text.replace(/\s/g, '')
  if (!compact || compact.length % 2 || !/^[0-9a-f]+$/i.test(compact)) return fail('invalid_hex')
  if (compact.length > 512) return fail('invalid_length')
  return compact.match(/../g)!.map(value => Number.parseInt(value, 16))
}
export function rawInteger(text: string, maximum = 65535, field: RawField | null = null, minimum = 0): number {
  if (!/^(?:\d+|0x[0-9a-f]+)$/i.test(text.trim())) return fail('invalid_value', field, { minimum, maximum })
  const value = Number(text.trim())
  if (!Number.isSafeInteger(value) || value < minimum || value > maximum) return fail('invalid_value', field, { minimum, maximum })
  return value
}
function appendCrc(bytes: number[]) { const crc = crc16(bytes); return [...bytes, crc & 255, crc >>> 8] }
function hasCrc(bytes: number[]) { return bytes.length >= 4 && crc16(bytes.slice(0, -2)) === (bytes.at(-2)! | bytes.at(-1)! << 8) }
export function calculateCrc(text: string): string {
  let bytes = parseHex(text)
  if (hasCrc(bytes)) return formatHex(bytes)
  const fn = bytes[1]
  const size = [1, 2, 3, 4, 5, 6].includes(fn) ? 6 : [15, 16].includes(fn) && bytes.length >= 7 ? 7 + bytes[6] : null
  if (size !== null) {
    if (bytes.length === size + 2) bytes = bytes.slice(0, -2)
    else if (bytes.length !== size) return fail('invalid_length')
  }
  if (bytes.length < 2 || bytes.length > 254) return fail('invalid_length')
  return formatHex(appendCrc(bytes))
}
export function validateFrame(bytes: number[], slave: number): { modifying: boolean } {
  if (bytes.length < 4 || bytes.length > 256) return fail('invalid_length')
  if (slave < 1 || slave > 247 || bytes[0] !== slave) return fail('invalid_slave')
  const fn = bytes[1]
  if (fn < 1 || fn > 127) return fail('invalid_function')
  if (!hasCrc(bytes)) return fail('invalid_crc')
  if (rawFunctions.includes(fn as typeof rawFunctions[number])) {
    if (bytes.length < 8) return fail('invalid_length')
    const address = bytes[2] * 256 + bytes[3]
    let count = bytes[4] * 256 + bytes[5]
    if (fn <= 4) {
      if (bytes.length !== 8 || count < 1 || count > (fn < 3 ? 2000 : 125)) return fail('invalid_quantity')
    } else if (fn === 5 || fn === 6) {
      if (bytes.length !== 8 || (fn === 5 && count !== 0 && count !== 0xff00)) return fail('invalid_value')
      count = 1
    } else {
      const size = fn === 15 ? Math.ceil(count / 8) : count * 2
      if (count < 1 || count > (fn === 15 ? 1968 : 123) || bytes[6] !== size || bytes.length !== size + 9) return fail('invalid_quantity')
      if (fn === 15 && count % 8 && bytes.at(-3)! >>> (count % 8)) return fail('invalid_value')
    }
    if (address + count > 65536) return fail('invalid_address')
  }
  return { modifying: ![1, 2, 3, 4].includes(fn) }
}
export function buildGuided(slave: number, fn: number, addressText: string, countText: string, valueText: string): number[] {
  if (!Number.isInteger(slave) || slave < 1 || slave > 247) return fail('invalid_slave', 'slave', { minimum: 1, maximum: 247 })
  const address = rawInteger(addressText, 65535, 'address')
  if (!rawFunctions.includes(fn as typeof rawFunctions[number])) return fail('invalid_function')
  const maximum = fn < 3 ? 2000 : fn === 15 ? 1968 : fn === 16 ? 123 : 125
  const count = [5, 6].includes(fn) ? 1 : rawInteger(countText, maximum, 'count', 1)
  if (address + count > 65536) return fail('invalid_address', 'address', { minimum: 0, maximum: 65536 - count })
  const word = (value: number) => [value >>> 8, value & 255]
  let bytes = [slave, fn, ...word(address)]
  if (fn <= 4) bytes.push(...word(count))
  else if (fn === 5) {
    const value = rawInteger(valueText, 1, 'values')
    bytes.push(value ? 255 : 0, 0)
  } else if (fn === 6) bytes.push(...word(rawInteger(valueText, 65535, 'values')))
  else {
    const tokens = valueText.trim().split(/[\s,;]+/).filter(Boolean)
    if (tokens.length !== count) return fail('invalid_quantity', 'values', { expected: count })
    const values = tokens.map(value => rawInteger(value, fn === 15 ? 1 : 65535, 'values'))
    const payload = fn === 15 ? Array.from({ length: Math.ceil(count / 8) }, (_, index) => values.slice(index * 8, index * 8 + 8).reduce((sum, bit, offset) => sum | bit << offset, 0)) : values.flatMap(word)
    bytes.push(...word(count), payload.length, ...payload)
  }
  bytes = appendCrc(bytes)
  validateFrame(bytes, slave)
  return bytes
}
export function decodeResponse(request: number[], response: number[]): { kind: string; values?: number[]; exception?: number } {
  if (!response.length) return { kind: 'empty' }
  if (response.length < 4 || !hasCrc(response)) return { kind: 'invalid_crc' }
  if (response[0] !== request[0] || (response[1] !== request[1] && response[1] !== (request[1] | 128))) return { kind: 'invalid_response' }
  if (response[1] & 128) return response.length === 5 ? { kind: 'exception', exception: response[2] } : { kind: 'invalid_response' }
  if (request[1] <= 4) {
    const count = request[4] * 256 + request[5], bytes = request[1] < 3 ? Math.ceil(count / 8) : 2 * count
    if (response.length !== bytes + 5 || response[2] !== bytes) return { kind: 'invalid_response' }
    return request[1] < 3 ? { kind: 'bits', values: Array.from({ length: count }, (_, i) => response[3 + Math.floor(i / 8)] >>> (i % 8) & 1) }
      : { kind: 'registers', values: Array.from({ length: count }, (_, i) => response[3 + 2 * i] * 256 + response[4 + 2 * i]) }
  }
  if ([5, 6, 15, 16].includes(request[1])) return response.length === 8 && response.slice(0, 6).every((v, i) => v === request[i]) ? { kind: 'write' } : { kind: 'invalid_response' }
  return { kind: 'raw' }
}
