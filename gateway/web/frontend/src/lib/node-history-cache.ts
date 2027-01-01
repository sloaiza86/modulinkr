import { periodFromPreset } from './history-period.ts'
import type { HistoryPreset, HistoryInterval } from './history-period.ts'

type Series = Record<string, unknown>
type Entry = { reference: number; data?: Series; result?: Series; failure?: { reason: unknown }; pending?: Promise<void> }
type Loader = (channels: number[], period: HistoryInterval, signal: AbortSignal) => Promise<{ series: Series[] }>
type HistoryProfile = 'preview' | 'detail'
type Batch = {
  preset: HistoryPreset
  reference: number
  loader: Loader
  profile: HistoryProfile
  entries: Map<number, Entry>
  request: Promise<void>
}
export class NodeHistoryCache {
  private entries = new Map<string, Entry>()
  private queuedBatches = new Set<Batch>()
  private pendingEntries = new Map<string, Entry>()
  private listeners = new Set<() => void>()
  private controller = new AbortController()
  private version = 0
  private deployment: string | null = null
  selectDeployment(deployment: string) {
    if (this.deployment === deployment) return
    this.deployment = deployment
    this.clear()
  }
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  snapshot = () => this.version
  scope = () => this.controller.signal
  private notify() { this.version++; this.listeners.forEach(listener => listener()) }
  private key(channel: number, preset: HistoryPreset, profile: HistoryProfile) { return `${channel}:${preset}:${profile}` }
  read(channels: number[], preset: HistoryPreset, reference: number, profile: HistoryProfile = 'detail') {
    const entries = channels.map(channel => this.entries.get(this.key(channel, preset, profile)))
    return { data: { series: entries.flatMap(entry => entry?.data ? [entry.data] : []) },
      loading: entries.some(entry => !entry?.data && !entry?.failure),
      failed: entries.some(entry => entry?.reference === reference && entry.failure !== undefined) }
  }
  async load(channels: number[], preset: HistoryPreset, reference: number, loader: Loader, retryFailed = false, profile: HistoryProfile = 'detail') {
    const ids = [...new Set(channels)].filter(id => Number.isInteger(id) && id > 0)
    const signal = this.controller.signal
    const requested: Entry[] = []
    let batch = [...this.queuedBatches].find(item => item.preset === preset && item.reference === reference && item.loader === loader && item.profile === profile)
    let changed = false
    for (const id of ids) {
      const key = this.key(id, preset, profile)
      const previous = this.entries.get(key)
      if (previous?.reference === reference && !(retryFailed && previous.failure)) {
        requested.push(previous)
        continue
      }
      const intervalKey = `${key}:${reference}`
      const pending = this.pendingEntries.get(intervalKey)
      if (pending) {
        requested.push(pending)
        continue
      }
      if (!batch || batch.entries.has(id)) batch = this.queueBatch(preset, reference, loader, signal, profile)
      const entry: Entry = { reference, data: previous?.data, pending: batch.request }
      batch.entries.set(id, entry)
      this.pendingEntries.set(intervalKey, entry)
      if (!previous || previous.reference <= reference) {
        this.entries.set(key, entry)
        changed = true
      }
      requested.push(entry)
    }
    if (changed) this.notify()
    await Promise.all(new Set(requested.map(entry => entry.pending)))
    if (signal.aborted) return { series: [] }
    for (const entry of requested) if (entry.failure) throw entry.failure.reason
    return { series: requested.flatMap(entry => entry.result ? [entry.result] : []) }
  }
  private queueBatch(preset: HistoryPreset, reference: number, loader: Loader, signal: AbortSignal, profile: HistoryProfile) {
    const entries = new Map<number, Entry>()
    const request: Promise<void> = Promise.resolve().then(async () => {
      this.queuedBatches.delete(batch)
      if (signal.aborted) return
      try {
        const result = await loader([...entries.keys()], periodFromPreset(preset, reference), signal)
        if (signal.aborted) return
        const byChannel = new Map(result.series.map(series => [series.channel_id, series]))
        for (const [id, entry] of entries) {
          entry.result = byChannel.get(id) ?? { channel_id: id, points: [] }
          entry.data = entry.result
        }
      } catch (reason) {
        if (!signal.aborted) for (const entry of entries.values()) entry.failure = { reason }
        throw reason
      } finally {
        for (const [id, entry] of entries) {
          entry.pending = undefined
          const intervalKey = `${this.key(id, preset, profile)}:${reference}`
          if (this.pendingEntries.get(intervalKey) === entry) this.pendingEntries.delete(intervalKey)
        }
        if (!signal.aborted && [...entries].some(([id, entry]) => this.entries.get(this.key(id, preset, profile)) === entry)) {
          this.notify()
        }
      }
    })
    const batch: Batch = { preset, reference, loader, profile, entries, request }
    this.queuedBatches.add(batch)
    return batch
  }
  retain(channels: number[]) {
    const keep = new Set(channels)
    for (const index of [this.entries, this.pendingEntries]) {
      for (const key of index.keys()) if (!keep.has(Number(key.split(':')[0]))) index.delete(key)
    }
  }
  clear() {
    this.controller.abort()
    this.controller = new AbortController()
    this.entries.clear()
    this.queuedBatches.clear()
    this.pendingEntries.clear()
    this.notify()
  }
}
export const nodeHistoryCache = new NodeHistoryCache()
