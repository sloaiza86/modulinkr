import { Spinner } from '@/components/ui/spinner'
import * as React from "react"
import { Toast as ToastPrimitive } from "@base-ui/react/toast"
import type { VariantProps } from "class-variance-authority"
import { toast, toastSurface, toastVariants, type ToastPresentation } from "./toast-manager"
export type { ToastPresentation } from "./toast-manager"
import messages from "@/locales/messages.catalog.ts"
import { cn } from "cn"

import { VelocityToastContent } from "@/components/easyui/velocity-toast-progress"
import { Button } from "@/components/ui/button"
import { XIcon, CheckIcon, InfoIcon, TriangleAlertIcon, type LucideIcon } from "lucide-react"

function ToastProvider({ ...props }: ToastPrimitive.Provider.Props) {
  return <ToastPrimitive.Provider {...props} />
}

function ToastPortal({ className, ...props }: ToastPrimitive.Portal.Props) {
  return <ToastPrimitive.Portal data-slot="toast-portal" className={cn("contents", className)} {...props} />
}

type ToastMode = "stacked" | "anchored"

function ToastViewport({ className, mode = "stacked", ...props }: ToastPrimitive.Viewport.Props & { mode?: ToastMode }) {
  return (
    <ToastPrimitive.Viewport
      data-slot="toast-viewport"
      data-mode={mode}
      className={cn(
        "pointer-events-none fixed z-50 outline-none",
        mode === "stacked" && "inset-x-4 bottom-4 mx-auto w-auto max-w-sm",
        mode === "anchored" && "inset-0",
        className
      )}
      {...props}
    />
  )
}

function Toast({ className, variant, mode = "stacked", ...props }: ToastPrimitive.Root.Props & VariantProps<typeof toastVariants> & { mode?: ToastMode }) {
  return (
    <ToastPrimitive.Root
      data-slot="toast"
      data-mode={mode}
      data-variant={variant ?? "default"}
      className={cn(
        toastSurface,
        mode === "anchored" && "relative origin-(--transform-origin) rounded-full transition-[opacity,transform] duration-150 data-starting-style:scale-95 data-starting-style:opacity-0 data-ending-style:scale-95 data-ending-style:opacity-0",
        mode === "stacked" && [
          "absolute right-0 bottom-0 z-[calc(1000-var(--toast-index))] origin-bottom will-change-transform",
          "[--gap:0.75rem] [--height:var(--toast-frontmost-height,var(--toast-height))] [--offset-y:calc(var(--toast-offset-y)*-1+calc(var(--toast-index)*var(--gap)*-1)+var(--toast-swipe-movement-y))] [--peek:0.75rem] [--scale:calc(max(0,1-(var(--toast-index)*0.1)))] [--shrink:calc(1-var(--scale))]",
          "h-(--height) [transform:translateX(var(--toast-swipe-movement-x))_translateY(calc(var(--toast-swipe-movement-y)-(var(--toast-index)*var(--peek))-(var(--shrink)*var(--height))))_scale(var(--scale))] [transition:transform_500ms_cubic-bezier(0.22,1,0.36,1),opacity_500ms,height_150ms]",
          "after:absolute after:top-full after:left-0 after:h-[calc(var(--gap)+1px)] after:w-full after:content-['']",
          "data-expanded:h-(--toast-height) data-expanded:[transform:translateX(var(--toast-swipe-movement-x))_translateY(var(--offset-y))]",
          "data-limited:pointer-events-none data-limited:opacity-0 data-starting-style:[transform:translateY(150%)]",
          "[&[data-ending-style]:not([data-limited]):not([data-swipe-direction])]:[transform:translateY(150%)]",
          "data-ending-style:data-[swipe-direction=down]:[transform:translateY(calc(var(--toast-swipe-movement-y)+150%))]",
          "data-ending-style:data-[swipe-direction=left]:[transform:translateX(calc(var(--toast-swipe-movement-x)-150%))_translateY(var(--offset-y))]",
          "data-ending-style:data-[swipe-direction=right]:[transform:translateX(calc(var(--toast-swipe-movement-x)+150%))_translateY(var(--offset-y))]",
          "data-ending-style:data-[swipe-direction=up]:[transform:translateY(calc(var(--toast-swipe-movement-y)-150%))]",
          "data-expanded:data-ending-style:data-[swipe-direction=down]:[transform:translateY(calc(var(--toast-swipe-movement-y)+150%))]",
          "data-expanded:data-ending-style:data-[swipe-direction=left]:[transform:translateX(calc(var(--toast-swipe-movement-x)-150%))_translateY(var(--offset-y))]",
          "data-expanded:data-ending-style:data-[swipe-direction=right]:[transform:translateX(calc(var(--toast-swipe-movement-x)+150%))_translateY(var(--offset-y))]",
          "data-expanded:data-ending-style:data-[swipe-direction=up]:[transform:translateY(calc(var(--toast-swipe-movement-y)-150%))]",
        ],
        "motion-reduce:transition-none",
        toastVariants({ variant }),
        className
      )}
      {...props}
    />
  )
}

