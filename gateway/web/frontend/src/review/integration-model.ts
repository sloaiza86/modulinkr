import messages from '../locales/messages.catalog.ts'
import serviceLabels from '../locales/server-status.catalog.ts'
import integrationCopy from '../locales/integrations.catalog.ts'

export const integrationPages = [
  { id: 'external-mqtt', service: 'mqtt', group: 'integrations', title: serviceLabels.external_mqtt, description: integrationCopy.purposeMQTT, searchTerms: ['MQTT'] },
  { id: 'external-database', service: 'database', group: 'integrations', title: serviceLabels.external_database, description: integrationCopy.purposeDB, searchTerms: ['PostgreSQL', 'SSH'] },
  { id: 'external-mcp', service: 'mcp', group: 'integrations', title: integrationCopy.mcp.title, description: integrationCopy.mcp.purpose, searchTerms: ['OAuth', 'Model Context Protocol'] },
] as const

export function accessIntegration(page: string | null) {
  const match = integrationPages.find(item => item.id === page)
  return match && match.service !== 'database' ? match : undefined
}

export type Point = { key: string; direction: 'read' | 'write'; origin: number; node_name: string; device_name: string; entry_id: string; name: string; unit: string; example_value?: number | boolean | boolean[] }
export type PointGrant = { name: string; read_points: string[]; write_points: string[] }
type MqttTopics = {data?: string; node_filter?: string; variable_filter?: string; set?: string; result?: string}
export type MqttClient = PointGrant & {
  client_id: string; topics: Record<string, MqttTopics>; filters: {data?: string; result?: string}
}

export function mqttGroups(points: Point[], client: MqttClient) {
  const indexed = new Map(points.map(point => [point.key, point]))
  const nodes = new Map<number, Point[]>()
  const writes: Point[] = []
  let missing = false
  for (const key of client.read_points) {
    const point = indexed.get(key)
    if (point?.direction !== 'read' || !client.topics?.[key]?.data) { missing = true; continue }
    const group = nodes.get(point.origin) ?? []
    group.push(point)
    nodes.set(point.origin, group)
  }
  for (const key of client.write_points) {
    const point = indexed.get(key)
    const routes = client.topics?.[key]
    if (point?.direction !== 'write' || !routes?.set || !routes.result) { missing = true; continue }
    writes.push(point)
  }
  return {nodes: [...nodes.values()], writes, missing}
}
export type MqttStatus = {
  installed: boolean; enabled: boolean; available: boolean; connected: boolean; host: string; port: number
  clients: MqttClient[]; points: Point[]; server_ca?: string
}

export function pointLabel(p: Point) {
  return [messages.network.nodeLabel.replace('{id}', String(p.origin)), p.node_name, p.device_name,
    p.name, p.unit, p.entry_id !== p.name && p.entry_id].filter(Boolean).join(' · ')
}

export const pointLimit = 256

export function pointGroup(points: Point[], direction: Point['direction'], selected: string[], query: string) {
  const choices = points.filter(p => p.direction === direction)
  const term = query.trim().toLocaleLowerCase()
  const matching = term ? choices.filter(p => pointLabel(p).toLocaleLowerCase().includes(term)) : choices
  const selection = new Set(selected)
  const visible = new Set(matching.map(p => p.key))
  const count = choices.filter(p => selection.has(p.key)).length
  const matched = matching.filter(p => selection.has(p.key)).length
  const all = matching.length > 0 && matched === matching.length
  const tooMany = count + matching.length - matched > pointLimit
  function toggle(checked: boolean) {
    if (!checked) return selected.filter(key => !visible.has(key))
    return tooMany ? selected : [...new Set([...selected, ...visible])]
  }
  // La búsqueda limita las filas y la selección masiva, pero conserva el recuento completo del nodo.
  const groups = new Map<number, { origin: number; title: string; total: number; selected: number; rows: Point[] }>()
  for (const point of choices) {
    const { origin } = point
    let node = groups.get(origin)
    if (!node) {
      const label = messages.network.nodeLabel.replace('{id}', String(origin))
      const name = point.node_name?.trim()
      node = { origin, title: name && name !== label ? name + ' · ' + label : label, total: 0, selected: 0, rows: [] }
      groups.set(origin, node)
    }
    node.total++
    if (selection.has(point.key)) node.selected++
    if (visible.has(point.key)) node.rows.push(point)
  }
  const nodes = [...groups.values()].filter(node => node.rows.length)
  return { matching, nodes, count, all, partial: matched > 0 && !all, tooMany, toggle, hasPoints: choices.length > 0 }
}

export function pointGrant(name: string, selection: string[], points: Point[]): PointGrant | null {
  const label = name.trim()
  if (!label || label.length > 64) return null
  const scope = pointSelection(selection, points)
  return scope ? {name: label, ...scope} : null
}

export function pointSelection(selection: string[], points: Point[]) {
  const selected = new Set(selection)
  if (!selection.length || selected.size !== selection.length) return null
  const keys = (direction: Point['direction']) => points.filter(p => p.direction === direction && selected.has(p.key)).map(p => p.key)
  const reads = keys('read')
  const writes = keys('write')
  if (reads.length + writes.length !== selected.size || reads.length > pointLimit || writes.length > pointLimit) return null
  return { read_points: reads, write_points: writes }
}
