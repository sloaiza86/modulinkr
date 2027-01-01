import copy from './alarms-copy.catalog.ts'

export type ConditionKind = keyof typeof copy.conditions
export type Condition = {
  kind: ConditionKind
  device_uid?: string
  channel_id?: number
  threshold?: number
  hysteresis?: number
  after_seconds?: number
  component?: string
  certificate_id?: string
}
type RuleDraft = {
  revision: number
  id?: string
  name: string
  enabled: boolean
  condition: Condition
  pending_seconds: number
  recipient_ids: string[]
  notify_recovery: boolean
}
export type AlarmRule = RuleDraft & {id: string}
export type AlarmOptions = {
  nodes: {device_uid: string; origin: number; name: string}[]
  channels: {channel_id: number; device_uid: string; read_id: string; name: string; unit: string}[]
  components: string[]
  resources: string[]
  certificates: string[]
  recipients: {id: string; username?: string; name: string}[]
}

export const MAX_ALARM_NAME_LENGTH = 100

export function nodeLabel(node: AlarmOptions['nodes'][number] | undefined) {
  return node?.name || (node ? copy.node.replace('{origin}', String(node.origin)) : copy.inactiveTarget)
}

export function channelFor(condition: Condition, options: AlarmOptions) {
  return options.channels.find(channel => channel.channel_id === condition.channel_id && channel.device_uid === condition.device_uid)
}

export type DraftFields = {
  name: string | null
  kind: ConditionKind
  device_uid: string
  channel_id: string
  threshold: string
  hysteresis: string
  after_seconds: string
  component: string
  certificate_id: string
  pending_seconds: string
  recipient_ids: string[]
  enabled: boolean
  notify_recovery: boolean
}

export function draftFields(rule: AlarmRule | null): DraftFields {
  const condition = rule?.condition
  return {
    name: rule?.name ?? null,
    kind: condition?.kind ?? 'measurement_high',
    device_uid: condition?.device_uid ?? '',
    channel_id: String(condition?.channel_id ?? ''),
    threshold: String(condition?.threshold ?? ''),
    hysteresis: String(condition?.hysteresis ?? ''),
    after_seconds: String(condition?.after_seconds ?? ''),
    component: condition?.component ?? '',
    certificate_id: condition?.certificate_id ?? '',
    pending_seconds: String(rule?.pending_seconds ?? 0),
    recipient_ids: rule?.recipient_ids ?? [],
    enabled: rule?.enabled ?? true,
    notify_recovery: rule?.notify_recovery ?? false,
  }
}

const readingThreshold = (kind: ConditionKind) => kind === 'measurement_high' || kind === 'measurement_low'
export const usesThreshold = (kind: ConditionKind) => readingThreshold(kind) || kind === 'resource_high'
export const usesReading = (kind: ConditionKind) => readingThreshold(kind) || kind === 'measurement_missing'
export const needsNode = (kind: ConditionKind) => usesReading(kind) || kind === 'node_offline' || kind === 'modbus_failure'
export const usesInactivity = (kind: ConditionKind) => kind === 'measurement_missing' || kind === 'node_offline' || kind === 'gateway_offline'

const suggestedNames: Partial<Record<ConditionKind, string>> = copy.suggestedNames

export function alarmRuleName(draft: DraftFields, options: AlarmOptions): string {
  if (draft.name !== null) return draft.name
  const {kind, device_uid} = draft
  if (kind === 'resource_high') {
    const component = copy.components[draft.component as keyof typeof copy.components]
    return component && options.resources.includes(draft.component) ? component : ''
  }
  const template = suggestedNames[kind]
  if (!template || kind === 'firmware_failure' && !device_uid) return copy.conditions[kind]
  const node = options.nodes.find(item => item.device_uid === device_uid)
  if (!node) return ''

  const channel = channelFor({kind, device_uid, channel_id: Number(draft.channel_id)}, options)
  const target = nodeLabel(node)
  const format = (reading: string) => template
    .replace(/\{(?:node|reading)\}/g, key => key === '{node}' ? target : reading)
    .replace(/\s+/g, ' ').trim()
  const name = format(channel?.name || channel?.read_id || copy.fields.channel_id)
  if (name.length <= MAX_ALARM_NAME_LENGTH) return name
  return format(copy.fields.channel_id).slice(0, MAX_ALARM_NAME_LENGTH).replace(/[\uD800-\uDBFF]$/, '').trimEnd()
}

