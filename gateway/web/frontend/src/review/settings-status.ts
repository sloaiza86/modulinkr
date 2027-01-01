import type { ReviewState } from './review-state'

export type ServiceKind = 'wifi' | 'mqtt' | 'database' | 'ai' | 'radio'
export type SettingsReviewState = ReviewState | 'connecting' | 'disconnected' | 'unconfigured' | 'disabled' | 'incomplete'
export type ServiceObservation = {
  current: boolean
  configured: boolean
  connected?: boolean | null
  enabled?: boolean | null
  connecting?: boolean
  credentialConfigured?: boolean
  connectionTested?: boolean
}
type StatusLabel = 'connected' | 'wifiConnected' | 'connecting' | 'disconnected' | 'wifiDisconnected' | 'available' | 'unavailable' | 'unconfigured' | 'databaseUnconfigured' | 'disabled' | 'configured' | 'incomplete' | 'unknown'
type ServiceStatus = { label: StatusLabel; variant: 'success' | 'destructive' | 'warning' | 'secondary' }

export function serviceStatus(kind: ServiceKind, observed: ServiceObservation): ServiceStatus {
  if (!observed.current) return { label: 'unknown', variant: 'secondary' }
  if (kind === 'ai') {
    if (!observed.configured && !observed.credentialConfigured) return { label: 'unconfigured', variant: 'secondary' }
    return observed.configured && observed.credentialConfigured && observed.connectionTested !== false
      ? { label: 'configured', variant: 'success' }
      : { label: 'incomplete', variant: 'warning' }
  }
  if (!observed.configured) return { label: kind === 'database' ? 'databaseUnconfigured' : 'unconfigured', variant: 'secondary' }
  if (kind === 'mqtt' && observed.enabled === false) return { label: 'disabled', variant: 'secondary' }
  if (kind === 'wifi' && observed.connecting) return { label: 'connecting', variant: 'secondary' }
  if (observed.connected === true) return { label: kind === 'database' ? 'available' : kind === 'wifi' ? 'wifiConnected' : 'connected', variant: 'success' }
  if (observed.connected === false) return { label: kind === 'database' ? 'unavailable' : kind === 'wifi' ? 'wifiDisconnected' : 'disconnected', variant: 'destructive' }
  return { label: 'unknown', variant: 'secondary' }
}

export function settingsReviewStates(page: string): SettingsReviewState[] {
  const base: SettingsReviewState[] = ['normal', 'loading', 'error', 'offline', 'readonly']
  if (page === 'users') return [...base, 'empty']
  if (page === 'wifi') return [...base, 'connecting', 'disconnected', 'stale']
  if (page === 'radio') return [...base, 'disconnected', 'unconfigured', 'stale']
  if (page === 'mqtt') return [...base, 'disconnected', 'unconfigured', 'disabled', 'stale']
  if (page === 'database') return [...base, 'disconnected', 'unconfigured', 'stale']
  if (page === 'ai') return [...base, 'incomplete', 'unconfigured', 'stale']
  return base
}

export function previewServiceObservation(scenario: SettingsReviewState, saved: Pick<ServiceObservation, 'configured' | 'credentialConfigured'>): ServiceObservation {
  return {
    ...saved,
    current: !['loading', 'error', 'offline', 'stale'].includes(scenario),
    configured: scenario === 'unconfigured' ? false : scenario === 'incomplete' ? true : saved.configured,
    credentialConfigured: scenario === 'unconfigured' || scenario === 'incomplete' ? false : saved.credentialConfigured,
    connected: scenario === 'connecting' ? null : scenario !== 'disconnected',
    enabled: scenario !== 'disabled',
    connecting: scenario === 'connecting',
  }
}
