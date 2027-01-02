import { pointGrant, pointSelection, type Point, type PointGrant } from './integration-model.ts'

export type McpApplication = { oauth_client_id: string; name: string; subject: string | null; allow_writes: boolean }
export type McpAccount = { subject: string; name: string; username: string }
export type McpDirectory = { current_subject: string; applications: McpApplication[]; accounts: McpAccount[] }
export type McpGrant = PointGrant & { oauth_client_id: string; subject: string; allow_history: boolean }
export type McpClient = McpGrant & { client_id: string; created_at: number; last_used_at: number | null }
export type McpStatus = {
  viewer_origin?: string | null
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

export type McpPreview = {name: string; redirect_uri: string; allow_writes: boolean}
type ConnectionDraft = McpDraft & {flow: 'direct' | 'manual' | 'agent'; redirect?: string; request?: string; preview?: McpPreview}
export type McpConnection = Omit<PointGrant, 'name'> & {allow_history: boolean} & (
  | {mode: 'direct'; request_id: string}
  | {mode: 'manual'; name: string; redirect_uri: string; subject?: string}
  | {mode: 'agent'; name: string}
)

export function mcpConnection(draft: ConnectionDraft, directory: McpDirectory, points: Point[]): McpConnection | null {
  const {flow, preview, request, history} = draft
  const name = draft.name.trim()
  if (flow !== 'direct' && (!name || name.length > 64)) return null
  const grant = pointSelection(draft.selection, points)
  if (!grant || (history && !grant.read_points.length)) return null
  const scope = {...grant, allow_history: history}
  if (flow === 'agent') return {...scope, mode: flow, name}
  if (!directory.current_subject) return null
  if (flow === 'direct') {
    if (!request || !preview || (grant.write_points.length && !preview.allow_writes)) return null
    return {...scope, mode: flow, request_id: request}
  }
  const redirect_uri = draft.redirect?.trim()
  if (!redirect_uri || !directory.accounts.some(a => a.subject === draft.account)) return null
  const delegate = draft.account === directory.current_subject ? {} : {subject: draft.account}
  return {...scope, mode: flow, name, redirect_uri, ...delegate}
}

export function mcpEndpoint(issuer: string | null, operation: 'auth' | 'token') {
  if (!issuer || !URL.canParse(issuer)) return ''
  const url = new URL(issuer)
  if (url.protocol !== 'https:' || url.username || url.password || /[?#]/.test(issuer)) return ''
  return url.href.replace(/\/$/, '') + '/protocol/openid-connect/' + operation
}

export function mcpAuthorization(issuer: string | null, destination: string) {
  const expected = mcpEndpoint(issuer, 'auth')
  if (!expected || typeof destination !== 'string' || destination.includes('#') || destination.split('?')[0] !== expected) return ''
  return destination
}
