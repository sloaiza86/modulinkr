'use client'

import {
  BlockStateText,
  SkeletonText,
} from '@/components/dashboardblocks/block-state'
import {
  StatusLabel,
} from '@/components/dashboardblocks/status-label'
import { useBlockState } from '@/lib/dashboardblocks/block-state'
import { statusToneClasses, type StatusTone } from '@/lib/dashboardblocks/status-tone'
import { getGaugeBand, getGaugeShare, type GaugeBand, type GaugeTone, type NpsResponses } from '@/lib/dashboardblocks/gauge-utils'
import { useReveal } from '@/hooks/use-reveal'
import { formatNumber } from '@/lib/dashboardblocks/format'
import { useId, type ReactNode } from 'react'

import { cn } from '@/lib/utils'
import messages from '@/locales/messages.catalog.ts'
import { TriangleAlertIcon, CheckIcon } from "lucide-react"
import { StatusInfoIcon } from '@/components/status-symbols'

interface GaugeToneConfig {
  icon: ReactNode
  soft: string
  stroke: string
  swatch: string
  text: string
  tone: StatusTone
}

const gaugeToneConfig: Record<GaugeTone, GaugeToneConfig> = {
  caution: {
    icon: (
      <TriangleAlertIcon aria-hidden />
    ),
    soft: 'bg-status-warning/10 text-status-warning',
    stroke: 'stroke-status-warning',
    swatch: 'bg-status-warning',
    text: statusToneClasses.warning,
    tone: 'warning',
  },
  critical: {
    icon: (
      <TriangleAlertIcon aria-hidden />
    ),
    soft: 'bg-destructive/10 text-destructive',
    stroke: 'stroke-destructive',
    swatch: 'bg-destructive',
    text: statusToneClasses.bad,
    tone: 'bad',
  },
  neutral: {
    icon: (
      <StatusInfoIcon aria-hidden />
    ),
    soft: 'bg-muted text-foreground',
    stroke: 'stroke-muted-foreground',
    swatch: 'bg-muted-foreground',
    text: statusToneClasses.neutral,
    tone: 'neutral',
  },
  positive: {
    icon: (
      <CheckIcon aria-hidden />
    ),
    soft: 'bg-status-success/10 text-status-success',
    stroke: 'stroke-status-success',
    swatch: 'bg-status-success',
    text: statusToneClasses.good,
    tone: 'good',
  },
}

const CENTER = 50
const TARGET_MARKER_OVERHANG = 4
const BAND_GAP = 1.5
const SCALE_WIDTH = 3
const SURFACE = 'var(--gauge-surface, var(--color-card))'

const round = (value: number) => Math.round(value * 100) / 100

function polar(angle: number, radius: number) {
  const radians = (angle * Math.PI) / 180
  return {
    x: round(CENTER + radius * Math.sin(radians)),
    y: round(CENTER - radius * Math.cos(radians)),
  }
}

function arcPath(startAngle: number, endAngle: number, radius: number) {
  const start = polar(startAngle, radius)
  const end = polar(endAngle, radius)
  const largeArc = endAngle - startAngle > 180 ? 1 : 0
  return `M ${start.x} ${start.y} A ${radius} ${radius} 0 ${largeArc} 1 ${end.x} ${end.y}`
}

interface GaugeProps {
  animated?: boolean
  /** Intervalos etiquetados, ordenados de `min` a `max`. */
  bands?: GaugeBand[]
  children?: ReactNode
  className?: string
  /** Se ignora con `colorByBand`; valor predeterminado `var(--color-chart-2)`. */
  color?: string
  colorByBand?: boolean
  fillStyle?: 'solid' | 'gradient-marker'
  formatScale?: (value: number) => string
  /** @default 'fill' */
  indicator?: 'fill' | 'marker'
  label: string
  /** @default 100 */
  max?: number
  /** @default 0 */
  min?: number
  origin?: number
  /** @default 180 */
  sweep?: 180 | 270
  target?: number
  /** Grosor en centésimas del ancho; valor predeterminado 10. */
  thickness?: number
  value: number
  valueText?: string
}

