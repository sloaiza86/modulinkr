import type { Values } from '../review/admin-primitives'
import { summaryPath } from './initial-network-summary.ts'
import { operationUuid } from './operation-uuid.ts'
import { operationText } from './node-operations.ts'
import { GatewayRequestError, gatewayRequest, gatewayPost, jobFailureMessage } from './workspace-api.ts'
import workspaceOperationsCopy from '../locales/workspace-operations.catalog.ts'
import atomUsbCopy from '../locales/atom-usb.catalog.ts'

export type Data = Record<string, unknown>
export const record = (value: unknown): Data => value && typeof value === 'object' && !Array.isArray(value) ? value as Data : {}
export const records = (value: unknown): Data[] => Array.isArray(value) ? value.map(record) : []
export const string = (value: unknown, fallback = '') => typeof value === 'string' || typeof value === 'number' ? String(value) : fallback
export const bool = (value: unknown) => value === true
export type SettingsData = { values: Values; choices: Record<string, { value: string; label: string }[]>; data: Data }
const fieldMap: Record<string, Record<string, string>> = {
  mqtt: { host: 'mqtt-host', port: 'mqtt-port' },
  database: { url: 'api-url' },
  mesh: { region: 'r-region', frequency_hz: 'r-freq', network_id: 'r-netid', sf: 'r-sf', bw_khz: 'r-bw', max_ttl: 'r-ttl' },
}
export function settingsValues(page: string, payload: Data): Values {
  const config = ['mqtt', 'database'].includes(page) ? record(payload.config) : payload
  const values: Values = {}
  for (const [key, field] of Object.entries(fieldMap[page] ?? {})) values[field] = typeof config[key] === 'boolean' ? bool(config[key]) : string(config[key])
  if (page === 'mesh') { values['r-sec'] = bool(record(config.security).enabled); values['r-seckey'] = string(record(config.security).key) }
  if (page === 'mesh' && (config.band === 'HF' || config.band === 'LF')) values['r-hardware-band'] = config.band
  if (page === 'wifi') values['wifi-ssid'] = string(payload.ssid)
  if (page === 'timezone') values['tz-select'] = string(payload.timezone, 'auto')
  if (page === 'radio') values['radio-puertos'] = string(payload.port)
  return values
}
export function settingsBody(page: string, values: Values): Data {
  if (page === 'timezone') return { timezone: values['tz-select'] }
  if (page === 'radio') return { port: values['radio-puertos'] }
  const body: Data = {}
  for (const [key, field] of Object.entries(fieldMap[page] ?? {})) {
    const value = values[field]
    body[key] = ['port', 'frequency_hz', 'network_id', 'sf', 'bw_khz', 'max_ttl'].includes(key) ? Number(value) : value
  }
  if (page === 'mesh') { body.security_enabled = bool(values['r-sec']); body.security_key = values['r-seckey'] || '' }
  return body
}
const paths: Record<string, string> = { mqtt: '/api/mqtt/estado', database: '/api/cloud/connection', wifi: '/api/wifi/estado', timezone: '/api/ajustes', radio: '/api/radio/estado', mesh: '/api/config/red', firmware: '/api/config/lora/firmware', diagnostic: '/api/debug/nodos', maintenance: '/api/mantenimiento/nodos', nodes: '/api/config/red' }
const savePaths: Record<string, string> = { mqtt: '/api/mqtt/guardar', database: '/api/cloud/connection', timezone: '/api/ajustes', radio: '/api/radio/puerto', mesh: '/api/net/guardar' }
export async function loadSettings(page: string, signal: AbortSignal): Promise<SettingsData> {
  if (!paths[page]) return { values: {}, choices: {}, data: {} }
  const data = await gatewayRequest<Data>(paths[page], { signal })
  const choices: SettingsData['choices'] = {}
  const values = page === "nodes" ? data.source === "gateway" ? nodeNetworkValues(data) : {} : settingsValues(page, data)
  if (page === 'radio') choices['radio-puertos'] = (Array.isArray(data.ports) ? data.ports : []).map(port => typeof port === 'string' ? { value: port, label: port } : { value: string(record(port).port ?? record(port).device), label: string(record(port).description ?? record(port).port ?? record(port).device) })
  if (['nodes', 'diagnostic', 'maintenance'].includes(page)) {
    const state = page === 'maintenance' || page === 'diagnostic' ? data : await gatewayRequest<Data>(summaryPath, { signal })
    const list = records(record(state.state).nodes ?? state.nodes ?? state.nodos)
    const options = list.map(node => {
      const value = string(node.origin ?? node.node_id)
      return { value, ...(page === 'nodes' && node.device_uid ? { uid: string(node.device_uid) } : {}), label: string(node.name) || atomUsbCopy.nodeNumber.replace('{number}', value) }
    }).filter(item => item.value)
    for (const field of ['f-lora-nodo', 'node-choice', 'mantenimiento-nodo']) { choices[field] = options; values[field] = '' }
  }
  return { values, choices, data }
}
export const saveSettings = (page: string, values: Values) => {
  if (!savePaths[page]) throw new Error(workspaceOperationsCopy.configuration.unavailable)
  return gatewayPost<Data>(savePaths[page], settingsBody(page, values))
}
export async function queueConfiguration(path: string, body: Data, signal: AbortSignal) {
  const request = { ...body, request_id: operationUuid().replaceAll('-', '') }
  const send = async () => {
    const job = await gatewayPost<{ id: number; transport?: string }>(path, request)
    if (!Number.isSafeInteger(job?.id) || job.id < 1) throw new TypeError()
    return job
  }
  try { return await send() } catch (error) {
    signal.throwIfAborted()
    if (error instanceof GatewayRequestError && error.status < 500) throw error
    if (!(error instanceof TypeError || error instanceof DOMException || error instanceof GatewayRequestError)) throw error
    try { return await send() } catch {
      throw new Error(operationText({ outcome: 'unconfirmed' }, path.endsWith('/leer')).message)
    }
  }
}

