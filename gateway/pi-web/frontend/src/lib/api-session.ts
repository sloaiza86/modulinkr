import workspaceOperationsCopy from '../locales/workspace-operations.catalog.ts'

export class SessionExpired extends Error {}

export async function apiGet(path: string, signal?: AbortSignal): Promise<unknown> {
  const timeout = AbortSignal.timeout(12000)
  const response = await fetch(path, {
    credentials: 'same-origin',
    cache: 'no-store',
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
  })
  if (response.status === 401) throw new SessionExpired(workspaceOperationsCopy.sessionRequired)
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return response.json()
}
