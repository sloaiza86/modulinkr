import { Spinner } from '../components/ui/spinner'
import { CheckIcon, HourglassIcon, ReplaceIcon, TriangleAlertIcon } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { StatusQuestionMarkIcon } from '../components/status-symbols'
import type { ActivityState } from './control-api'

export const activityPresentation: Record<ActivityState, { icon: LucideIcon; className: string }> = {
  queued: { icon: HourglassIcon, className: 'text-muted-foreground' },
  accepted: { icon: HourglassIcon, className: 'text-muted-foreground' },
  sending: { icon: Spinner, className: 'text-muted-foreground' },
  awaitingReading: { icon: HourglassIcon, className: 'text-muted-foreground' },
  verified: { icon: CheckIcon, className: 'text-status-success' },
  different: { icon: TriangleAlertIcon, className: 'text-status-warning' },
  unverified: { icon: StatusQuestionMarkIcon, className: 'text-status-warning' },
  rejected: { icon: TriangleAlertIcon, className: 'text-destructive' },
  executed: { icon: CheckIcon, className: 'text-status-success' },
  uncertain: { icon: StatusQuestionMarkIcon, className: 'text-status-warning' },
  error: { icon: TriangleAlertIcon, className: 'text-destructive' },
  catalogChanged: { icon: TriangleAlertIcon, className: 'text-status-warning' },
  superseded: { icon: ReplaceIcon, className: 'text-muted-foreground' },
  unknown: { icon: StatusQuestionMarkIcon, className: 'text-muted-foreground' },
}
