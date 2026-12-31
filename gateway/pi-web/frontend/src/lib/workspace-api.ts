import networkErrorsEs from '../locales/network-errors.es.json' with { type: 'json' }
import { localizedDateFormat, workspaceCatalog } from './locale.ts'
import messages from '../locales/messages.catalog.ts'
import services from '../locales/server-status.catalog.ts'
import workspaceOperationsCopy from '../locales/workspace-operations.catalog.ts'
import updatesCopy from '../review/updates-copy.catalog.ts'
import type { NotificationMessage } from './notification-copy.ts'
import { SessionExpired } from './api-session.ts'
import { historyDevice, historySources } from './history-selection.ts'
import { displayUnit } from './catalog-presentation.ts'
import { cloudErrorCode, cloudErrorMessage } from './cloud-errors.ts'
import type { HistoryPoint, ViewPeriod } from '../review/history-model'

const networkErrors = workspaceCatalog('network-errors', networkErrorsEs)
const serviceErrors = {
  ...networkErrors,
  radio_update_busy: networkErrors.gateway_operation_busy,
  update_gateway_busy: updatesCopy.errors.update_gateway_busy,
}

export function jobFailureMessage(code: unknown, read: boolean) {
  return serviceErrorMessage(code, read ? networkErrors.config_read_failed : networkErrors.config_write_failed)
}

function serviceErrorMessage(code: unknown, fallback: string): string {
  return typeof code === 'string' && Object.hasOwn(serviceErrors, code)
    ? serviceErrors[code as keyof typeof serviceErrors] : fallback
}

export class GatewayRequestError extends Error {
  readonly status: number
  readonly field?: string
  readonly code?: string
  readonly space?: { volume: string; missing_bytes: number }
  constructor(message: string, status: number, field?: string, code?: string, space?: GatewayRequestError['space']) {
    super(message)
    this.status = status
    this.field = field
    this.code = code
    this.space = space
  }
}

export function gatewayErrorLabel(error: unknown, fallback: string) {
  if (!(error instanceof GatewayRequestError)) return fallback
  const label = error.status === 403 ? networkErrors.gateway_permission_denied : fallback
  return error.code ? serviceErrorMessage(error.code, cloudErrorMessage(error.code, label)) : label
}

// Las vistas de servicio no deben presentar diagnósticos internos ni respuestas libres.
export function gatewayFailureText(error: unknown, context: 'read' | 'write' | 'network'): string {
  const fallback = context === 'read' ? networkErrors.gateway_load_failed
    : context === 'network' ? networkErrors.network_operation_failed : networkErrors.gateway_request_failed
  if (error instanceof GatewayRequestError) return gatewayErrorLabel(error, fallback)
  if (error instanceof SessionExpired) return workspaceOperationsCopy.sessionRequired
  if (context === 'write' && error instanceof Error && !(error instanceof TypeError || error instanceof DOMException || error instanceof SyntaxError)) return error.message
  return fallback
}

const gatewayTimeoutMs = 20000
let loginRedirectUntil = 0

function releaseLoginRedirect(event?: Event) {
  if (event?.type === 'pageshow' && !(event as PageTransitionEvent).persisted) return
  loginRedirectUntil = 0
  window.navigation?.removeEventListener('navigateerror', releaseLoginRedirect)
  window.removeEventListener?.('pageshow', releaseLoginRedirect)
}

// El resumen y la vista pueden detectar la misma caducidad en consultas simultáneas.
export function redirectExpiredSession() {
  const now = performance.now()
  if (now < loginRedirectUntil) return
  // Si el navegador no comunica la cancelación, se admite otro intento tras el plazo de consulta.
  loginRedirectUntil = now + gatewayTimeoutMs
  window.navigation?.addEventListener('navigateerror', releaseLoginRedirect, { once: true })
  window.addEventListener?.('pageshow', releaseLoginRedirect)
  try {
    window.location.assign('/login')
  } catch (error) {
    releaseLoginRedirect()
    throw error
  }
}

