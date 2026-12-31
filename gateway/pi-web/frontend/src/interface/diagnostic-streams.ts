import { useEffect, useEffectEvent, useRef, useState } from 'react'
import type { AtomUsbPickerHandle } from '@/components/atom-usb-picker'
import type { AtomPort } from '@/lib/atom-usb-ports'
import type { UsbConfig } from '@/lib/usb-config'
import usbCopy from '@/locales/atom-usb.catalog.ts'
import adminCopy from '@/review/admin-copy.catalog.ts'
import catalog from '@/review/admin-fields.catalog.ts'
import { diagnosticParts } from '@/lib/diagnostic-level'
import { localizedDateFormat } from '@/lib/locale'
import { hideFirmwareBuildInLog } from '@/lib/firmware-version'
type Source = 'gateway' | 'usb' | 'modbus'
type ConsoleState = {
  key: string
  source: Source
  origin?: string
  title: string
  status: 'idle' | 'connecting' | 'running'
  hidden?: boolean
  error?: string
  lines: StreamRow[]
}
const copy = adminCopy.diagnostic
const fields = catalog.fields
const sources = fields['diagnostic-source'].options
const gateway = newConsole('gateway', 'gateway', sources[0].label)
const lineLimit = 2000
const modbusOrigin = (line: string) => line.match(/\borigin=(\d+)\b/)?.[1]

const clock = localizedDateFormat({ hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' })
export function parseStreamLine(line: string, index: number, time: string) {
  const { level, prefix, marker, message } = diagnosticParts(line)
  const sourceTime = prefix.trim()
  const instant = /^\d{4}-\d\d-\d\d[T ]/.test(sourceTime) ? Date.parse(sourceTime.replace(',', '.')) : NaN
  const shortTime = sourceTime.match(/^\d\d:\d\d:\d\d/)?.[0]
  const parts = level && message.match(/^\]?\s*(?:modulinkr\.([\w.-]+)|(\[[^\]\n]+\]|[\w.-]+):)\s+(.*)$/s)
  const detail = parts ? parts[3] : message.trimStart()
  const extra = !Number.isFinite(instant) && !shortTime && sourceTime ? sourceTime + ' ' : ''
  return {
    index, level, time: Number.isFinite(instant) ? clock.format(instant) : shortTime ?? time, severity: marker,
    component: parts ? parts[1] ?? parts[2] : '', message: hideFirmwareBuildInLog(extra + detail),
    text: (time + ' ' + line).toLowerCase(),
  }
}
type StreamRow = ReturnType<typeof parseStreamLine>
function newConsole(key: string, source: Source, title: string, origin?: string): ConsoleState {
  return { key, source, title, origin, status: 'idle', lines: [] }
}
function closeUsb(session: UsbConfig, occupied: Set<AtomPort>) {
  session.onLine = undefined
  void session.close().catch(() => {}).finally(() => occupied.delete(session.port))
}