export async function pollJob(path: string, id: number, signal: AbortSignal, report: (state: Data) => void, read = false): Promise<Data> {
  for (;;) {
    signal.throwIfAborted()
    const get = () => gatewayRequest<Data>(`${path}?id=${id}`, { signal: AbortSignal.any([signal, AbortSignal.timeout(20000)]) })
    let state: Data
    try { state = await get() } catch (error) {
      signal.throwIfAborted()
      if (error instanceof GatewayRequestError && error.status < 500) throw error
      try { state = await get() } catch {
        signal.throwIfAborted()
        throw new Error(operationText({ outcome: 'unconfirmed' }, read).message)
      }
    }
    if (state.id != null && state.id !== id) throw new Error(operationText({ outcome: 'unconfirmed' }, read).message)
    report(state)
    if (state.outcome === 'rejected' || state.outcome === 'unconfirmed') throw new Error(operationText(state, read).message)
    if (state.outcome === 'applied') return state
    if (read && state.state === 'cancelled') return state
    if (['failed', 'error', 'cancelled', 'timeout', 'rejected'].includes(string(state.state))) {
      throw new Error(jobFailureMessage(state.code, read))
    }
    if (!state.viva && ((read && state.config) || ['done', 'ok', 'applied', 'ready'].includes(string(state.state)))) return state
    signal.throwIfAborted()
    await new Promise<void>((resolve, reject) => {
      const stop = () => { clearTimeout(timer); reject(signal.reason) }
      const timer = setTimeout(() => { signal.removeEventListener('abort', stop); resolve() }, 1500)
      signal.addEventListener('abort', stop, { once: true })
    })
  }
}

export function nodeNetworkValues(profile: Data): Values {
  const security = record(profile.security), mqtt = record(profile.mqtt)
  return {
    'f-region': string(profile.region), 'f-freq': string(profile.frequency_hz), 'f-netid': string(profile.network_id), 'f-sf': string(profile.sf), 'f-bw': string(profile.bw_khz), 'f-ttl': string(profile.max_ttl),
    'f-sec': security.enabled === true, 'f-seckey': string(security.key),
    'f-mbroker': string(mqtt.host), 'f-mport': string(mqtt.port), 'f-mtls': true,
  }
}
export function nodeNetworkDifferences(values: Values, profile: Data): string[] {
  const expected = nodeNetworkValues(profile)
  const hasComparableKey = (expected['f-sec'] || values['f-sec']) && (values['f-fuente'] !== 'lora' || values['f-seckey'])
  const fields = ['f-region', 'f-freq', 'f-netid', 'f-sf', 'f-bw', 'f-ttl', 'f-sec', ...(hasComparableKey ? ['f-seckey'] : []), ...(values['f-type'] === 'super_node' ? ['f-mbroker', 'f-mport', 'f-mtls'] : [])]
  return fields.filter(key => String(values[key] ?? '') !== String(expected[key]))
}
