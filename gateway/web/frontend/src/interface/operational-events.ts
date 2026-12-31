import { configurationHistory } from '@/lib/node-operations'
import { useMemo, useState } from 'react'
import { measurementLocale, formatMeasurement } from '@/lib/measurement'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import { gatewayRequest } from '@/lib/workspace-api'
import { displayUnit } from '@/lib/catalog-presentation'
import messages from '@/locales/messages.catalog.ts'
import firmwareCopy from '@/review/firmware-copy.catalog.ts'
import usbConfigurationCopy from '@/locales/usb-configuration.catalog.ts'
import nodeRadioCopy from '@/locales/node-radio.catalog.ts'

type Event = { event_id: string; occurred_at: number; observed_at: number; received_at?: number | null; origin: number; device_uid: string | null; code: string; level: string; source: string; data: Record<string, unknown> }
type Page = { events: Event[]; cloud_available: boolean; has_more: boolean; next_cursor: string | null }
const copy = messages.operationalLog
const number = new Intl.NumberFormat(measurementLocale, { maximumFractionDigits: 6 })
const text = (value: unknown) => typeof value === 'string' ? value : ''
const { saved, confirmed, reverted, failed, unconfirmed } = usbConfigurationCopy
const usbStateSummaries: Record<string, string> = { saved, confirmed, reverted, failed, unconfirmed, ...nodeRadioCopy.errors }

function description(event: Event) {
  const data = event.data
  const operation = configurationHistory(event.code, data)
  if (operation) return operation
  if (event.code === 'node.config.usb.applied') return usbConfigurationCopy.legacySaved
  const usbState = text(data.state)
  if (event.code.startsWith('node.config.usb.') && Object.hasOwn(usbStateSummaries, usbState)) {
    const reasonCode = text(data.reason)
    const reasons: Record<string, string> = usbConfigurationCopy.errors
    return [usbStateSummaries[usbState], Object.hasOwn(reasons, reasonCode) ? reasons[reasonCode] : ''].filter(Boolean).join(' ')
  }
  if (event.code === 'firmware.reported' && data.current && typeof data.current === 'object') {
    const report = data.current as Record<string, unknown>
    const phase = (firmwareCopy.phases as Record<string, string>)[String(report.phase)]
    const cause = (firmwareCopy.causes as Record<string, string>)[String(report.cause)]
    if (phase || cause) return [phase, cause].filter(Boolean).join(' · ')
  }
  if (event.code === 'communications.state') return data.current === true ? copy.serviceUp : copy.serviceDown
  if (event.code === 'gateway.radio.state') return data.current === true ? copy.radioUp : copy.radioDown
  if (event.code.endsWith('.state') && typeof data.current === 'boolean') return data.current ? copy.connected : copy.disconnected
  if (event.code === 'gateway.boot.observed' || event.code === 'node.boot.reported' || event.code === 'node.boot.observed' || event.code.endsWith('.started')) {
    const reason = (copy.resetReasons as Record<string, string>)[String(data.reason)]
    return [reason ? copy.reportedCause.replace('{cause}', reason) : event.code.endsWith('.boot.observed') ? copy.unknownCause : '', data.planned === true ? copy.planned : data.planned === false ? copy.unplanned : ''].filter(Boolean).join('. ')
  }
  if (event.code.startsWith('node.route.')) {
    const path = Array.isArray(data.path) ? data.path.map(node => node === 255 ? copy.gateway : copy.node.replace('{id}', String(node))).join(' · ') : ''
    return `${data.transport === 'nbiot' ? copy.nbiot : copy.lora} · ${copy.route.replace('{path}', path)}`
  }
  const state = (copy.states as Record<string, string>)[text(data.state)] ?? copy.observed
  return data.reason === 'imported_existing_record' && event.code.endsWith('.observed') ? `${state}. ${copy.importedObservation}` : state
}

export function useOperationalEvents(path: string, enabled: boolean) {
  const resource = useGatewayResource<Page>(enabled ? path : null, 5000, undefined, { visibleOnly: true })
  const [archive, setArchive] = useState<Event[]>([])
  const [cursor, setCursor] = useState<string | null | undefined>()
  const [busy, setBusy] = useState(false)
  const [issue, setIssue] = useState(false)
  const events = useMemo(() => [...new Map([...archive, ...(resource.data?.events ?? [])].map(event => [event.event_id, event])).values()].sort((a, b) => b.occurred_at - a.occurred_at || b.event_id.localeCompare(a.event_id)), [archive, resource.data])
  const next = cursor === undefined ? resource.data?.next_cursor : cursor
  const older = async () => {
    if (!next || busy) return
    setBusy(true); setIssue(false)
    try {
      const page = await gatewayRequest<Page>(`${path}&before=${encodeURIComponent(next)}`)
      setArchive(previous => [...new Map([...previous, ...events, ...page.events].map(event => [event.event_id, event])).values()])
      setCursor(page.next_cursor)
    } catch { setIssue(true) }
    finally { setBusy(false) }
  }
  return { resource, events, busy, issue, next, older }
}

export function operationalEventDetails(event: Event) {
  const data = event.data, failed = event.level === 'error' || event.level === 'warning'
  const requested = event.code.endsWith('.requested')
  const confirmed = event.code.endsWith('.confirmed') || event.code.endsWith('.verified') || data.state === 'confirmed' || data.state === 'done'
  const maintenance = event.code.startsWith('node.maintenance.') ? (copy.maintenanceActions as Record<string, string>)[String(data.action_key)] : undefined
  const title = text(data.name) || maintenance || (copy.titles as Record<string, string>)[event.code] || copy.event
  const equipment = data.kind === 'node' && !event.device_uid ? copy.usbNode : data.kind === 'radio' ? copy.usbRadio : text(data.node_name) || (event.origin === 255 ? copy.gateway : copy.node.replace('{id}', String(event.origin)))
  const value = typeof data.value === 'number' ? number.format(data.value) : typeof data.value === 'boolean' ? data.value ? messages.network.on : messages.network.off : Array.isArray(data.value) ? data.value.map(value => value ? messages.network.on : messages.network.off).join(', ') : ''
  const reading = value && data.kind !== 'action'
    ? (event.code === 'write.verified' ? copy.observedValue : copy.requestedValue).replace('{value}', () => formatMeasurement(value, displayUnit(text(data.unit))))
    : ''
  return { failed, confirmed, requested, title, equipment, reading, description: description(event) }
}
