import { Spinner } from './spinner'
import { LoadingSymbol } from './loading-symbol'
import messages from '@/locales/messages.catalog.ts'

export function WorkspaceLoading() {
  return (
    <div role="status" className="workspace-loading flex min-h-[calc(100dvh-10rem)] md:min-h-[calc(100dvh-7rem)] w-full flex-col items-center justify-center">
      <LoadingSymbol />
      <p className="startup-label">{messages.common.loading}</p>
    </div>
  )
}

export function LoadingPanel({ chart = false, label = messages.common.loading }: { chart?: boolean; label?: string }) {
  return (
    <div role="status" className="section-loading" data-chart={chart || undefined}>
      <Spinner aria-hidden="true" className="size-8" />
      <span>{label}</span>
    </div>
  )
}
