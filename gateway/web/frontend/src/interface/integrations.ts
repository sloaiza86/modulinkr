import { useSession } from '@/interface/session'
import { useCallback, useEffect, useState } from 'react'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import { accessSession, identityCsrf } from '@/lib/login-api'
import { gatewayRequest, gatewayPost, GatewayRequestError } from '@/lib/workspace-api'
import type { MqttStatus, PointGrant } from '@/review/integration-model'
import type { McpConnection, McpDirectory, McpGrant, McpPreview, McpStatus } from '@/review/mcp-model'
import t from '@/locales/integrations.catalog'
import services from '@/locales/server-status.catalog'

type DatabaseStatus = {
  enabled: boolean; available: boolean; host: string; port: number
  clients: {client_id: string; name: string; fingerprint?: string}[]
  host_key?: string; username?: string; database?: string; schema?: string; views?: string[]
}
type Status = MqttStatus | McpStatus | DatabaseStatus
type Grant = PointGrant | McpGrant | {name: string; public_key: string}
type Created = {client_id: string; password?: string; status: Status}
type Service = 'mqtt' | 'mcp' | 'database'
const copy = t.mcp
const errors = {
  external_mqtt_client_id_changed: t.mqtt.changed,
  external_mqtt_client_limit: t.limit,
  external_mqtt_permissions_invalid: copy.pointError,
  external_mcp_request_expired: copy.expired,
  external_mcp_registration_failed: copy.registrationError,
  external_mcp_callback_invalid: copy.callbackError,
  external_mcp_unconfigured: copy.setup,
  external_mcp_duplicate: copy.duplicate,
  external_mcp_directory_unavailable: copy.directoryError,
  external_mcp_identity_invalid: copy.identityError,
  external_mcp_point_unavailable: copy.pointError,
  external_mcp_invalid_client: copy.invalid,
  external_mcp_limit: t.limit,
  external_mcp_not_found: copy.notFound,
  external_database_invalid_key: t.keyHelp,
  external_database_duplicate: t.keyDuplicate,
  external_database_limit: t.limit,
} as const

export function integrationError(reason: unknown) {
  const code = reason instanceof GatewayRequestError && (reason.code || reason.message)
  return code && Object.hasOwn(errors, code) ? errors[code as keyof typeof errors] : t.error
}

async function readIntegration(path: string, signal: AbortSignal, canSelect: boolean) {
  const request = {signal: AbortSignal.any([signal, AbortSignal.timeout(25000)])}
  const status = await gatewayRequest<Status>(path, request)
  let directory: McpDirectory | null = null
  if (canSelect && 'configured' in status && status.configured) {
    try {
      directory = await gatewayRequest<McpDirectory>(path + '/directory', request)
    } catch (reason) {
      // Si falla el directorio, se mantienen disponibles las revocaciones.
      if (signal.aborted || reason instanceof GatewayRequestError && [401, 403].includes(reason.status)) throw reason
    }
  }
  return {status, directory}
}

export function endpointLabel(host: string, port: number) {
  if (!host) return services.unknown
  return (host.includes(':') && !host.startsWith('[') ? '[' + host + ']' : host) + ':' + port
}

export function integrationStatus(status: Status) {
  if ('installed' in status && !status.installed) return t.notInstalled
  if ('configured' in status && !status.configured) return copy.unconfigured
  if (!status.available) return services.down
  if (!status.enabled) return services.disabled
  if ('configured' in status) return copy.enabled
  return 'connected' in status && !status.connected ? services.disconnected : services.up
}

export function useIntegration(service: Service) {
  const path = '/api/integrations/' + service
  const { access } = useSession()
  const canSelect = access.allowed('integrations.mcp.configure') && access.allowed('integrations.mcp.credentials')
  const load = useCallback((url: string, signal: AbortSignal) => readIntegration(url, signal, canSelect), [canSelect])
  return useGatewayResource(path, 0, load, {clearOnDenied: true})
}

async function headers() {
  await accessSession()
  return {'X-Modulinkr-CSRF': identityCsrf()}
}

export function expiredMcpRequest(reason: unknown) {
  return reason instanceof GatewayRequestError && (reason.code || reason.message) === 'external_mcp_request_expired'
}

export async function previewMcp(request_id: string, signal: AbortSignal) {
  const preview = await gatewayPost<McpPreview>('/api/integrations/mcp/preview', {request_id}, await headers(), signal)
  if (typeof preview?.name !== 'string' || !preview.name.trim() || typeof preview.redirect_uri !== 'string' ||
      !preview.redirect_uri.trim() || typeof preview.allow_writes !== 'boolean') throw new Error('incomplete_request')
  return preview
}

export function useMqttPreview(name: string) {
  const [attempt, retry] = useState(0)
  const [response, setResponse] = useState<{name: string; id: string; attempt: number}>()
  useEffect(() => {
    if (!name) return
    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      let id = ''
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(25000)])
        const result = await gatewayPost<{client_id: string}>('/api/integrations/mqtt/preview', {name}, await headers(), signal)
        id = result.client_id
      } catch {
        // El alta queda pendiente hasta que el Servidor confirme el identificador.
      }
      if (!controller.signal.aborted) setResponse({name, id, attempt})
    }, 250)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [name, attempt])
  const latest = response?.name === name && response.attempt === attempt
  return {id: latest ? response.id : '', failed: latest && !response.id, refresh: () => retry(n => n + 1)}
}

export function useIntegrationActions(service: Service, initial: Status) {
  const path = '/api/integrations/' + service
  const [status, update] = useState(initial)
  async function create(grant: Grant, signal: AbortSignal) {
    const result = await gatewayPost<Created>(path + '/clients', grant, await headers(), signal)
    if (signal.aborted) return
    update(result.status)
    const client = result.status.clients.find(v => v.client_id === result.client_id)
    if (!client || (service !== 'mcp' && !result.password)) throw new Error('incomplete_client')
    return {client, password: service === 'mcp' ? '' : result.password}
  }
  async function connect(grant: McpConnection, signal: AbortSignal) {
    type Result = {client_id: string; status: McpStatus; oauth_client_id: string; authorization_url?: string; client_secret?: string}
    const result = await gatewayPost<Result>(path + '/connect', grant, await headers(), signal)
    if (signal.aborted) return
    update(result.status)
    const client = result.status.clients.find(v => v.client_id === result.client_id && v.oauth_client_id === result.oauth_client_id)
    if (!client) throw new Error('incomplete_client')
    return {client, password: grant.mode === 'agent' ? result.client_secret : '', authorization: result.authorization_url}
  }
  async function revoke(id: string, signal: AbortSignal) {
    const result = await gatewayPost<Status>(path + '/clients/' + encodeURIComponent(id) + '/revoke', {}, await headers(), signal)
    if (!signal.aborted) update(result)
  }
  async function toggle(enabled: boolean, signal: AbortSignal) {
    const result = await gatewayPost<Status>(path + '/settings', {enabled}, await headers(), signal)
    if (!signal.aborted) update(result)
  }
  return {status, create, connect, revoke, toggle}
}
