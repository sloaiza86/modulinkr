'use client'

import { measurementLocale, formatMeasurement } from '@/lib/measurement'
import { type KeyboardEvent, type PointerEvent, useRef, useState } from 'react'
import { useBlockState } from '@/lib/dashboardblocks/block-state'
import { ChartFloatingTooltip, ChartPlaceholder, ChartTooltipItem } from '@/components/dashboardblocks/chart'
import { cn } from '@/lib/utils'
import messages from '@/locales/messages.catalog.ts'

const t = messages.network.gatewayHistory
export type StatusLevel = 'operational' | 'partial' | 'major' | 'unknown'
const statusConfig = {
  operational: { color: 'var(--availability-available)', fill: 'bg-(--availability-available)', label: t.states.available },
  partial: { color: 'var(--availability-interrupted)', fill: 'bg-(--availability-interrupted)', label: t.states.interrupted },
  major: { color: 'var(--availability-unavailable)', fill: 'bg-(--availability-unavailable)', label: t.states.unavailable },
  unknown: { color: 'var(--availability-unknown)', fill: 'bg-(--availability-unknown)', label: t.states.unknown },
} satisfies Record<StatusLevel, { color: string; fill: string; label: string }>

const number = new Intl.NumberFormat(measurementLocale, { maximumFractionDigits: 2 })
function formatUptime(value: number) {
  return formatMeasurement(number.format(Math.floor(value * 100) / 100), '%')
}

interface StatusLegendProps {
  className?: string
  statuses: StatusLevel[]
}

function StatusLegend({ className, statuses }: StatusLegendProps) {
  return (
    <ul
      className={cn(
        'text-muted-foreground flex flex-wrap items-center gap-x-4 gap-y-1 text-xs',
        className,
      )}
    >
      {statuses.map((status) => (
        <li key={status} className='flex items-center gap-1.5'>
          <span
            aria-hidden
            className={cn('h-2.5 w-1 rounded-[1px]', statusConfig[status].fill)}
          />
          {statusConfig[status].label}
        </li>
      ))}
    </ul>
  )
}

interface UptimeDay {
  label: string
  note?: string
  status: StatusLevel
  /** Porcentaje de tiempo con servicio dentro del intervalo. */
  uptime?: number
}

function describeDay(day: UptimeDay | undefined) {
  if (!day) return ''
  const parts = [day.label, statusConfig[day.status].label]
  if (day.uptime !== undefined && day.status !== 'unknown') {
    parts.push(`${t.availability}: ${formatUptime(day.uptime)}`)
  }
  if (day.note) parts.push(day.note)
  return parts.join(', ')
}

const UPTIME_BAR_HEIGHT = 32

interface UptimeBarProps {
  className?: string
  days: UptimeDay[]
  label: string
}

function UptimeBar({ className, days, label }: UptimeBarProps) {
  const [active, setActive] = useState<number | null>(null)
  const [shown, setShown] = useState({ index: 0, x: 0, y: UPTIME_BAR_HEIGHT })
  const ref = useRef<HTMLDivElement>(null)
  const state = useBlockState()
  const last = days.length - 1
  const shownDay = days[shown.index]

  if (state) {
    return <ChartPlaceholder className={className} height={UPTIME_BAR_HEIGHT} />
  }

  const show = (index: number) => {
    const width = ref.current?.offsetWidth ?? 0
    setActive(index)
    setShown({ index, x: ((index + 0.5) / days.length) * width, y: ref.current?.offsetHeight ?? UPTIME_BAR_HEIGHT })
  }

  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    const rect = ref.current?.getBoundingClientRect()
    if (!rect || days.length === 0) return
    const ratio = (event.clientX - rect.left) / rect.width
    show(Math.min(last, Math.max(0, Math.floor(ratio * days.length))))
  }

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const current = active ?? last
    const next =
      event.key === 'ArrowLeft'
        ? current - 1
        : event.key === 'ArrowRight'
          ? current + 1
          : event.key === 'Home'
            ? 0
            : event.key === 'End'
              ? last
              : null
    if (next === null) return
    event.preventDefault()
    show(Math.min(last, Math.max(0, next)))
  }

  return (
    <div className={cn('@container relative', className)}>
      <div
        ref={ref}
        role='slider'
        tabIndex={0}
        aria-label={label}
        aria-orientation='horizontal'
        aria-valuemax={days.length}
        aria-valuemin={1}
        aria-valuenow={(active ?? last) + 1}
        aria-valuetext={describeDay(days[active ?? last])}
        data-slot='uptime-bar'
        className='focus-visible:ring-ring/50 flex h-8 cursor-default gap-px rounded-[3px] outline-none focus-visible:ring-[3px] pointer-coarse:h-11 @md:gap-0.5'
        onBlur={() => setActive(null)}
        onFocus={() => show(active ?? last)}
        onKeyDown={onKeyDown}
        onPointerLeave={(event) => { if (event.pointerType !== 'touch') setActive(null) }}
        onPointerMove={onPointerMove}
        onPointerDown={(event) => { event.currentTarget.focus(); onPointerMove(event) }}
      >
        {days.map((day, index) => (
          <span
            key={`${day.label}-${index}`}
            aria-hidden
            data-status={day.status}
            className={cn(
              'h-full min-w-0 flex-1 rounded-[2px] transition-opacity duration-150',
              statusConfig[day.status].fill,
              active !== null && active !== index && 'opacity-50',
            )}
          />
        ))}
      </div>
      {shownDay && (
        <ChartFloatingTooltip
          active={active !== null}
          flip={shown.index > days.length / 2}
          x={shown.x}
          y={shown.y}
        >
          <span className='font-medium'>{shownDay.label}</span>
          <ChartTooltipItem
            color={statusConfig[shownDay.status].color}
            name={statusConfig[shownDay.status].label}
            value={
              shownDay.uptime !== undefined && shownDay.status !== 'unknown'
                ? formatUptime(shownDay.uptime)
                : ''
            }
          />
          {shownDay.note && (
            <span className='text-muted-foreground max-w-48'>{shownDay.note}</span>
          )}
        </ChartFloatingTooltip>
      )}
    </div>
  )
}

export { StatusLegend, UptimeBar }
export type { UptimeDay }