function ToastContent({ className, ...props }: ToastPrimitive.Content.Props) {
  return (
    <ToastPrimitive.Content
      data-slot="toast-content"
      className={cn(
        "flex h-full items-center gap-3 overflow-hidden p-4 transition-opacity duration-250 ease-[cubic-bezier(0.22,1,0.36,1)] data-behind:opacity-0 data-expanded:opacity-100 motion-reduce:transition-none",
        className
      )}
      {...props}
    />
  )
}

function ToastTitle({ className, ...props }: ToastPrimitive.Title.Props) {
  return (
    <ToastPrimitive.Title
      data-slot="toast-title"
      className={cn("text-sm font-medium", className)}
      {...props}
    />
  )
}

function ToastDescription({
  className,
  ...props
}: ToastPrimitive.Description.Props) {
  return (
    <ToastPrimitive.Description
      data-slot="toast-description"
      className={cn("text-sm text-muted-foreground", className)}
      {...props}
    />
  )
}

function ToastAction({
  className,
  render = <Button variant="outline" size="sm" />,
  ...props
}: ToastPrimitive.Action.Props) {
  return (
    <ToastPrimitive.Action
      data-slot="toast-action"
      render={render}
      className={cn("shrink-0", className)}
      {...props}
    />
  )
}

function ToastClose({
  className,
  children,
  render = <Button variant="ghost" size="icon-sm" />,
  ...props
}: ToastPrimitive.Close.Props) {
  return (
    <ToastPrimitive.Close
      data-slot="toast-close"
      aria-label={messages.common.closeNotice}
      render={render}
      className={cn(
        "relative shrink-0 text-muted-foreground after:absolute after:-inset-2 after:content-[''] hover:text-foreground",
        className
      )}
      {...props}
    >
      {children ?? (
        <XIcon aria-hidden="true" />
      )}
    </ToastPrimitive.Close>
  )
}

function ToastIcon({ type, icon: Icon }: { type: string | undefined; icon?: LucideIcon | null }) {
  if (Icon === null) return null

  let icon: React.ReactNode = Icon ? <Icon aria-hidden="true" /> : null

  if (!Icon && type === "success") {
    icon = (
      <CheckIcon aria-hidden="true" />
    )
  }

  if (!Icon && type === "info") {
    icon = (
      <InfoIcon aria-hidden="true" />
    )
  }

  if (!Icon && type === "warning") {
    icon = (
      <TriangleAlertIcon aria-hidden="true" />
    )
  }

  if (!Icon && type === "error") {
    icon = (
      <TriangleAlertIcon className="text-destructive" aria-hidden="true" />
    )
  }

  if (!Icon && type === "loading") {
    icon = (
      <Spinner aria-hidden="true" />
    )
  }

  if (!icon) {
    return null
  }

  return (
    <span
      data-slot="toast-icon"
      className="shrink-0 [&_svg]:pointer-events-none [&_svg:not([class*='size-'])]:size-4"
    >
      {icon}
    </span>
  )
}

function ToastArrow() {
  return (
    <ToastPrimitive.Arrow
      data-slot="toast-arrow"
      className="absolute flex h-2 w-6 items-center justify-center data-[side=top]:-bottom-2 data-[side=bottom]:-top-2 data-[side=bottom]:rotate-180 data-[side=left]:-right-4 data-[side=left]:-rotate-90 data-[side=right]:-left-4 data-[side=right]:rotate-90 data-[side=inline-end]:-start-4 data-[side=inline-end]:rotate-90 data-[side=inline-start]:-end-4 data-[side=inline-start]:-rotate-90 rtl:data-[side=inline-end]:-rotate-90 rtl:data-[side=inline-start]:rotate-90"
    >
      <svg width="24" height="8" viewBox="0 0 24 8" aria-hidden="true" className="fill-popover stroke-border">
        <path d="M0 0H24C20 0 18 2 16 4L14 6C13 8 11 8 10 6L8 4C6 2 4 0 0 0Z" stroke="none" />
        <path d="M0 0C4 0 6 2 8 4L10 6C11 8 13 8 14 6L16 4C18 2 20 0 24 0" fill="none" />
      </svg>
    </ToastPrimitive.Arrow>
  )
}

