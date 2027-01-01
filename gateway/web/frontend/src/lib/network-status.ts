import { usesSingular } from './locale.ts'
import messages from '../locales/messages.catalog.ts'

export type EquipmentKind = 'gateway' | 'node' | 'supernode'
export type Technology = 'lora' | 'mqtt' | 'nbiot' | 'modbus'
export type ConnectionState = 'connected' | 'warning' | 'offline' | 'unknown'
export type TechnologySignal = 'missing' | 'unconfirmed' | 'disabled'

type RecordValue = Record<string, unknown>
export type TechnologyReading = { technology: Technology; state: ConnectionState; detail?: string; label?: string; signal?: TechnologySignal; mode?: 'relay' | 'outgoing' | 'incoming' }
export type CommunicationNotice = { kind: 'incident' | 'unconfirmed'; description: string }
const t = messages.network.communication
const record = (value: unknown): RecordValue => value !== null && typeof value === 'object' && !Array.isArray(value) ? value as RecordValue : {}
const rows = (value: unknown) => Array.isArray(value) ? value.map(record) : []
const number = (value: unknown): number | null => typeof value === 'number' && Number.isFinite(value) ? value : null
const seconds = (now: number, at: unknown) => { const value = number(at); return value !== null && value > 0 && value <= now ? now - value : null }
const fill = (template: string, values: Record<string, string | number>) => template.replace(/\{(\w+)\}/g, (_, key: string) => String(values[key] ?? ''))
const status = (technology: Technology, state: ConnectionState, label: string, signal?: TechnologySignal, mode?: TechnologyReading['mode']): TechnologyReading => ({ technology, state, label, detail: label.slice(label.indexOf(':') + 1).trim(), ...(signal && { signal }), ...(mode && { mode }) })
const unknown = (technology: Technology, label: string, signal: TechnologySignal = 'unconfirmed') => status(technology, 'unknown', label, signal)

export function observationUnavailable(state: RecordValue) {
  return state.observation_lost === true || state.service_online !== true || state.lora_link === false && state.mqtt_connected !== true
}

export function gatewayTechnologies(state: RecordValue, loading = false): TechnologyReading[] {
  const stale = state.service_online === false || state.observation_lost === true
  const known = state.service_online === true && !stale
  const lora = !known ? unknown('lora', stale ? t.gatewayRadioUnobserved : fill(loading ? t.loading : t.waiting, { protocol: 'LoRa' }), stale ? 'unconfirmed' : 'missing')
    : state.lora_link === true ? status('lora', 'connected', t.gatewayRadioUp)
    : state.lora_link === false ? status('lora', 'offline', t.gatewayRadioDown) : unknown('lora', fill(t.waiting, { protocol: 'LoRa' }), 'missing')
  const mqtt = state.mqtt_enabled === false ? unknown('mqtt', t.gatewayMqttDisabled, 'disabled')
    : !known ? unknown('mqtt', stale ? t.gatewayMqttUnobserved : fill(loading ? t.loading : t.waiting, { protocol: 'MQTT' }), stale ? 'unconfirmed' : 'missing')
    : state.mqtt_connected === true ? status('mqtt', 'connected', t.gatewayMqttUp)
    : state.mqtt_connected === false ? status('mqtt', 'offline', t.gatewayMqttDown) : unknown('mqtt', fill(t.waiting, { protocol: 'MQTT' }), 'missing')
  return [lora, mqtt]
}

