import workspaceOperationsCopy from '../locales/workspace-operations.catalog.ts'

// Se agrupan solo los eventos ya recibidos de la misma incidencia. La lista
// principal conserva su orden y la evolución se lee de más antiguo a más reciente.
export function notificationTimelines<T extends { episode: string; at: number }>(
  events: readonly T[], describe: (event: T) => string,
) {
  const timelines = new Map<string, { at: number; message: string }[]>()
  for (const event of events) {
    if (!event.episode) continue
    const entries = timelines.get(event.episode) ?? []
    entries.push({ at: event.at, message: describe(event) })
    timelines.set(event.episode, entries)
  }
  for (const entries of timelines.values()) entries.sort((a,b) => a.at - b.at)
  return timelines
}

export function mergeNotificationEvents<T extends { id: string; at: number }>(...pages: readonly T[][]): T[] {
  return [...new Map(pages.flat().map(event => [event.id, event])).values()]
    .sort((a, b) => b.at - a.at || a.id.localeCompare(b.id))
    .slice(0, 5000)
}

export function updateNotificationArchive<T extends { id: string; at: number }>(
  previous: T[], revision: string | undefined, page: { events: T[]; inbox_revision?: string; event_count: number },
): T[] {
  // Al retirar avisos cambian todos los desplazamientos, también en las demás sesiones.
  if (revision !== page.inbox_revision || previous.length > page.event_count) return page.events
  return mergeNotificationEvents(previous, page.events)
}

export function notificationPagePath(offset = 0, firmwareAttempts = false, softwareUpdates = false): string {
  if (!Number.isSafeInteger(offset) || offset < 0 || offset > 5000) throw new RangeError(workspaceOperationsCopy.invalidNotificationPage)
  const params = new URLSearchParams({ offset: String(offset), limit: '50' })
  if (firmwareAttempts) params.set('firmware_attempts', 'true')
  if (softwareUpdates) params.set('software_updates', 'true')
  return `/api/sistema/notificaciones?${params}`
}