function ToastList({ closeLabel = messages.common.closeNotice, mode = "stacked" }: { closeLabel?: string; mode?: ToastMode }) {
  const { toasts, close } = ToastPrimitive.useToastManager<ToastPresentation>()

  const locked = toasts.some(item => item.data?.locked && item.transitionStatus !== "ending")
  React.useEffect(() => {
    if (mode !== "stacked" || locked || !toasts.length) return
    // La captura precede a la acción que puede generar un aviso nuevo.
    const dismissOutside = (event: MouseEvent) => {
      if (event.detail === 0 || !(event.target instanceof Element) || event.target.closest('[data-slot="toast"]')) return
      for (const item of toasts) {
        if (item.type !== "loading" && !item.data?.locked && item.timeout !== 0 &&
          !item.limited && item.transitionStatus !== "ending") close(item.id)
      }
    }
    document.addEventListener("click", dismissOutside, true)
    return () => document.removeEventListener("click", dismissOutside, true)
  }, [close, locked, mode, toasts])
  React.useEffect(() => {
    if (!locked) return
    const root = document.getElementById("root")
    const inert = root?.inert, overflow = document.body.style.overflow
    if (root) root.inert = true
    document.body.style.overflow = "hidden"
    return () => { if (root) root.inert = inert ?? false; document.body.style.overflow = overflow }
  }, [locked])
  return <>
    {locked && <div aria-hidden="true" data-slot="configuration-read-backdrop" className="pointer-events-auto fixed inset-0 bg-background/90" />}
    {toasts.map((toastItem) => {
    const body = (
        <ToastContent className={cn(mode === "anchored" && "gap-2 px-3 py-1")}>
          <ToastIcon type={toastItem.type} icon={toastItem.data?.icon} />
          <div className="flex min-w-0 flex-1 flex-col gap-1">
            <ToastTitle />
            <ToastDescription />
          </div>
          {mode === "stacked" && !toastItem.data?.locked && <><ToastAction /><ToastClose aria-label={closeLabel} /></>}
        </ToastContent>
    )
    const content = (
      <Toast toast={toastItem} mode={mode} variant={toastItem.data?.variant} swipeDirection={mode === "anchored" || toastItem.data?.locked ? [] : undefined}>
        {mode === "anchored" && <ToastArrow />}
        {toastItem.data?.velocity ? <VelocityToastContent progress={toastItem.data.transferProgress}>{body}</VelocityToastContent> : body}
      </Toast>
    )

    return mode === "anchored" ? (
      <ToastPrimitive.Positioner key={toastItem.id} toast={toastItem} data-slot="toast-positioner" className="isolate w-max max-w-[calc(100vw-2rem)] data-anchor-hidden:invisible">
        {content}
      </ToastPrimitive.Positioner>
    ) : <React.Fragment key={toastItem.id}>{content}</React.Fragment>
  })}</>
}

function ToastViewportReservation({ onReservedHeightChange, ...props }: React.ComponentProps<"div"> & {
  onReservedHeightChange: (height: string) => void
}) {
  const { toasts } = ToastPrimitive.useToastManager<ToastPresentation>()
  const heights = React.useRef(new Map<string, number>())
  React.useLayoutEffect(() => {
    const present = new Set(toasts.map(item => item.id))
    for (const id of heights.current.keys()) if (!present.has(id)) heights.current.delete(id)
    for (const item of toasts) if (item.height) heights.current.set(item.id, item.height)
    const visible = toasts.filter(item => !item.limited)
    const locked = visible.some(item => item.data?.locked)
    // Base UI pone height a cero al cerrar; se conserva hasta terminar la salida.
    const measuredHeight = visible.reduce((height, item) => height + (heights.current.get(item.id) ?? 0), 0)
    // Reservar la pila completa evita mover un botón durante su contracción.
    onReservedHeightChange(measuredHeight && !locked
      ? `calc(${measuredHeight}px + ${Math.max(0, visible.length - 1)} * 0.75rem + 2rem)`
      : "0px")
  }, [toasts, onReservedHeightChange])
  React.useLayoutEffect(() => () => onReservedHeightChange("0px"), [onReservedHeightChange])
  return <div {...props} />
}

function Toaster({
  children,
  toastManager = toast,
  container,
  label,
  closeLabel,
  mode = "stacked",
  onReservedHeightChange,
  ...props
}: ToastPrimitive.Provider.Props & {
  container?: ToastPrimitive.Portal.Props["container"]
  label?: string
  closeLabel?: string
  mode?: ToastMode
  onReservedHeightChange?: (height: string) => void
}) {
  return (
    <ToastProvider toastManager={toastManager} {...props}>
      {children}
      <ToastPortal container={container}>
        <ToastViewport aria-label={label} mode={mode} render={mode === "stacked" && onReservedHeightChange
          ? viewportProps => <ToastViewportReservation {...viewportProps} onReservedHeightChange={onReservedHeightChange} />
          : undefined}>
          <ToastList closeLabel={closeLabel} mode={mode} />
        </ToastViewport>
      </ToastPortal>
    </ToastProvider>
  )
}

export {
  Toaster,
  Toast,
  ToastAction,
  ToastClose,
  ToastContent,
  ToastIcon,
  ToastDescription,
  ToastPortal,
  ToastProvider,
  ToastTitle,
  ToastViewport,
}
