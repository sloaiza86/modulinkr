import { operationUuid } from '../lib/operation-uuid.ts'
import { activeLocale } from '../lib/locale.ts'
import { newPasswordIssue } from '../lib/account-password.ts'

// Modelo efímero para revisar la interfaz; no concede permisos en el servidor.
export type PermissionOverride = 'inherit' | 'allow' | 'deny'
export type FactorRequirement = 'inherit' | 'required'
export type UserSection = 'data' | 'permissions' | 'security'
export type DeliveryMethod = 'manual' | 'email'
export type AccessPolicy = {twoFactorRequired: boolean; idleMinutes: number; maximumHours: number; emailDelivery: 'unavailable' | 'available' | 'failure'}
export type AccountPreferences = {theme: 'light' | 'dark' | 'system'; timezone: string}
export type PreviewProfile = {
  id: string
  label: string
  administrator: boolean
  permissions: string[]
  twoFactorRequired: boolean
}
export type PreviewAccount = {
  id: string
  effectivePermissions?: string[]
  deletionProtection?: 'initial' | 'last' | 'self' | 'unavailable' | null
  username: string
  name: string
  email: string
  emailVerified?: boolean
  mobile: string
  profileId: string
  overrides: Record<string, PermissionOverride>
  enabled: boolean
  factorRequirement: FactorRequirement
  factorConfigured: boolean
  passwordChangeRequired: boolean
  sessions: number
  photo?: string
  preferences?: AccountPreferences
  initialDelivery?: 'manual' | 'sent' | 'failed'
  resetEmailStatus?: 'sent' | 'failed'
}
export type AccountDraft = Pick<PreviewAccount, 'username' | 'name' | 'email' | 'mobile' | 'photo' | 'profileId' | 'overrides' | 'factorRequirement'>
export type DraftError = 'required' | 'duplicate' | 'invalidEmail' | 'invalidMobile' | 'mismatch' | 'passwordTooShort' | 'passwordTooLong' | 'passwordCharacters' | 'lastAdministrator' | 'unknownProfile'
export type DraftErrors = Partial<Record<keyof AccountDraft | 'password' | 'confirmation', DraftError>>

const exclusive = ['backups.restore', 'smtp.configure', 'users.manage', 'security.manage', 'system.reset']
const integration = (id: string, actions: string[]) => ({
  id, integration: true, permissions: actions.map(action => 'integrations.' + id + '.' + action),
})
const clientActions = ['view', 'toggle', 'configure', 'credentials', 'writes']
export const previewPermissionGroups = [
  { id: 'monitoring', permissions: ['readings.view', 'data.export', 'controls.write', 'notifications.confirm'] },
  { id: 'equipment', permissions: ['nodes.configure', 'nodes.restart', 'firmware.install'] },
  { id: 'network', permissions: ['lora.configure', 'gateway.configure', 'gateway.restart'] },
  integration('bacnet', ['view', 'toggle', 'configure', 'writes']),
  integration('mqtt', clientActions),
  integration('database', ['view', 'credentials']),
  integration('mcp', clientActions),
  { id: 'alarms', permissions: ['alarms.view', 'alarms.manage'] },
  { id: 'maintenance', permissions: ['diagnostics.view', 'diagnostics.run', 'data.manage', 'updates.install', 'backups.create'] },
  { id: 'administration', permissions: exclusive },
]
const catalog = new Set(previewPermissionGroups.flatMap(group => group.permissions))
export const permissionLocked = (key: string) => exclusive.includes(key) || key.endsWith('.writes')
export function permissionDependency(key: string) {
  if (key.startsWith('integrations.') && !key.endsWith('.view')) return key.slice(0, key.lastIndexOf('.')) + '.view'
  return ({'data.export': 'readings.view', 'diagnostics.run': 'diagnostics.view', 'alarms.manage': 'alarms.view'} as Record<string, string>)[key]
}

export function permissionAllowed(profile: PreviewProfile, operation: string, override: PermissionOverride = 'inherit', overrides: AccountDraft['overrides'] = {}): boolean {
  if (!catalog.has(operation)) return false
  if (profile.administrator) return true
  if (permissionLocked(operation)) return false
  const required = permissionDependency(operation)
  if (required && !permissionAllowed(profile, required, overrides[required])) return false
  return override === 'inherit' ? profile.permissions.includes(operation) : override === 'allow'
}

export function factorSources(profile: PreviewProfile, requirement: FactorRequirement, installationRequired: boolean): string[] {
  return [installationRequired && 'installation', profile.administrator && 'administrator', !profile.administrator && profile.twoFactorRequired && 'profile', requirement === 'required' && 'user'].filter((source): source is string => !!source)
}

export function accountDraft(account?: PreviewAccount): AccountDraft {
  return account ? {username: account.username, name: account.name, email: account.email, mobile: account.mobile, photo: account.photo ?? '', profileId: account.profileId, overrides: {...account.overrides}, factorRequirement: account.factorRequirement}
    : {username: '', name: '', email: '', mobile: '', photo: '', profileId: '', overrides: {}, factorRequirement: 'inherit'}
}

export function draftChanged(draft: AccountDraft, baseline: AccountDraft): boolean {
  const overrides = (values: AccountDraft['overrides']) => Object.entries(values).filter(([, value]) => value !== 'inherit').sort(([a], [b]) => a.localeCompare(b))
  return draft.username !== baseline.username || draft.name !== baseline.name || draft.email !== baseline.email || draft.mobile !== baseline.mobile || draft.photo !== baseline.photo || draft.profileId !== baseline.profileId || draft.factorRequirement !== baseline.factorRequirement || JSON.stringify(overrides(draft.overrides)) !== JSON.stringify(overrides(baseline.overrides))
}

