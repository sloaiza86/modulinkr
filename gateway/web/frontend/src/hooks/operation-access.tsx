import type { ReactNode } from 'react'
import { useOperationAccess } from './use-operation-access'
import operations from '@/locales/operations.catalog'

export function ReadingAccess({ children }: { children: ReactNode }) {
  const access = useOperationAccess()
  if (access.checking) return null
  return access.read ? children : <p role="status" className="text-sm text-muted-foreground">
    {access.unavailable ? operations.permissionsUnavailable : operations.readDenied}
  </p>
}
