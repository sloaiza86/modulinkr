import { localizedDateFormat } from '@/lib/locale'
import { formatMeasurement, measurementLocale } from '@/lib/measurement'
import { displayUnit } from '@/lib/catalog-presentation'
import messages from '@/locales/messages.catalog'
import type { BackupRecord, BackupServer } from '@/lib/backup-api'
import type { ProviderState } from './modbus-assistant-model'
import copy from './lirki.catalog'

export type Destination = {type: 'manual'; chapter: number} | {type: 'node'; origin: number}
  | {type: 'graph'; channels: number[]; period: [number, number]} | {type: 'provider' | 'history'}
type Label = {origin: number; node: string; device: string; name: string; unit: string; type: 'read' | 'write' | 'node'}
export type ChatSummary = {id: string; title: string; updated: number}
export type Home = {
  suggestions: {reading: Label | null; pair: Label[]; action: Label | null}
  provider: ProviderState
  history: ChatSummary[]
  readings: boolean
  admin: boolean
  can_configure_nodes: boolean
}
export type NodeReport = {
  reported_at?: number; fault?: number; radio_boots_observed?: number; radio_boots_since?: number
  reboots?: number; counters_since?: number; attempted_at?: number; radio_link_recovered_at?: number
  resets?: number; probes?: number; reinits?: number
}
export type Row = Label & {
  value?: number | null; captured?: number; online?: boolean | null; stale?: boolean; seen?: number
  report?: NodeReport | null
  maximum?: number; minimum?: number; average?: number; maximum_at?: number; minimum_at?: number
  valid_count?: number; rssi?: number | null; snr?: number | null; signal_at?: number; status?: number | null; source?: string
  routes?: {source: string; path: number[]; current: boolean; at: number}[]; parent?: number; hops?: number
  step?: number; entry_id?: string; device_id?: number; options?: {label: string; value: number}[]
}
export type Control = Label & {
  description: string; observed: number | boolean | boolean[] | null; captured?: number; mode: string
  minimum: number | null; maximum: number | null; step: number | null; options: {label: string; value: number}[]
}
export type Value = string | boolean | string[]
export type Values = Record<string, Value>
export type Credentials = Record<string, string>
export type Fact = {key: string; value?: string | number | boolean | null; at?: number; unit?: string; code?: string}
export type FormField = {
  key: string; type: 'text' | 'url' | 'email' | 'number' | 'integer' | 'tel' | 'boolean' | 'select' | 'multi' | 'ssh'
  server?: BackupServer | null
  optional: boolean; initial: Value; unit?: string; limit: number; min?: number; max?: number
  suggestion?: {reason: 'currentNode' | 'ownEmail'; value: string}
  options?: {value: string; label: string; at?: number; code?: string}[]
}
export type LiveForm = {
  fields?: FormField[]; server?: BackupServer | null; origin?: number | null; identity?: string | null; radio?: boolean
}
export type Answer = {
  kind: string; title?: string; texts?: string[]; chapter?: number; rows?: Row[]
  invitation?: 'sent' | 'failed'; resume_failed?: boolean; action?: string; facts?: Fact[]; groups?: Fact[][]; notice?: string; secrets?: string[]; danger?: boolean
  online_count?: number; offline_count?: number; missing_reports?: number; no_fault_count?: number
  more?: boolean; total?: number; backups?: BackupRecord[]; due?: number; compare?: boolean
  samples?: {value?: number | null; captured: number; source?: string; quality?: string; status?: number; rssi?: number; snr?: number}[]
  analysis?: {average?: number; deviation?: number; slope_per_hour?: number; outliers?: number; valid_count: number; last_outlier_at?: number; last_outlier?: number}
  reports?: {label: Row; frequency: string; hour: number; zone: string; due: number; runs: {period: [number, number]; row: Row | null}[]}[]
  channels?: number[]; period?: [number, number]; graph?: boolean
  alarms?: {name: string; opened: number}[]
  values?: {cpu?: number; memory?: number; storage?: number}
  server_values?: {cpu?: number; memory?: number; storage?: number}
  control?: Control; requested?: number | boolean | boolean[]; sent?: number; accepted?: number; measured?: number; observed?: number | boolean | boolean[]
}
export type Turn = {prerequisite?: 'mail_settings' | 'integration_settings' | 'update_prepare'; question: string; at: number; revision: number; answer: Answer}
export type Conversation = {id: string; revision: number; turns: Turn[]}
export type Reply = Omit<Conversation, 'turns'> & {turn: Turn; confirmation?: string; expires_in?: number; form?: LiveForm}
export type DecisionResult = {turn: Turn; disclosure?: Credentials | null} | Reply

const formatNumber = new Intl.NumberFormat(measurementLocale, {maximumFractionDigits: 8})
const day = localizedDateFormat({dateStyle: 'medium'})
const hour = localizedDateFormat({hour: '2-digit', minute: '2-digit'})
const precise = localizedDateFormat({hour: '2-digit', minute: '2-digit', second: '2-digit'})
export const reviewDeadline = (seconds: number) => Date.now() + seconds * 1000
export const deadlinePassed = (until: number) => Date.now() >= until
export const clock = (at: number) => hour.format(at * 1000)
export function groupDate(at: number) {
  const today = new Date(), date = new Date(at * 1000)
  const {today: current, yesterday} = messages.network.historyPeriod.presets
  if (date.toDateString() === today.toDateString()) return current
  today.setDate(today.getDate() - 1)
  return date.toDateString() === today.toDateString() ? yesterday : day.format(date)
}
export function time(at?: number, seconds = false) {
  return at ? groupDate(at) + ', ' + (seconds ? precise : hour).format(at * 1000) : ''
}

export function measurement(value: number | boolean | boolean[] | null | undefined, unit = '', control?: Control): string {
  if (Array.isArray(value)) return value.map(bit => measurement(bit)).join(', ')
  if (typeof value === 'boolean') return value ? copy.on : copy.off
  if (value == null || !Number.isFinite(value)) return messages.network.unknown
  const label = control?.options.find(option => option.value === value)?.label
  return label || formatMeasurement(formatNumber.format(value), displayUnit(unit))
}
export function comparison(answer: Answer): Destination | null {
  return answer.period && answer.channels?.length ? {type: 'graph', channels: answer.channels, period: answer.period} : null
}
export function chosenNode() {
  const params = new URLSearchParams(location.search)
  const origin = Number(params.get('detailNode') || params.get('node'))
  return Number.isInteger(origin) && origin >= 1 && origin <= 254 ? origin : 0
}
