'use client'

import { type ReactNode, useLayoutEffect, useRef, useState } from 'react'
import { useBlockState } from '@/lib/dashboardblocks/block-state'
import { cn } from '@/lib/utils'

function ChartTooltipFrame({ children }: { children: ReactNode }) {
  return (
    <div className='bg-popover text-popover-foreground grid min-w-32 items-start gap-1.5 rounded-md px-2.5 py-1.5 text-xs shadow-md ring-1 ring-foreground/10'>
      {children}
    </div>
  )
}

interface ChartTooltipItemProps {
  /** La muestra de color acompaña el estado cuando se proporciona. */
  color?: string
  name?: ReactNode
  value: ReactNode
}

function ChartTooltipItem({ color, name, value }: ChartTooltipItemProps) {
  return (
    <div className='flex items-center gap-1.5'>
      {color !== undefined && (
        <div
          className='size-2.5 shrink-0 rounded-[2px]'
          style={{ backgroundColor: color }}
        />
      )}
      {name !== undefined && <span className='text-muted-foreground'>{name}</span>}
      <span className='ml-auto pl-3 font-medium tabular-nums'>{value}</span>
    </div>
  )
}

interface ChartFloatingTooltipProps {
  active: boolean
  children: ReactNode
  /** Abre hacia la izquierda cuando el punto se encuentra en la mitad derecha. */
  flip?: boolean
  /** Posición respecto al contenedor de la gráfica, en píxeles. */
  x: number
  y: number
}

function ChartFloatingTooltip({
  active,
  children,
  flip,
  x,
  y,
}: ChartFloatingTooltipProps) {
  const offset = 10
  const ref = useRef<HTMLDivElement>(null)
  const [left, setLeft] = useState(0)
  useLayoutEffect(() => {
    const element = ref.current
    const parent = element?.parentElement
    if (!active || !element || !parent) return
    const position = () => {
      const desired = flip ? x - offset - element.offsetWidth : x + offset
      setLeft(Math.max(0, Math.min(desired, parent.clientWidth - element.offsetWidth)))
    }
    position()
    const observer = new ResizeObserver(position)
    observer.observe(parent)
    observer.observe(element)
    return () => observer.disconnect()
  }, [active, flip, x])
  if (!active) return null
  return (
    <div
      ref={ref}
      aria-hidden
      className='pointer-events-none absolute top-0 left-0 z-10 w-max max-w-full transition-transform duration-400 ease-out motion-reduce:transition-none'
      style={{
        transform: `translate(${left}px, ${y + offset}px)`,
      }}
    >
      <ChartTooltipFrame>{children}</ChartTooltipFrame>
    </div>
  )
}

interface ChartPlaceholderProps {
  className?: string
  height?: number | string
}

function ChartPlaceholder({ className, height = 180 }: ChartPlaceholderProps) {
  const state = useBlockState()

  return (
    <div
      aria-hidden
      data-slot='chart-placeholder'
      className={cn(
        'w-full',
        state === 'loading'
          ? 'bg-muted animate-pulse rounded-md motion-reduce:animate-none'
          : 'border-b border-dashed',
        className,
      )}
      style={{ height }}
    />
  )
}


export { ChartFloatingTooltip, ChartPlaceholder, ChartTooltipItem }
