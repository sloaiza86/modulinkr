import { InboxContext, useInbox } from './inbox'
import { useEffect, useRef, type ReactNode } from 'react'
import { CircleQuestionMark, Info, TriangleAlert } from 'lucide-react'
import { useNotifications } from '@/hooks/use-notifications'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { useCurrentNetwork, useSession } from './session'
import { useOperationAccess } from '@/hooks/use-operation-access'
import operations from '@/locales/operations.catalog'
import copy from '@/review/admin-copy.catalog'

export function NotificationProvider({ children, ring }: { children: ReactNode; ring: (name: string) => void }) {
  const { catalog } = useCurrentNetwork()
  const { read, checking } = useOperationAccess()
  const { account } = useSession()
  const actor = read ? account?.actorId : undefined
  const inbox = useNotifications(actor, catalog)
  const previous = useRef<number | null>(null)
  useEffect(() => { previous.current = null }, [actor])
  useEffect(() => {
    if (inbox.scenario === 'denied') {
      previous.current = null
      return
    }
    if (inbox.loading || inbox.scenario === 'offline') return
    if (previous.current !== null && inbox.unread > previous.current) ring('notify')
    previous.current = inbox.unread
  }, [inbox.loading, inbox.unread, inbox.scenario, ring])
  return <InboxContext.Provider value={checking ? {...inbox, loading: true} : inbox}>{children}</InboxContext.Provider>
}

export function NotificationStatus() {
  const { scenario } = useInbox()
  const { unavailable } = useOperationAccess()
  const t = copy.notification
  if (scenario === 'denied') return <Alert role="status">
    <Info/><AlertTitle>{unavailable ? operations.permissionsUnavailable : operations.permissionTitle}</AlertTitle>
  </Alert>
  if (scenario === 'offline') return <Alert>
    <CircleQuestionMark/><AlertTitle>{t.offline}</AlertTitle><AlertDescription>{t.offlineHelp}</AlertDescription>
  </Alert>
  if (scenario === 'storage') return <Alert variant="destructive">
    <TriangleAlert/><AlertTitle>{t.storageError}</AlertTitle><AlertDescription>{t.storageHelp}</AlertDescription>
  </Alert>
  return null
}
