export const nodeConfigurationSchema = '3.8'
export const configurationLimits = { usb: 16384, mesh: 4096 }

export function configurationBytes(config: Record<string, unknown>, transport: keyof typeof configurationLimits) {
  const candidate = structuredClone(config)
  const node = record(candidate.node)
  // El gateway completa el identificador de despliegue antes de enviar el JSON.
  node.deployment_id ||= '0'.repeat(12)
  if (transport === 'mesh') delete record(record(record(candidate.transport).lora).security).key
  return new TextEncoder().encode(JSON.stringify(candidate)).length
}

const record = (value: unknown): Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
export function normalizeNodeConfiguration(input: unknown): Record<string, unknown> {
  const root = structuredClone(record(input))
  if (root.schema_version !== '3.3' && root.schema_version !== '3.4' && root.schema_version !== '3.5' && root.schema_version !== '3.6' && root.schema_version !== '3.7') return root
  const previous = root.schema_version
  const transport = record(root.transport), lora = record(transport.lora), mesh = record(transport.mesh)
  if (previous === '3.3') {
  if (lora.max_ttl !== undefined && mesh.max_ttl !== undefined && lora.max_ttl !== mesh.max_ttl) throw new Error('conflicting-network-ttl')
  lora.max_ttl ??= mesh.max_ttl
  delete mesh.max_ttl
  }
  const nb = record(transport.nbiot)
  const mqtt = record(transport.mqtt)
  for (const [oldKey, key] of [['mqtt_broker','host'],['mqtt_port','port'],['tls','tls'],['mqtt_user','user'],['mqtt_pass','password']]) {
    if (nb[oldKey] === undefined) continue
    if (mqtt[key] !== undefined && mqtt[key] !== nb[oldKey]) throw new Error('conflicting-network-mqtt')
    mqtt[key] = nb[oldKey]
    delete nb[oldKey]
  }
  if (Object.keys(mqtt).length) transport.mqtt = mqtt
  if (record(root.node).type === 'super_node') {
    delete mqtt.user; delete mqtt.password
    mqtt.tls = true; mqtt.authentication = 'client_certificate'
    transport.mqtt = mqtt
  }
  root.schema_version = nodeConfigurationSchema
  const devices = record(root.modbus).devices
  if (Array.isArray(devices)) for (const raw of devices) {
    const device = record(raw)
    const addressing = record(device.addressing)
    if (device.slave_id !== undefined && addressing.desired_slave_id !== undefined && device.slave_id !== addressing.desired_slave_id) throw new Error('conflicting-modbus-address')
    device.slave_id ??= addressing.desired_slave_id
    delete device.addressing
    for (const key of ['reads', 'writes']) {
      if (previous === '3.3' && Array.isArray(device[key])) for (const rawEntry of device[key]) {
        const entry = record(rawEntry)
        if (entry.unit === 'C') entry.unit = '°C'
        else if (entry.unit === '%RH') entry.unit = '% HR'
      }
    }
  }
  return root
}
