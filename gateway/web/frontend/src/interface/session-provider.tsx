import type { ReactNode } from 'react'
import { Operations } from '@/hooks/use-operation-access'
import { ConnectionContext, SessionContext, useSession, useSessionState } from './session'
import { useConnectionReadings } from './connection-readings'

export function ConnectionProvider({ page, children }: { page: string; children: ReactNode }) {
  const { account, access } = useSession()
  const readings = useConnectionReadings(account, access.allowed('gateway.configure'), page)
  return <ConnectionContext.Provider value={readings}>{children}</ConnectionContext.Provider>
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const session = useSessionState()
  return <SessionContext.Provider value={session}>
    <Operations.Provider value={session.operations}>{children}</Operations.Provider>
  </SessionContext.Provider>
}
