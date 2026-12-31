import { activityPresentation } from '@/lib/activity-presentation'
import type { ActivityState } from '@/lib/control-api'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverDescription, PopoverTitle, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import messages from '@/locales/messages.catalog.ts'

export type ControlIssue = 'unverified' | 'rejected'

export function ControlNotice({ issue, label, description }: { issue?: ActivityState; label: string; description?: string }) {
  if (!issue) return null
  const text = description ?? (issue === 'unverified' ? messages.network.pendingReading : issue === 'rejected' ? messages.network.rejectedState : messages.network.nodeDetail.activityStates[issue])
  const accessibleName = messages.network.controlNotice.replace('{control}', label).replace('{status}', text)
  const StateIcon = activityPresentation[issue].icon
  return <span data-control-notice className="inline-flex h-lh shrink-0 items-center"><Popover>
    <Tooltip>
      <TooltipTrigger render={<PopoverTrigger render={<Button variant="ghost" size="icon-sm" aria-label={accessibleName} />} />}>
        <StateIcon />
      </TooltipTrigger>
      <TooltipContent>{text}</TooltipContent>
    </Tooltip>
    <PopoverContent side="top" className="w-64">
      <PopoverTitle>{label}</PopoverTitle>
      <PopoverDescription>{text}</PopoverDescription>
    </PopoverContent>
  </Popover></span>
}
