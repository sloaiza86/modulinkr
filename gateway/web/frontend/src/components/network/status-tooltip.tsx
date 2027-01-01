import type { ReactNode } from 'react'
import { buttonVariants } from '@/components/ui/button-variants'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { Button } from '@/components/ui/button'
import { InformationTip } from '@/components/information-tip'
import { cn } from '@/lib/utils'

export function StatusTooltip({ label, className, children, passive = false, notice = false, size = 'icon-xs' }: { label: string; className?: string; children: ReactNode; passive?: boolean; notice?: boolean; size?: 'icon-xs' | 'icon-sm' }) {
  if (passive && !window.matchMedia('(pointer:coarse)').matches) {
    return <Tooltip>
      <TooltipTrigger closeOnClick={false} render={
        <span tabIndex={0} role="img" aria-label={label} className={cn(buttonVariants({ variant: 'status', size }), className, 'passive34')} />
      }>{children}</TooltipTrigger>
      <TooltipContent className="max-w-[min(20rem,calc(100vw-2rem))] whitespace-pre-wrap wrap-anywhere">{label}</TooltipContent>
    </Tooltip>
  }
  return <InformationTip label={label} description={label} trigger={
    <Button type="button" variant="status" size={size} className={cn('cursor-default pointer-coarse:cursor-pointer', className, passive && 'passive34')} data-node-connection-notice={notice || undefined} />
  }>{children}</InformationTip>
}
