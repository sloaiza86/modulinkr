import { catalogAction, type CatalogAction } from './control-api.ts'
import { gatewayStatus, systemObservation, type GatewayStatus, type LiveMetrics } from './system-status.ts'
import { serverStatus } from './server-status.ts'
import type { CommunicationNotice, EquipmentKind, TechnologyReading } from './network-status.ts'
import { gatewayTechnologies, nodeTechnologies, observationUnavailable } from './network-status.ts'
import type { DemoNodeReading, HistoryCatalogStatus, MetricPoint } from './demo-metrics'
import type { NodeDiagnostic } from './demo-node-detail'
import type { HistoryPoint } from './demo-reading-history'
import type { HistoryInterval } from './history-period'
import { displayUnit } from './catalog-presentation.ts'
import type { TransportHistory } from './history-transport'
import messages from '../locales/messages.catalog.ts'

type ObjectValue = Record<string, unknown>
export type LiveEquipment = {
  id: string
  origin?: number
  deviceUid?: string
  name: string
  subtitle: string
  kind: EquipmentKind
  gatewayIdentity?: { address: string | null; physicalId: string | null }
  online: boolean | null
  configuration?: { transport?: { lora?: { send_interval_ms?: number } } }
  lastReadingSeconds?: number
  lastSeenSeconds?: number
  communicationNotice?: CommunicationNotice
  technologies: TechnologyReading[]
  controls?: CatalogAction[]
  readings: DemoNodeReading[]
  allReadings: DemoNodeReading[]
  diagnostics: NodeDiagnostic
}
export type LiveNetwork = { observation?: Pick<ReturnType<typeof systemObservation>, 'local' | 'cloud' | 'time'>; gateway: GatewayStatus; server: ReturnType<typeof serverStatus>; equipment: LiveEquipment[]; metrics: LiveMetrics; generatedAt: number; deployment: string; known: boolean; confirmedEmpty: boolean; stale?: boolean }
const obj = (value: unknown): ObjectValue => value !== null && typeof value === 'object' && !Array.isArray(value) ? value as ObjectValue : {}
const objects = (value: unknown): ObjectValue[] => Array.isArray(value) ? value.map(obj) : []
export const finite = (value: unknown): number | null => typeof value === 'number' && Number.isFinite(value) ? value : null
const text = (value: unknown): string | null => typeof value === 'string' && value.trim() ? value : null
const boolean = (value: unknown): boolean | null => typeof value === 'boolean' ? value : null
const age = (now: number, value: unknown) => { const at = finite(value); return at !== null && at > 0 && at <= now ? Math.floor(now - at) : undefined }
const unsignedHealthValue = (value: unknown) => typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 0xffffffff ? value : undefined
import { apiGet, SessionExpired } from './api-session.ts'
export { apiGet, SessionExpired }
export function readingLabel(reading: DemoNodeReading, labels: Record<string, unknown>) {
  return reading.label ?? (typeof labels[reading.id] === 'string' ? labels[reading.id] as string : reading.id)
}
export function readingValue(reading: DemoNodeReading) {
  return reading.live ? reading.value ?? null : reading.points.at(-1)?.value ?? null
}
export function unobservedNetwork(previous: LiveNetwork, now = Date.now()): LiveNetwork {
  const names = { lora: 'LoRa', modbus: 'Modbus', nbiot: 'NB-IoT', mqtt: 'MQTT' }
  const elapsed = Math.max(0, Math.floor((now - previous.generatedAt) / 1000))
  const gateway = gatewayStatus(null)
  return { ...previous, observation: undefined, gateway, server: serverStatus(null), generatedAt: previous.generatedAt + elapsed * 1000, stale: true, known: false, confirmedEmpty: false, metrics: gateway.metrics, equipment: previous.equipment.map((equipment) => ({
    ...equipment, online: null,
    lastReadingSeconds: equipment.lastReadingSeconds === undefined ? undefined : equipment.lastReadingSeconds + elapsed,
    lastSeenSeconds: equipment.lastSeenSeconds === undefined ? undefined : equipment.lastSeenSeconds + elapsed,
    readings: equipment.readings.map((reading) => ({ ...reading, points: reading.points.map((point) => ({ ...point, hour: point.hour - elapsed / 3600 })) })),
    ...(equipment.kind !== 'gateway' && { communicationNotice: { kind: 'unconfirmed' as const, description: messages.network.communication.nodeQueryError } }),
    technologies: equipment.technologies.map(({ technology }) => ({ technology, state: 'unknown' as const, signal: 'unconfirmed' as const, label: messages.network.communication.queryError.replace('{protocol}', names[technology]) })),
  })) }
}
export function historySeries(payload: unknown, channel: number): { points: HistoryPoint[]; bucketSeconds: number; sources?: TransportHistory } {
  const series = objects(obj(payload).series).find((item) => item.channel_id === channel)
  const parse = (rows: unknown): HistoryPoint[] => (Array.isArray(rows) ? rows : []).flatMap((row: unknown) => {
    if (!Array.isArray(row)) return []
    const at = finite(row[0]); return at === null ? [] : [{ timestamp: at * 1000, value: finite(row[1]) }]
  }).sort((a, b) => a.timestamp - b.timestamp)
  const points = parse(series?.points), source = obj(series?.source_points)
  const sources = Array.isArray(source.lora) || Array.isArray(source.nbiot) ? { lora: parse(source.lora), nbiot: parse(source.nbiot) } : undefined
  return { points, bucketSeconds: finite(series?.bucket_s) ?? 0, ...(sources && { sources }) }
}
export async function getHistory(channel: number, period: HistoryInterval, signal?: AbortSignal) {
  const query = new URLSearchParams({ channels: String(channel), desde: new Date(period.start).toISOString(), hasta: new Date(period.end).toISOString(), max_puntos: '2000', unificar: 'true' })
  return historySeries(await apiGet(`/api/datos/series?${query}`, signal), channel)
}
export async function getHistoryBatch(channels: number[], period: HistoryInterval, signal?: AbortSignal, strict = false, preview = false) {
  const series: ObjectValue[] = []
  const ids = [...new Set(channels)]
  for (let start = 0; start < ids.length; start += 50) {
    const query = new URLSearchParams({ channels: ids.slice(start, start + 50).join(','), desde: new Date(period.start).toISOString(), hasta: new Date(period.end).toISOString(), max_puntos: preview ? '250' : '2000', unificar: 'true' })
    if (preview) query.set('include_sources', 'false')
    try { series.push(...objects(obj(await apiGet(`/api/datos/series?${query}`, signal)).series)) }
    catch (reason) { if (strict || reason instanceof SessionExpired || signal?.aborted) throw reason }
  }
  return { series }
}
export function getStrictHistoryBatch(channels: number[], period: HistoryInterval, signal: AbortSignal) {
  return getHistoryBatch(channels, period, signal, true)
}
export function getPreviewHistoryBatch(channels: number[], period: HistoryInterval, signal: AbortSignal) {
  return getHistoryBatch(channels, period, signal, true, true)
}
export function gatewayNetwork(payload: unknown) {
  const root = obj(payload), state = obj(root.state), catalog = objects(root.catalogs)
  const states = objects(state.nodes), bindings = objects(obj(state.identity).bindings)
  const origins = [...new Set([...states, ...catalog, ...bindings].map(node => node.origin))]
    .filter((id): id is number => typeof id === 'number' && Number.isInteger(id) && id >= 1 && id <= 254).sort((a, b) => a - b)
  const known = (finite(state.generated_at) ?? 0) > 0
  const unavailable = !known || observationUnavailable(state)
  const duty = finite(state.gateway_duty_1h)
  const identity = { address: typeof location === 'undefined' ? null : location.origin, physicalId: text(state.deployment_id) }
  const byOrigin = new Map(states.map(node => [node.origin, node]))
  const nodes = origins.map(origin => {
    const node = byOrigin.get(origin) ?? {}
    return { origin, node, online: unavailable ? null : boolean(node.delivery_online) }
  })
  return { state, catalog, nodes, known, identity, dutyCycle: known && state.service_online === true && duty !== null ? duty * 100 : null }
}

