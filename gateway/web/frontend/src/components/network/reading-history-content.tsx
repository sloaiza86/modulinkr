import { measurementLocale } from '@/lib/measurement'
import { MeasurementValue } from '@/components/network/measurement-value'
import type { ReactNode } from 'react'
import { ChevronRightIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { HistoryPeriodSelector } from '@/components/network/history-period-selector'
import { ChartMotionScope } from '@/components/network/chart-ready-frame'
import type { HistoryPeriod } from '@/lib/history-period'
import messages from '@/locales/messages.catalog.ts'

type Props = {
  label: string
  name: string
  value: number | null | undefined
  unit: string
  lastReading: string | null
  period: HistoryPeriod
  reference: number
  onPeriodChange: (period: HistoryPeriod) => void
  onViewMore?: () => void
  children: ReactNode
  valueText?: string
  emptyValueText?: string
  maximumFractionDigits?: number
}
const t = messages.network

export function ReadingHistoryContent({ label, name, value, unit, lastReading, period, reference, onPeriodChange, onViewMore, children, valueText, emptyValueText = t.unknown, maximumFractionDigits = 1 }: Props) {
  const number = new Intl.NumberFormat(measurementLocale, { maximumFractionDigits })
  return <DialogContent
    showCloseButton={false}
    overlayClassName="reading-history-backdrop"
    className="flex max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] min-w-0 max-w-4xl flex-col gap-0 overflow-hidden p-0 sm:max-w-4xl"
    data-reading-history="true"
  >
    <div className="grid shrink-0 gap-4 px-4 pt-4 sm:px-6 sm:pt-6 md:grid-cols-[minmax(0,1fr)_auto] md:items-end md:gap-6">
      <div className="flex min-w-0 flex-col gap-3">
        <DialogHeader className="min-w-0 gap-1 pr-12"><DialogTitle className="wrap-anywhere">{label}</DialogTitle><DialogDescription className="wrap-anywhere">{name}</DialogDescription></DialogHeader>
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-1">
          <p className="text-3xl font-semibold tracking-tight tabular-nums">{value == null ? emptyValueText : <MeasurementValue value={valueText ?? number.format(value)} unit={unit} unitClassName="text-lg font-normal text-muted-foreground" />}</p>
          {value != null && lastReading && <p className="text-sm text-muted-foreground">{lastReading}</p>}
        </div>
      </div>
      <div className="min-w-0">
        <HistoryPeriodSelector period={period} reference={reference} onChange={onPeriodChange} />
      </div>
    </div>
    <div className="flex min-h-0 flex-col overflow-y-auto px-4 pt-6 sm:px-6" data-reading-history-scroll="true">
      <div className="min-h-0 w-full shrink h-60 sm:h-80" data-reading-history-frame="true"><ChartMotionScope>{children}</ChartMotionScope></div>
    </div>
    <DialogFooter className="mx-0 mt-4 mb-0 shrink-0 flex-row justify-end px-4 sm:px-6">
      <Button type="button" variant="ghost" size="sm" onClick={onViewMore}>{t.viewMoreData}<ChevronRightIcon data-icon="inline-end" /></Button>
    </DialogFooter>
    <DialogClose render={<Button variant="ghost" size="comfortable" className="absolute top-2 right-2 aspect-square px-0" />}><XIcon /><span className="sr-only">{messages.common.close}</span></DialogClose>
  </DialogContent>
}