function Gauge({
  animated = true,
  bands = [],
  children,
  className,
  color = 'var(--color-chart-2)',
  colorByBand = false,
  fillStyle = 'solid',
  formatScale,
  indicator = 'fill',
  label,
  max = 100,
  min = 0,
  origin = min,
  sweep = 180,
  target,
  thickness = 10,
  value,
  valueText,
}: GaugeProps) {
  const gradientId = useId()
  const gradientMarker = indicator === 'fill' && fillStyle === 'gradient-marker'
  const { ref, revealed } = useReveal(animated)
  const state = useBlockState()

  const radius = CENTER - TARGET_MARKER_OVERHANG - thickness / 2
  const startAngle = -sweep / 2
  const endAngle = sweep / 2
  const angleOf = (at: number) => startAngle + getGaugeShare(at, min, max) * sweep
  const end = polar(endAngle, radius)
  const height = round(Math.max(end.y, CENTER) + thickness / 2 + TARGET_MARKER_OVERHANG)
  const track = arcPath(startAngle, endAngle, radius)

  const band = getGaugeBand(value, bands)
  const valueShare = getGaugeShare(value, min, max)
  const originShare = getGaugeShare(origin, min, max)
  const shown = revealed ? valueShare : originShare
  const fillStart = Math.min(originShare, shown) * 100
  const fillLength = Math.abs(shown - originShare) * 100
  const cap = (thickness / 2 / ((radius * sweep * Math.PI) / 180)) * 100
  const startInset = fillStart > 0 ? cap : 0
  const endInset = fillStart + fillLength < 100 ? cap : 0
  const dashStart = fillStart + startInset
  const dashLength = Math.max(0, fillLength - startInset - endInset)

  const bandRadius =
    indicator === 'marker' ? radius : radius - thickness / 2 - 2.5 - SCALE_WIDTH / 2
  const bandWidth = indicator === 'marker' ? thickness : SCALE_WIDTH
  const gapAngle = (BAND_GAP / bandRadius) * (180 / Math.PI)

  const endpoint = polar(angleOf(min + shown * (max - min)), radius)
  const fill = colorByBand && band ? `var(--color-${{positive: 'status-success', caution: 'status-warning', critical: 'destructive', neutral: 'muted-foreground'}[band.tone]})` : color

  const motion =
    'duration-1000 ease-[cubic-bezier(0.33,1,0.68,1)] motion-reduce:transition-none'
  const scaleEnd = polar(startAngle, radius)
  const scaleInset = `${scaleEnd.x}%`

  return (
    <div
      ref={ref}
      role={state ? undefined : 'meter'}
      aria-label={state ? undefined : label}
      aria-valuemax={state ? undefined : max}
      aria-valuemin={state ? undefined : min}
      aria-valuenow={state ? undefined : value}
      aria-valuetext={state ? undefined : valueText}
      className={cn('relative shrink-0', className)}
    >
      <div className='relative'>
        <svg
          aria-hidden
          viewBox={`0 0 100 ${height}`}
          className={cn(
            'block h-auto w-full overflow-visible',
            state === 'loading' && 'animate-pulse motion-reduce:animate-none',
          )}
          fill='none'
        >
          {gradientMarker && !state && (
            <defs>
              <linearGradient id={gradientId} x1="0%" y1="100%" x2="100%" y2="0%">
                <stop offset="0%" stopColor={fill} stopOpacity=".35" />
                <stop offset="68%" stopColor={fill} />
              </linearGradient>
            </defs>
          )}
          {(state || indicator === 'fill' || bands.length === 0) && (
            <path
              d={track}
              className='stroke-muted'
              style={gradientMarker && !state ? { stroke: `color-mix(in oklch, ${fill} 16%, transparent)` } : undefined}
              strokeLinecap={indicator === 'fill' ? 'round' : 'butt'}
              strokeWidth={thickness}
            />
          )}
          {!state &&
            bands.map((item, index) => {
              const from = angleOf(item.from) + (index > 0 ? gapAngle / 2 : 0)
              const to = angleOf(item.to) - (index < bands.length - 1 ? gapAngle / 2 : 0)
              if (to <= from) return null
              return (
                <path
                  key={item.label}
                  d={arcPath(from, to, bandRadius)}
                  className={gaugeToneConfig[item.tone].stroke}
                  strokeWidth={bandWidth}
                />
              )
            })}
          {!state && indicator === 'fill' && (
            <path
              d={track}
              pathLength={100}
              className={cn(
                'transition-[stroke-dasharray,stroke-dashoffset]',
                motion,
                colorByBand && band && gaugeToneConfig[band.tone].stroke,
              )}
              style={gradientMarker ? { stroke: `url(#${gradientId})` } : colorByBand && band ? undefined : { stroke: color }}
              strokeDasharray={`${round(dashLength)} ${round(200 - dashLength)}`}
              strokeDashoffset={round(200 - dashStart)}
              strokeLinecap='round'
              strokeOpacity={fillLength > 0 ? 1 : 0}
              strokeWidth={thickness}
            />
          )}
          {!state && gradientMarker && (
            <circle cx={endpoint.x} cy={endpoint.y} r={thickness / 2 - 0.5}
              className={cn('transition-[cx,cy]', motion)} fill={fill} stroke={SURFACE} strokeWidth={1.5} />
          )}
          {!state && target !== undefined && target >= min && target <= max && (
            <g strokeLinecap='round'>
              {[
                { stroke: SURFACE, width: 5 },
                { stroke: 'var(--color-foreground)', width: 2 },
              ].map((line) => {
                const angle = angleOf(target)
                const inner = polar(angle, radius - thickness / 2 - 2.5)
                const outer = polar(angle, radius + thickness / 2 + 2.5)
                return (
                  <line
                    key={line.width}
                    stroke={line.stroke}
                    strokeWidth={line.width}
                    x1={inner.x}
                    x2={outer.x}
                    y1={inner.y}
                    y2={outer.y}
                  />
                )
              })}
            </g>
          )}
          {!state && indicator === 'marker' && (
            <g
              className={cn('transition-transform', motion)}
              style={{
                transform: `rotate(${round(startAngle + shown * sweep)}deg)`,
                transformOrigin: `${CENTER}px ${CENTER}px`,
              }}
            >
              <circle
                className='stroke-foreground'
                cx={CENTER}
                fill={SURFACE}
                cy={CENTER - radius}
                r={thickness / 2 + 1}
                strokeWidth={2.5}
              />
            </g>
          )}
        </svg>
        {children && (
          <div
            aria-hidden={state ? undefined : true}
            className={cn(
              'absolute inset-x-0 flex flex-col items-center text-center',
              sweep === 180 ? 'bottom-0 justify-end' : '-translate-y-1/2',
            )}
            style={sweep === 180 ? undefined : { top: `${(CENTER / height) * 100}%` }}
          >
            {children}
          </div>
        )}
      </div>
      {formatScale && (
        <div
          aria-hidden
          className='text-muted-foreground mt-1 flex justify-between text-xs tabular-nums'
          style={{ paddingInline: sweep === 180 ? 0 : scaleInset }}
        >
          <span>{formatScale(min)}</span>
          <span>{formatScale(max)}</span>
        </div>
      )}
    </div>
  )
}

