import { useState } from 'react'
import type { LiveEquipment } from '@/lib/network-api'

const hosts = ['gateway', 'server']

function readOrder(key: string): string[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(key) ?? 'null')
    return Array.isArray(saved) ? saved.filter((id): id is string => typeof id === 'string') : []
  } catch {
    return []
  }
}

function indices(ids: string[], saved: string[]) {
  const positions = new Map(ids.map((id, index) => [id, index]))
  const result = new Set<number>()
  for (const id of saved) {
    const index = positions.get(id)
    if (index !== undefined) result.add(index)
  }
  ids.forEach((_, index) => result.add(index))
  return [...result]
}

export function useNetworkOrder(deployment: string, fleet: readonly LiveEquipment[]) {
  const key = `modulinkr.network-order.${deployment}`
  const [saved, setSaved] = useState(() => ({ key, order: readOrder(key) }))
  const [draft, setDraft] = useState<string[] | null>(null)
  if (saved.key !== key) {
    setSaved({ key, order: readOrder(key) })
    setDraft(null)
  }

  const nodes = fleet.map(node => node.deviceUid ? `uid-${node.deviceUid}` : node.id)
  const current = draft ?? saved.order
  const positions = indices(hosts, current)
  const order = indices(nodes, current)
  const editing = draft !== null

  function update(hostOrder: number[], nodeOrder: number[]) {
    setDraft([...hostOrder.map(index => hosts[index]), ...nodeOrder.map(index => nodes[index])])
  }

  function finish() {
    setDraft(null)
    if (draft === null || draft === saved.order) return true
    setSaved({ key, order: draft })
    if (!deployment || deployment === 'unknown') return false
    try {
      localStorage.setItem(key, JSON.stringify(draft))
      return true
    } catch {
      return false
    }
  }

  return {
    positions, order, editing, finish,
    start: () => setDraft(saved.order),
    cancel: () => setDraft(null),
    reset: () => setDraft([]),
    setPositions: (next: number[]) => update(next, order),
    sort: (next: number[]) => update(positions, next),
  }
}
