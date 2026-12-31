import { apiGet } from './api-session.ts'

export const summaryPath = '/api/red/resumen?include_series=false'
let initial: { response: Promise<unknown>; expiresAt: number } | undefined

export function primeNetworkSummary(search = '') {
  const params = new URLSearchParams(search)
  const screen = params.get('screen')
  if (params.get('scenario') === 'icon-states' || (screen && screen !== 'overview' && screen !== 'notifications')) return
  if (initial && performance.now() < initial.expiresAt) return
  const response = apiGet(summaryPath)
  void response.catch(() => undefined)
  initial = { response, expiresAt: performance.now() + 12000 }
}

export async function requestNetworkSummary(signal: AbortSignal) {
  const request = initial
  if (!request || performance.now() >= request.expiresAt) {
    initial = undefined
    return apiGet(summaryPath, signal)
  }
  try {
    return await request.response
  } finally {
    // El segundo montaje de StrictMode aún puede consumir la consulta inicial.
    if (!signal.aborted && initial === request) initial = undefined
  }
}
