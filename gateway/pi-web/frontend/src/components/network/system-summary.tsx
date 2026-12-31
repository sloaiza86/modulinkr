import { Badge } from '@/components/ui/badge'
import { serviceSummary, serviceVariant, type EquipmentService } from '@/lib/system-readings'
import t from '@/locales/server-status.catalog'

export function ServerConnection({ connected }: { connected: boolean | null }) {
  return <Badge wrap variant={connected === null ? 'outline' : connected ? 'success' : 'warning'}>
    {connected === null ? t.unknown : connected ? t.connected : t.disconnected}
  </Badge>
}

export function SystemSummary({ status }: { status: { services: EquipmentService[] } }) {
  const entries = serviceSummary(status.services)
  return <div data-multiple={entries.length > 1 || undefined} className="system-summary flex min-w-0 flex-1 flex-wrap items-center gap-2">
    {entries.map(({ state, value }) =>
      <Badge key={state} data-state={state} wrap variant={serviceVariant[state]} className="text-center text-balance">{value}</Badge>)}
  </div>
}
