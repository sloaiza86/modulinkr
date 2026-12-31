import { createContext, useContext } from 'react'
import type { useNotifications } from '@/hooks/use-notifications'

type Inbox = ReturnType<typeof useNotifications>
export const InboxContext = createContext<Inbox | null>(null)

export function useInbox() {
  const inbox = useContext(InboxContext)
  if (!inbox) throw new Error('inbox_context_missing')
  return inbox
}