interface GaugeValueProps {
  children: ReactNode
  className?: string
}

function GaugeValue({ children, className }: GaugeValueProps) {
  const state = useBlockState()

  return (
    <span
      data-slot='gauge-value'
      className={cn('font-light tracking-tight tabular-nums', className)}
    >
      {state === 'loading' ? (
        <SkeletonText className='w-[2.5em]' />
      ) : state ? (
        <BlockStateText className='text-xl' variant='short' />
      ) : (
        children
      )}
    </span>
  )
}

function GaugeToneBadge({
  className,
  label,
  tone,
}: {
  className?: string
  label: string
  tone: GaugeTone
}) {
  const config = gaugeToneConfig[tone]
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap [&_svg]:size-3.5 [&_svg]:shrink-0',
        config.soft,
        className,
      )}
    >
      {config.icon}
      {label}
    </span>
  )
}

function GaugeToneLabel({
  className,
  label,
  tone,
}: {
  className?: string
  label: string
  tone: GaugeTone
}) {
  return (
    <StatusLabel className={className} tone={gaugeToneConfig[tone].tone}>
      {label}
    </StatusLabel>
  )
}

function GaugeLegend({
  bands,
  className,
  format = (value) => formatNumber(value),
}: {
  bands: GaugeBand[]
  className?: string
  format?: (value: number) => string
}) {
  const state = useBlockState()
  if (state === 'empty' || state === 'error') return null

  return (
    <ul
      className={cn(
        'text-muted-foreground flex flex-wrap gap-x-4 gap-y-1 text-xs',
        className,
      )}
    >
      {bands.map((band) => (
        <li key={band.label} className='flex items-center gap-1.5'>
          <span
            aria-hidden
            className={cn('size-2.5 rounded-full', gaugeToneConfig[band.tone].swatch)}
          />
          <span className='text-foreground font-medium'>{band.label}</span>
          <span className='tabular-nums'>
            {format(band.from)}–{format(band.to)}
          </span>
        </li>
      ))}
    </ul>
  )
}

function GaugeTargetKey({
  className,
  label = messages.network.target,
}: {
  className?: string
  label?: string
}) {
  const state = useBlockState()
  if (state === 'empty' || state === 'error') return null

  return (
    <span
      className={cn(
        'text-muted-foreground inline-flex items-center gap-1.5 text-xs',
        className,
      )}
    >
      <span aria-hidden className='bg-foreground h-3 w-0.5 rounded-full' />
      {label}
    </span>
  )
}

export {
  Gauge,
  GaugeLegend,
  GaugeTargetKey,
  GaugeToneBadge,
  GaugeToneLabel,
  GaugeValue,
}

export type {
  GaugeBand,
  GaugeProps,
  GaugeTone,
  GaugeToneConfig,
  GaugeValueProps,
  NpsResponses,
}
