import type { TopologyGraph } from './workspace-api'

export function topologyPositions(graph: TopologyGraph): Record<string, { x: number; y: number }> {
  const positions: Record<string, { x: number; y: number }> = {}
  const parents = new Map(graph.edges.filter(edge => edge.online).sort((a,b) => String(a.to).localeCompare(String(b.to))).map(edge => [String(edge.from), String(edge.to)]))
  const branch = (id: string, seen = new Set<string>()): { root: string; depth: number } => {
    if (seen.has(id)) return { root: 'gateway', depth: 0 }
    seen.add(id)
    const node = graph.nodes.find(node => String(node.id) === id)
    if (node?.role === 'cellular' || node?.role === 'gateway') return { root: node.role, depth: 0 }
    const parent = parents.get(id)
    const upstream = parent ? branch(parent, seen) : { root: 'gateway', depth: 0 }
    return { root: upstream.root, depth: upstream.depth + 1 }
  }
  const nodes = graph.nodes.filter(node => node.role !== 'gateway' && node.role !== 'cellular').sort((a,b) => String(a.id).localeCompare(String(b.id), 'en', { numeric: true })).map(node => ({ id:String(node.id), ...branch(String(node.id)) }))
  const widths = Object.fromEntries(['gateway','cellular'].map(root => [root, Math.max(1,...nodes.filter(node => node.root === root).map(node => nodes.filter(other => other.root === root && other.depth === node.depth).length))*180]))
  const both = graph.nodes.some(node => node.role === 'cellular')
  const centers = { gateway: both ? -(widths.cellular+240)/2 : 0, cellular: (widths.gateway+240)/2 }
  graph.nodes.forEach(node => { if (node.role === 'gateway' || node.role === 'cellular') positions[String(node.id)] = { x:centers[node.role], y:-180 } })
  for (const node of nodes) {
    const layer = nodes.filter(other => other.root === node.root && other.depth === node.depth)
    positions[node.id] = { x:centers[node.root as keyof typeof centers] + (layer.indexOf(node)-(layer.length-1)/2)*180, y:-180+node.depth*260 }
  }
  return positions
}
