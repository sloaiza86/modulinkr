import type { LiveEquipment } from '@/lib/network-api'

const normalize = (text: string) => text.trim().toLocaleLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')

// Se filtra por el catálogo de Resumen sin consultar los controles de los nodos fuera de la página.
export function matchesNode(node: LiveEquipment, term: string, category: number) {
  if (!normalize(node.name + ' ' + node.subtitle).includes(normalize(term))) return false
  const actions = node.controls ?? []
  switch (category) {
    case 0: return true
    case 1: return actions.some(item => item.kind === 'number')
    case 2: return actions.some(item => item.kind === 'select' && item.options.length >= 2 && item.options.length <= 3)
    case 3: return actions.some(item => item.kind === 'select' && (item.options.length < 2 || item.options.length > 3))
    case 4: return actions.some(item => item.kind === 'switch' && item.count === 1)
    case 5: return actions.some(item => item.kind === 'switch' && item.count > 1)
    case 6: return actions.some(item => item.kind === 'action')
    case 7: return actions.some(item => item.advanced)
    case 8: return !actions.length && node.readings.length > 0
    case 9: return actions.length > 0 && !node.readings.length
    case 10: return actions.some(item => item.kind !== 'action' && (!Array.isArray(item.definition.read_channels) || !item.definition.read_channels.length))
    default: return false
  }
}
