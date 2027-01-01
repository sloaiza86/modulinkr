import { useGatewayResource } from '@/hooks/use-gateway-resource'
import { useSession } from '@/interface/session'
import { accessSession, identityCsrf } from '@/lib/login-api'
import { gatewayPost } from '@/lib/workspace-api'
import { campaignTimezone } from '@/lib/firmware-campaign'
import { activeLocale } from '@/lib/locale'
import copy from '@/review/alarms-copy.catalog'
import type { AlarmOptions, AlarmRule, Condition, ConditionKind } from '@/review/alarms-model'

type Episode = {
  id: string
  rule_id: string
  name: string
  kind: ConditionKind
  condition: Condition
  opened_at: number
  closed_at: number | null
  close_reason: string | null
  opening_reason: string | null
  reason: string | null
  observed_at: number | null
  value: number | null
  delivery_counts?: Record<string, number>
}
type Delivery = {
  recipient_id: string
  transition: 'opened' | 'recovered'
  state: string
  reason: string | null
  attempts: number
  updated_at: number
}
type EpisodeDetail = Episode & { deliveries: Delivery[] }
type AlarmSnapshot = {rules: AlarmRule[]; active: Episode[]; history: Episode[]; smtp_state: 'configured' | 'unconfigured' | 'unavailable'}
const endpoint = '/api/alarms'
const emptyOptions: AlarmOptions = { nodes: [], channels: [], components: [], resources: [], certificates: [], recipients: [] }
type Message = {subject: string; body: string}
type Preview = {opened: Message; recovered: Message | null}

export function useAlarmWorkspace(episode: string | null) {
  const snapshot = useGatewayResource<AlarmSnapshot>(endpoint, 15000, undefined, { visibleOnly: true })
  const { access } = useSession()
  const manage = access.allowed('alarms.manage')
  const options = useGatewayResource<AlarmOptions>(endpoint + '/options', 0, undefined, {clearOnDenied: true})
  const settings = useGatewayResource<{timezone: string}>(access.allowed('gateway.configure') ? '/api/ajustes' : null)
  const timezone = campaignTimezone(settings.data?.timezone) ?? 'UTC'
  const dateFormat = new Intl.DateTimeFormat(activeLocale, {dateStyle: 'short', timeStyle: 'short', timeZone: timezone})

  function time(seconds: number | null) {
    if (seconds == null) return copy.unknownValue
    const date = new Date(seconds * 1000)
    return Number.isFinite(date.getTime()) ? dateFormat.format(date) : copy.unknownValue
  }
  const detail = useGatewayResource<EpisodeDetail>(episode ? endpoint + '/episodes/' + encodeURIComponent(episode) : null, 15000, undefined, { visibleOnly: true })
  return { manage, snapshot, choices: options.data ?? emptyOptions, options, detail, time }
}

async function submit<T>(path: string, payload: unknown, signal?: AbortSignal) {
  await accessSession()
  signal?.throwIfAborted()
  return gatewayPost<T>(endpoint + path, payload, { 'X-Modulinkr-CSRF': identityCsrf() }, signal)
}

export async function previewRule(message: { notify_recovery: boolean }, signal: AbortSignal) {
  const preview = await submit<Preview>('/preview', message, signal)
  if (!preview?.opened?.subject || typeof preview.opened.body !== 'string' ||
      message.notify_recovery && (!preview.recovered?.subject || typeof preview.recovered.body !== 'string')) {
    throw new Error('alarm_preview_invalid')
  }
  return preview
}

export async function writeAlarm(rule: AlarmRule, remove: boolean) {
  if (remove) {
    const result = await submit<{id: string; removed: boolean}>('/rules/remove', { id: rule.id, revision: rule.revision })
    if (!result?.removed || result.id !== rule.id) throw new Error('alarm_remove_unconfirmed')
  } else {
    const result = await submit<AlarmRule>('/rules', rule)
    if (!result?.id || (rule.id && result.id !== rule.id)) throw new Error('alarm_save_unconfirmed')
  }
}
