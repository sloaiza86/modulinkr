import type { ComponentProps } from 'react'

import { cn } from '@/lib/utils'

import { statusToneClasses, type StatusTone } from '@/lib/dashboardblocks/status-tone'

interface StatusLabelProps extends ComponentProps<'span'> {
  tone: StatusTone
}

function StatusLabel({ className, tone, ...props }: StatusLabelProps) {
  return (
    <span
      data-slot='status-label'
      data-tone={tone}
      className={cn(
        'text-sm font-medium whitespace-nowrap',
        statusToneClasses[tone],
        className,
      )}
      {...props}
    />
  )
}

export { StatusLabel }

export type { StatusLabelProps, StatusTone }
