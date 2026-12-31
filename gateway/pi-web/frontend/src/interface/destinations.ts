import { visualizationInitialPeriod } from '@/lib/workspace-navigation'
import type { ViewPeriod } from '@/review/history-model'
import type { SystemHost } from '@/lib/system-status'

export const routes = ['overview', 'topology', 'locations', 'visualization', 'modbus', 'notifications', 'settings', 'help', 'logout', 'setup']
const parameters = ['section', 'group', 'tab', 'panel', 'equipment', 'node', 'channel', 'detailNode', 'detailTab', 'start', 'end', 'historyPreset', 'topic', 'attempt', 'firmwareChannel', 'campaign']
type Target = { node?: number; channel?: number; channels?: string[]; period?: ViewPeriod }

export function pageFromUrl() {
  const params = new URLSearchParams(location.search)
  const name = params.get('screen') ?? params.get('page')
  const index = routes.indexOf(name ?? '')
  return index < 0 || index > 7 ? 0 : index
}

export function sectionFromUrl(sections: readonly string[]) {
  const params = new URLSearchParams(location.search)
  switch (params.get('screen') ?? params.get('page')) {
    case 'settings': {
      const section = params.get('section')
      if (section === 'firmware') return 'updates'
      return section && sections.includes(section) ? section : null
    }
    case 'help': return params.get('topic')
    case 'visualization': return {
      channels: params.getAll('channel').slice(0, 4),
      node: Number(params.get('node')) || undefined,
      period: visualizationInitialPeriod(location.search, Date.now()),
    }
    default: return null
  }
}

export function equipmentFromUrl() {
  const params = new URLSearchParams(location.search)
  if (params.get('screen') !== 'settings' || params.get('section') !== 'system') return null
  return params.get('equipment') === 'server' ? 'server' : 'gateway'
}

export function updateRoute(index: number, target?: Target | string | null, equipment?: SystemHost, push = false) {
  const url = new URL(location.href)
  const params = url.searchParams
  for (const key of parameters) params.delete(key)
  url.hash = ''
  params.delete('page')
  params.set('screen', routes[index])
  if (index === 6 && typeof target === 'string') {
    params.set('section', target)
    if (equipment) params.set('equipment', equipment)
  }
  if (index === 7 && typeof target === 'string') {
    params.set('topic', target)
    const chapter = /^(\d+)\.0$/.exec(target)
    if (chapter) url.hash = 'chapter-' + chapter[1]
  }
  if (index === 3 && target && typeof target === 'object') {
    if (target.node != null) params.set('node', String(target.node))
    const channels = target.channels ?? (target.channel != null ? [String(target.channel)] : [])
    for (const channel of channels) params.append('channel', channel)
    if (target.period) {
      params.set('start', String(target.period.start))
      params.set('end', String(target.period.end))
      params.set('historyPreset', target.period.preset)
    }
  }
  if (push) history.pushState({fromOverview: true}, '', url)
  else history.replaceState(equipment && history.state?.fromOverview ? history.state : null, '', url)
}
