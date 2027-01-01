import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { periodFromPreset } from '@/lib/history-period'
import type { HistoryPeriod } from '@/lib/history-period'
import messages from '@/locales/messages.catalog.ts'

const presets = ['now-1h', 'now-24h', 'now-7d', 'now-30d'] as const
type Props = { period: { preset: HistoryPeriod['preset'] | 'custom' }; reference?: number; onChange: (period: HistoryPeriod) => void }
export function HistoryPeriodSelector({ period, reference, onChange }: Props) {
  const selected = presets.find(preset => preset === period.preset)
  return (
    <ToggleGroup
      size="sm"
      spacing={0.5}
      className="quick-period shrink-0 rounded-full bg-muted p-0.5 data-[size=sm]:rounded-full"
      aria-label={messages.network.historyPeriod.label}
      value={selected ? [selected] : []}
      onValueChange={values => {
        const next = presets.find(preset => preset === values[0])
        if (next) onChange(periodFromPreset(next, reference ?? Date.now()))
      }}
    >
      {presets.map(value => (
        <ToggleGroupItem
          key={value}
          value={value}
          aria-label={messages.network.historyPeriod.presets[value]}
          className="h-6 min-w-8 rounded-full px-1 text-xs font-normal text-muted-foreground hover:text-foreground aria-pressed:bg-card aria-pressed:font-medium aria-pressed:text-foreground aria-pressed:shadow-xs data-[state=on]:bg-card motion-reduce:transition-none max-md:min-h-11 max-md:min-w-11 pointer-coarse:min-h-11 pointer-coarse:min-w-11"
        >
          {messages.network.compactPeriods[value]}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  )
}
