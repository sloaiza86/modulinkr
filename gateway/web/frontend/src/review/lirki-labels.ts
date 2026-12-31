import { format } from './modbus-assistant-model'
import { Bell, CalendarClock, Database, Network, Radio, Server, Settings, ShieldCheck, SlidersHorizontal, Users } from 'lucide-react'
import modbus from '@/locales/modbus-console.catalog'
import integrations from '@/locales/integrations.catalog'
import admin from './admin-copy.catalog'
import alarms from './alarms-copy.catalog'
import bacnet from './bacnet-copy.catalog'
import t from './lirki.catalog'
import smtp from './smtp-copy.catalog'
import proxy from './proxy-copy.catalog'
import updates from './updates-copy.catalog'
import users from './users-copy.catalog'
import { measurement, type Row } from './lirki-model'

const copy = t.tasks
const maintenance = admin.maintenance
const operationNames = Object.fromEntries(Object.entries(users.operations).map(([operation, name]) => {
  const service = operation.split('.')[1] as keyof typeof users.groups
  return [operation, operation.startsWith('integrations.') ? [users.groups[service], name].join(' · ') : name]
}))
const labels: Record<string, string> = {
  ...users.fields, ...operationNames, ...alarms.fields, ...alarms.columns, ...bacnet.fields, ...smtp.fields,
  ...copy.labels, coils:modbus.coilsHelp, quantityBits:modbus.quantityBits, requested:t.requested, proxyMode:proxy.mode, proxyHost:proxy.host, proxyUser:proxy.username,
  bypass:proxy.bypass, opened: alarms.columns.time, ended: alarms.detail.ended,
  application: integrations.mcp.application, allow_history: integrations.mcp.history, public_key: integrations.publicKey,
  read_points: integrations.measurements, write_points: integrations.commands, profileId: users.fields.profile,
  factorRequirement: users.fields.factor, delivery: users.wizard.delivery, allow: users.allow, deny: users.deny, average: t.mean,
}
const codes: Record<string, string> = {
  ...copy.labels, on:t.on, off:t.off, mail_settings:copy.actions.mail_settings, integration_settings:copy.labels.enableService,
  update_prepare:copy.actions.update_prepare, ...alarms.reasons, ...alarms.components, ...alarms.transitions, ...alarms.delivery,
  ...alarms.conditions, ...smtp.security, ...updates.targets, ...operationNames, ...users.profiles,
  mcp: integrations.mcp.title, bacnet: bacnet.title, manualPassword: copy.labels.manual,
  inherit: users.inherit, required: users.factorRequire, allow: users.allow, deny: users.deny,
  web: maintenance.web, communications: maintenance.comms, node: maintenance.node,
}
const notices: Record<string, string> = {
  ...copy.notice, mailUnknown:alarms.smtpUnknown, networkScope: integrations.mcp.networkHelp,
  restart_web: maintenance.webImpact, restart_gateway: maintenance.gatewayImpact,
  restart_communications: maintenance.commsImpact, restart_node: maintenance.nodeImpact,
  update_gateway: updates.gatewayImpact, update_server: updates.serverImpact,
}
const titles: Record<string, string> = {
  ...copy.actions, alarm_high: copy.actions.alarm_create, alarm_low: copy.actions.alarm_create,
}
export const actionTitle = (action = 'write') => Object.hasOwn(titles, action) ? titles[action] : copy.ui.review
export const notice = (key?: string) => key && Object.hasOwn(notices, key) ? notices[key] : ''
export const labelOf = (key: string) => Object.hasOwn(labels, key) ? labels[key] : Object.hasOwn(copy.questions, key)
  ? copy.questions[key as keyof typeof copy.questions] : admin.unknown
export function actionIcon(action = 'write') {
  if (action.startsWith('alarm') || ['mail_settings', 'mail_test', 'deliveries'].includes(action)) return Bell
  if (action.startsWith('user')) return Users
  if (action.startsWith('node') || action === 'device_config') return Radio
  if (action.startsWith('access')) return ShieldCheck
  if (action.startsWith('integration')) return Network
  if (action.startsWith('backup')) return Database
  if (action.includes('report')) return CalendarClock
  if (action.startsWith('update') || action === 'restart') return Server
  return action === 'write' ? SlidersHorizontal : Settings
}

export function codeLabel(code: string, key = '') {
  if (key === 'locale') {
    try { return new Intl.DisplayNames([code], {type:'language'}).of(code) ?? code }
    catch { return code }
  }
  if (key === 'proxyMode') return code === 'manual' ? proxy.manual : proxy.direct
  if (key === 'delivery' && code === 'email') return copy.labels.mailInvite
  if (key === 'factorRequirement' && code === 'inherit') return users.factorInherit
  if (key === 'reason' && Object.hasOwn(alarms.reasons, code)) return alarms.reasons[code as keyof typeof alarms.reasons]
  return Object.hasOwn(codes, code) ? codes[code] : code
}

export const signal = (row: Pick<Row, 'rssi' | 'snr'>) => [
  row.rssi != null && format(t.rssi, {value:measurement(row.rssi)}),
  row.snr != null && format(t.snr, {value:measurement(row.snr)})].filter(Boolean).join(' · ') || copy.ui.noSignal