export async function gatewayRequest<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(path, { ...options, credentials: 'same-origin', cache: 'no-store', signal: options.signal ?? AbortSignal.timeout(gatewayTimeoutMs) })
  if (response.status === 401) {
    redirectExpiredSession()
    throw new SessionExpired()
  }
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const nested = cloudErrorCode(payload)
    const direct = typeof payload?.error === 'string' && Object.hasOwn(serviceErrors, payload.error) ? payload.error : undefined
    const code = nested ?? (typeof payload?.code === 'string' ? payload.code : direct)
    const field = typeof payload?.field === 'string' ? payload.field : undefined
    const network = /^\/api\/conexiones\/red(?:[/?]|$)/.test(path)
    const fallback = response.status === 403 ? networkErrors.gateway_permission_denied : networkErrors.network_operation_failed
    const detail = typeof payload?.detail === 'string' ? payload.detail : typeof payload?.error === 'string' ? payload.error : 'HTTP ' + response.status
    const label = network ? fallback : nested ? cloudErrorMessage(nested) : detail
    throw new GatewayRequestError(serviceErrorMessage(code, label), response.status, field, code, payload?.space)
  }
  return payload as T
}
export const gatewayPost = <T>(path: string, body: unknown = {}, headers: Record<string, string> = {}, signal?: AbortSignal) => gatewayRequest<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify(body), signal: signal ?? AbortSignal.timeout(60000) })
export type TopologyGraph = { nodes: { id: number | string; label: string; role: string; online: boolean | null }[]; edges: { from: number | string; to: number | string; transport: string; online: boolean; relation: string }[] }
export type CatalogNode = { node_id: number; name: string; channels: { channel_id: number; channel_ids?: number[]; read_id: string; name: string; unit: string; device?: number; device_name?: string; previous?: boolean; has_values?: boolean; active_to?: string | null }[] }
export type LiveMeasure = { id: string; name: string; node: string; unit: string; base: number; channel: number; origin: number; catalogKey?: string; device?: string; deviceIndex?: number }
const seriesEnd = localizedDateFormat({ dateStyle: 'medium', timeStyle: 'short' })
function channelName(origin: number, channel: CatalogNode['channels'][number]) {
  if (channel.previous) {
    const end = Date.parse(channel.active_to ?? '')
    const period = Number.isFinite(end) ? workspaceOperationsCopy.seriesUntil.replace('{date}', seriesEnd.format(end))
      : workspaceOperationsCopy.previousSeries + ' ' + channel.channel_id
    return [channel.name, period].join(' · ')
  }
  if (channel.channel_id >= 0) return channel.name
  if (channel.read_id === 'coverage') return services.coverage
  if (origin === 0 && channel.read_id === 'availability') return messages.network.gatewayHistory.availability
  return (messages.network.gatewayCatalog as Record<string, string>)[channel.read_id] ?? channel.name
}
export function catalogMeasures(nodes: CatalogNode[]): LiveMeasure[] {
  return historySources(nodes).flatMap(({node, name, catalogKey}) => (node.channels ?? [])
    .filter(channel => !channel.previous || channel.has_values !== false)
    .map(channel => ({
      ...(catalogKey ? { catalogKey } : {}),
      id: String(channel.channel_id), channel: channel.channel_id, origin: node.node_id,
      device: historyDevice(channel.device_name, channel.device), deviceIndex: channel.device,
      name: channelName(node.node_id, channel),
      node: node.node_id === 0 ? services.server : name || messages.network.nodeLabel.replace('{id}', String(node.node_id)),
      unit: displayUnit(channel.unit), base: 0,
    })))
}
export type SeriesPayload = { series: { channel_id: number; node_id?: number; points: number[][]; source_points?: Record<string, number[][]> }[] }
export function visualizationSamples(payload: SeriesPayload): Record<string, HistoryPoint[]> {
  return Object.fromEntries(payload.series.map(series => {
    const bySource = series.source_points
    const points: HistoryPoint[] = bySource ? Object.entries(bySource).flatMap(([source, entries]) => entries.map(point => ({ timestamp: point[0] * 1000, value: point[1], source: source === 'lora' ? 'LoRa' : source === 'nbiot' ? 'NB-IoT' : source === 'gateway' ? 'Gateway' : source === 'server' ? services.server : source }))) : series.points.map(point => ({ timestamp: point[0] * 1000, value: point[1], source: series.node_id === 0 ? services.server : series.channel_id < 0 ? 'Gateway' : point[3] > 0 && !point[2] ? 'NB-IoT' : 'LoRa' }))
    return [String(series.channel_id), points.sort((a, b) => a.timestamp - b.timestamp)]
  }))
}
export function seriesQuery(channels: string[], period: ViewPeriod) {
  return new URLSearchParams({ channels: channels.join(','), desde: new Date(period.start).toISOString(), hasta: new Date(period.end).toISOString(), unificar: 'true' })
}
export type NotificationEvent = {
  id: string; key: string; title: string; detail: string; severity: string; href: string; at: number; read: boolean; kind: string; episode: string
  title_message?: NotificationMessage; detail_message?: NotificationMessage
}
export type NotificationSnapshot = { events: NotificationEvent[]; active: NotificationEvent[]; unread: number; event_count: number; storage_error: boolean; inbox_revision?: string }
export function notificationDestination(href: string): string {
  const attempt = /^#?\/configuracion\/nodo\/firmware\?channel=(usb|campaign)&attempt=([0-9a-f]{32})$/.exec(href)
  if (attempt) return `firmware:${attempt[1]}:${attempt[2]}`
  const campaign = /^#?\/configuracion\/nodo\/firmware\?campaign=([0-9a-f]{32})$/.exec(href)
  if (campaign) return `firmware:${campaign[1]}`
  const routes: Record<string, string> = {
    '/configuracion/ia': 'ai',
    '/configuracion/actualizaciones': 'updates', '/configuracion/bd': 'database', '/configuracion/mqtt': 'mqtt',
    '/configuracion/radio': 'radio', '/configuracion/sistema': 'system', '/configuracion/mantenimiento': 'maintenance',
    '/configuracion/nodo/firmware': 'firmware', '/configuracion/servidor/cuarentena': 'quarantine', '/red': 'network',
    'cfg-mqtt': 'mqtt', 'cfg-db': 'database', 'cfg-wifi': 'wifi', 'cfg-radio': 'radio', 'cfg-nodos': 'nodes',
    'cfg-red-lora': 'mesh', 'op-cuarentena': 'quarantine', 'op-estado': 'system', 'op-mantenimiento': 'maintenance',
  }
  return routes[href.replace(/^#/, '')] ?? 'system'
}

export function settingsDestinationPath(page: string): string {
  if (page === 'network') return '/'
  const attempt = /^firmware:(usb|campaign):([0-9a-f]{32})$/.exec(page)
  if (attempt) return `/?screen=settings&section=firmware&firmwareChannel=${attempt[1]}&attempt=${attempt[2]}`
  const campaign = /^firmware:([0-9a-f]{32})$/.exec(page)
  if (campaign) return `/?screen=settings&section=firmware&campaign=${campaign[1]}`
  return '/?screen=settings&section=' + encodeURIComponent(page)
}

export function measureColorSlot(id: string): number {
  const channel = Number(id)
  return Number.isSafeInteger(channel) ? (Math.abs(channel) + 4) % 5 : 0
}
