import { Alert, AlertDescription } from '@/components/ui/alert'
import { Empty, EmptyDescription, EmptyHeader } from '@/components/ui/empty'
import { Spinner } from '@/components/ui/spinner'
import messages from '@/locales/messages.catalog.ts'

export function ReadingHistoryState({ state }: { state: 'loading' | 'empty' | 'error' }) {
  const t = messages.network
  if (state === 'loading') return <div role="status" className="flex h-full w-full flex-col items-center justify-center gap-3"><Spinner className="size-8" aria-label={t.readingHistoryLoading} /><p className="text-sm text-muted-foreground">{t.readingHistoryLoading}</p></div>
  if (state === 'error') return <div className="flex h-full items-center"><Alert variant="destructive"><AlertDescription>{t.readingHistoryError}</AlertDescription></Alert></div>
  return <Empty role="status" className="h-full"><EmptyHeader><EmptyDescription>{messages.bench.noData}</EmptyDescription></EmptyHeader></Empty>
}