type ValidationError = 'invalidRule' | 'invalidSelection' | 'invalidNumber' | 'unavailableRecipientHelp' | 'tooManyRecipients'

function makeCondition(draft: DraftFields, options: AlarmOptions, previous: Condition | null = null):
  {condition: Condition} | {error: 'invalidSelection' | 'invalidNumber'} {
  const {kind, device_uid} = draft
  const condition: Condition = {kind}
  if (needsNode(kind) || kind === 'firmware_failure' && device_uid) {
    if (!device_uid || (previous?.device_uid !== device_uid && !options.nodes.some(node => node.device_uid === device_uid))) {
      return {error: 'invalidSelection'}
    }
    condition.device_uid = device_uid
  }
  if (usesReading(kind)) {
    condition.channel_id = Number(draft.channel_id)
    const sameReading = previous?.device_uid === device_uid && previous.channel_id === condition.channel_id
    if (!sameReading && !channelFor(condition, options)) return {error: 'invalidSelection'}
  }
  if (usesThreshold(kind)) {
    condition.threshold = Number(draft.threshold)
    condition.hysteresis = Number(draft.hysteresis)
    if (!draft.threshold.trim() || !Number.isFinite(condition.threshold) ||
      !Number.isFinite(condition.hysteresis) || condition.hysteresis < 0) return {error: 'invalidNumber'}
    if (kind === 'resource_high' && (condition.hysteresis > condition.threshold || condition.threshold >= 100)) {
      return {error: 'invalidNumber'}
    }
  }
  if (usesInactivity(kind) && draft.after_seconds.trim()) {
    condition.after_seconds = Number(draft.after_seconds)
    if (!Number.isInteger(condition.after_seconds) || condition.after_seconds < 1 || condition.after_seconds > 604800) {
      return {error: 'invalidNumber'}
    }
  }
  if (kind === 'infrastructure_failure' || kind === 'resource_high') {
    const components = kind === 'resource_high' ? options.resources : options.components
    if (!draft.component || (previous?.component !== draft.component && !components.includes(draft.component))) {
      return {error: 'invalidSelection'}
    }
    condition.component = draft.component
  }
  if (kind === 'certificate_expiring') {
    if (!draft.certificate_id || (previous?.certificate_id !== draft.certificate_id && !options.certificates.includes(draft.certificate_id))) {
      return {error: 'invalidSelection'}
    }
    condition.certificate_id = draft.certificate_id
  }
  return {condition}
}

export function makeAlarmPreview(draft: DraftFields, options: AlarmOptions):
  {message: Pick<RuleDraft, 'name' | 'condition' | 'notify_recovery'>} | {error: 'invalidRule' | 'invalidSelection' | 'invalidNumber'} {
  const name = alarmRuleName(draft, options).trim()
  if (!name) return {error: 'invalidRule'}
  const validated = makeCondition(draft, options)
  if ('error' in validated) return validated
  return {message: {name, condition: validated.condition, notify_recovery: draft.notify_recovery}}
}

export function makeRule(draft: DraftFields, initial: AlarmRule | null, options: AlarmOptions): {rule: RuleDraft} | {error: ValidationError} {
  const {kind, enabled, recipient_ids, notify_recovery} = draft
  const name = alarmRuleName(draft, options).trim()
  const previous = !enabled && initial?.condition.kind === kind ? initial.condition : null
  if (!name || !recipient_ids.length) return {error: 'invalidRule'}
  if (recipient_ids.length > 20) return {error: 'tooManyRecipients'}
  if (recipient_ids.some(id => !options.recipients.some(recipient => recipient.id === id) &&
    (enabled || !initial?.recipient_ids.includes(id)))) return {error: 'unavailableRecipientHelp'}
  const validated = makeCondition(draft, options, previous)
  if ('error' in validated) return validated
  const pending_seconds = Number(draft.pending_seconds)
  if (!draft.pending_seconds.trim() || !Number.isInteger(pending_seconds) || pending_seconds < 0 || pending_seconds > 86400) {
    return {error: 'invalidNumber'}
  }
  return {rule: { ...(initial && {id: initial.id}), revision: initial?.revision ?? 0, name,
    enabled, condition: validated.condition, pending_seconds, recipient_ids, notify_recovery }}
}
