export type NotificationCatalogNode = { node_id: number; name: string }

export function notificationNodeTarget(key: string, nodes: NotificationCatalogNode[], fallback: string) {
  const match = /^node\.(\d+)\.([a-z_]+)$/.exec(key)
  if (!match) return null
  const origin = Number(match[1])
  if (!Number.isInteger(origin) || origin < 1 || origin > 254) return null
  return { origin, name: nodes.find(node => node.node_id === origin)?.name || fallback.replace('{id}', String(origin)), tab: match[2] === 'offline' || match[2] === 'modbus' ? 'diagnostics' as const : 'summary' as const }
}