export function nodeTechnologies(state: RecordValue, node: RecordValue, sample: RecordValue, definitions: RecordValue[], names: Map<number, string>, now: number): { technologies: TechnologyReading[]; notice?: CommunicationNotice } {
  const origin = number(node.origin), unavailable = observationUnavailable(state)
  const routes = (entry: RecordValue) => rows(entry.observed_routes).filter((route) => number(route.until) !== null && (route.until as number) > now && seconds(now, route.at) !== null && Array.isArray(route.path) && route.path[0] === entry.origin && route.path.every((hop) => Number.isInteger(hop) && hop >= 1 && hop <= 255))
  const observed = rows(state.nodes).flatMap((entry) => routes(entry))
  const own = routes(node)
  const cellular = observed.filter((route) => route.source === 'nbiot')
  const outgoing = own.find((route) => route.source === 'nbiot' && (route.path as number[]).at(-1) !== origin)
  const incoming = cellular.some((route) => (route.path as number[]).at(-1) === origin && (route.path as number[])[0] !== origin)
  const intermediate = cellular.find((route) => (route.path as number[]).slice(1, -1).includes(origin!))
  const finalPublisher = outgoing ?? intermediate
  const publisherId = finalPublisher ? (finalPublisher.path as number[]).at(-1) : null
  const publisherName = publisherId == null ? '' : names.get(publisherId) ?? fill(messages.network.nodeLabel, { id: publisherId })
  const loraObserved = own.find((route) => route.source === 'lora')
  const historical = rows(node.observed_routes).some((route) => number(route.at) !== null)
  let lora: TechnologyReading
  if (unavailable) lora = unknown('lora', t.loraUnobserved)
  else if (outgoing) lora = status('lora', 'connected', `${fill(t.loraOutgoing, { name: publisherName })}${incoming ? ` ${t.loraAlsoIncoming}` : ''}`, undefined, 'outgoing')
  else if (incoming) lora = status('lora', 'connected', t.loraIncoming, undefined, 'incoming')
  else if (intermediate) lora = status('lora', 'connected', fill(t.loraIntermediate, { name: publisherName }), undefined, 'relay')
  else if (node.lora_route_online === true) lora = status('lora', 'connected', loraObserved && (loraObserved.path as number[]).length > 2 ? t.loraHops : t.loraUp, undefined, loraObserved && (loraObserved.path as number[]).length > 2 ? 'relay' : undefined)
  else lora = unknown('lora', historical ? t.loraExpired : t.loraUnconfirmed, historical ? 'missing' : 'unconfirmed')

  const channels = rows(sample.channels)
  const sampleAge = seconds(now, sample.captured_ts ?? sample.t_last), window = number(node.datos_s)
  const report = definitions.map((definition, index) => channels.find((channel) => channel.read_id === (definition.id ?? definition.read_id ?? String(index))) ?? {})
  const codes = report.map((channel) => number(channel.st_code) ?? 0)
  const valid = report.filter((channel, index) => codes[index] === 0 && number(channel.value) !== null && number(channel.value_ago_s) === null).length
  const failures = codes.filter((code) => code > 0)
  const errorCounts = new Map<number, number>()
  failures.forEach((code) => errorCounts.set(code, (errorCounts.get(code) ?? 0) + 1))
  const errors = [...errorCounts].map(([code, count]) => fill(code === 1 && count !== report.length ? usesSingular(count) ? t.modbusErrors.partialTimeoutOne : t.modbusErrors.partialTimeout : code === 3 && usesSingular(count) ? t.modbusErrors.exceptionOne : t.modbusErrors[String(code) as keyof typeof t.modbusErrors] ?? t.modbusErrors.unknown, { count })).join(' ')
  let modbus: TechnologyReading
  if (unavailable || node.delivery_online === false) modbus = unknown('modbus', t.modbusUnobserved)
  else if (!definitions.length) modbus = unknown('modbus', t.modbusNoCatalog, 'missing')
  else if (!channels.length) modbus = unknown('modbus', t.modbusWaiting, 'missing')
  else if (sampleAge === null || window === null || window <= 0) modbus = unknown('modbus', t.modbusDate)
  else if (sampleAge >= window) modbus = unknown('modbus', t.modbusExpired, 'missing')
  else if (failures.length) modbus = status('modbus', 'warning', failures.length < report.length ? fill(t.modbusPartial, { valid, total: report.length, errors }) : `Modbus: ${errors}`)
  else if (valid !== report.length) modbus = unknown('modbus', t.modbusMissing)
  else modbus = status('modbus', 'connected', t.modbusUp)
  const technologies = [lora, modbus]
  if (node.role === 'supernode') {
    const ownCellular = own.some((route) => route.source === 'nbiot' && (route.path as number[]).at(-1) === origin)
    const publicationAge = number(node.mqtt_ago_s) !== null && (node.mqtt_ago_s as number) >= 0 ? node.mqtt_ago_s as number : null
    const publication = ownCellular || incoming || node.mqtt_recent === true && number(node.publication_until) !== null && (node.publication_until as number) > now
    const latestPublication = cellular.filter((route) => (route.path as number[]).at(-1) === origin).reduce<number | null>((latest, route) => latest === null ? seconds(now, route.at) : Math.min(latest, seconds(now, route.at)!), null)
    const receivedAge = latestPublication ?? (publication ? publicationAge : null)
    const flags = number(node.nbiot_flags)
    const modemReport = rows(record(node.modem_options).nbiot).some((option) => option.until as number > now)
    const mqttReport = rows(record(node.modem_options).mqtt).some((option) => option.until as number > now)
    const diagnosticWindow = Math.max(number(node.observed_until) ?? 0, number(node.lora_until) ?? 0)
    const diagnosticFresh = number(node.nbiot_ago_s) !== null && diagnosticWindow > now
    const unknownRegistration = node.nbiot_state === 'unknown' && (modemReport || diagnosticFresh && flags !== null && Boolean(flags & 8))
    const unknownSession = node.mqtt_state === 'unknown' && (mqttReport || diagnosticFresh && flags !== null && Boolean(flags & 12))
    let nbiot: TechnologyReading, mqtt: TechnologyReading
    if (unavailable) {
      nbiot = unknown('nbiot', t.nbiotExpired)
      mqtt = unknown('mqtt', t.mqttUnobserved)
    } else {
      if (node.nbiot_state === 'down') nbiot = status('nbiot', 'offline', t.nbiotDown)
      else if (node.nbiot_state !== 'up') nbiot = unknown('nbiot', receivedAge !== null ? t.nbiotReceived : unknownRegistration ? t.nbiotUnknown : t.nbiotExpired, unknownRegistration || receivedAge !== null ? 'unconfirmed' : 'missing')
      else nbiot = status('nbiot', 'connected', ownCellular && loraObserved ? t.nbiotDual : ownCellular && incoming ? t.nbiotBoth : incoming ? t.nbiotForwarding : ownCellular ? t.nbiotOwn : node.mqtt_state === 'down' ? t.nbiotMqttDown : node.mqtt_state !== 'up' ? t.nbiotMqttUnknown : loraObserved ? t.nbiotBackup : t.nbiotReady)
      if (node.mqtt_state === 'down') mqtt = status('mqtt', 'offline', node.nbiot_state === 'down' ? t.mqttDependency : t.mqttDown)
      else if (node.mqtt_state === 'up') mqtt = status('mqtt', 'connected', t.mqttUp)
      else mqtt = unknown('mqtt', receivedAge !== null ? t.mqttReceived : unknownSession ? t.mqttUnknown : t.mqttExpired, unknownSession || receivedAge !== null ? 'unconfirmed' : 'missing')
    }
    technologies.push(nbiot, mqtt)
  }
  return { technologies, ...(unavailable ? { notice: { kind: 'unconfirmed' as const, description: t.nodeUnobserved } } : node.delivery_online === false ? { notice: { kind: 'incident' as const, description: messages.network.nodeDisconnected } } : {}) }
}
