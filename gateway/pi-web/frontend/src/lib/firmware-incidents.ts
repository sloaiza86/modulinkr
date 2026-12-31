import es from '../../../static/locales/firmware-incidents.es.json' with { type: 'json' }
import type { CampaignIncident } from './firmware-campaign.ts'
import { attemptReason } from './firmware-attempts.ts'
import { workspaceCatalog } from './locale.ts'

const catalog = workspaceCatalog('firmware-incidents', es)

export const incidentCopy = catalog.fields
export const incidentPhases: Record<string, string> = catalog.phases
const reasons: Record<string, { title: string; detail: string }> = catalog.reasons

export function incidentReason(incident: Pick<CampaignIncident, 'code'>) {
  return reasons[incident.code] ?? attemptReason(incident.code) ?? reasons.unknown_failure
}

export function incidentSummary(incident: CampaignIncident) {
  const reason = incidentReason(incident).title
  return incident.resolved_at == null ? reason : incidentCopy.historySummary.replace('{reason}', reason)
}

export function incidentRetry(incident: CampaignIncident, terminal: boolean, completed = false) {
  if (incident.resolution === 'recovered') return incidentCopy.retryRecovered
  if (completed) return incidentCopy.retryCompleted
  if (terminal) return incidentCopy.retryClosed
  return incident.retryable ? incidentCopy.retryAutomatic : incidentCopy.retryReview
}