export function liveNetwork(payload: unknown, systemPayload: unknown, cloudCatalog: unknown, histories: unknown, noData: string, historyCatalogStatus: HistoryCatalogStatus = 'ready'): LiveNetwork {
  const { state, catalog, nodes: records, known, identity, dutyCycle } = gatewayNetwork(payload)
  const root = obj(payload)
  const latestNodes = obj(root.latest).nodes
  const latest = objects(latestNodes)
  const bindings = obj(state.identity).bindings
  // El catálogo del Servidor incluye sus propias métricas (0) y las del Gateway (255).
  const confirmedEmpty = known && !observationUnavailable(state) && records.length === 0 &&
    Array.isArray(state.nodes) && state.nodes.length === 0 &&
    Array.isArray(bindings) && bindings.every(item => obj(item).origin === 255) &&
    Array.isArray(root.catalogs) && root.catalogs.length === 0 &&
    Array.isArray(latestNodes) && latestNodes.length === 0 &&
    historyCatalogStatus === 'ready' && Array.isArray(cloudCatalog) &&
    cloudCatalog.every(item => obj(item).node_id === 0 || obj(item).node_id === 255)
  const now = finite(state.generated_at) ?? Date.now() / 1000
  const cloudChannels: ObjectValue[] = objects(cloudCatalog).flatMap((node) => objects(node.channels).map((channel) => ({ ...channel, node_id: node.node_id })))
  const names = new Map(records.map(({ origin, node }) => [origin, text(node.name) ?? text(catalog.find((node) => node.origin === origin)?.name) ?? messages.network.nodeLabel.replace('{id}', String(origin))]))
  const nodes: LiveEquipment[] = records.map(({ origin, node, online }) => {
    const cat = catalog.find((item) => item.origin === origin) ?? {}
    const sample = latest.find((item) => item.origin === origin) ?? {}
    const readDefinitions = objects(cat.reads), channels = objects(sample.channels)
    const definitions = readDefinitions.length ? readDefinitions : channels
    const controlChannels = new Set(objects(cat.writes).flatMap((action) => Array.isArray(action.read_channels) ? action.read_channels.filter((index): index is number => typeof index === 'number' && Number.isInteger(index) && index >= 0 && index < readDefinitions.length) : []))
    const allReadings: DemoNodeReading[] = definitions.map((definition, index) => {
      const id = text(definition.id) ?? text(definition.read_id) ?? String(index)
      const channel = channels.find((item) => item.read_id === id) ?? {}
      const cloud = cloudChannels.find((item) => item.node_id === origin && item.read_id === id)
      const channelId = finite(cloud?.channel_id)
      const series = channelId === null ? { points: [], bucketSeconds: 0 } : historySeries(histories, channelId)
      const points: MetricPoint[] = series.points.map((point) => ({ hour: (point.timestamp / 1000 - now) / 3600, value: point.value }))
      return { id, label: text(definition.name) ?? id, unit: displayUnit(text(definition.unit) ?? text(channel.unit) ?? ''), live: true,
        channelId, points, value: (finite(channel.st_code) ?? 0) === 0 ? finite(channel.value) : null,
        bucketSeconds: series.bucketSeconds, historyCatalogStatus }
    })
    const readings = allReadings.filter((_, index) => !controlChannels.has(index))
    const supernode = node.role === 'supernode'
    const h = obj(node.health)
    const routes = objects(node.observed_routes).sort((a, b) => (finite(b.at) ?? 0) - (finite(a.at) ?? 0))
    const route = routes[0], path = Array.isArray(route?.path) ? route.path : []
    const delivery = route?.source === 'lora' ? path.length > 2 ? 'lora-relay' : 'lora-direct' : route?.source === 'nbiot' ? path.at(-1) === origin ? 'nbiot-direct' : 'nbiot-relay' : null
    const recovery = obj(h.radio_recovery)
    const attemptedAtSeconds = unsignedHealthValue(recovery.attempted_at) || undefined
    const cause = text(recovery.cause) ?? undefined
    const outcome = text(recovery.reset) ?? undefined
    const health = Object.keys(h).length ? {
      fault: finite(h.fault), resetReason: finite(h.reset_reason), boots: finite(h.boots), probes: finite(h.probes),
      reinits: finite(h.reinits), resets: finite(h.resets), reboots: finite(h.reboots),
      countersSinceSeconds: finite(h.counters_since) ?? undefined, ageSeconds: finite(h.ago_s) ?? undefined,
      radioBootsObserved: unsignedHealthValue(h.radio_boots_observed),
      radioBootsSinceSeconds: unsignedHealthValue(h.radio_boots_since) || undefined,
      radioLinkRecoveredAtSeconds: unsignedHealthValue(h.radio_link_recovered_at) || undefined,
      radioRecovery: attemptedAtSeconds || cause || outcome ? { attemptedAtSeconds, cause, outcome } : undefined,
    } : null
    const diagnostics: NodeDiagnostic = { firmware: text(node.fw_version) ?? text(cat.fw_version), delivery, rssi: finite(node.rssi), snr: finite(node.snr), hops: finite(node.hop_count), dutyCycle: finite(node.duty_1h) === null ? null : (node.duty_1h as number) * 100, modemFlags: finite(node.nbiot_flags), cellularSignalCsq: finite(node.nbiot_csq), diagnosticSeconds: finite(node.nbiot_ago_s) ?? undefined, publicationSeconds: finite(node.mqtt_ago_s) ?? undefined, health }
    const communication = nodeTechnologies(state, node, sample, definitions, names, now)
    const controls = objects(cat.writes).map(catalogAction).filter((action): action is CatalogAction => action !== null)
    return { origin, controls, deviceUid: text(node.device_uid) ?? text(cat.device_uid) ?? undefined, id: `node-${origin}`, name: names.get(origin)!, subtitle: messages.network.nodeLabel.replace('{id}', String(origin)), kind: supernode ? 'supernode' : 'node', online, lastReadingSeconds: age(now, sample.captured_ts ?? sample.t_last), lastSeenSeconds: age(now, node.last_activity_at), readings, allReadings, diagnostics, communicationNotice: communication.notice, technologies: communication.technologies }
  })
  const gateway: LiveEquipment = { id: 'gateway', name: text(state.gateway_name) ?? messages.network.gatewayName, subtitle: '', kind: 'gateway', gatewayIdentity: { ...identity, physicalId: identity.physicalId ?? noData }, online: boolean(state.service_online), readings: [], allReadings: [], diagnostics: { firmware: null, delivery: null, rssi: null, snr: null, hops: null, dutyCycle: null, modemFlags: null, cellularSignalCsq: null, health: null }, technologies: gatewayTechnologies(state, payload === null) }
  const status = gatewayStatus(systemPayload, now)
  status.metrics.dutyCycle = dutyCycle
  const { local, cloud, time } = systemObservation(systemPayload, now)
  return { observation: { local, cloud, time }, gateway: status, server: serverStatus(systemPayload), equipment: [gateway, ...nodes], generatedAt: now * 1000,
    deployment: identity.physicalId ?? 'unknown', known, confirmedEmpty, metrics: status.metrics }
}
