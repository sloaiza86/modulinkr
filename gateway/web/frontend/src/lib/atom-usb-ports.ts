import type { Data } from './settings-api.ts'

export type AtomPort = {
  readable: ReadableStream<Uint8Array>
  writable: WritableStream<Uint8Array>
  open: (options: { baudRate: number }) => Promise<void>
  close: () => Promise<void>
  setSignals: (signals: { dataTerminalReady: boolean; requestToSend: boolean }) => Promise<void>
}

export type AtomSerial = EventTarget & {
  getPorts: () => Promise<AtomPort[]>
  requestPort: () => Promise<AtomPort>
}

export type AtomUsbSession = {
  port: AtomPort
  close: () => Promise<void>
  hello: (signal?: AbortSignal) => Promise<Data>
  isOpen: () => boolean
}

export function browserSerial() {
  return (navigator as Navigator & { serial?: AtomSerial }).serial
}

export class AtomUsbPorts<Session extends AtomUsbSession> {
  private readonly identities = new WeakMap<AtomPort, Data>()
  readonly serial: AtomSerial
  private readonly open: (port: AtomPort) => Promise<Session>

  constructor(serial: AtomSerial, open: (port: AtomPort) => Promise<Session>) {
    this.serial = serial
    this.open = open
  }

  list() { return this.serial.getPorts() }
  authorize() { return this.serial.requestPort() }
  known(port: AtomPort) { return this.identities.get(port) }
  forgetIdentity(port: AtomPort) { this.identities.delete(port) }

  async identify(port: AtomPort, signal?: AbortSignal): Promise<{ session: Session; identity: Data | null }> {
    signal?.throwIfAborted()
    this.forgetIdentity(port)
    const session = await this.open(port)
    let identity: Data | null = null
    try {
      signal?.throwIfAborted()
      try { identity = await session.hello(signal) }
      catch (reason) { if (!session.isOpen()) throw reason }
      signal?.throwIfAborted()
      if (!session.isOpen()) throw new DOMException('USB connection closed', 'NetworkError')
      const uid = typeof identity?.device_uid === 'string' ? identity.device_uid.toLowerCase() : ''
      if (!/^[0-9a-f]{12}$/.test(uid) || uid === '000000000000') identity = null
      if (identity) this.identities.set(port, identity)
      return { session, identity }
    } catch (reason) {
      await session.close().catch(() => {})
      throw reason
    }
  }
}
