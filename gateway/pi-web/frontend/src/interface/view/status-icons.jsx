import { CircleQuestionMark as CircleQuestionMarkIcon, Info as InfoIcon } from 'lucide-react'
import * as React from 'react'
import { cn } from 'cn'
const UnknownStatusIcon = React.forwardRef(function ({ className: e, ...t }, n) {
  return <CircleQuestionMarkIcon {...t} ref={n} data-status-symbol="unknown" className={e} />
})
const StatusInformationIcon = React.forwardRef(function ({ className: e, ...t }, n) {
  return (
    <InfoIcon
      {...t}
      ref={n}
      viewBox="7 5 10 14"
      strokeWidth={7 / 6}
      data-status-symbol="information"
      className={cn(`[&>circle]:hidden`, e)}
    />
  )
})
export { StatusInformationIcon, UnknownStatusIcon }
