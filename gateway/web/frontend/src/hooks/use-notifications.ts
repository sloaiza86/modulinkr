import { configurationNotice } from '@/lib/node-operations'
import { activeLocale } from '../lib/locale.ts'
import { notificationText } from '@/lib/notification-copy'
import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import copy from '@/review/admin-copy.catalog.ts'
import { incidentCopy } from '@/lib/firmware-incidents'
import { elapsedAgo } from '@/lib/elapsed-time'
import { gatewayPost, gatewayRequest, notificationDestination } from '@/lib/workspace-api'
import type { NotificationSnapshot } from '@/lib/workspace-api'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import { notificationNodeTarget, type NotificationCatalogNode } from '@/lib/notification-target'
import { mergeNotificationEvents, notificationPagePath, notificationTimelines, updateNotificationArchive } from '@/lib/notification-pages'

export function useNotifications(actor: string | undefined, overviewCatalog?: NotificationCatalogNode[]) {
  const enabled = !!actor
  const scope = useMemo(() => ({ actor }), [actor])
  const resource = useGatewayResource<NotificationSnapshot>(enabled ? notificationPagePath(0, true, true) : null, 5000, undefined, { clearOnDenied: true, scope })
  const catalog = useGatewayResource<NotificationCatalogNode[]>(enabled && overviewCatalog === undefined ? '/api/datos/nodos?unificar=true' : null, 60000, undefined, { scope })
  const catalogNodes = overviewCatalog ?? catalog.data
  const [archive, setArchive] = useState<{ data: NotificationSnapshot | null; events: NotificationSnapshot['events'] }>({ data: null, events: [] })
  const [action, setAction] = useState<'older' | 'clear' | { ids?: string[] } | null>(null)
  const busy = action !== null
  const [sessionOnly, setSessionOnly] = useState<string[]>([])
  const data = resource.data
  const denied = !enabled || resource.errorStatus === 403
  const pending = useRef<AbortController | null>(null)
  useLayoutEffect(() => {
    const controller = new AbortController()
    pending.current = controller
    return () => controller.abort()
  }, [scope, denied])
  if (!data && busy) setAction(null)
  if (!data && archive.data) setArchive({ data: null, events: [] })
  if (!data && sessionOnly.length) setSessionOnly([])
  if (data && archive.data !== data) setArchive({ data, events: updateNotificationArchive(archive.events, archive.data?.inbox_revision, data) })
  const events = archive.events
  const timelines = useMemo(() => notificationTimelines(events, event =>
    configurationNotice(event.key)?.heading ?? notificationText(event.title_message, event.title)), [events])
  const items = useMemo(() => events.map(event => {
    const operation = configurationNotice(event.key)
    const node = notificationNodeTarget(operation ? 'node.' + operation.origin + '.configuration' : event.key, catalogNodes ?? [], copy.notification.nodeFallback)
    const destination = operation ? operation.destination : node ? `node:${node.origin}:${node.tab}` : notificationDestination(event.href)
    const activeItem = (data?.active ?? []).find(item => item.episode === event.episode)
    const active = !!activeItem
    const title = operation?.heading ?? notificationText(event.title_message, event.title)
    const detail = operation ? [operation.reference, operation.action].filter(Boolean).join(' · ') : notificationText(event.detail_message, event.detail)
    return { id: event.id, episode: event.episode, title, detail, severity: event.kind === 'recovered' ? 'recovery' : event.severity, active, observable: !resource.error && (!activeItem || (activeItem as typeof activeItem & { observable?: boolean }).observable !== false), read: event.read,
      target: node?.name ?? copy.pages.find(page => page.id === destination.split(':')[0])?.title ?? copy.system.gateway,
      age: elapsedAgo(Math.max(0, resource.receivedAt / 1000 - event.at)) ?? copy.unknown,
      at: new Date(event.at * 1000).toLocaleString(activeLocale), destination,
      link: destination === 'updates' || destination.startsWith('firmware:') ? incidentCopy.openUpdate : node ? copy.notification.viewNode : copy.notification.viewSection, evolution: timelines.get(event.episode) ?? [] }
  }), [data, events, catalogNodes, resource.error, resource.receivedAt, timelines])
  const older = async () => {
    if (busy || !data || events.length >= data.event_count) return
    const signal = pending.current?.signal
    if (!signal || signal.aborted) return
    setAction('older')
    try {
      const page = await gatewayRequest<NotificationSnapshot>(notificationPagePath(events.length, true, true), { signal: AbortSignal.any([signal, AbortSignal.timeout(20000)]) })
      signal.throwIfAborted()
      if (page.inbox_revision !== data.inbox_revision) { resource.refresh(); return }
      setArchive(previous => previous.data?.inbox_revision !== page.inbox_revision ? previous
        : { ...previous, events: mergeNotificationEvents(previous.events, page.events) })
    } finally { if (!signal.aborted) setAction(null) }
  }
  const review = async (ids?: string[]) => {
    if (busy || !data) return
    const signal = pending.current?.signal
    if (!signal || signal.aborted) return
    setAction({ ids })
    try {
      const result = await gatewayPost<NotificationSnapshot>(
        '/api/sistema/notificaciones/leidas?firmware_attempts=true&software_updates=true',
        ids ? { ids } : {}, { 'X-Modulinkr-Notifications': '1' }, AbortSignal.any([signal, AbortSignal.timeout(60000)]),
      )
      signal.throwIfAborted()
      setArchive(previous => ({ ...previous, events: previous.events.map(event => !ids || ids.includes(event.id) ? { ...event, read: true } : event) }))
      resource.refresh()
      if (result.storage_error) {
        setSessionOnly(old => [...new Set([...old, ...(ids ?? items.map(item => item.id))])])
        return 'session' as const
      }
    } finally { if (!signal.aborted) setAction(null) }
  }
  const clearRead = async () => {
    if (busy || !data || resource.error || data.storage_error) return false
    const signal = pending.current?.signal
    if (!signal || signal.aborted) return
    setAction('clear')
    try {
      const result = await gatewayPost<NotificationSnapshot>(
        '/api/sistema/notificaciones/clear-read?firmware_attempts=true&software_updates=true',
        { confirm: true }, { 'X-Modulinkr-Notifications': '1' }, AbortSignal.any([signal, AbortSignal.timeout(60000)]),
      )
      signal.throwIfAborted()
      if (result.storage_error) return false
      setArchive(previous => ({ ...previous, events: result.events }))
      setSessionOnly([])
      resource.refresh()
      return true
    } finally { if (!signal.aborted) setAction(null) }
  }
  const unread = data?.unread ?? 0
  return { items, sessionOnly, loading: resource.loading && !resource.data, unread, active: data?.active.length ?? 0, scenario: denied ? 'denied' : resource.error ? 'offline' : data?.storage_error ? 'storage' : data && !items.length ? 'empty' : 'normal',
    remote: { review, older, clearRead, action, reviewing: (id?: string) => !!action && typeof action === 'object' && (id ? !!action.ids?.includes(id) : !action.ids), unread, read: (data?.event_count ?? 0) - unread, active: data?.active.length ?? 0, hasOlder: !!data && data.event_count > events.length && events.length < 5000, busy: busy || resource.loading } }
}