export function lastAdministrator(accounts: PreviewAccount[], target: PreviewAccount, nextProfile: PreviewProfile | undefined, nextEnabled: boolean, profiles: PreviewProfile[]): boolean {
  const wasAdministrator = profiles.find(profile => profile.id === target.profileId)?.administrator
  return !!(target.enabled && wasAdministrator && (!nextEnabled || !nextProfile?.administrator) && !accounts.some(account => account.id !== target.id && account.enabled && profiles.find(profile => profile.id === account.profileId)?.administrator))
}

export function validateAccountDraft(draft: AccountDraft, accounts: PreviewAccount[], profiles: PreviewProfile[], target: PreviewAccount | undefined, password: string, confirmation: string, delivery: DeliveryMethod = 'manual'): DraftErrors {
  const errors: DraftErrors = {}
  const username = draft.username.trim()
  if (!username) errors.username = 'required'
  else if (accounts.some(account => account.id !== target?.id && account.username.toLowerCase() === username.toLowerCase())) errors.username = 'duplicate'
  Object.assign(errors, validateContactDraft(draft))
  const profile = profiles.find(item => item.id === draft.profileId)
  if (!profile) errors.profileId = 'unknownProfile'
  else if (target && lastAdministrator(accounts, target, profile, target.enabled, profiles)) errors.profileId = 'lastAdministrator'
  if (!target && delivery === 'manual') {
    const issue = newPasswordIssue(password, confirmation)
    if (issue) errors[issue === 'mismatch' ? 'confirmation' : 'password'] = issue
  }
  return errors
}

export function filteredAccounts(accounts: PreviewAccount[], query: string): PreviewAccount[] {
  const search = query.trim().toLocaleLowerCase(activeLocale)
  return accounts.filter(account => [account.username, account.name, account.email].some(value => value.toLocaleLowerCase(activeLocale).includes(search))).sort((a, b) => a.username.localeCompare(b.username, activeLocale))
}

export function savedPreviewAccount(draft: AccountDraft, target?: PreviewAccount): PreviewAccount {
  return {
    id: target?.id ?? operationUuid(), username: target?.username ?? draft.username.trim(), name: draft.name.trim(), email: draft.email.trim(), mobile: normalizeMobile(draft.mobile), profileId: draft.profileId,
    overrides: {...draft.overrides}, factorRequirement: draft.factorRequirement, enabled: target?.enabled ?? true,
    factorConfigured: target?.factorConfigured ?? false, passwordChangeRequired: target?.passwordChangeRequired ?? true, sessions: target?.sessions ?? 0,
    photo: draft.photo ?? '', preferences: target?.preferences,
    initialDelivery: target?.initialDelivery, resetEmailStatus: target?.resetEmailStatus,
  }
}

export type ContactDraft = Pick<AccountDraft, 'username' | 'name' | 'email' | 'mobile' | 'photo'>
export type ContactErrors = Partial<Record<'email' | 'mobile', DraftError>>
export function normalizeMobile(value: string): string {
  return value.trim().replace(/[ ().-]/g, '')
}
export function validateContactDraft(draft: ContactDraft): ContactErrors {
  const errors: ContactErrors = {}
  if (!draft.email.trim()) errors.email = 'required'
  else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(draft.email.trim())) errors.email = 'invalidEmail'
  if (!draft.mobile.trim()) errors.mobile = 'required'
  else if (!/^\+[1-9]\d{1,14}$/.test(normalizeMobile(draft.mobile))) errors.mobile = 'invalidMobile'
  return errors
}
export function updatedOwnContact(account: PreviewAccount, draft: ContactDraft): PreviewAccount {
  return {...account, name: draft.name.trim(), email: draft.email.trim(), mobile: normalizeMobile(draft.mobile), photo: draft.photo ?? account.photo ?? ''}
}

export function emailResult(policy: AccessPolicy): 'sent' | 'failed' | 'unavailable' {
  return policy.emailDelivery === 'available' ? 'sent' : policy.emailDelivery === 'failure' ? 'failed' : 'unavailable'
}

export function resetPreviewPassword(account: PreviewAccount, method: DeliveryMethod, policy: AccessPolicy): PreviewAccount {
  if (method === 'manual') return {...account, passwordChangeRequired: true}
  const result = emailResult(policy)
  return result === 'unavailable' ? account : {...account, resetEmailStatus: result}
}

export function canRemoveProfile(profile: PreviewProfile, accounts: PreviewAccount[]): boolean {
  return !profile.administrator && !accounts.some(account => account.profileId === profile.id)
}

export function profileImpact(before: PreviewProfile, after: PreviewProfile, accounts: PreviewAccount[], installationRequired = false) {
  const operations = previewPermissionGroups.flatMap(group => [...group.permissions]).filter(operation => permissionAllowed(before, operation) !== permissionAllowed(after, operation))
  const affected = accounts.filter(account => account.profileId === before.id && ([...catalog].some(operation => permissionAllowed(before, operation, account.overrides[operation], account.overrides) !== permissionAllowed(after, operation, account.overrides[operation], account.overrides)) || !!factorSources(before, account.factorRequirement, installationRequired).length !== !!factorSources(after, account.factorRequirement, installationRequired).length))
  return {operations, affected}
}

export function validAccessPolicy(policy: AccessPolicy): boolean {
  return Number.isInteger(policy.idleMinutes) && policy.idleMinutes > 0 && Number.isInteger(policy.maximumHours) && policy.maximumHours > 0 && policy.idleMinutes <= policy.maximumHours * 60
}
