import es from '../../../static/locales/supervision.es.json' with { type: 'json' }
import updatesEs from '../../../static/locales/update-notifications.es.json' with { type: 'json' }
import campaignsEs from '../../../static/locales/firmware-campaigns.es.json' with { type: 'json' }
import { attemptCopy, attemptPhase, attemptReason } from './firmware-attempts.ts'
import { incidentCopy, incidentPhases, incidentReason } from './firmware-incidents.ts'
import messages from '../locales/messages.catalog.ts'
import { activeLocale, workspaceCatalog } from './locale.ts'

export type NotificationMessage = { code: string; values: Record<string, string | number> }
const strings: Record<string, string> = workspaceCatalog('supervision', es)
const number = new Intl.NumberFormat(activeLocale)

const updates = workspaceCatalog('update-notifications', updatesEs)
const campaigns = workspaceCatalog('firmware-campaigns', campaignsEs)

function templateFor({ code, values }: NotificationMessage) {
  if (Object.hasOwn(strings, code)) return { template: strings[code], values }
  const component = values.component as keyof typeof updates.components
  if (code === 'availableUpdate' && Object.hasOwn(updates.components, component)) {
    return { template: updates.availableTitle, values: { component: updates.components[component] } }
  }
  if (code === 'availableVersion') return { template: updates.availableDetail, values }
  if (code === 'campaignResult') return { template: campaigns.result, values }
  if (code === 'campaignTitle' && Object.hasOwn(campaigns, values.result) && values.result !== 'result') {
    return { template: campaigns[values.result as keyof typeof campaigns], values }
  }
  if (typeof values.reason !== 'string' || ['__proto__', 'constructor', 'prototype'].includes(values.reason)) return
  const attempt = code === 'attemptTitle' || code === 'attemptDetail'
  const reason = attempt ? attemptReason(values.reason) : incidentReason({ code: values.reason })
  if (!reason?.title) return
  if (code === 'incidentClosed') return { template: messages.common.updateClosed, values: { reason: reason.title } }
  if (code === 'attemptTitle' || code === 'incidentTitle') {
    return { template: attempt ? attemptCopy.notificationTitle : incidentCopy.notificationTitle, values: { reason: reason.title } }
  }
  if (typeof values.origin !== 'number' || typeof values.phase !== 'string') return
  if (code === 'attemptDetail') {
    const target = values.channel === 'campaign' ? attemptCopy.campaign : values.name ||
      (values.origin < 255 ? attemptCopy.nodeNumber.replace('{origin}', String(values.origin)) : attemptCopy.usbNode)
    return { template: attemptCopy.notificationDetail, values: { target, phase: attemptPhase(values.phase), detail: reason.detail } }
  }
  if (code === 'incidentDetail') {
    const node = values.name || (values.origin === 255 ? incidentCopy.gateway : incidentCopy.node + ' ' + values.origin)
    const phase = Object.hasOwn(incidentPhases, values.phase) ? incidentPhases[values.phase] : incidentPhases.preparation
    return { template: incidentCopy.notificationDetail, values: { node, phase, detail: reason.detail } }
  }
}

export function notificationText(message: NotificationMessage | undefined, recorded: string): string {
  const resolved = message && templateFor(message)
  if (!resolved) return recorded
  const { template } = resolved
  const values: NotificationMessage['values'] = resolved.values
  if (Array.from(template.matchAll(/\{(\w+)\}/g)).some(([, key]) => !Object.hasOwn(values, key))) return recorded
  return template.replace(/\{(\w+)\}/g, (_, key) => {
    const value = values[key]
    return typeof value === 'number' ? number.format(value) : value
  })
}
