import type { ComponentProps } from 'react'
import { Card } from '@/components/ui/card'
import { cn } from '@/lib/utils'

type ModuleKind = 'reading' | 'gauge' | 'control' | 'boolean' | 'group' | 'action'

export function ModuleGrid({ className, ...props }: ComponentProps<'div'>) {
  return <div className={cn('module-grid', className)} {...props} />
}

export function ModuleCard({ kind, className, ...props }: ComponentProps<typeof Card> & { kind: ModuleKind }) {
  return <Card className={cn('module-card', className)} data-module-kind={kind} {...props} />
}
