import { useMemo } from 'react'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import type { TopologyGraph } from '@/lib/workspace-api'
import type { LocationSnapshot } from '@/lib/node-location'
import mapCopy from '@/locales/node-map.catalog'

type Unit = {
  id: number
  name: string
  device_uid?: string
  kind: string
  detail: string
  symbol: string
  readings: { id: string; label: string; unit: string; value: number }[]
}

function locatedUnits(snapshot: LocationSnapshot | null, units: Unit[], graph: TopologyGraph | null) {
  const identities = new Map(units.filter(unit => unit.device_uid).map(unit => [unit.device_uid, unit]))
  const roles = new Map(graph?.nodes.map(point => [String(point.id), point.role]))
  return (snapshot?.nodes ?? []).map(point => {
    const unit = identities.get(point.device_uid)
    const matches = !point.identity_conflict && unit?.id === point.node_id
    const kind = roles.get(String(point.node_id)) ?? (matches ? unit?.kind : undefined)
    const label = kind === 'supernode' ? mapCopy.supernode : mapCopy.node
    return {
      ...point, id: point.node_id, kind,
      status: point.identity_conflict ? 'identity_conflict' : point.status,
      name: point.name || (matches && unit?.name) || mapCopy.nodeName.replace('{id}', String(point.node_id)),
      detail: label + ' ' + point.node_id,
      readings: matches && unit ? unit.readings : [],
    }
  })
}

export function useGeography(page: number, canRead: boolean, units: Unit[]) {
  const showMap = canRead && page === 2
  const graph = useGatewayResource<TopologyGraph>(canRead && (page === 1 || showMap) ? '/api/topologia' : null, 5000, undefined, { visibleOnly: true })
  const locations = useGatewayResource<LocationSnapshot>(showMap ? '/api/locations' : null, 5000, undefined, { visibleOnly: true })
  const points = useMemo(() => locatedUnits(locations.data, units, graph.data), [locations.data, units, graph.data])
  const active = showMap ? locations : graph
  return { graph: graph.data, points, error: active.error, loading: active.loading && !active.data }
}

export function topologyData(graph: TopologyGraph, units: Unit[], gateway: string, cellular: string,
  symbols: { gateway: string; cellular: string; node: string; supernode: string }) {
  const details = new Map(units.map(unit => [String(unit.id), unit]))
  const nodes = graph.nodes.map(point => {
    const id = String(point.id)
    const unit = details.get(id)
    const role = point.role === 'cellular' || point.role === 'gateway' || point.role === 'supernode' ? point.role : 'node'
    const label = role === 'gateway' ? gateway : role === 'cellular' ? cellular : point.label || unit?.name
    return { id, label: label || mapCopy.nodeName.replace('{id}', id), role, image: symbols[role],
      online: point.online, detail: unit?.detail ?? '' }
  })
  const ids = new Set(nodes.map(item => item.id))
  const edges = graph.edges.map(edge => ({
    from: String(edge.from), to: String(edge.to), online: edge.online, transport: edge.transport, relation: edge.relation,
  })).filter(edge => ids.has(edge.from) && ids.has(edge.to))
  return { nodes, edges }
}

type Coordinates = { x: number; y: number }

// Se conserva la distribución de la V52. Una ruta ausente o dos ramas
// coincidentes necesitan espacio propio para que todos los nodos sean accesibles.
export function positionUnits(nodes: {id: string}[], source: Record<string, Coordinates>, gap: number, row: number) {
  const positions: Record<string, Coordinates> = {}
  const coordinates = Object.values(source)
  let bottom = Math.max(0, ...coordinates.map(point => point.y)) + row
  for (const { id } of nodes) {
    const point = source[id]
    if (!point) {
      positions[id] = { x: 0, y: bottom }
      bottom += row
      continue
    }
    const candidate = { ...point }
    while (Object.values(positions).some(other =>
      Math.abs(other.x - candidate.x) < gap && Math.abs(other.y - candidate.y) < row)) {
      candidate.y += row
    }
    positions[id] = candidate
  }
  return positions
}
