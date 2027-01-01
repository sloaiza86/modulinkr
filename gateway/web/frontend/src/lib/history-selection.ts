import messages from '../locales/messages.catalog.ts'
import admin from '../review/admin-copy.catalog.ts'

export type HistoryChoice = {
  id: string
  node: string
  name: string
  unit: string
  origin?: number
  catalogKey?: string
  deviceIndex?: number
  device?: string
}

export const isWrite = (id: string) => id.startsWith('write:')

export function historyDevice(name?: string | null, index?: number | null) {
  return name?.trim() || (index == null ? '' : admin.operationDefaults.device.replace('{index}', String(index + 1)))
}

function buckets<T>(items: readonly T[], key: (value: T) => string) {
  const groups = new Map<string, T[]>()
  for (const item of items) {
    const id = key(item)
    const group = groups.get(id)
    if (group) group.push(item)
    else groups.set(id, [item])
  }
  return [...groups]
}

type HistoryNode = { node_id: number; name: string; channels?: { channel_id: number }[] }

// El servicio ya reúne los canales de una misma identidad. Si se reutiliza el número,
// cada fila se distingue por un canal de referencia, incluso con nombres iguales.
export function historySources<T extends HistoryNode>(nodes: readonly T[]) {
  const sources = new Map<number, T[]>()
  for (const node of nodes) {
    const group = sources.get(node.node_id) ?? []
    group.push(node)
    sources.set(node.node_id, group)
  }
  return nodes.map(node => {
    const peers = sources.get(node.node_id) ?? []
    const channel = node.channels?.[0]?.channel_id
    if (peers.length < 2 || channel == null) return { node, name: node.name }
    const repeated = peers.some(peer => peer !== node && peer.name === node.name)
    const name = repeated ? [node.name, channel].join(' · ') : node.name
    return { node, name, catalogKey: node.node_id + ':' + channel }
  })
}

function sourceKey(item: HistoryChoice) {
  return item.catalogKey ?? String(item.origin ?? item.node)
}

// La identidad del nodo y el índice de dispositivo distinguen equipos con el mismo nombre.
export function historyGroups<T extends HistoryChoice>(items: readonly T[], byName = false) {
  const nodes = buckets(items, item => byName ? item.name : sourceKey(item))
  const names = new Map<string, number>()
  for (const [, [first]] of nodes) names.set(first.node, (names.get(first.node) ?? 0) + 1)
  return nodes.map(([key, choices]) => {
    const first = choices[0]
    const node = first.origin != null && (names.get(first.node) ?? 0) > 1
      ? [first.node, messages.operationalLog.node.replace('{id}', String(first.origin))].join(' · ') : first.node
    const groups = buckets(choices, item => JSON.stringify([sourceKey(item), item.deviceIndex, item.device]))
    const devices = groups.map(([id, entries]) => {
      const item = entries[0]
      const repeated = item.deviceIndex != null && groups.some(([otherId, [other]]) =>
        otherId !== id && sourceKey(other) === sourceKey(item) && other.device === item.device)
      const device = repeated ? [item.device, historyDevice(null, item.deviceIndex)].join(' · ') : item.device
      return { id, device, entries }
    })
    return { key, title: byName ? first.name : node, devices }
  })
}
