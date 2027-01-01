import { recentPresets, calendarPresets, periodFromPreset } from './history-period.ts'
import workspaceOperationsCopy from '../locales/workspace-operations.catalog.ts'
import { isEquipmentChannel } from './equipment-history.ts'
import type { ViewPeriod } from '../review/history-model.ts'
export const workspaceNavigationEvent = 'modulinkr:navigate'
export function openNodeVisualization(node: number | string) {
  const url = new URL(location.href)
  url.searchParams.set('screen', 'visualization')
  url.searchParams.set('node', String(node))
  for (const key of ['section', 'channel', 'start', 'end', 'historyPreset']) url.searchParams.delete(key)
  history.pushState(null, '', url)
  window.dispatchEvent(new Event(workspaceNavigationEvent))
}

export function channelVisualizationUrl(channel: number, period: ViewPeriod, base: string) {
  if (!Number.isSafeInteger(channel) || (channel <= 0 && !isEquipmentChannel(channel)) || !Number.isFinite(period.start) || !Number.isFinite(period.end) || period.start >= period.end) throw new Error(workspaceOperationsCopy.invalidHistoryDestination)
  const url = new URL(base)
  url.searchParams.set('screen', 'visualization')
  url.searchParams.set('channel', String(channel))
  url.searchParams.set('start', String(period.start))
  url.searchParams.set('end', String(period.end))
  url.searchParams.set('historyPreset', period.preset)
  for (const key of ['node', 'section', 'panel']) url.searchParams.delete(key)
  return url
}

export function openChannelVisualization(channel: number, period: ViewPeriod) {
  history.pushState(null, '', channelVisualizationUrl(channel, period, location.href))
  window.dispatchEvent(new Event(workspaceNavigationEvent))
}

export function visualizationInitialPeriod(search: string, reference: number): ViewPeriod {
  const params = new URLSearchParams(search)
  const start = Number(params.get('start')), end = Number(params.get('end'))
  if (!params.has('start') || !params.has('end') || !Number.isFinite(start) || !Number.isFinite(end) || start < 0 || start >= end) return periodFromPreset('now-24h', reference)
  const preset = [...recentPresets, ...calendarPresets].find(value => value === params.get('historyPreset')) ?? 'custom'
  return { preset, start, end }
}

export function openNotificationNode(destination: string): boolean {
  const match = /^node:(\d+):(summary|diagnostics)(?::(read|write):(\d+))?$/.exec(destination)
  if (!match) return false
  const origin = Number(match[1])
  if (origin < 1 || origin > 254) return false
  const url = new URL(location.href)
  url.searchParams.set('screen', 'overview')
  url.searchParams.set('detailNode', String(origin))
  url.searchParams.set('detailTab', match[2])
  if (match[3]) url.searchParams.set('configuration', match[3] + ':' + match[4])
  else url.searchParams.delete('configuration')
  for (const key of ['section', 'panel']) url.searchParams.delete(key)
  history.pushState(null, '', url)
  window.dispatchEvent(new Event(workspaceNavigationEvent))
  return true
}
