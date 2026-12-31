import { forwardRef } from 'react'
import { cn } from "cn"
import { LoadingSymbol } from "./loading-symbol"
import messages from "@/locales/messages.catalog.ts"

const Spinner = forwardRef<SVGSVGElement, React.ComponentPropsWithoutRef<"svg">>(function Spinner({ className, ...props }, ref) {
  return (
    <LoadingSymbol
      ref={ref}
      monochrome
      data-slot="spinner"
      role="status"
      aria-hidden={undefined}
      aria-label={messages.common.loading}
      className={cn("size-4 shrink-0", className)}
      {...props}
    />
  )
})

export { Spinner }
