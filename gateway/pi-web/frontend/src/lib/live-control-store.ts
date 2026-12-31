import { ControlApiError, controlFetch, operationState, readbackTimeout, parseControlData, pendingActivity, validControlValue } from './control-api.ts'
import type { ActivityState, BackendOperation, CatalogAction, ControlData, ControlValue } from './control-api.ts'

export type ControlSnapshot = { data: ControlData | null; phase: 'loading' | 'ready' | 'error'; drafts: Record<string, string>; submitting: string | null; ambiguous: string | null; error: string | null; now: number }
export type Completion = { state: ActivityState; operation: BackendOperation }
type Client = (origin: number, signal: AbortSignal, body?: { device: number; action: string; value: ControlValue }, expected?: Record<string, unknown>) => Promise<unknown>
type Tracking = { id: number; key: string; resolve: (result: Completion) => void; reject: (reason: ControlApiError) => void }

export class LiveControlStore {
  origin: number
  private client: Client
  private clock: () => number
  private listeners = new Set<() => void>()
  private controller = new AbortController()
  private pollTimer: ReturnType<typeof setTimeout> | undefined
  private deadlineTimer: ReturnType<typeof setTimeout> | undefined
  private inFlight: Promise<void> | null = null
  private tracking: Tracking | null = null
  private running = false
  private visible = true
  private deferred = false
  private receivedAt = 0
  private dirty = new Set<string>()
  private snapshot: ControlSnapshot = { data: null, phase: 'loading', drafts: {}, submitting: null, ambiguous: null, error: null, now: 0 }
  constructor(origin: number, client: Client = controlFetch, clock = Date.now) { this.origin = origin; this.client = client; this.clock = clock }
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  getSnapshot = () => this.snapshot
  private update(patch: Partial<ControlSnapshot>) { this.snapshot = { ...this.snapshot, ...patch }; for (const listener of this.listeners) listener() }
  setVisible(visible: boolean) {
    this.visible = visible
    if (visible && this.deferred && this.running) {
      this.deferred = false
      this.update({ phase: 'loading' })
      void this.refresh()
    }
  }
  private serverNow() { return this.snapshot.data?.generatedAt !== null && this.snapshot.data?.generatedAt !== undefined ? this.snapshot.data.generatedAt + Math.max(0, this.clock() - this.receivedAt) : this.clock() }
  start() { this.running = true; if (this.controller.signal.aborted) this.controller = new AbortController(); void this.refresh() }
  stop() { this.running = false; clearTimeout(this.pollTimer); clearTimeout(this.deadlineTimer); this.controller.abort(); this.tracking?.reject(new ControlApiError('interrupted')); this.tracking = null }
  setDraft = (key: string, value: string) => { this.dirty.add(key); this.update({ drafts: { ...this.snapshot.drafts, [key]: value } }) }
  private project() {
    clearTimeout(this.deadlineTimer)
    const data = this.snapshot.data, now = this.serverNow()
    this.update({ now })
    if (!data) return
    if (this.tracking) {
      const op = data.operations.find((operation) => operation.id === this.tracking!.id)
      if (op) {
        const state = operationState(op, data.intervalMs, now)
        if (!pendingActivity(state)) {
          const tracking = this.tracking; this.tracking = null
          if (state === 'verified' || state === 'executed' || state === 'different') { this.dirty.delete(op.key); const action = data.actions.find((item) => item.key === op.key); if (action) this.syncDraft(action) }
          tracking.resolve({ state, operation: op })
        }
      }
    }
    if (this.running) {
      const deadlines = data.operations.filter((op) => operationState(op, data.intervalMs, now) === 'awaitingReading').map((op) => op.updated + readbackTimeout(data.intervalMs) - now)
      if (deadlines.length) this.deadlineTimer = setTimeout(() => this.project(), Math.max(1, Math.min(2147483647, ...deadlines)))
    }
  }
  private syncDraft(action: CatalogAction) {
    if (this.dirty.has(action.key)) return
    const value = typeof action.observed === 'number' ? String(action.observed) : ''
    this.update({ drafts: { ...this.snapshot.drafts, [action.key]: value } })
  }
  refresh = (): Promise<void> => {
    if (this.inFlight) return this.inFlight
    const signal = this.controller.signal
    this.inFlight = (async () => {
      try {
        const data = parseControlData(await this.client(this.origin, signal), this.origin)
        if (signal.aborted) return
        const old = this.snapshot.data
        if (old?.identity !== data.identity) this.dirty.clear()
        for (const action of data.actions) if (old?.actions.find((a) => a.key === action.key)?.fingerprint !== action.fingerprint) this.dirty.delete(action.key)
        this.receivedAt = this.clock()
        this.update({ data, phase: 'ready', error: null, ambiguous: null })
        for (const action of data.actions) this.syncDraft(action)
        this.project()
      } catch (reason) {
        if (!signal.aborted) this.update({ phase: 'error', error: reason instanceof ControlApiError ? reason.status === 401 ? 'session' : reason.message : 'connection' })
      } finally {
        this.inFlight = null
        if (this.running && !signal.aborted) {
          clearTimeout(this.pollTimer)
          this.pollTimer = setTimeout(() => {
            if (!this.visible && !this.isBusy() && !this.snapshot.ambiguous) this.deferred = true
            else void this.refresh()
          }, this.isBusy() ? 1000 : 5000)
        }
      }
    })()
    return this.inFlight
  }
  awaitingStatus(key: string) {
    return this.tracking?.key === key && !this.snapshot.data?.operations.some(op => op.id === this.tracking?.id)
  }
  isBusy() { return this.tracking !== null || this.snapshot.submitting !== null || Boolean(this.snapshot.data?.operations.some((op) => pendingActivity(operationState(op, this.snapshot.data!.intervalMs, this.snapshot.now)))) }
  execute = async (key: string, value: ControlValue, expectedFingerprint?: string): Promise<Completion> => {
    const current = this.snapshot, action = current.data?.actions.find((item) => item.key === key)
    if (this.isBusy() || current.phase !== 'ready' || current.data?.unavailable || !action || !validControlValue(action, value)) throw new ControlApiError('blocked')
    if (expectedFingerprint !== undefined && expectedFingerprint !== action.fingerprint) throw new ControlApiError('catalogChanged')
    this.update({ submitting: key, ambiguous: null })
    let response: unknown
    const identity = JSON.parse(current.data!.identity)
    try { response = await this.client(this.origin, this.controller.signal, { device: action.device, action: action.id, value }, { 'X-Modulinkr-Action-Signature': action.definition.signature, 'X-Modulinkr-Read-Signature': action.definition.read_signature ?? 0, 'X-Modulinkr-Device-Uid': identity.device_uid, 'X-Modulinkr-Catalog-Tag': identity.tag }) }
    catch (reason) {
      const error = reason instanceof ControlApiError ? reason : new ControlApiError('ambiguous')
      this.update({ submitting: null, ambiguous: error.status === null ? key : null, phase: 'error', error: error.status === 401 ? 'session' : error.message })
      void this.refresh()
      throw error
    }
    const id = response && typeof response === 'object' ? (response as { id?: unknown }).id : null
    if (!Number.isInteger(id)) { this.update({ submitting: null, phase: 'error', ambiguous: key, error: 'ambiguous' }); void this.refresh(); throw new ControlApiError('ambiguous') }
    const completion = new Promise<Completion>((resolve, reject) => { this.tracking = { id: id as number, key, resolve, reject } })
    this.update({ submitting: null })
    void this.refresh()
    return completion
  }
  actionIssue(action: CatalogAction): ActivityState | null {
    if (this.snapshot.ambiguous === action.key) return 'uncertain'
    const operation = this.snapshot.data?.operations.find((op) => op.key === action.key && op.action?.definition.signature === action.definition.signature)
    if (!operation) return null
    const state = operationState(operation, this.snapshot.data!.intervalMs, this.snapshot.now)
    return ['different', 'unverified', 'rejected', 'error', 'uncertain', 'catalogChanged', 'superseded', 'unknown'].includes(state) ? state : null
  }
}
