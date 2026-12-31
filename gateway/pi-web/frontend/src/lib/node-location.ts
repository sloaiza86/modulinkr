import copy from '../locales/node-map.catalog.ts'

type Values = Record<string, string | boolean>
type ObjectValue = Record<string, unknown>
const record = (value: unknown): ObjectValue => value !== null && typeof value === 'object' && !Array.isArray(value) ? value as ObjectValue : {}
const number = (value: unknown) => typeof value === 'string' && !value.trim() ? NaN : Number(value)

export function locationValues(input: unknown): Values {
  const location = record(input), initial = record(location.initial), mapping = record(location.modbus)
  return {
    'f-location-source': String(location.source ?? 'none'),
    'f-location-latitude': String(initial.latitude ?? ''), 'f-location-longitude': String(initial.longitude ?? ''),
    'f-location-device': String(mapping.slave_id ?? ''),
    'f-location-latitude-read': String(mapping.latitude_read_id ?? ''),
    'f-location-longitude-read': String(mapping.longitude_read_id ?? ''),
    'f-location-fix-read': String(mapping.fix_read_id ?? 'none'),
    'f-location-fix-values': Array.isArray(mapping.valid_fix_values) ? mapping.valid_fix_values.join(', ') : '',
    'f-location-max-age': String(mapping.max_age_s ?? 60),
  }
}

export function applyLocationValues(node: ObjectValue, values: Values) {
  const source = values['f-location-source']
  if (source === undefined) return
  if (source === 'none') { delete node.location; return }
  const initial = {latitude: number(values['f-location-latitude']), longitude: number(values['f-location-longitude'])}
  node.location = {initial, source, ...(source === 'modbus' && {modbus: {
    slave_id: number(values['f-location-device']), latitude_read_id: values['f-location-latitude-read'],
    longitude_read_id: values['f-location-longitude-read'], max_age_s: number(values['f-location-max-age']),
    ...(values['f-location-fix-read'] && values['f-location-fix-read'] !== 'none' && {
      fix_read_id: values['f-location-fix-read'], valid_fix_values: String(values['f-location-fix-values'] ?? '').split(',').map(value => number(value.trim())),
    }),
  }})}
}

export function validateNodeLocation(configuration: unknown): Record<string, string> {
  const root = record(configuration), location = record(record(root.node).location)
  if (!Object.keys(location).length) return {}
  const errors: Record<string, string> = {}, initial = record(location.initial)
  if (!['fixed','modbus'].includes(String(location.source))) errors['f-location-source'] = copy.form.invalidSource
  for (const [key, limit] of [['latitude', 90], ['longitude', 180]] as const) {
    const value = initial[key]
    if (typeof value !== 'number' || !Number.isFinite(value) || Math.abs(value) > limit)
      errors[`f-location-${key}`] = copy.form.invalidCoordinates.replace('{min}', String(-limit)).replace('{max}', String(limit))
  }
  if (location.source !== 'modbus') return errors
  const mapping = record(location.modbus), raw = record(root.modbus).devices
  const devices = Array.isArray(raw) ? raw.map(record) : []
  const matchingDevices = devices.filter(item => item.slave_id === mapping.slave_id)
  if (matchingDevices.length !== 1 || !Number.isInteger(mapping.slave_id) || Number(mapping.slave_id) < 1 || Number(mapping.slave_id) > 247)
    errors['f-location-device'] = copy.form.invalidDevice
  const reads: ObjectValue[] = devices.flatMap(item => (Array.isArray(item.reads) ? item.reads.map(record) : []).map(reading => ({...reading, slave_id: item.slave_id})))
  const ids = ['latitude_read_id', 'longitude_read_id', ...('fix_read_id' in mapping ? ['fix_read_id'] : [])]
  const fields = ['latitude', 'longitude', 'fix']
  ids.forEach((key, index) => {
    const id = mapping[key], matches = reads.filter(reading => reading.id === id)
    const reading = matches[0]
    if (typeof id !== 'string' || !/^[a-z0-9_]{2,8}$/.test(id) || matches.length !== 1 ||
        reading?.slave_id !== mapping.slave_id || !['read_holding_registers','read_input_registers'].includes(String(reading?.function)) ||
        !Number.isFinite(Number(reading?.scale ?? 1)) || Number(reading?.scale ?? 1) === 0 || !Number.isFinite(Number(reading?.offset ?? 0)) ||
        ids.some(other => other !== key && mapping[other] === id)) errors[`f-location-${fields[index]}-read`] = copy.form.invalidRead
  })
  if (!Number.isInteger(mapping.max_age_s) || Number(mapping.max_age_s) < 1 || Number(mapping.max_age_s) > 86400)
    errors['f-location-max-age'] = copy.form.invalidAge
  if ('fix_read_id' in mapping) {
    const values = mapping.valid_fix_values
    if (!Array.isArray(values) || !values.length || values.length > 8 || values.some(value => typeof value !== 'number' || !Number.isFinite(value)) || new Set(values).size !== values.length)
      errors['f-location-fix-values'] = copy.form.invalidFix
  }
  return errors
}

export type NodeLocation = {node_id: number; device_uid: string; name: string; status: keyof typeof copy.statuses; identity_conflict?: boolean; latitude: number | null; longitude: number | null; captured_at: number | null}
export type LocationSnapshot = {checked_at: number; nodes: NodeLocation[]}
export const hasPosition = (node: NodeLocation): node is NodeLocation & {latitude: number; longitude: number} =>
  typeof node.latitude === 'number' && Number.isFinite(node.latitude) && Math.abs(node.latitude) <= 90 &&
  typeof node.longitude === 'number' && Number.isFinite(node.longitude) && Math.abs(node.longitude) <= 180 &&
  ['fixed','initial','gps','last_known'].includes(node.status)

export function locationBounds(nodes: NodeLocation[]): [[number, number], [number, number]] | null {
  const points = nodes.filter(hasPosition)
  if (!points.length) return null
  const latitudes = points.map(point => point.latitude)
  const longitudes = points.map(point => point.longitude < 0 ? point.longitude + 360 : point.longitude).sort((a,b) => a-b)
  let gap = -1, start = 0
  for (let i=0; i<longitudes.length; i++) {
    const width = (i+1 === longitudes.length ? longitudes[0]+360 : longitudes[i+1])-longitudes[i]
    if (width > gap) { gap = width; start = (i+1)%longitudes.length }
  }
  const west = longitudes[start], east = west+360-gap
  return [[west > 180 ? west-360 : west, Math.min(...latitudes)], [west > 180 ? east-360 : east, Math.max(...latitudes)]]
}
