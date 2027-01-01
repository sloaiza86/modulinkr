import type { ServerStatus } from '@/lib/server-status'
import { databaseFacts } from '@/lib/system-readings'
import t from '@/locales/server-status.catalog'
import { GatewayMetrics } from './gateway-metrics'

export function ServerMetrics({ status, editing, live, reference }: { status: ServerStatus; editing: boolean; live: boolean; reference?: number }) {
  return <section className="flex min-w-0 flex-col gap-4 max-md:gap-2 max-md:pb-2" aria-label={t.server}>
    <GatewayMetrics server period={status} nodes={[]} editing={editing} liveMetrics={status.metrics} live={live} reference={reference} />
    <dl className="system-database">
      {databaseFacts(status).map(({ key, label, value }) => <div key={key} className="flex min-w-0 flex-wrap items-baseline justify-between gap-x-2 gap-y-1">
        <dt className="text-muted-foreground">{label}</dt>
        <dd className="font-medium tabular-nums">{value}</dd>
      </div>)}
    </dl>
  </section>
}
