'use client'
import { Spinner } from '@/components/ui/spinner'
import type { ComponentProps, ReactNode } from 'react'
import { BlockStateContext, useBlockState, type BlockState } from '@/lib/dashboardblocks/block-state'
import { Skeleton } from '@/components/ui/skeleton'

import { cn } from '@/lib/utils'
import messages from '@/locales/messages.catalog.ts'

function SkeletonText({ className, ...props }: ComponentProps<'span'>) {
  return (
    <span
      aria-hidden
      className={cn(
        'bg-muted inline-block h-[0.8em] max-w-full animate-pulse rounded-sm align-middle motion-reduce:animate-none',
        className,
      )}
      {...props}
    />
  )
}

interface BlockStateProviderProps {
  children: ReactNode
  state?: BlockState
}

function BlockStateProvider({ children, state }: BlockStateProviderProps) {
  return <BlockStateContext.Provider value={state}>{children}</BlockStateContext.Provider>
}

const blockStateMessages = {
  empty: messages.network.noHistory,
  error: messages.network.historyError,
}

interface BlockStateTextProps {
  className?: string
  /** Sustituye el estado del bloque. */
  state?: BlockState
  /** `short` ajusta la carga al espacio junto al título. @default 'sentence' */
  variant?: 'sentence' | 'short'
}

function BlockStateText({
  className,
  state: shown,
  variant = 'sentence',
}: BlockStateTextProps) {
  const blockState = useBlockState()
  const state = shown ?? blockState
  if (!state) return null

  if (state === 'loading') {
    return (
      <span data-slot='block-state-text' className={cn('block', className)}>
        <SkeletonText className={variant === 'short' ? 'w-16' : 'w-48'} />
        <span className='sr-only'>{messages.network.loadingHistory}</span>
      </span>
    )
  }

  return (
    <span
      data-slot='block-state-text'
      className={cn(
        'block',
        state === 'error' ? 'text-destructive' : 'text-muted-foreground',
        className,
        'text-xl font-light tracking-normal',
      )}
    >
      {blockStateMessages[state]}
    </span>
  )
}

interface BlockReadyProps {
  children: ReactNode
  /** Tamaño de la línea de carga, por ejemplo `text-xs`. */
  className?: string
}

function BlockReady({ children, className }: BlockReadyProps) {
  const state = useBlockState()
  if (!state) return children
  if (state !== 'loading') return null
  return (
    <span className={cn('block', className)}>
      <SkeletonText className='w-2/3' />
    </span>
  )
}

interface BlockStateRowsProps {
  className?: string
  /** Filas de carga. @default 4 */
  rows?: number
}

function BlockStateRows({ className, rows = 4 }: BlockStateRowsProps) {
  const state = useBlockState()
  if (!state) return null

  if (state !== 'loading') {
    return <BlockStateText className={cn('py-2.5 text-sm', className)} />
  }

  return (
    <div data-slot='block-state-rows' className={className}>
      <span className='sr-only'>{messages.network.loadingHistory}</span>
      <ul aria-hidden className='flex flex-col'>
        {Array.from({ length: rows }, (_, index) => (
          <li
            key={index}
            className='flex items-center gap-4 border-b py-2.5 text-sm last:border-b-0'
          >
            <SkeletonText className='w-1/3' />
            <SkeletonText className='ml-auto w-16' />
          </li>
        ))}
      </ul>
    </div>
  )
}

interface BlockBusyProps {
  busy: boolean
  children: ReactNode
  className?: string
  label: string
}

function BlockBusy({ busy, children, className, label }: BlockBusyProps) {
  return (
    <>
      <div
        aria-busy={busy}
        inert={busy}
        className={cn(
          'transition-opacity duration-200 motion-reduce:transition-none',
          busy && 'opacity-50',
          className,
        )}
      >
        {children}
      </div>
      {/* Se sitúa fuera de aria-busy para permitir el anuncio durante la actualización. */}
      <span role='status' className='sr-only'>
        {busy ? `${label}…` : ''}
      </span>
    </>
  )
}

function BlockBusyIndicator({
  className,
  label = messages.network.refreshing,
}: {
  className?: string
  label?: string
}) {
  return (
    <span
      aria-hidden
      className={cn(
        'text-muted-foreground inline-flex items-center gap-1.5 text-xs',
        className,
      )}
    >
      <Spinner className="size-3.5" aria-hidden="true" />
      {label}
    </span>
  )
}

interface BlockMessageProps {
  action?: ReactNode
  className?: string
  description?: ReactNode
  icon?: ReactNode
  title: string
  tone?: 'default' | 'error'
}

function BlockMessage({
  action,
  className,
  description,
  icon,
  title,
  tone = 'default',
}: BlockMessageProps) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center gap-3 px-6 py-10 text-center',
        className,
      )}
    >
      {icon && (
        <span
          aria-hidden
          className={cn(
            'flex size-10 items-center justify-center rounded-full [&_svg]:size-5',
            tone === 'error'
              ? 'bg-destructive/10 text-destructive'
              : 'bg-muted text-muted-foreground',
          )}
        >
          {icon}
        </span>
      )}
      <div className='flex max-w-xs flex-col gap-1'>
        <p className='text-sm font-medium'>{title}</p>
        {description && (
          <p className='text-muted-foreground text-sm text-pretty'>{description}</p>
        )}
      </div>
      {action}
    </div>
  )
}


export {
  BlockBusy,
  BlockBusyIndicator,
  BlockMessage,
  BlockReady,
  BlockStateProvider,
  BlockStateRows,
  BlockStateText,
  Skeleton,
  SkeletonText,
}

export type {
  BlockBusyProps,
  BlockMessageProps,
  BlockReadyProps,
  BlockStateProviderProps,
  BlockStateRowsProps,
  BlockStateTextProps,
}
