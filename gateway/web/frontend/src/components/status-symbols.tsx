import { forwardRef } from 'react'
import { CircleQuestionMarkIcon, InfoIcon } from 'lucide-react'
import type { LucideProps } from 'lucide-react'
import { cn } from 'cn'

export const StatusQuestionMarkIcon = forwardRef<SVGSVGElement, LucideProps>(function StatusQuestionMarkIcon({ className, ...props }, ref) {
  return <CircleQuestionMarkIcon {...props} ref={ref} data-status-symbol="unknown" className={className} />
})

export const StatusInfoIcon = forwardRef<SVGSVGElement, LucideProps>(function StatusInfoIcon({ className, ...props }, ref) {
  return <InfoIcon {...props} ref={ref} viewBox="7 5 10 14" strokeWidth={7 / 6} data-status-symbol="information" className={cn('[&>circle]:hidden', className)} />
})
