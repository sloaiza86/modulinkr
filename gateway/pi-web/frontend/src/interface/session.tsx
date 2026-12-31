import { createContext, useContext, useMemo } from 'react'
import type { Access } from '@/hooks/use-operation-access'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import { settingsAccess, networkPageAvailable } from '@/review/settings-access'
import type { useConnectionReadings } from './connection-readings'
import type { IdentitySnapshot } from '@/review/identity-connection'
import type { useNetwork } from './network'

type Network = ReturnType<typeof useNetwork>
export const NetworkContext = createContext<Network | null>(null)

export function useCurrentNetwork() {
  const context = useContext(NetworkContext)
  if (!context) throw new Error('network_context_missing')
  return context
}

type Session = ReturnType<typeof useSessionState>
export const SessionContext = createContext<Session | null>(null)

export function useSessionState() {
  const identity = useGatewayResource<IdentitySnapshot>('/api/identity/me', 30000)
  const account = identity.error ? null : identity.data
  const access = useMemo(() => settingsAccess(account), [account])
  const operations: Access | null = identity.error ? { unavailable: true } : account
  return { identity, access, account, operations }
}

export function useSession() {
  const context = useContext(SessionContext)
  if (!context) throw new Error('session_context_missing')
  return context
}

export const ConnectionContext = createContext<ReturnType<typeof useConnectionReadings> | null>(null)

export function useSettingsPage(page: string) {
  const { access, identity, account } = useSession()
  const connections = page === 'wifi' || page === 'ethernet'
  const resources = useContext(ConnectionContext)
  if (!resources) throw new Error('connection_context_missing')
  const { network, proxy } = resources
  const permitted = account && access.allowed('gateway.configure')
  const state = permitted && connections ? network : permitted && page === 'proxy' ? proxy : identity
  const canOpen = (id: string) => !!account && access.canOpen(id) && networkPageAvailable(id, network.data)
  return { canOpen, state, network, proxy, access }
}
