import type { Dispatch, SetStateAction } from 'react'
import copy from './admin-copy.catalog'
import { NotificationsPlus } from './notifications-review'

export function NotificationsReview({ onSettings, items, setItems, scenario, sessionOnly, setSessionOnly }: {
  onSettings: (page: string) => void;
  items: typeof copy.examples;
  setItems: Dispatch<SetStateAction<typeof copy.examples>>;
  sessionOnly: string[];
  setSessionOnly: Dispatch<SetStateAction<string[]>>;
  scenario: string;
}) {
  const data = scenario === 'empty' ? [] : items.map(item => ({
    ...item, evolution: item.evolution.map(event => {
      const [at,...parts] = event.split(' · ')
      return { at, message: parts.join(' · ') }
    }),
  }))
  const unread = data.filter(item => !item.read).length
  return <NotificationsPlus data={data} sessionOnly={sessionOnly} scenario={scenario} canConfirm onSettings={onSettings}
    remote={{
      unread, read: data.length - unread, active: data.filter(item => item.active).length, busy: false, action: null, reviewing: () => false,
      hasOlder: data.length > 0 && !data.some(item => item.id === 'disk-older'),
      async review(ids) {
        if (scenario === 'ack-failure') throw new Error('Review failed')
        const selected = ids ?? data.map(item => item.id)
        setItems(old => old.map(item => selected.includes(item.id) ? { ...item, read: true } : item))
        if (scenario === 'storage') {
          setSessionOnly(old => [...new Set([...old, ...selected])])
          return 'session' as const
        }
      },
      async older() {
        setItems(old => [...old, { ...copy.examples[5], ...copy.notification.olderPreview, id: 'disk-older', episode: 'disk-older' }])
      },
      async clearRead() {
        setItems(old => old.filter(item => !item.read))
        return true
      },
    }} />
}
