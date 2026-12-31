import { Toast as ToastPrimitive } from "@base-ui/react/toast"
import { cva, type VariantProps } from "class-variance-authority"
import type { LucideIcon } from "lucide-react"
import type { TransferProgress } from "@/components/easyui/velocity-toast-progress"

export const toastVariants = cva("", {
  variants: {
    variant: {
      default: "text-popover-foreground",
      destructive: "text-destructive [&_[data-slot=toast-description]]:text-destructive/90",
    },
  },
  defaultVariants: {
    variant: "default",
  },
})

export type ToastPresentation = {
  velocity?: boolean
  locked?: boolean
  transferProgress?: TransferProgress | null
  controlToken?: string
  icon?: LucideIcon | null
  variant?: NonNullable<VariantProps<typeof toastVariants>["variant"]>
}

export const toast = ToastPrimitive.createToastManager<ToastPresentation>()

export const toastSurface = "group/toast pointer-events-auto w-full rounded-2xl border bg-popover shadow-lg outline-none select-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50"

export const createToastManager = ToastPrimitive.createToastManager
export const useToastManager = ToastPrimitive.useToastManager
