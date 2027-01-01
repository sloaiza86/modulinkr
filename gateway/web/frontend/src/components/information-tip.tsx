import { useRef, useState } from 'react'
import type { ReactElement, ReactNode } from 'react'
import { Popover, PopoverContent, PopoverDescription, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

export function InformationTip({ label, description, trigger, children }: {
  label: string
  description: string
  trigger: ReactElement
  children: ReactNode
}) {
  const pointer = useRef('')
  const [open, setOpen] = useState(false)

  return <Popover open={open} onOpenChange={next => {
    if (!next || pointer.current === 'touch') setOpen(next)
  }}>
    <Tooltip disabled={open}>
      <TooltipTrigger closeOnClick={false} render={
        <PopoverTrigger
          aria-label={label}
          onPointerDown={event => { pointer.current = event.pointerType; event.stopPropagation() }}
          onKeyDown={() => { pointer.current = '' }}
          onClick={event => event.stopPropagation()}
          render={trigger}
        />
      }>{children}</TooltipTrigger>
      <TooltipContent className="max-w-[min(20rem,calc(100vw-2rem))] whitespace-pre-wrap wrap-anywhere">{description}</TooltipContent>
    </Tooltip>
    <PopoverContent aria-label={label} side="top" className="max-w-[calc(100vw-2rem)]" initialFocus={false}>
      <PopoverDescription className="whitespace-pre-wrap wrap-anywhere">{description}</PopoverDescription>
    </PopoverContent>
  </Popover>
}
