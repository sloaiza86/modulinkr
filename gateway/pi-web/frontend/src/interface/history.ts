import { useMemo, useState } from 'react'
import { useHistoryDownload } from '@/hooks/use-history-download'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import { useWriteTimeline } from '@/hooks/use-write-timeline'
import { catalogMeasures, seriesQuery, visualizationSamples, type CatalogNode, type SeriesPayload } from '@/lib/workspace-api'
import { type WriteOption, splitSelection, writeCatalogPath, writeOptions } from '@/lib/write-history'
import { calendarPresets, recentPresets } from '@/lib/history-period'
import type { ViewPeriod } from '@/review/history-model'
import type { HistoryChoice } from '@/lib/history-selection'

type SavedView = { id: string; name: string; ids: string[]; period: ViewPeriod }
type HistoryDestination = { channels?: string[]; channel?: number; node?: number; reading?: string | number }
const validPresets = new Set<string>([...calendarPresets, ...recentPresets, 'custom'])

function readViews(key: string | null): SavedView[] {
  if (!key) return []
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(key) ?? '[]')
    if (!Array.isArray(saved)) return []
    return saved.flatMap(item => {
      const ids = item?.selected ?? item?.ids
      const period = item?.period
      if (typeof item?.name !== 'string' || typeof item.id !== 'string' || !Array.isArray(ids) ||
          !ids.every(id => typeof id === 'string') || !validPresets.has(period?.preset) ||
          !Number.isFinite(period.start) || !Number.isFinite(period.end) || period.start >= period.end) return []
      return [{id:item.id, name:item.name, ids, period}]
    })
  } catch { return [] }
}

export function useSavedViews(deployment: string) {
  const key = deployment && deployment !== 'unknown' ? `modulinkr-views:${deployment}` : null
  const [stored, setStored] = useState(() => ({ key, views: readViews(key) }))
  if (key !== stored.key) setStored({ key, views: readViews(key) })

  function save(next: SavedView[]) {
    if (!key) throw new Error('history_deployment_unavailable')
    localStorage.setItem(key, JSON.stringify(next.map(({ ids, ...view }) => ({ ...view, selected: ids }))))
    setStored({ key, views: readViews(key) })
  }

  return { views: stored.views, save, canSave: key !== null }
}

export function initialSelection(items: HistoryChoice[], catalog: CatalogNode[], target?: HistoryDestination) {
  const ids = target?.channels ?? (target?.channel != null ? [String(target.channel)] : [])
  if (ids.length) {
    const aliases = new Map<string, string>()
    for (const node of catalog) {
      for (const channel of node.channels) {
        for (const id of channel.channel_ids ?? []) aliases.set(String(id), String(channel.channel_id))
      }
    }
    const available = new Set(items.map(item => item.id))
    return [...new Set(ids.map(id => aliases.get(id) ?? id).filter(id => available.has(id)))]
  }
  if (target?.node == null) return []
  const origin = Number(target.node)
  const channels = catalog.find(node => Number(node.node_id) === origin)?.channels ?? []
  const match = typeof target.reading === 'number' ? channels[target.reading] :
    channels.find(channel => channel.read_id === target.reading || channel.name === target.reading)
  if (match) return [String(match.channel_id)]
  if (channels.length) return channels.map(channel => String(channel.channel_id))
  return splitSelection(items.filter(item => item.origin === origin).map(item => item.id)).writes
}

export function useHistoryCatalog(period: ViewPeriod) {
  // La consulta del Histórico incluye canales cerrados sin incorporarlos al inventario operativo.
  const catalog = useGatewayResource<CatalogNode[]>('/api/datos/nodos?unificar=true&incluir_anteriores=true', 60000, undefined, { visibleOnly: true })
  const options = useGatewayResource<WriteOption[]>(writeCatalogPath(period), 60000, undefined, { visibleOnly: true })
  const items = useMemo(() => {
    const nodes = catalog.data ?? []
    return [...catalogMeasures(nodes), ...writeOptions(options.data ?? [], nodes)]
  }, [options.data, catalog.data])
  return { catalog, items, options }
}

export function useHistorySeries(selected: string[], period: ViewPeriod) {
  const {readings, writes} = splitSelection(selected)
  const timeline = useWriteTimeline(period, writes)
  const query = seriesQuery(readings, period)
  query.set('max_puntos', '2000')
  const history = useGatewayResource<SeriesPayload>(readings.length ? '/api/datos/series?' + query : null)
  const samples = useMemo(() => visualizationSamples(history.data ?? {series: []}), [history.data])
  const { download, exportFailed, exporting } = useHistoryDownload(readings.length ? seriesQuery(readings, period) : null)
  return { history, samples, timeline, download, exportFailed, exporting }
}
