import { useCallback, useEffect, useEffectEvent, useImperativeHandle, useRef, useState, type Ref } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Item, ItemActions, ItemContent, ItemDescription, ItemGroup, ItemTitle } from '@/components/ui/item'
import { AtomUsbPorts, browserSerial, type AtomPort } from '@/lib/atom-usb-ports'
import { UsbConfig } from '@/lib/usb-config'
import type { Data } from '@/lib/settings-api'
import copy from '@/locales/atom-usb.catalog.ts'

type Selection = { session: UsbConfig; identity: Data | null }
type Request = {
  allowPreparation: boolean
  occupiedPorts: ReadonlySet<AtomPort>
  controller: AbortController
  resolve: (value: Selection) => void
  reject: (reason: unknown) => void
}

export type AtomUsbPickerHandle = {
  choose: (allowPreparation?: boolean, trigger?: HTMLElement | null, occupiedPorts?: ReadonlySet<AtomPort>) => Promise<Selection>
  cancel: () => void
}

export function AtomUsbPicker({ ref, portalContainer, identifyOnOpen = false }: {
  ref: Ref<AtomUsbPickerHandle>; portalContainer?: ShadowRoot; identifyOnOpen?: boolean
}) {
  const [source] = useState(() => {
    const serial = browserSerial()
    return serial?.getPorts && new AtomUsbPorts(serial, UsbConfig.openPort)
  })
  const pending = useRef<Request | null>(null)
  const prepared = useRef<Selection | null>(null)
  const probe = useRef<Promise<void> | null>(null)
  const scan = useRef<Promise<void> | null>(null)
  const closing = useRef<Promise<void> | null>(null)
  const actionActive = useRef<Request | null>(null)
  const focused = useRef<HTMLElement | null>(null)
  const keys = useRef(new WeakMap<AtomPort, number>())
  const nextKey = useRef(1)
  const [request, setRequest] = useState<Request | null>(null)
  const [entries, setEntries] = useState<{ port: AtomPort; key: number; identity?: Data }[]>([])
  const [loading, setLoading] = useState(false)
  const [pendingPort, setPendingPort] = useState<AtomPort | 'authorize' | null>(null)
  const busy = pendingPort !== null
  const [message, setMessage] = useState('')

  const closePrepared = useCallback((selection: Selection | null) => {
    if (!selection) return
    const sessionClose = selection.session.close().catch(() => {})
    if (identifyOnOpen) {
      closing.current = sessionClose
      void sessionClose.finally(() => {
        if (closing.current === sessionClose) closing.current = null
      })
    }
    return sessionClose
  }, [identifyOnOpen])

  function cancel() {
    const current = pending.current
    if (!current) return
    pending.current = null
    current.controller.abort()
    const discard = prepared.current
    const inFlight = probe.current
    const scanning = scan.current
    prepared.current = null
    setRequest(null)
    void (async () => {
      await Promise.allSettled([closePrepared(discard), inFlight, scanning])
      current.reject(new DOMException('USB selection cancelled', 'NotFoundError'))
    })()
  }
  useImperativeHandle(ref, () => ({
    choose(allowPreparation = false, trigger = document.activeElement instanceof HTMLElement ? document.activeElement : null, occupiedPorts = new Set<AtomPort>()) {
      if (pending.current) return Promise.reject(new DOMException('USB selection already open', 'InvalidStateError'))
      focused.current = trigger
      setEntries([])
      setMessage('')
      setLoading(Boolean(source))
      setPendingPort(null)
      return new Promise<Selection>((resolve, reject) => {
        const current = { allowPreparation, occupiedPorts, controller: new AbortController(), resolve, reject }
        pending.current = current
        setRequest(current)
      })
    },
    cancel,
  }))
  const cancelOnUnmount = useEffectEvent(cancel)
  useEffect(() => () => cancelOnUnmount(), [])

  const displayPorts = useCallback((ports: AtomPort[]) => {
    setEntries(ports.map(port => {
      let key = keys.current.get(port)
      if (key === undefined) {
        key = nextKey.current++
        keys.current.set(port, key)
      }
      return { port, key, identity: source?.known(port) }
    }))
  }, [source])

  useEffect(() => {
    if (!request || !source) return
    let revision = 0
    const attempted = new Set<AtomPort>()
    function refresh(event?: Event) {
      if (event?.type === 'disconnect') attempted.delete(event.target as unknown as AtomPort)
      if (event?.type === 'disconnect' && prepared.current?.session.port === event.target as unknown) {
        const lost = prepared.current
        prepared.current = null
        void closePrepared(lost)
        setMessage(copy.disconnected)
      }
      const current = ++revision
      const signal = request!.controller.signal
      const isCurrent = () => !signal.aborted && revision === current
      const previousScan = scan.current
      if (identifyOnOpen && actionActive.current !== request) setLoading(true)
      async function update() {
        if (identifyOnOpen) await Promise.allSettled([previousScan, probe.current, closing.current])
        if (!isCurrent()) return
        try {
          const ports = (await source!.list()).filter(port => !request!.occupiedPorts.has(port))
          if (identifyOnOpen && actionActive.current !== request && !prepared.current) {
            for (const port of ports) {
              if (!isCurrent()) return
              if (source!.known(port) || attempted.has(port)) continue
              attempted.add(port)
              try {
                const { session } = await source!.identify(port, signal)
                await session.close()
              } catch {
                if (signal.aborted) return
              }
            }
          }
          if (isCurrent()) displayPorts(ports)
        } catch {
          if (isCurrent()) setMessage(copy.listError)
        } finally {
          if (isCurrent()) setLoading(false)
        }
      }
      const inFlight = update()
      if (identifyOnOpen) scan.current = inFlight
      void inFlight.finally(() => {
        if (scan.current === inFlight) scan.current = null
      })
    }
    source.serial.addEventListener('connect', refresh)
    source.serial.addEventListener('disconnect', refresh)
    refresh()
    return () => {
      revision++
      source.serial.removeEventListener('connect', refresh)
      source.serial.removeEventListener('disconnect', refresh)
    }
  }, [request, source, identifyOnOpen, displayPorts, closePrepared])

  useEffect(() => {
    if (!source) return
    const rememberDisconnect = (event: Event) => source.forgetIdentity(event.target as unknown as AtomPort)
    source.serial.addEventListener('disconnect', rememberDisconnect)
    return () => source.serial.removeEventListener('disconnect', rememberDisconnect)
  }, [source])

  function finish(current: Request, selection: Selection) {
    prepared.current = null
    pending.current = null
    setRequest(null)
    current.resolve(selection)
  }

  function hasSelection(selection: Selection, allowPreparation: boolean) {
    return selection.session.isOpen() && (selection.identity !== null || allowPreparation)
  }

  async function select(current: Request, port: AtomPort, alreadyListed: boolean) {
    const signal = current.controller.signal
    signal.throwIfAborted()
    const previous = prepared.current
    if (alreadyListed && previous?.session.port === port && hasSelection(previous, current.allowPreparation)) {
      finish(current, previous)
      return
    }
    prepared.current = null
    await previous?.session.close().catch(() => {})
    const expectedUid = source!.known(port)?.device_uid
    const selection = await source!.identify(port, signal)
    if (signal.aborted) {
      await selection.session.close().catch(() => {})
      return
    }
    prepared.current = selection
    setEntries(previous => {
      if (previous.some(entry => entry.port === port)) {
        return previous.map(entry => entry.port === port ? { ...entry, identity: selection.identity ?? undefined } : entry)
      }
      let key = keys.current.get(port)
      if (key === undefined) { key = nextKey.current++; keys.current.set(port, key) }
      return [...previous, { port, key, identity: selection.identity ?? undefined }]
    })
    if (!selection.identity) setMessage(current.allowPreparation ? copy.blankIdentity : copy.noIdentity)
    else if (alreadyListed && expectedUid && selection.identity.device_uid === expectedUid && hasSelection(selection, current.allowPreparation)) { finish(current, selection); return }
    else if (expectedUid && selection.identity.device_uid !== expectedUid) setMessage(copy.changedIdentity)
    if (!hasSelection(selection, current.allowPreparation)) {
      prepared.current = null
      await selection.session.close().catch(() => {})
    }
  }

  async function act(port?: AtomPort) {
    const current = pending.current
    if (!source || !current || busy || (identifyOnOpen && (scan.current || closing.current || actionActive.current === current))) return
    if (identifyOnOpen) actionActive.current = current
    setPendingPort(port ?? 'authorize')
    setMessage('')
    try {
      let candidate = port
      if (!candidate) {
        try { candidate = await source.authorize() }
        catch (error) {
          if (!current.controller.signal.aborted && !(error instanceof DOMException && error.name === 'NotFoundError')) setMessage(copy.permissionError)
          return
        }
      }
      if (!current.controller.signal.aborted) {
        if (current.occupiedPorts.has(candidate)) {
          setMessage(copy.portInUse)
          return
        }
        const inFlight = select(current, candidate, Boolean(port))
        probe.current = inFlight
        try { await inFlight }
        finally { if (probe.current === inFlight) probe.current = null }
      }
    } catch (reason) {
      if (!current.controller.signal.aborted) setMessage(reason instanceof DOMException && reason.name === 'NetworkError' ? copy.disconnected : copy.connectionError)
    } finally {
      if (actionActive.current === current) actionActive.current = null
      if (!current.controller.signal.aborted) setPendingPort(null)
    }
  }

  const ports = <div className="min-h-0 space-y-3 overflow-y-auto p-1 -m-1">
        {entries.length > 0 && <ItemGroup>
          {entries.map(({ port, key, identity }) => {
            const name = identity ? String(identity.name || identity.node_name || (identity.configured === false ? copy.unconfigured : copy.unnamed)) : copy.unknownPort.replace('{number}', String(key))
            const node = typeof identity?.node_id === 'number' ? copy.nodeNumber.replace('{number}', String(identity.node_id)) : ''
            const uid = identity ? copy.deviceUid.replace('{uid}', String(identity.device_uid)) : ''
            return <Item role="listitem" key={key} variant="outline" size="sm">
              <ItemContent className="min-w-0 basis-40">
                <ItemTitle className="line-clamp-none break-words">{name}</ItemTitle>
                {identity && <ItemDescription className="line-clamp-none break-words tabular-nums">{[node, uid].filter(Boolean).join(' · ')}</ItemDescription>}
              </ItemContent>
              <ItemActions><Button size="sm" variant="outline" disabled={busy || (identifyOnOpen && loading)} aria-label={copy.selectDevice.replace('{name}', [name, node, uid].filter(Boolean).join(', '))} busy={pendingPort === port} onClick={() => void act(port)}>{copy.select}</Button></ItemActions>
            </Item>
          })}
        </ItemGroup>}
        <p role="status" className="text-sm text-muted-foreground empty:hidden">
          {message || (busy ? copy.checking : loading ? identifyOnOpen ? copy.identifying : copy.loading : source && entries.length === 0 ? copy.noPorts : '')}
        </p>
      </div>
  const authorize = source && <Button disabled={busy || (identifyOnOpen && loading)} busy={pendingPort === 'authorize'} onClick={() => void act()}>{copy.authorize}</Button>
  return <Dialog open={request !== null} onOpenChange={open => { if (!open) cancel() }}>
    <DialogContent showCloseButton={false} portalContainer={portalContainer} aria-label={portalContainer ? copy.title : undefined} finalFocus={() => focused.current?.isConnected ? focused.current : false} className="max-h-[calc(100dvh-2rem)] grid-rows-[auto_minmax(0,1fr)_auto] sm:max-w-md" data-atom-usb-picker>
      <DialogHeader>
        <DialogTitle>{copy.title}</DialogTitle>
        <DialogDescription>{source ? copy.description : copy.unsupported}</DialogDescription>
      </DialogHeader>
      {ports}
      <DialogFooter>
        <DialogClose render={<Button variant="outline" />}>{copy.cancel}</DialogClose>
        {authorize}
      </DialogFooter>
    </DialogContent>
  </Dialog>
}
