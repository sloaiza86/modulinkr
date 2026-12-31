import { operationUuid } from './operation-uuid.ts'
import { activeLocale } from './locale.ts'
import { isNewerFirmware, versionWithoutBuild } from './firmware-version.ts'

export type CampaignWindow = { start: string; end: string; number: number }
export type CampaignIncident = { incident_id: string; device_uid: string; origin: number; node_name: string; code: string; phase: string; retryable: boolean; severity: string; first_seen: number; last_seen: number; resolved_at: number | null; resolution: string | null }
export type CampaignSchedule = { active_window: CampaignWindow | null; next_windows: CampaignWindow[]; ends_at: string | null; expired: boolean }
export type CampaignTarget = { device_uid: string; initial_origin: number; initial_version: string | null; version_observed_at: number | null; state: string; received_fragments: number; updated_at: number; job_id: number | null; transfer_state: string | null; last_phase?: number | null; last_cause?: number | null; failure_requires_review?: boolean; latest_incident?: CampaignIncident | null }
export type Campaign = { campaign_id: string; state: string; archived_at?: number | null; image: { image_id: string; image_size: number; version: string; fragment_count: number }; settings: { timezone: string; starts_at: string; start_time: string; end_time: string; radio_mode: string; auto_install?: boolean }; targets: CampaignTarget[]; schedule: CampaignSchedule; execution_available: boolean; execution_blockers: string[]; created_at: number; incidents?: CampaignIncident[]; latest_incident?: CampaignIncident | null; active_incident_count?: number }
export const terminalCampaignStates = ['completed', 'expired', 'cancelled']
export type CampaignDraft = { request_id: string; device_uids: string[]; start_date: string; start_time: string; end_time: string; timezone: string; limited_date: boolean; deadline_date: string; exclusive: boolean; measurement_policy: string; auto_install: boolean; allow_duty_override: boolean }
export type CampaignNode = { origin: number; device_uid?: string; name?: string; fw_version?: string; last_seen?: number; version_observed_at?: number; version_current?: boolean; identity_blocked?: unknown; online?: boolean; parent_id?: number; hop_count?: number; transport?: string; transportAvailable?: boolean }
export type CampaignNodeRoute = 'lora_direct' | 'lora_relay' | 'nbiot' | 'unknown'
export type CampaignNodeAvailability = 'installed' | 'newer_installed' | 'identity_blocked' | 'offline' | 'online' | 'transport_pending'
export type CampaignNodeFilters = { version: string; route: CampaignNodeRoute | 'all'; availability: CampaignNodeAvailability | 'all' }
export const emptyCampaignNodeFilters: CampaignNodeFilters = { version: 'all', route: 'all', availability: 'all' }
export function campaignTimezone(configured: unknown, browser = Intl.DateTimeFormat().resolvedOptions().timeZone): string | null {
  const zone = configured === 'auto' ? browser : configured
  if (typeof zone !== 'string' || !zone) return null
  try {
    new Intl.DateTimeFormat(activeLocale, {timeZone: zone})
    return zone
  } catch {
    return null
  }
}

export function newCampaignDraft(timezone = Intl.DateTimeFormat().resolvedOptions().timeZone, now = Date.now()): CampaignDraft {
  const date = new Intl.DateTimeFormat('en', {timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit'})
  const parts = Object.fromEntries(date.formatToParts(now).map(part => [part.type, part.value]))
  const day = `${parts.year}-${parts.month}-${parts.day}`
  return { request_id: operationUuid().replaceAll('-',''), device_uids: [], start_date: day, start_time: '23:00', end_time: '05:00', timezone, limited_date: false, deadline_date: day, exclusive: false, measurement_policy: '', auto_install: true, allow_duty_override: false }
}
export function campaignStages(target: CampaignTarget): ('done' | 'active' | 'pending' | 'blocked')[] {
  if (target.state === 'confirmed') return ['done','done','done','done']
  if (target.state === 'installing') return ['done','done','active','pending']
  if (target.state === 'verified') return ['done','done','pending','pending']
  if (target.state === 'verifying') return ['done','active','pending','pending']
  if (target.state === 'failed') return [1,2,3,4].map(phase => target.last_phase ? phase < target.last_phase ? 'done' : phase === target.last_phase ? 'blocked' : 'pending' : 'pending')
  return [target.state === 'receiving' ? 'active' : 'pending','pending','pending','pending']
}
export function receivedPercent(target: CampaignTarget, count: number) { return count > 0 ? Math.min(100, Math.floor(100 * target.received_fragments / count)) : 0 }
type CampaignCandidate = Pick<CampaignNode, 'device_uid' | 'identity_blocked' | 'fw_version' | 'version_current'>

function campaignBlocker(node: CampaignCandidate, availableVersion?: string) {
  if (!node.device_uid || !/^[0-9a-f]{12}$/.test(node.device_uid) || node.device_uid === '000000000000' || node.identity_blocked) return 'identity_blocked'
  if (availableVersion && node.version_current === true && node.fw_version === availableVersion) return 'installed'
  if (isNewerFirmware(node.fw_version, availableVersion)) return 'newer_installed'
  return null
}

export function canSelectCampaignNode(node: CampaignCandidate, availableVersion?: string) {
  return !campaignBlocker(node, availableVersion)
}

export function campaignNodeRoute(node: CampaignNode): CampaignNodeRoute {
  if (node.transport === 'nbiot') return 'nbiot'
  if (node.parent_id === 255 && node.hop_count === 1) return 'lora_direct'
  return node.parent_id ? 'lora_relay' : 'unknown'
}

export function campaignNodeAvailability(node: CampaignNode, availableVersion?: string): CampaignNodeAvailability {
  const blocker = campaignBlocker(node, availableVersion)
  if (blocker) return blocker
  if (!node.online) return 'offline'
  return (node.transportAvailable ?? (campaignNodeRoute(node) === 'lora_direct')) ? 'online' : 'transport_pending'
}

export function filterCampaignNodes(nodes: CampaignNode[], query: string, filters: CampaignNodeFilters, availableVersion?: string) {
  const search = query.trim().toLocaleLowerCase(activeLocale)
  const exactVersion = versionWithoutBuild(filters.version) !== filters.version
  return nodes.filter(node => `${node.name ?? ''} ${node.device_uid ?? ''}`.toLocaleLowerCase(activeLocale).includes(search)
    && (filters.version === 'all' || (exactVersion ? node.fw_version : versionWithoutBuild(node.fw_version || 'unknown')) === filters.version)
    && (filters.route === 'all' || campaignNodeRoute(node) === filters.route)
    && (filters.availability === 'all' || campaignNodeAvailability(node, availableVersion) === filters.availability))
}

export function toggleVisibleCampaignNodes(selected: string[], visible: CampaignNode[], checked: boolean, availableVersion?: string) {
  const eligible = new Set(visible.filter(node => canSelectCampaignNode(node, availableVersion)).map(node => node.device_uid!))
  return checked ? [...new Set([...selected, ...eligible])] : selected.filter(uid => !eligible.has(uid))
}

export function campaignReference(id: string, campaigns: Pick<Campaign, 'campaign_id'>[]) {
  let length = 8
  while (length < id.length && campaigns.some(item => item.campaign_id !== id && item.campaign_id.startsWith(id.slice(0, length)))) length++
  return id.slice(0, length)
}