export function useDiagnosticStreams() {
  const [consoles, setConsoles] = useState<Record<string, ConsoleState>>({ gateway })
  const [usbNotice, setUsbNotice] = useState('')
  const [selectingUsb, setSelectingUsb] = useState(false)
  const gatewayStream = useRef<EventSource | null>(null)
  const modbusStream = useRef<EventSource | null>(null)
  const modbusActive = useRef(new Set<string>())
  const modbusHistory = useRef<StreamRow[]>([])
  const usbSessions = useRef(new Map<string, UsbConfig>())
  const occupied = useRef(new Set<AtomPort>())
  const picker = useRef<AtomUsbPickerHandle>(null)
  const selection = useRef<symbol | null>(null)

  const sequence = useRef(0)
  function receive(line: string) {
    return parseStreamLine(line, ++sequence.current, clock.format(new Date()))
  }
  function limitLines(previous: StreamRow[], added: StreamRow[]) {
    return [...previous, ...added].slice(-lineLimit)
  }
  const disconnectAll = useEffectEvent(() => {
    selection.current = null
    picker.current?.cancel()
    gatewayStream.current?.close()
    gatewayStream.current = null
    modbusStream.current?.close()
    modbusStream.current = null
    modbusActive.current.clear()
    modbusHistory.current = []
    for (const session of usbSessions.current.values()) closeUsb(session, occupied.current)
    usbSessions.current.clear()
  })
  useEffect(() => () => disconnectAll(), [])

  function update(entry: ConsoleState, change: Partial<ConsoleState> | ((current: ConsoleState) => Partial<ConsoleState>)) {
    setConsoles(previous => {
      const current = previous[entry.key] ?? entry
      return { ...previous, [entry.key]: { ...current, ...(typeof change === 'function' ? change(current) : change) } }
    })
  }

  function startStream(entry: ConsoleState) {
    const modbus = entry.source === 'modbus'
    if (modbus) modbusActive.current.add(entry.key)
    const stream = modbus ? modbusStream : gatewayStream
    const history = modbusHistory.current.filter(line => modbus && (entry.origin === 'all' || modbusOrigin(line.text) === entry.origin))
    update(entry, current => ({ status: stream.current?.readyState === EventSource.OPEN ? 'running' : 'connecting',
      hidden: false, error: undefined, lines: current.hidden || current.lines.length ? current.lines : history }))
    if (stream.current) return
    const connection = new EventSource(modbus ? '/api/debug/modbus' : '/api/debug/gateway')
    stream.current = connection
    connection.onopen = () => {
      if (stream.current !== connection) return
      setConsoles(previous => Object.fromEntries(Object.entries(previous).map(([key, current]) =>
        [key, current.source === entry.source && current.status === 'connecting' ? { ...current, status: 'running' } : current])))
    }
    connection.onmessage = event => {
      if (stream.current !== connection) return
      const line = receive(String(event.data))
      if (!modbus) {
        update(entry, current => ({ lines: limitLines(current.lines, [line]) }))
        return
      }
      modbusHistory.current = limitLines(modbusHistory.current, [line])
      const origin = modbusOrigin(line.text)
      setConsoles(previous => Object.fromEntries(Object.entries(previous).map(([key, current]) =>
        [key, current.source === 'modbus' && current.status !== 'idle' && (current.origin === 'all' || current.origin === origin)
          ? { ...current, lines: limitLines(current.lines, [line]) } : current])))
    }
    connection.onerror = () => {
      if (stream.current !== connection) return
      connection.close()
      stream.current = null
      if (modbus) {
        modbusActive.current.clear()
        modbusHistory.current = []
      }
      setConsoles(previous => Object.fromEntries(Object.entries(previous).map(([key, current]) =>
        [key, current.source === entry.source && current.status !== 'idle' ? { ...current, status: 'idle', error: copy.connectionError } : current])))
    }
  }

  function stop(entry: ConsoleState) {
    if (entry.source === 'usb') {
      const current = usbSessions.current.get(entry.key)
      if (current) {
        usbSessions.current.delete(entry.key)
        closeUsb(current, occupied.current)
      }
    } else if (entry.source === 'gateway') {
      gatewayStream.current?.close()
      gatewayStream.current = null
    } else {
      modbusActive.current.delete(entry.key)
      if (!modbusActive.current.size) {
        modbusStream.current?.close()
        modbusStream.current = null
        modbusHistory.current = []
      }
    }
    update(entry, { status: 'idle' })
  }

  async function addUsb(trigger: HTMLElement) {
    if (!picker.current || selection.current) return
    const request = Symbol()
    selection.current = request
    setSelectingUsb(true)
    setUsbNotice('')
    try {
      const { session, identity } = await picker.current.choose(false, trigger, occupied.current)
      occupied.current.add(session.port)
      if (selection.current !== request || !identity) {
        closeUsb(session, occupied.current)
        return
      }
      const key = 'usb:' + String(identity.device_uid)
      if (usbSessions.current.has(key)) {
        closeUsb(session, occupied.current)
        setUsbNotice(usbCopy.portInUse)
        return
      }
      const label = String(identity.name || identity.node_name || usbCopy.unnamed)
      const number = typeof identity.node_id === 'number' ? usbCopy.nodeNumber.replace('{number}', String(identity.node_id)) : ''
      const entry = newConsole(key, 'usb', [label, number].filter(Boolean).join(' · '))
      usbSessions.current.set(key, session)
      update(entry, { title: entry.title, status: 'running', hidden: false, error: undefined })
      const initial: StreamRow[] = []
      const append = (lines: StreamRow[]) => update(entry, current => ({ lines: limitLines(current.lines, lines) }))
      session.startMonitor(line => initial.push(receive(line)), () => {
        if (usbSessions.current.get(key) !== session) return
        usbSessions.current.delete(key)
        closeUsb(session, occupied.current)
        update(entry, { status: 'idle', error: usbCopy.disconnected })
      })
      if (usbSessions.current.get(key) === session) {
        session.onLine = line => append([receive(line)])
        if (initial.length) append(initial)
      }
    } catch (error) {
      if (selection.current === request && !(error instanceof DOMException && error.name === 'NotFoundError')) setUsbNotice(usbCopy.connectionError)
    } finally {
      if (selection.current === request) {
        selection.current = null
        setSelectingUsb(false)
      }
    }
  }

  return {
    entries: Object.values(consoles).filter(entry => !entry.hidden),
    toggle: (entry: ConsoleState) => entry.status === 'idle' ? startStream(entry) : stop(entry),
    addModbus: (id: string, label: string) => startStream(newConsole('modbus:' + id, 'modbus', label, id)),
    clear: (entry: ConsoleState) => update(entry, { lines: [] }),
    hide: (entry: ConsoleState) => update(entry, { hidden: true }),
    addUsb, picker, selectingUsb, usbNotice,
  }
}
