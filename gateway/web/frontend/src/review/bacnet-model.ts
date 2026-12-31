export type BacnetPoint = {
  key: string
  direction: 'read' | 'write'
  device_uid: string
  origin: number
  node_name: string
  device_name: string
  name: string
  unit: string | null
  object_type: string
  object_instance: number | null
  selected: boolean
  state: 'available' | 'changed' | 'unavailable'
}

type BacnetServiceSettings = {
  enabled: boolean
  name: string
  instance: number | null
  udp_port: number
  interfaces?: string[] | null
  restrict_write_peers: boolean
  write_peers: string[]
}

export type BacnetSnapshot = {
  revision: number
  settings: BacnetServiceSettings
  points: BacnetPoint[]
  runtime: {
    state: 'disabled' | 'starting' | 'active' | 'unavailable'
    addresses: {interface: string; address: string}[]
    reason: string | null
  }
}

export type BacnetDraft = {
  enabled: boolean
  name: string
  instance: string
  udp_port: string
  interfaces: string[] | null
  restrict_write_peers: boolean
  write_peers: string
  selected: string[]
}

type BacnetFieldError = 'name' | 'instance' | 'udp_port' | 'interfaces' | 'write_peers' | 'peersRequired'

export function bacnetDraft(snapshot: BacnetSnapshot): BacnetDraft {
  const {settings, points} = snapshot
  return {
    enabled: settings.enabled,
    name: settings.name,
    instance: settings.instance?.toString() ?? '',
    udp_port: String(settings.udp_port),
    interfaces: settings.interfaces == null ? null : [...settings.interfaces].sort(),
    restrict_write_peers: settings.restrict_write_peers !== false,
    write_peers: settings.write_peers.join(', '),
    selected: points.filter(point => point.selected && point.state === 'available').map(point => point.key).sort(),
  }
}

function ipv4(address: string) {
  const segments = address.split('.')
  return segments.length === 4 && segments.every(segment =>
    /^(0|[1-9][0-9]{0,2})$/.test(segment) && Number(segment) <= 255)
}

export function bacnetRequest(draft: BacnetDraft, revision: number, points: BacnetPoint[]):
  {body: {revision: number; settings: BacnetServiceSettings; selected: string[]}} | {error: BacnetFieldError} {
  const name = draft.name.trim()
  if (!name || name.length > 64) return {error: 'name'}

  const instance = draft.instance.trim() ? Number(draft.instance) : null
  if ((draft.enabled && instance === null) ||
      (instance !== null && (!/^[0-9]+$/.test(draft.instance.trim()) || instance > 4194302))) return {error: 'instance'}

  const udp_port = Number(draft.udp_port)
  if (!/^[0-9]+$/.test(draft.udp_port.trim()) || udp_port < 1024 || udp_port > 65535) return {error: 'udp_port'}

  const interfaces = draft.interfaces === null ? null : [...draft.interfaces].sort()
  if (interfaces !== null && (!interfaces.length || interfaces.length > 16 || new Set(interfaces).size !== interfaces.length ||
      interfaces.some(name => !/^[A-Za-z0-9_.-]{1,15}$/.test(name) || ['lo', '.', '..'].includes(name)))) return {error: 'interfaces'}

  const write_peers = [...new Set(draft.write_peers.trim().split(/[,\s]+/).filter(Boolean))]
  if (write_peers.length > 16 || write_peers.some(peer => !ipv4(peer))) return {error: 'write_peers'}

  const selected = points.filter(point => point.state === 'available' && draft.selected.includes(point.key))
  if (draft.enabled && draft.restrict_write_peers && !write_peers.length && selected.some(point => point.direction === 'write')) return {error: 'peersRequired'}
  return {body: {revision, settings: {enabled: draft.enabled, name, instance, udp_port, interfaces,
    restrict_write_peers: draft.restrict_write_peers, write_peers},
    selected: selected.map(point => point.key).sort()}}
}
