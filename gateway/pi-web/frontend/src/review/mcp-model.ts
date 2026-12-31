import { pointGrant, type Point, type PointGrant } from './integration-model.ts'

export type McpApplication = { oauth_client_id: string; name: string; subject: string | null; allow_writes: boolean }
export type McpAccount = { subject: string; name: string; username: string }
export type McpDirectory = { applications: McpApplication[]; accounts: McpAccount[] }
export type McpGrant = PointGrant & { oauth_client_id: string; subject: string; allow_history: boolean }
export type McpClient = McpGrant & { client_id: string; created_at: number }
export type McpStatus = {
  installed: boolean; available: boolean; configured: boolean; enabled: boolean; resource: string | null; issuer: string | null
  clients: McpClient[]; points: Point[]
}
export type McpMode = 'user' | 'agent'
export type McpDraft = {
  mode: McpMode; name: string; application: string; account: string; selection: string[]; history: boolean
}

export function newMcpDraft(mode: McpMode = 'user', name = ''): McpDraft {
  return { mode, name, application: '', account: '', selection: [], history: false }
}

export function mcpApplications(directory: McpDirectory, mode: McpMode) {
  return directory.applications.filter(app => (app.subject === null) === (mode === 'user'))
}

export function mcpAccountLabel(account: McpAccount) {
  return account.name ? [account.name, account.username].join(' · ') : account.username
}

export function mcpGrant(draft: McpDraft, directory: McpDirectory, points: Point[]): McpGrant | null {
  const grant = pointGrant(draft.name, draft.selection, points)
  const app = mcpApplications(directory, draft.mode).find(item => item.oauth_client_id === draft.application)
  if (!grant || !app || (grant.write_points.length && !app.allow_writes) || (draft.history && !grant.read_points.length)) return null
  const subject = app.subject ?? directory.accounts.find(item => item.subject === draft.account)?.subject
  return subject ? { ...grant, oauth_client_id: app.oauth_client_id, subject, allow_history: draft.history } : null
}
