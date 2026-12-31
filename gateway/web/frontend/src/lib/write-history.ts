import { displayUnit } from './catalog-presentation.ts'
import { historyDevice, historySources, isWrite } from './history-selection.ts'
import { localizedDateFormat } from './locale.ts'
import { formatMeasurement, measurementLocale } from './measurement.ts'
import messages from '../locales/messages.catalog.ts'
import admin from '../review/admin-copy.catalog.ts'
import review from '../review/review-copy.catalog.ts'
import type { ViewPeriod } from '../review/history-model.ts'

export type WriteRecord = {
  series_id: string
  event_id: string
  requested_at: string
  origin: number
  node_name: string | null
  device: number | null
  device_name: string | null
  action_key: string | null
  name: string | null
  kind: string | null
  value: number | string | boolean | (number | boolean)[] | null
  unit: string | null
  state: string
}

export type WriteOption = Pick<WriteRecord, 'origin' | 'node_name' | 'device' | 'device_name' | 'name' | 'unit'> & { id: string }
export type WritePage = { writes: WriteRecord[]; next_cursor: string | null }

const copy = review.visualization.writeHistory
const [date, node, device] = review.visualization.csvColumns
const time = localizedDateFormat({ dateStyle: 'medium', timeStyle: 'medium' })
const number = new Intl.NumberFormat(measurementLocale, { maximumSignificantDigits: 15, useGrouping: false })
export const writeColumns = [date, node, device, copy.order, copy.requested, copy.result]

function rangeQuery(period: ViewPeriod) {
  return new URLSearchParams({ start: new Date(period.start).toISOString(), end: new Date(period.end).toISOString() })
}

export function writeCatalogPath(period: ViewPeriod) {
  return '/api/datos/writes/catalog?' + rangeQuery(period)
}

export function writePath(period: ViewPeriod, before: string | null, limit = 50, selected: readonly string[] = []) {
  const params = rangeQuery(period)
  params.set('limit', String(limit))
  for (const id of selected) params.append('series', id)
  if (before) params.set('before', before)
  return '/api/datos/writes?' + params
}

export function splitSelection(ids: readonly string[]) {
  return { readings: ids.filter(id => !isWrite(id)), writes: ids.filter(isWrite) }
}

export function writeOptions(options: readonly WriteOption[], nodes: readonly { node_id: number, name: string }[]) {
  const sources = historySources(nodes)
  return options.map(option => {
    const peers = sources.filter(({node}) => node.node_id === option.origin)
    const matches = peers.length > 1 ? peers.filter(({node}) => node.name === option.node_name) : peers
    const source = matches.length === 1 ? matches[0] : undefined
    return {
      ...(source?.catalogKey ? { catalogKey: source.catalogKey } : {}),
      id: option.id, origin: option.origin, deviceIndex: option.device ?? undefined,
      name: option.name || admin.unknown,
      node: source?.name || option.node_name || messages.operationalLog.node.replace('{id}', String(option.origin)),
      unit: displayUnit(option.unit ?? ''),
      device: historyDevice(option.device_name, option.device),
    }
  })
}

function requestedValue(record: WriteRecord) {
  if (record.kind === 'action') return copy.notApplicable
  if (record.value == null) return admin.unknown
  const values = Array.isArray(record.value) ? record.value : [record.value]
  const formatted = values.map(value => {
    if (typeof value === 'boolean') return value ? copy.yes : copy.no
    return typeof value === 'number' ? number.format(value) : value
  })
  return formatMeasurement(formatted.join(' · '), displayUnit(record.unit ?? ''))
}

export function writeCells(record: WriteRecord) {
  const nodeNumber = messages.operationalLog.node.replace('{id}', String(record.origin))
  const states: Record<string, string> = messages.operationalLog.states
  return [
    time.format(new Date(record.requested_at)),
    record.node_name ? record.node_name + ' · ' + nodeNumber : nodeNumber,
    historyDevice(record.device_name, record.device) || admin.unknown,
    record.name || record.action_key || admin.unknown,
    requestedValue(record),
    Object.hasOwn(states, record.state) ? states[record.state] : admin.unknown,
  ]
}

function csvRow(values: string[]) {
  return values.map(value => {
    const text = /^\s*[=+@-]|^[\t\r\n]/.test(value) && !/^-\d+([.,]\d+)?([ \u00a0\u202f][\p{L}\d%°/²³]+)*$/u.test(value) ? "'" + value : value
    return '"' + text.replaceAll('"', '""') + '"'
  }).join(',') + '\r\n'
}

// La gráfica, la tabla y la exportación comparten la misma consulta, incluidas las páginas posteriores.
export async function collectWrites(path: string, load: (path: string) => Promise<WritePage>) {
  const rows: WriteRecord[] = []
  const seen = new Set<string>()
  let cursor: string | null = null
  do {
    const page: WritePage = await load(cursor ? path + '&' + new URLSearchParams({ before: cursor }) : path)
    rows.push(...page.writes)
    cursor = page.next_cursor
    if (cursor && (!page.writes.length || seen.has(cursor))) throw new Error('write_history_invalid_cursor')
    if (cursor) seen.add(cursor)
  } while (cursor)
  return rows
}

export function writeCsv(records: readonly WriteRecord[]) {
  return '\ufeff' + csvRow(writeColumns) + records.map(row => {
    const cells = writeCells(row)
    cells[0] = row.requested_at
    return csvRow(cells)
  }).join('')
}

export function writeOutcome(state: string) {
  if (['failed', 'error', 'rejected', 'expired', 'timeout'].includes(state)) return 'failed'
  if (['confirmed', 'completed', 'done', 'applied', 'verified'].includes(state)) return 'confirmed'
  return 'unconfirmed'
}

export type WriteOutcome = ReturnType<typeof writeOutcome>
export type WriteMarker = { timestamp: number; records: WriteRecord[]; outcome: WriteOutcome }

// Se reserva un área táctil por marca y se conserva la hora original de cada orden.
export function groupWriteMarkers(records: readonly WriteRecord[], period: ViewPeriod, width: number, spacing = 44) {
  const duration = period.end - period.start
  if (width <= 0 || duration <= 0 || !Number.isFinite(width)) return []
  const gap = duration * spacing / width
  const ordered = records.map(record => ({ record, timestamp: Date.parse(record.requested_at) }))
    .filter(({ timestamp }) => timestamp >= period.start && timestamp <= period.end)
    .sort((a, b) => a.timestamp - b.timestamp)
  const groups: WriteMarker[] = []
  for (const { record, timestamp } of ordered) {
    const last = groups.at(-1)
    const outcome = writeOutcome(record.state)
    if (!last || timestamp - last.timestamp >= gap) {
      groups.push({ timestamp, records: [record], outcome })
      continue
    }
    last.records.push(record)
    if (outcome === 'failed' || last.outcome === 'confirmed') last.outcome = outcome
  }
  // Se acerca el contador al centro de sus órdenes sin invadir la marca siguiente.
  for (let index = groups.length - 1; index >= 0; index--) {
    const group = groups[index]
    if (group.records.length === 1) continue
    const end = Date.parse(group.records.at(-1)!.requested_at)
    const center = (group.timestamp + end) / 2
    group.timestamp = Math.min(center, (groups[index + 1]?.timestamp ?? Infinity) - gap)
    group.records.reverse()
  }
  return groups
}
