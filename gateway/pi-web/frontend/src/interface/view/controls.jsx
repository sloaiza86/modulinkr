import { Spinner } from '@/components/ui/spinner'
import { Dialog as DialogPrimitive } from '@base-ui/react/dialog'
import { Tooltip as TooltipPrimitive } from '@base-ui/react/tooltip'
import { Toast as ToastPrimitive } from '@base-ui/react/toast'
import { Popover as PopoverPrimitive } from '@base-ui/react/popover'
import { Button as WorkspaceButton } from '@/components/ui/button'
import { Toggle as TogglePrimitive } from '@base-ui/react/toggle'
import { ToggleGroup as ToggleGroupPrimitive } from '@base-ui/react/toggle-group'
import { Separator as SeparatorPrimitive } from '@base-ui/react/separator'
import { Input as InputPrimitive } from '@base-ui/react/input'
import {
  ArrowDownLeft as ArrowDownLeftIcon,
  ArrowRight as ArrowRightIcon,
  Check as CheckIcon,
  ChevronDown as ChevronDownIcon,
  ChevronUp as ChevronUpIcon,
  CircleMinus as CircleMinusIcon,
  Forward as ForwardIcon,
  Info as InfoIcon,
  TriangleAlert as TriangleAlertIcon,
  X as XIcon,
} from 'lucide-react'
import { toast } from '@/components/ui/toast-manager'
import * as React from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { cn } from 'cn'
import { cva } from 'class-variance-authority'
import loraConnectedImage from '@/assets/network/lora-connected.png'
import loraWarningImage from '@/assets/network/lora-warning.png'
import loraOfflineImage from '@/assets/network/lora-offline.png'
import mqttConnectedImage from '@/assets/network/mqtt-connected.png'
import mqttWarningImage from '@/assets/network/mqtt-warning.png'
import mqttOfflineImage from '@/assets/network/mqtt-offline.png'
import nbiotConnectedImage from '@/assets/network/nbiot-connected.png'
import nbiotWarningImage from '@/assets/network/nbiot-warning.png'
import nbiotOfflineImage from '@/assets/network/nbiot-offline.png'
import modbusConnectedImage from '@/assets/network/modbus-connected.png'
import modbusWarningImage from '@/assets/network/modbus-warning.png'
import modbusOfflineImage from '@/assets/network/modbus-offline.png'
import { buttonVariants } from './variants.js'
import {
  settingsLabels,
  formattedValue,
  messages,
  parseNumber,
  roundValue,
  stepValue,
  unitParts,
} from './formatting.js'
import { NoticeContext } from './context.js'
import { UnknownStatusIcon } from './status-icons.jsx'
function WorkspaceCard({ className: e, size: t = `default`, ...n }) {
  return (
    <div
      data-slot="card"
      data-size={t}
      className={cn(
        `group/card flex flex-col gap-(--card-spacing) overflow-hidden rounded-xl bg-card py-(--card-spacing) text-sm text-card-foreground ring-1 ring-foreground/10 [--card-spacing:calc(--spacing(4)_+_var(--style-spacing-adjustment,0rem))] has-data-[slot=card-footer]:pb-0 has-[>img:first-child]:pt-0 data-[size=sm]:[--card-spacing:calc(--spacing(3)_+_var(--style-spacing-adjustment,0rem))] data-[size=sm]:has-data-[slot=card-footer]:pb-0 *:[img:first-child]:rounded-t-xl *:[img:last-child]:rounded-b-xl`,
        e,
      )}
      {...n}
    />
  )
}
function WorkspaceCardHeader({ className: e, ...t }) {
  return (
    <div
      data-slot="card-header"
      className={cn(
        `group/card-header @container/card-header grid auto-rows-min items-start gap-1 rounded-t-xl px-(--card-spacing) has-data-[slot=card-action]:grid-cols-[1fr_auto] has-data-[slot=card-description]:grid-rows-[auto_auto] [.border-b]:pb-(--card-spacing)`,
        e,
      )}
      {...t}
    />
  )
}
function WorkspaceCardTitle({ className: e, ...t }) {
  return (
    <div
      data-slot="card-title"
      className={cn(`font-heading text-base leading-snug font-medium group-data-[size=sm]/card:text-sm`, e)}
      {...t}
    />
  )
}
function CardDescription({ className: e, ...t }) {
  return <div data-slot="card-description" className={cn(`text-sm text-muted-foreground`, e)} {...t} />
}
function CardAction({ className: e, ...t }) {
  return (
    <div
      data-slot="card-action"
      className={cn(`col-start-2 row-span-2 row-start-1 self-start justify-self-end`, e)}
      {...t}
    />
  )
}
function WorkspaceCardContent({ className: e, ...t }) {
  return <div data-slot="card-content" className={cn(`px-(--card-spacing)`, e)} {...t} />
}
function CardFooter({ className: e, ...t }) {
  return (
    <div
      data-slot="card-footer"
      className={cn(`flex items-center rounded-b-xl border-t bg-muted/50 p-(--card-spacing)`, e)}
      {...t}
    />
  )
}
function Dialog({ ...e }) {
  return <DialogPrimitive.Root data-slot="dialog" {...e} />
}
function DialogTrigger({ ...e }) {
  return <DialogPrimitive.Trigger data-slot="dialog-trigger" {...e} />
}
function DialogPortal({ ...e }) {
  return <DialogPrimitive.Portal data-slot="dialog-portal" {...e} />
}
function DialogClose({ ...e }) {
  return <DialogPrimitive.Close data-slot="dialog-close" {...e} />
}
function DialogOverlay({ className: e, ...t }) {
  return (
    <DialogPrimitive.Backdrop
      data-slot="dialog-overlay"
      className={cn(
        `fixed inset-0 isolate z-50 bg-black/10 duration-100 supports-backdrop-filter:backdrop-blur-xs data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0`,
        e,
      )}
      {...t}
    />
  )
}
function DialogContent({
  className: e,
  children: t,
  showCloseButton: n = true,
  overlayClassName: r,
  renderNestedOverlay: i,
  portalContainer: a,
  ...o
}) {
  return (
    <DialogPortal container={a}>
      <DialogOverlay className={r} forceRender={i} />
      <DialogPrimitive.Popup data-slot="dialog-content" className={cn(dialogClasses, e)} {...o}>
        {t}
        {n && (
          <DialogPrimitive.Close
            data-slot="dialog-close"
            render={<WorkspaceButton variant="ghost" className="absolute top-2 right-2" size="icon-sm" />}
          >
            <XIcon />
            <span className="sr-only">{messages.common.close}</span>
          </DialogPrimitive.Close>
        )}
      </DialogPrimitive.Popup>
    </DialogPortal>
  )
}
function DialogHeader({ className: e, ...t }) {
  return <div data-slot="dialog-header" className={cn(`flex flex-col gap-2`, e)} {...t} />
}
function DialogFooter({ className: e, showCloseButton: t = false, children: n, ...r }) {
  return (
    <div
      data-slot="dialog-footer"
      className={cn(
        `-mx-4 -mb-4 flex flex-col-reverse gap-2 rounded-b-xl border-t bg-muted/50 p-4 sm:flex-row sm:justify-end`,
        e,
      )}
      {...r}
    >
      {n}
      {t && (
        <DialogPrimitive.Close render={<WorkspaceButton variant="outline" />}>
          {messages.common.close}
        </DialogPrimitive.Close>
      )}
    </div>
  )
}
function DialogTitle({ className: e, ...t }) {
  return (
    <DialogPrimitive.Title
      data-slot="dialog-title"
      className={cn(`font-heading text-base leading-none font-medium`, e)}
      {...t}
    />
  )
}
function DialogDescription({ className: e, ...t }) {
  return (
    <DialogPrimitive.Description
      data-slot="dialog-description"
      className={cn(
        `text-sm text-muted-foreground *:[a]:underline *:[a]:underline-offset-3 *:[a]:hover:text-foreground`,
        e,
      )}
      {...t}
    />
  )
}
function TooltipProvider({ delay: e = 0, ...t }) {
  return <TooltipPrimitive.Provider data-slot="tooltip-provider" delay={e} {...t} />
}
function WorkspaceTooltip({ ...e }) {
  return <TooltipPrimitive.Root data-slot="tooltip" {...e} />
}
function TooltipTrigger({ ...e }) {
  return <TooltipPrimitive.Trigger data-slot="tooltip-trigger" {...e} />
}
function TooltipContent({
  className: e,
  side: t = `top`,
  sideOffset: n = 4,
  align: r = `center`,
  alignOffset: i = 0,
  children: a,
  ...o
}) {
  return (
    <TooltipPrimitive.Portal>
      <TooltipPrimitive.Positioner align={r} alignOffset={i} side={t} sideOffset={n} className="isolate z-50">
        <TooltipPrimitive.Popup
          data-slot="tooltip-content"
          className={cn(
            tooltipClasses,
            `z-50 has-data-[slot=kbd]:pr-1.5 data-[side=bottom]:slide-in-from-top-2 data-[side=inline-end]:slide-in-from-left-2 data-[side=inline-start]:slide-in-from-right-2 data-[side=left]:slide-in-from-right-2 data-[side=right]:slide-in-from-left-2 data-[side=top]:slide-in-from-bottom-2 **:data-[slot=kbd]:relative **:data-[slot=kbd]:isolate **:data-[slot=kbd]:z-50 **:data-[slot=kbd]:rounded-sm data-[state=delayed-open]:animate-in data-[state=delayed-open]:fade-in-0 data-[state=delayed-open]:zoom-in-95 data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95`,
            e,
          )}
          {...o}
        >
          {a}
          <TooltipPrimitive.Arrow className="z-50 size-2.5 translate-y-[calc(-50%-2px)] rotate-45 rounded-[2px] bg-foreground fill-foreground data-[side=bottom]:top-1 data-[side=inline-end]:top-1/2! data-[side=inline-end]:-left-1 data-[side=inline-end]:-translate-y-1/2 data-[side=inline-start]:top-1/2! data-[side=inline-start]:-right-1 data-[side=inline-start]:-translate-y-1/2 data-[side=left]:top-1/2! data-[side=left]:-right-1 data-[side=left]:-translate-y-1/2 data-[side=right]:top-1/2! data-[side=right]:-left-1 data-[side=right]:-translate-y-1/2 data-[side=top]:-bottom-2.5" />
        </TooltipPrimitive.Popup>
      </TooltipPrimitive.Positioner>
    </TooltipPrimitive.Portal>
  )
}
const dialogClasses = `fixed top-1/2 left-1/2 z-50 grid w-full max-w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 gap-4 rounded-xl bg-popover p-4 text-sm text-popover-foreground ring-1 ring-foreground/10 duration-100 outline-none sm:max-w-sm data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95`
const tooltipClasses = `inline-flex w-fit max-w-xs origin-(--transform-origin) items-center gap-1.5 rounded-md bg-foreground px-3 py-1.5 text-xs text-background`
const toastVariants = cva(``, {
  variants: {
    variant: {
      default: `text-popover-foreground`,
      destructive: `text-destructive [&_[data-slot=toast-description]]:text-destructive/90`,
    },
  },
  defaultVariants: {
    variant: `default`,
  },
})
const toastClasses = `group/toast pointer-events-auto w-full rounded-2xl border bg-popover shadow-lg outline-none select-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50`
function ToastProgress({ children: e, progress: t }) {
  let n = useReducedMotion()
  let r = t && t.total > 0 ? Math.max(0, Math.min(100, (t.received / t.total) * 100)) : null
  return (
    <motion.div
      className="relative overflow-hidden rounded-2xl"
      initial={
        !n && {
          opacity: 0,
          y: 22,
          scale: 0.94,
        }
      }
      animate={{
        opacity: 1,
        y: 0,
        scale: 1,
      }}
      transition={
        n
          ? {
              duration: 0,
            }
          : {
              type: `spring`,
              stiffness: 380,
              damping: 30,
              mass: 0.5,
            }
      }
    >
      {e}
      {r !== null && (
        <div
          role="progressbar"
          aria-label={settingsLabels.configurationRead.progressLabel}
          aria-valuenow={r}
          aria-valuetext={formattedValue(String(Math.round(r)), `%`)}
          aria-valuemin={0}
          aria-valuemax={100}
          className="absolute inset-x-0 bottom-0 h-0.5 overflow-hidden bg-border"
        >
          <motion.div
            className="h-full bg-foreground"
            initial={false}
            animate={{
              width: `${r}%`,
            }}
            transition={{
              duration: n ? 0 : 0.2,
            }}
          />
        </div>
      )}
    </motion.div>
  )
}
function ToastProvider({ ...e }) {
  return <ToastPrimitive.Provider {...e} />
}
function ToastPortal({ className: e, ...t }) {
  return <ToastPrimitive.Portal data-slot="toast-portal" className={cn(`contents`, e)} {...t} />
}
function ToastContainer({ className: e, mode: t = `stacked`, ...n }) {
  return (
    <ToastPrimitive.Viewport
      data-slot="toast-viewport"
      data-mode={t}
      className={cn(
        `pointer-events-none fixed z-50 outline-none`,
        t === `stacked` && `inset-x-4 bottom-4 mx-auto w-auto max-w-sm`,
        t === `anchored` && `inset-0`,
        e,
      )}
      {...n}
    />
  )
}
function ToastItem({ className: e, variant: t, mode: n = `stacked`, ...r }) {
  return (
    <ToastPrimitive.Root
      data-slot="toast"
      data-mode={n}
      data-variant={t ?? `default`}
      className={cn(
        toastClasses,
        n === `anchored` &&
          `relative origin-(--transform-origin) rounded-full transition-[opacity,transform] duration-150 data-starting-style:scale-95 data-starting-style:opacity-0 data-ending-style:scale-95 data-ending-style:opacity-0`,
        n === `stacked` && [
          `absolute right-0 bottom-0 z-[calc(1000-var(--toast-index))] origin-bottom will-change-transform`,
          `[--gap:0.75rem] [--height:var(--toast-frontmost-height,var(--toast-height))] [--offset-y:calc(var(--toast-offset-y)*-1+calc(var(--toast-index)*var(--gap)*-1)+var(--toast-swipe-movement-y))] [--peek:0.75rem] [--scale:calc(max(0,1-(var(--toast-index)*0.1)))] [--shrink:calc(1-var(--scale))]`,
          `h-(--height) [transform:translateX(var(--toast-swipe-movement-x))_translateY(calc(var(--toast-swipe-movement-y)-(var(--toast-index)*var(--peek))-(var(--shrink)*var(--height))))_scale(var(--scale))] [transition:transform_500ms_cubic-bezier(0.22,1,0.36,1),opacity_500ms,height_150ms]`,
          `after:absolute after:top-full after:left-0 after:h-[calc(var(--gap)+1px)] after:w-full after:content-['']`,
          `data-expanded:h-(--toast-height) data-expanded:[transform:translateX(var(--toast-swipe-movement-x))_translateY(var(--offset-y))]`,
          `data-limited:pointer-events-none data-limited:opacity-0 data-starting-style:[transform:translateY(150%)]`,
          `[&[data-ending-style]:not([data-limited]):not([data-swipe-direction])]:[transform:translateY(150%)]`,
          `data-ending-style:data-[swipe-direction=down]:[transform:translateY(calc(var(--toast-swipe-movement-y)+150%))]`,
          `data-ending-style:data-[swipe-direction=left]:[transform:translateX(calc(var(--toast-swipe-movement-x)-150%))_translateY(var(--offset-y))]`,
          `data-ending-style:data-[swipe-direction=right]:[transform:translateX(calc(var(--toast-swipe-movement-x)+150%))_translateY(var(--offset-y))]`,
          `data-ending-style:data-[swipe-direction=up]:[transform:translateY(calc(var(--toast-swipe-movement-y)-150%))]`,
          `data-expanded:data-ending-style:data-[swipe-direction=down]:[transform:translateY(calc(var(--toast-swipe-movement-y)+150%))]`,
          `data-expanded:data-ending-style:data-[swipe-direction=left]:[transform:translateX(calc(var(--toast-swipe-movement-x)-150%))_translateY(var(--offset-y))]`,
          `data-expanded:data-ending-style:data-[swipe-direction=right]:[transform:translateX(calc(var(--toast-swipe-movement-x)+150%))_translateY(var(--offset-y))]`,
          `data-expanded:data-ending-style:data-[swipe-direction=up]:[transform:translateY(calc(var(--toast-swipe-movement-y)-150%))]`,
        ],
        `motion-reduce:transition-none`,
        toastVariants({
          variant: t,
        }),
        e,
      )}
      {...r}
    />
  )
}
function ToastContent({ className: e, ...t }) {
  return (
    <ToastPrimitive.Content
      data-slot="toast-content"
      className={cn(
        `flex h-full items-center gap-3 overflow-hidden p-4 transition-opacity duration-250 ease-[cubic-bezier(0.22,1,0.36,1)] data-behind:opacity-0 data-expanded:opacity-100 motion-reduce:transition-none`,
        e,
      )}
      {...t}
    />
  )
}
function ToastTitle({ className: e, ...t }) {
  return <ToastPrimitive.Title data-slot="toast-title" className={cn(`text-sm font-medium`, e)} {...t} />
}
function ToastDescription({ className: e, ...t }) {
  return (
    <ToastPrimitive.Description
      data-slot="toast-description"
      className={cn(`text-sm text-muted-foreground`, e)}
      {...t}
    />
  )
}
function ToastAction({ className: e, render: t = <WorkspaceButton variant="outline" size="sm" />, ...n }) {
  return <ToastPrimitive.Action data-slot="toast-action" render={t} className={cn(`shrink-0`, e)} {...n} />
}
function ToastClose({
  className: e,
  children: t,
  render: n = <WorkspaceButton variant="ghost" size="icon-sm" />,
  ...r
}) {
  return (
    <ToastPrimitive.Close
      data-slot="toast-close"
      aria-label={messages.common.closeNotice}
      render={n}
      className={cn(
        `relative shrink-0 text-muted-foreground after:absolute after:-inset-2 after:content-[''] hover:text-foreground`,
        e,
      )}
      {...r}
    >
      {t ?? <XIcon aria-hidden="true" />}
    </ToastPrimitive.Close>
  )
}
function ToastIcon({ type: e, icon: Element }) {
  if (Element === null) return null
  let n = Element ? <Element aria-hidden="true" /> : null
  if (!Element && e === `success`) {
    n = <CheckIcon aria-hidden="true" />
  }
  if (!Element && e === `info`) {
    n = <InfoIcon aria-hidden="true" />
  }
  if (!Element && e === `warning`) {
    n = <TriangleAlertIcon aria-hidden="true" />
  }
  if (!Element && e === `error`) {
    n = <TriangleAlertIcon className="text-destructive" aria-hidden="true" />
  }
  if (!Element && e === `loading`) {
    n = <Spinner aria-hidden="true" />
  }
  return n ? (
    <span
      data-slot="toast-icon"
      className={`shrink-0 [&_svg]:pointer-events-none [&_svg:not([class*='size-'])]:size-4`}
    >
      {n}
    </span>
  ) : null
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
function ToastViewport({ closeLabel: e = messages.common.closeNotice, mode: t = `stacked` }) {
  let { toasts: n, close: r } = ToastPrimitive.useToastManager()
  let i = n.some((e) => e.data?.locked && e.transitionStatus !== `ending`)
  const height = Math.max(0, ...n.map(toast => toast.height ?? 0))
  React.useLayoutEffect(() => {
    if (!height || t !== 'stacked') return
    const style = document.documentElement.style
    const layers = Math.min(2, n.length - 1)
    style.setProperty('--toast-clearance', (height + 20 + 8 * layers) + 'px')
    return () => style.removeProperty('--toast-clearance')
  }, [height, n.length, t])
  React.useEffect(() => {
    if (t !== `stacked` || i || !n.length) return
    let e = (e) => {
      if (e.detail !== 0 && e.target instanceof Element && !e.target.closest(`[data-slot="toast"]`))
        for (let e of n)
          if (
            e.type !== `loading` &&
            !e.data?.locked &&
            e.timeout !== 0 &&
            !e.limited &&
            e.transitionStatus !== `ending`
          ) {
            r(e.id)
          }
    }
    document.addEventListener(`click`, e, true)
    return () => document.removeEventListener(`click`, e, true)
  }, [r, i, t, n])
  React.useEffect(() => {
    if (!i) return
    let e = document.getElementById(`root`)
    let t = e?.inert
    let n = document.body.style.overflow
    if (e) {
      e.inert = true
    }
    document.body.style.overflow = `hidden`
    return () => {
      if (e) {
        e.inert = t ?? false
      }
      document.body.style.overflow = n
    }
  }, [i])
  return (
    <React.Fragment>
      {i && (
        <div
          aria-hidden="true"
          data-slot="configuration-read-backdrop"
          className="pointer-events-auto fixed inset-0 bg-background/90"
        />
      )}
      {n.map((n) => {
        let r = (
          <ToastContent className={cn(t === `anchored` && `gap-2 px-3 py-1`)}>
            <ToastIcon type={n.type} icon={n.data?.icon} />
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <ToastTitle />
              <ToastDescription />
            </div>
            {t === `stacked` && !n.data?.locked && (
              <React.Fragment>
                <ToastAction />
                <ToastClose aria-label={e} />
              </React.Fragment>
            )}
          </ToastContent>
        )
        let i = (
          <ToastItem
            toast={n}
            mode={t}
            variant={n.data?.variant}
            swipeDirection={t === `anchored` || n.data?.locked ? [] : void 0}
          >
            {t === `anchored` && <ToastArrow />}
            {n.data?.velocity ? <ToastProgress progress={n.data.transferProgress}>{r}</ToastProgress> : r}
          </ToastItem>
        )
        return t === `anchored` ? (
          <ToastPrimitive.Positioner
            toast={n}
            data-slot="toast-positioner"
            className="isolate w-max max-w-[calc(100vw-2rem)] data-anchor-hidden:invisible"
            key={n.id}
          >
            {i}
          </ToastPrimitive.Positioner>
        ) : (
          <React.Fragment key={n.id}>{i}</React.Fragment>
        )
      })}
    </React.Fragment>
  )
}
function ToastList({ onReservedHeightChange: e, ...t }) {
  let { toasts: n } = ToastPrimitive.useToastManager()
  let r = React.useRef(new Map())
  React.useLayoutEffect(() => {
    let t = new Set(n.map((e) => e.id))
    for (let e of r.current.keys())
      if (!t.has(e)) {
        r.current.delete(e)
      }
    for (let e of n)
      if (e.height) {
        r.current.set(e.id, e.height)
      }
    let i = n.filter((e) => !e.limited)
    let a = i.some((e) => e.data?.locked)
    let o = i.reduce((e, t) => e + (r.current.get(t.id) ?? 0), 0)
    e(o && !a ? `calc(${o}px + ${Math.max(0, i.length - 1)} * 0.75rem + 2rem)` : `0px`)
  }, [n, e])
  React.useLayoutEffect(() => () => e(`0px`), [e])
  return <div {...t} />
}
function Toaster({
  children: e,
  toastManager: t = toast,
  container: n,
  label: r,
  closeLabel: i,
  mode: a = `stacked`,
  onReservedHeightChange: o,
  ...s
}) {
  return (
    <ToastProvider toastManager={t} {...s}>
      {e}
      <ToastPortal container={n}>
        <ToastContainer
          aria-label={r}
          mode={a}
          render={a === `stacked` && o ? (e) => <ToastList {...e} onReservedHeightChange={o} /> : void 0}
        >
          <ToastViewport closeLabel={i} mode={a} />
        </ToastContainer>
      </ToastPortal>
    </ToastProvider>
  )
}
function Popover({ ...e }) {
  return <PopoverPrimitive.Root data-slot="popover" {...e} />
}
function PopoverTrigger({ ...e }) {
  return <PopoverPrimitive.Trigger data-slot="popover-trigger" {...e} />
}
function PopoverContent({
  className: e,
  backdrop: t = false,
  align: n = `center`,
  alignOffset: r = 0,
  anchor: i,
  side: a = `bottom`,
  sideOffset: o = 4,
  ...s
}) {
  return (
    <PopoverPrimitive.Portal>
      {t && <PopoverPrimitive.Backdrop className="fixed inset-0 z-50 bg-black/10" />}
      <PopoverPrimitive.Positioner
        anchor={i}
        align={n}
        alignOffset={r}
        side={a}
        sideOffset={o}
        className="isolate z-50"
      >
        <PopoverPrimitive.Popup
          data-slot="popover-content"
          className={cn(
            `z-50 flex w-72 origin-(--transform-origin) flex-col gap-2.5 rounded-lg bg-popover p-2.5 text-sm text-popover-foreground shadow-md ring-1 ring-foreground/10 outline-hidden duration-100 data-[side=bottom]:slide-in-from-top-2 data-[side=inline-end]:slide-in-from-left-2 data-[side=inline-start]:slide-in-from-right-2 data-[side=left]:slide-in-from-right-2 data-[side=right]:slide-in-from-left-2 data-[side=top]:slide-in-from-bottom-2 data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95`,
            e,
          )}
          {...s}
        />
      </PopoverPrimitive.Positioner>
    </PopoverPrimitive.Portal>
  )
}
function PopoverTitle({ className: e, ...t }) {
  return <PopoverPrimitive.Title data-slot="popover-title" className={cn(`font-medium`, e)} {...t} />
}
function PopoverDescription({ className: e, ...t }) {
  return (
    <PopoverPrimitive.Description
      data-slot="popover-description"
      className={cn(`text-muted-foreground`, e)}
      {...t}
    />
  )
}
function FieldNotice({ label: e, description: t, trigger: n, children: r }) {
  let i = React.useRef(``)
  let [a, o] = React.useState(false)
  return (
    <Popover
      open={a}
      onOpenChange={(e) => {
        if (!e || i.current === `touch`) {
          o(e)
        }
      }}
    >
      <WorkspaceTooltip disabled={a}>
        <TooltipTrigger
          closeOnClick={false}
          render={
            <PopoverTrigger
              aria-label={e}
              onPointerDown={(e) => {
                i.current = e.pointerType
                e.stopPropagation()
              }}
              onKeyDown={() => {
                i.current = ``
              }}
              onClick={(e) => e.stopPropagation()}
              render={n}
            />
          }
        >
          {r}
        </TooltipTrigger>
        <TooltipContent className="max-w-[min(20rem,calc(100vw-2rem))] whitespace-pre-wrap wrap-anywhere">
          {t}
        </TooltipContent>
      </WorkspaceTooltip>
      <PopoverContent aria-label={e} side="top" className="max-w-[calc(100vw-2rem)]" initialFocus={false}>
        <PopoverDescription className="whitespace-pre-wrap wrap-anywhere">{t}</PopoverDescription>
      </PopoverContent>
    </Popover>
  )
}
function NoticeLabel({ label: e, className: t, children: n, notice: r = false, size: i = `icon-xs` }) {
  return (
    <FieldNotice
      label={e}
      description={e}
      trigger={
        <WorkspaceButton
          type="button"
          variant="status"
          size={i}
          className={cn(`cursor-default pointer-coarse:cursor-pointer`, t)}
          data-node-connection-notice={r || void 0}
        />
      }
    >
      {n}
    </FieldNotice>
  )
}
function HelpTrigger({ label: e, className: t, children: n }) {
  let r = React.useContext(NoticeContext)
  return !r || window.matchMedia(`(pointer:coarse)`).matches ? (
    <NoticeLabel label={e} className={cn(t, r && `passive34`)}>
      {n}
    </NoticeLabel>
  ) : (
    <WorkspaceTooltip>
      <TooltipTrigger
        closeOnClick={false}
        render={
          <span
            tabIndex={0}
            role="img"
            aria-label={e}
            className={cn(
              buttonVariants({
                variant: `status`,
                size: `icon-xs`,
              }),
              t,
              `passive34`,
            )}
          />
        }
      >
        {n}
      </TooltipTrigger>
      <TooltipContent className="max-w-[min(20rem,calc(100vw-2rem))] whitespace-pre-wrap wrap-anywhere">
        {e}
      </TooltipContent>
    </WorkspaceTooltip>
  )
}
const protocolImages = {
  lora: {
    name: `LoRa`,
    sources: {
      unknown: loraOfflineImage,
      connected: loraConnectedImage,
      warning: loraWarningImage,
      offline: loraOfflineImage,
    },
  },
  mqtt: {
    name: `MQTT`,
    sources: {
      unknown: mqttOfflineImage,
      connected: mqttConnectedImage,
      warning: mqttWarningImage,
      offline: mqttOfflineImage,
    },
  },
  nbiot: {
    name: `NB-IoT`,
    sources: {
      unknown: nbiotOfflineImage,
      connected: nbiotConnectedImage,
      warning: nbiotWarningImage,
      offline: nbiotOfflineImage,
    },
  },
  modbus: {
    name: `Modbus`,
    sources: {
      unknown: modbusOfflineImage,
      connected: modbusConnectedImage,
      warning: modbusWarningImage,
      offline: modbusOfflineImage,
    },
  },
}
const protocolStates = {
  unknown: messages.bench.noData,
  connected: messages.network.statusConnected,
  warning: messages.network.statusWarning,
  offline: messages.network.statusOffline,
}
function ProtocolIndicator({ technology: e, state: t, detail: n, mode: r, signal: i, label: a }) {
  let o = protocolImages[e]
  let s = a ?? `${o.name}: ${protocolStates[t]}${n ? `. ${n}` : ``}`
  let c = t === `warning` || t === `offline`
  let l = i ?? (c ? `incident` : t === `unknown` ? `missing` : r)
  let Element =
    l === `disabled` && e === `mqtt`
      ? CircleMinusIcon
      : l === `disabled` || l === `unconfirmed` || l === `missing`
        ? UnknownStatusIcon
        : c
          ? TriangleAlertIcon
          : r === `incoming`
            ? ArrowDownLeftIcon
            : ForwardIcon
  return (
    <HelpTrigger
      label={s}
      className={`technology-slot technology-state-${t} relative h-10 w-auto min-w-10 px-1`}
    >
      <img
        className={`technology-image technology-${e}`}
        src={o.sources[t]}
        width={e === `lora` ? 100 / 3 : e === `modbus` ? 188 / 3 : e === `nbiot` ? 172 / 3 : 94 / 3}
        height={32}
        alt=""
      />
      <span
        aria-hidden="true"
        data-technology-marker={l ?? `none`}
        className={cn(
          `technology-secondary absolute right-0 flex items-center`,
          l === `outgoing` ? `-top-1` : `top-0.5`,
          !l && `invisible`,
        )}
      >
        {l === `outgoing` ? (
          <React.Fragment>
            <ArrowRightIcon data-icon="inline-end" />
            <span className="technology-cellular-mark">
              <span className="technology-cellular-crop">
                <img src={nbiotConnectedImage} alt="" />
              </span>
            </span>
          </React.Fragment>
        ) : (
          <Element data-icon="inline-end" />
        )}
      </span>
    </HelpTrigger>
  )
}
function LirkiMark({ variant: e = `chat`, active: t = false, className: n = `` }) {
  let r = e === `chat` ? lirkiChatPaths : e === `button` ? lirkiButtonPaths : lirkiAssistantPaths
  return (
    <svg
      className={`lirki-mark ` + n}
      data-lirki={e}
      data-active={t || void 0}
      data-icon={e === `button` ? `inline-start` : void 0}
      width={24}
      height={24}
      viewBox="0 0 24 24"
      aria-hidden="true"
      focusable="false"
    >
      <g className="oldGlyph">
        <path
          fill="var(--lirki-ink)"
          transform={r.letter}
          d="M17.4 84H31.56L47.04 29.76H47.28L81.72 84H97.8L83.04 0H67.32L76.32 51.12H76.08L49.92 11.76H39.84L27.6 51.12H27.36L18.36 0H2.64Z"
        />
      </g>
      <g
        className="newGlyph"
        strokeWidth="2.85"
        stroke="var(--lirki-ink)"
        strokeLinecap="round"
        transform={e === `chat` ? `translate(-1.1 .95)` : `translate(-1.22 1.65)`}
      >
        <path d="M8 11h.01" />
        <path d="M12 11h.01" />
        <path d="M16 11h.01" />
      </g>
      <g
        fill="none"
        stroke="var(--lirki-ink)"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth={r === lirkiButtonPaths ? 2.25 : 2}
      >
        <path d={r.outline} pathLength={100} className="lirki-track" />
        {t &&
          lirkiWaves.map(([e, t, n]) => (
            <path
              d={r.outline}
              className="lirki-ray"
              pathLength={100}
              strokeWidth={n}
              style={{
                '--lirki-length': e + `px`,
                '--lirki-intensity': t,
              }}
              key={e}
            />
          ))}
      </g>
      <g transform={r.spark} fill="var(--lirki-spark)">
        <path
          className="lirki-star"
          d="M-.61-9.53Q0-10.74.61-9.53C2.18-3.85 3.85-2.18 9.53-.61Q10.74 0 9.53.61C3.85 2.18 2.18 3.85 .61 9.53Q0 10.74-.61 9.53C-2.18 3.85-3.85 2.18-9.53.61Q-10.74 0-9.53-.61C-3.85-2.18-2.18-3.85-.61-9.53Z"
        />
      </g>
    </svg>
  )
}
function ToggleGroup({
  className: e,
  variant: t,
  size: n,
  spacing: r = 2,
  orientation: i = `horizontal`,
  children: a,
  ...o
}) {
  return (
    <ToggleGroupPrimitive
      data-slot="toggle-group"
      data-variant={t}
      data-size={n}
      data-spacing={r}
      data-orientation={i}
      style={{
        '--gap': r,
      }}
      className={cn(
        `group/toggle-group flex w-fit flex-row items-center gap-[--spacing(var(--gap))] rounded-lg data-[size=sm]:rounded-[min(var(--radius-md),10px)] data-vertical:flex-col data-vertical:items-stretch`,
        e,
      )}
      {...o}
    >
      <ToggleGroupContext.Provider
        value={{
          variant: t,
          size: n,
          spacing: r,
          orientation: i,
        }}
      >
        {a}
      </ToggleGroupContext.Provider>
    </ToggleGroupPrimitive>
  )
}
function ToggleGroupItem({ className: e, children: t, variant: n = `default`, size: r = `default`, ...i }) {
  let a = React.useContext(ToggleGroupContext)
  return (
    <TogglePrimitive
      data-slot="toggle-group-item"
      data-variant={a.variant || n}
      data-size={a.size || r}
      data-spacing={a.spacing}
      className={cn(
        `shrink-0 group-data-[spacing=0]/toggle-group:rounded-none group-data-[spacing=0]/toggle-group:px-2 focus:z-10 focus-visible:z-10 group-data-[spacing=0]/toggle-group:has-data-[icon=inline-end]:pr-1.5 group-data-[spacing=0]/toggle-group:has-data-[icon=inline-start]:pl-1.5 group-data-horizontal/toggle-group:data-[spacing=0]:first:rounded-l-lg group-data-vertical/toggle-group:data-[spacing=0]:first:rounded-t-lg group-data-horizontal/toggle-group:data-[spacing=0]:last:rounded-r-lg group-data-vertical/toggle-group:data-[spacing=0]:last:rounded-b-lg group-data-horizontal/toggle-group:data-[spacing=0]:data-[variant=outline]:border-l-0 group-data-vertical/toggle-group:data-[spacing=0]:data-[variant=outline]:border-t-0 group-data-horizontal/toggle-group:data-[spacing=0]:data-[variant=outline]:first:border-l group-data-vertical/toggle-group:data-[spacing=0]:data-[variant=outline]:first:border-t`,
        toggleVariants({
          variant: a.variant || n,
          size: a.size || r,
        }),
        e,
      )}
      {...i}
    >
      {t}
    </TogglePrimitive>
  )
}
const lirkiAssistantPaths = {
  outline: `M10.83 4.17 A9 9 0 1 0 19.83 13.17`,
  letter: `translate(10.88 17.5) scale(.10119047619047619 -.10119047619047619) translate(-50.22 0)`,
  spark: `translate(18.59 5.48) scale(.468)`,
}
const lirkiButtonPaths = {
  outline: `M10.5 4.5 A9 9 0 1 0 19.5 13.5`,
  letter: `translate(10.5 18) scale(.10357142857142856 -.10357142857142856) translate(-50.22 0)`,
  spark: `translate(18.9 5.25) scale(.435)`,
}
const lirkiChatPaths = {
  outline: `M11 4.5H4.9A3 3 0 0 0 1.9 7.5V21.75Q1.9 22.72 2.8 22L5.48 19.83Q6.19 19.25 7.18 19.25H16.85A3 3 0 0 0 19.85 16.25V12.72`,
  letter: `translate(10.94 16.3) scale(.09738095238095237 -.09738095238095237) translate(-50.22 0)`,
  spark: `translate(18.59 5.18) scale(.45)`,
}
const lirkiWaves = [
  [34, 0.15, 2],
  [27, 0.24, 2],
  [21, 0.4, 2],
  [15, 0.56, 2],
  [10, 0.85, 2],
  [5, 1, 2.1],
  [0.2, 1, 2.68],
]
const toggleVariants = cva(
  `group/toggle inline-flex items-center justify-center gap-1 rounded-lg text-sm font-medium whitespace-nowrap transition-all outline-none hover:bg-muted hover:text-foreground focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-destructive/20 aria-pressed:bg-muted data-[state=on]:bg-muted dark:aria-invalid:ring-destructive/40 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4`,
  {
    variants: {
      variant: {
        default: `bg-transparent`,
        outline: `border border-input bg-transparent hover:bg-muted`,
      },
      size: {
        default: `h-8 min-w-8 px-2.5 has-data-[icon=inline-end]:pr-2 has-data-[icon=inline-start]:pl-2`,
        sm: `h-7 min-w-7 rounded-[min(var(--radius-md),12px)] px-2.5 text-[0.8rem] has-data-[icon=inline-end]:pr-1.5 has-data-[icon=inline-start]:pl-1.5 [&_svg:not([class*='size-'])]:size-3.5`,
        lg: `h-9 min-w-9 px-2.5 has-data-[icon=inline-end]:pr-2 has-data-[icon=inline-start]:pl-2`,
      },
    },
    defaultVariants: {
      variant: `default`,
      size: `default`,
    },
  },
)
const ToggleGroupContext = React.createContext({
  size: `default`,
  variant: `default`,
  spacing: 2,
  orientation: `horizontal`,
})
function ResponsiveOptions(e) {
  let t = React.useRef(null)
  let [n, r] = React.useState(false)
  React.useLayoutEffect(() => {
    let e = t.current
    let n = e?.parentElement
    if (!e || !n) return
    let i = () => {
      let t = [...e.querySelectorAll(`[data-slot="toggle-group-item"]`)]
      let i = t.map((e) => {
        let t = document.createRange()
        t.selectNodeContents(e)
        let n = getComputedStyle(e)
        return (
          t.getBoundingClientRect().width +
          parseFloat(n.paddingLeft) +
          parseFloat(n.paddingRight) +
          parseFloat(n.borderLeftWidth) +
          parseFloat(n.borderRightWidth)
        )
      })
      let a = parseFloat(getComputedStyle(e).columnGap) || 0
      r(i.reduce((e, t) => e + t, 0) + a * Math.max(0, t.length - 1) > n.clientWidth)
    }
    let a = new ResizeObserver(i)
    a.observe(n)
    for (let t of e.children) a.observe(t)
    i()
    let o = false
    document.fonts.ready.then(() => {
      if (!o) {
        i()
      }
    })
    return () => {
      o = true
      a.disconnect()
    }
  }, [e.children])
  return (
    <ToggleGroup
      {...e}
      className={cn(
        `w-full [&>[data-slot=toggle-group-item]]:flex-1`,
        n && `[&>[data-slot=toggle-group-item]]:w-full`,
        e.className,
      )}
      ref={t}
      orientation={n ? `vertical` : `horizontal`}
    />
  )
}
function Label({ className: e, ...t }) {
  return (
    <label
      data-slot="label"
      className={cn(
        `flex items-center gap-2 text-sm leading-none font-medium select-none group-data-[disabled=true]:pointer-events-none group-data-[disabled=true]:opacity-50 peer-disabled:cursor-not-allowed peer-disabled:opacity-50`,
        e,
      )}
      {...t}
    />
  )
}
function Separator({ className: e, orientation: t = `horizontal`, ...n }) {
  return (
    <SeparatorPrimitive
      data-slot="separator"
      orientation={t}
      className={cn(
        `shrink-0 bg-border data-horizontal:h-px data-horizontal:w-full data-vertical:w-px data-vertical:self-stretch`,
        e,
      )}
      {...n}
    />
  )
}
function FieldSet({ className: e, ...t }) {
  return (
    <fieldset
      data-slot="field-set"
      className={cn(
        `flex flex-col gap-4 has-[>[data-slot=checkbox-group]]:gap-3 has-[>[data-slot=radio-group]]:gap-3`,
        e,
      )}
      {...t}
    />
  )
}
function FieldLegend({ className: e, variant: t = `legend`, ...n }) {
  return (
    <legend
      data-slot="field-legend"
      data-variant={t}
      className={cn(`mb-1.5 font-medium data-[variant=label]:text-sm data-[variant=legend]:text-base`, e)}
      {...n}
    />
  )
}
function FieldGroup({ className: e, ...t }) {
  return (
    <div
      data-slot="field-group"
      className={cn(
        `group/field-group @container/field-group flex w-full flex-col gap-5 data-[slot=checkbox-group]:gap-3 *:data-[slot=field-group]:gap-4`,
        e,
      )}
      {...t}
    />
  )
}
function Field({ className: e, orientation: t = `vertical`, ...n }) {
  return (
    <div
      role="group"
      data-slot="field"
      data-orientation={t}
      className={cn(
        fieldVariants({
          orientation: t,
        }),
        e,
      )}
      {...n}
    />
  )
}
function FieldContent({ className: e, ...t }) {
  return (
    <div
      data-slot="field-content"
      className={cn(`group/field-content flex flex-1 flex-col gap-0.5 leading-snug`, e)}
      {...t}
    />
  )
}
function FieldLabel({ className: e, ...t }) {
  return (
    <Label
      data-slot="field-label"
      className={cn(
        `group/field-label peer/field-label flex w-fit gap-2 leading-snug group-data-[disabled=true]/field:opacity-50 has-data-checked:border-primary/30 has-data-checked:bg-primary/5 has-[>[data-slot=field]]:rounded-lg has-[>[data-slot=field]]:border has-[>[data-slot=field]]:not-has-[:disabled,[data-disabled]]:hover:bg-muted/50 has-[>[data-slot=field]]:has-[:focus-visible]:border-ring has-[>[data-slot=field]]:has-[:focus-visible]:ring-3 has-[>[data-slot=field]]:has-[:focus-visible]:ring-ring/50 *:data-[slot=field]:p-2.5 dark:has-data-checked:border-primary/20 dark:has-data-checked:bg-primary/10`,
        `has-[>[data-slot=field]]:w-full has-[>[data-slot=field]]:flex-col`,
        e,
      )}
      {...t}
    />
  )
}
function FieldTitle({ className: e, ...t }) {
  return (
    <div
      data-slot="field-label"
      className={cn(
        `flex w-fit items-center gap-2 text-sm font-medium group-data-[disabled=true]/field:opacity-50`,
        e,
      )}
      {...t}
    />
  )
}
function FieldDescription({ className: e, ...t }) {
  return (
    <p
      data-slot="field-description"
      className={cn(
        `text-left text-sm leading-normal font-normal text-muted-foreground group-has-data-horizontal/field:text-balance [[data-variant=legend]+&]:-mt-1.5`,
        `last:mt-0 nth-last-2:-mt-1`,
        `[&>a]:underline [&>a]:underline-offset-4 [&>a:hover]:text-primary`,
        e,
      )}
      {...t}
    />
  )
}
function FieldError({ className: e, children: t, errors: n, ...r }) {
  let i = React.useMemo(() => {
    if (t) return t
    if (!n?.length) return null
    let e = [...new Map(n.map((e) => [e?.message, e])).values()]
    return e?.length == 1 ? (
      e[0]?.message
    ) : (
      <ul className="ml-4 flex list-disc flex-col gap-1">
        {e.map((e, t) => e?.message && <li key={t}>{e.message}</li>)}
      </ul>
    )
  }, [t, n])
  return i ? (
    <div
      role="alert"
      data-slot="field-error"
      className={cn(`text-sm font-normal text-destructive`, e)}
      {...r}
    >
      {i}
    </div>
  ) : null
}
const fieldVariants = cva(`group/field flex w-full gap-2 data-[invalid=true]:text-destructive`, {
  variants: {
    orientation: {
      vertical: `flex-col *:w-full [&>.sr-only]:w-px`,
      horizontal: `flex-row items-center has-[>[data-slot=field-content]]:items-start *:data-[slot=field-label]:flex-auto has-[>[data-slot=field-content]]:[&>[role=checkbox],[role=radio]]:mt-px`,
      responsive: `flex-col *:w-full @md/field-group:flex-row @md/field-group:items-center @md/field-group:*:w-auto @md/field-group:has-[>[data-slot=field-content]]:items-start @md/field-group:*:data-[slot=field-label]:flex-auto [&>.sr-only]:w-px @md/field-group:has-[>[data-slot=field-content]]:[&>[role=checkbox],[role=radio]]:mt-px`,
    },
  },
  defaultVariants: {
    orientation: `vertical`,
  },
})
function measureChildren(e) {
  let t = getComputedStyle(e)
  let n = [...e.children].filter((e) => {
    let t = getComputedStyle(e)
    return t.display !== `none` && t.position !== `absolute` && t.position !== `fixed`
  })
  return Math.ceil(
    n.reduce((e, t) => e + t.getBoundingClientRect().height, 0) +
      parseFloat(t.paddingTop) +
      parseFloat(t.paddingBottom) +
      (parseFloat(t.rowGap) || 0) * Math.max(0, n.length - 1),
  )
}
function ResponsiveField({ variant: e, children: t }) {
  let n = React.useRef(null)
  React.useLayoutEffect(() => {
    let t = n.current
    if (!t || e === `detail`) return
    let r = t.closest(`.equipment-grid`) ?? t
    let i = 0
    let a = () => {
      let e =
        r === t
          ? [t]
          : [...r.querySelectorAll(`.node-control-grid`)].filter((e) => e.getBoundingClientRect().width > 0)
      let n = e.flatMap((e) =>
        [...e.children].filter((e) => e instanceof HTMLElement && e.matches(`.module-card`)),
      )
      if (!n.length) return
      let i = n.flatMap((e) => [...e.querySelectorAll(`[data-control-slot="heading"]`)])
      let a = Math.max(0, ...i.flatMap((e) => [...e.children].map((e) => e.getBoundingClientRect().height)))
      let o = n.map((e) => {
        let t = e.querySelector(`[data-control-slot="editor"]`)
        let n = e.querySelector(`[data-control-slot="feedback"]`)
        return {
          card: e,
          editor: t ? measureChildren(t) : 0,
          feedback: n ? measureChildren(n) : 0,
        }
      })
      let s = Math.max(0, ...o.map((e) => e.editor + e.feedback))
      for (let e of o) {
        e.card.style.setProperty(`--control-heading-height`, `${a}px`)
        e.card.style.setProperty(`--control-feedback-height`, `${Math.max(e.feedback, s - e.editor)}px`)
      }
      let c = Math.max(...n.map(measureChildren))
      for (let t of e) t.style.setProperty(`--control-card-height`, `${c}px`)
    }
    let o = () => {
      cancelAnimationFrame(i)
      i = requestAnimationFrame(a)
    }
    let s = new ResizeObserver(o)
    let c = () => {
      s.disconnect()
      s.observe(r)
      for (let e of r.querySelectorAll(
        `.node-control-grid [data-control-slot], .node-control-grid [data-slot="card-content"]`,
      )) {
        s.observe(e)
        for (let t of e.children) s.observe(t)
      }
      o()
    }
    let l = new MutationObserver(c)
    l.observe(r, {
      childList: true,
      subtree: true,
      characterData: true,
    })
    c()
    a()
    return () => {
      cancelAnimationFrame(i)
      s.disconnect()
      l.disconnect()
    }
  }, [e, t])
  return (
    <FieldGroup
      ref={n}
      className={
        e === `detail` ? `node-control-detail gap-4` : `module-grid node-control-grid grid gap-(--layout-gap)`
      }
    >
      {t}
    </FieldGroup>
  )
}
function WorkspaceInput({ className: e, type: t, controlSize: n = `default`, ...r }) {
  return (
    <InputPrimitive
      type={t}
      data-slot="input"
      data-control-size={n}
      className={cn(
        `data-[control-size=comfortable]:h-(--control-height-comfortable)`,
        `h-8 w-full min-w-0 rounded-lg border border-input bg-transparent px-2.5 py-1 text-base transition-colors outline-none file:inline-flex file:h-6 file:border-0 file:bg-transparent file:text-sm file:font-medium file:text-foreground placeholder:text-muted-foreground aria-invalid:placeholder:text-destructive focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:cursor-not-allowed disabled:bg-input/50 disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 md:text-sm dark:bg-input/30 dark:disabled:bg-input/80 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40`,
        e,
      )}
      {...r}
    />
  )
}
function Textarea({ className: e, ...t }) {
  return (
    <textarea
      data-slot="textarea"
      className={cn(
        `flex field-sizing-content min-h-16 w-full rounded-lg border border-input bg-transparent px-2.5 py-2 text-base transition-colors outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:bg-input/50 disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 md:text-sm dark:bg-input/30 dark:disabled:bg-input/80 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40`,
        e,
      )}
      {...t}
    />
  )
}
function InputGroup({ className: e, controlSize: t = `default`, ...n }) {
  return (
    <div
      data-slot="input-group"
      data-control-size={t}
      role="group"
      className={cn(
        `data-[control-size=comfortable]:h-(--control-height-comfortable)`,
        `group/input-group relative flex h-8 w-full min-w-0 items-center rounded-lg border border-input transition-colors outline-none in-data-[slot=combobox-content]:focus-within:border-inherit in-data-[slot=combobox-content]:focus-within:ring-0 has-disabled:bg-input/50 has-disabled:opacity-50 has-[[data-slot=input-group-control]:focus-visible]:border-ring has-[[data-slot=input-group-control]:focus-visible]:ring-3 has-[[data-slot=input-group-control]:focus-visible]:ring-ring/50 has-[[data-slot][aria-invalid=true]]:border-destructive has-[[data-slot][aria-invalid=true]]:ring-3 has-[[data-slot][aria-invalid=true]]:ring-destructive/20 has-[>[data-align=block-end]]:h-auto has-[>[data-align=block-end]]:flex-col has-[>[data-align=block-start]]:h-auto has-[>[data-align=block-start]]:flex-col has-[>textarea]:h-auto dark:bg-input/30 dark:has-disabled:bg-input/80 dark:has-[[data-slot][aria-invalid=true]]:ring-destructive/40 has-[>[data-align=block-end]]:[&>input]:pt-3 has-[>[data-align=block-start]]:[&>input]:pb-3 has-[>[data-align=inline-end]]:[&>input]:pr-1.5 has-[>[data-align=inline-start]]:[&>input]:pl-1.5`,
        e,
      )}
      {...n}
    />
  )
}
function InputGroupAddon({ className: e, align: t = `inline-start`, ...n }) {
  return (
    <div
      role="group"
      data-slot="input-group-addon"
      data-align={t}
      className={cn(
        inputAddonVariants({
          align: t,
        }),
        e,
      )}
      onClick={(e) => {
        if (!e.target.closest(`button`)) {
          e.currentTarget.parentElement?.querySelector(`input`)?.focus()
        }
      }}
      {...n}
    />
  )
}
function InputGroupButton({ className: e, type: t = `button`, variant: n = `ghost`, size: r = `xs`, ...i }) {
  return (
    <WorkspaceButton
      type={t}
      data-size={r}
      variant={n}
      className={cn(
        inputButtonVariants({
          size: r,
        }),
        e,
      )}
      {...i}
    />
  )
}
function InputGroupControl({ className: e, ...t }) {
  return (
    <WorkspaceInput
      data-slot="input-group-control"
      className={cn(
        `group-data-[control-size=comfortable]/input-group:h-full`,
        `flex-1 rounded-none border-0 bg-transparent shadow-none ring-0 focus-visible:ring-0 disabled:bg-transparent aria-invalid:ring-0 dark:bg-transparent dark:disabled:bg-transparent`,
        e,
      )}
      {...t}
    />
  )
}
function NumberField({
  value: e,
  onValueChange: t,
  min: n,
  max: r,
  step: i,
  prefix: a,
  suffix: o,
  suffixPlacement: s = `inline`,
  containerRef: c,
  disabled: l,
  readOnly: u,
  className: d,
  onKeyDown: f,
  ...p
}) {
  let m = parseNumber(e)
  let h = l || u
  let g = r !== void 0 && m !== null && m >= r
  let _ = n !== void 0 && m !== null && m <= n
  let v = s === `below`
  let y = (a) => {
    if (!h) {
      t(stepValue(e, a, i, n, r))
    }
  }
  return (
    <div
      ref={c}
      data-slot="number-input"
      data-disabled={l || void 0}
      data-unit-layout={v ? `block` : `inline`}
      className={cn(
        `flex w-full min-w-0 items-center rounded-lg border border-input transition-colors has-[input:disabled]:opacity-50 has-[input:disabled]:bg-input/50 has-[[data-slot=input-group-control]:focus-visible]:border-ring has-[[data-slot=input-group-control]:focus-visible]:ring-3 has-[[data-slot=input-group-control]:focus-visible]:ring-ring/50 has-[[aria-invalid=true]]:border-destructive has-[[aria-invalid=true]]:ring-3 has-[[aria-invalid=true]]:ring-destructive/20`,
        v ? `flex-wrap` : `h-8`,
      )}
    >
      {a && (
        <span
          data-slot="number-input-prefix"
          aria-hidden="true"
          className="shrink-0 ps-2.5 text-sm whitespace-nowrap text-muted-foreground select-none"
        >
          {a}
        </span>
      )}
      <InputGroupControl
        {...p}
        type="text"
        inputMode="decimal"
        autoComplete="off"
        role="spinbutton"
        aria-valuenow={m ?? void 0}
        aria-valuetext={m === null ? void 0 : (p[`aria-valuetext`] ?? [a, e, o].filter(Boolean).join(` `))}
        aria-valuemin={n}
        aria-valuemax={r}
        disabled={l}
        readOnly={u}
        value={e}
        onChange={(e) => t(e.currentTarget.value.replace(`,`, `.`))}
        onKeyDown={(e) => {
          f?.(e)
          if (!(e.defaultPrevented || h) && (e.key === `ArrowUp` || e.key === `ArrowDown`)) {
            e.preventDefault()
            y(e.key === `ArrowUp` ? 1 : -1)
          }
        }}
        className={cn(`min-w-0 flex-1 tabular-nums`, v ? `h-8` : `h-full`, d)}
      />
      {o && (
        <span
          data-slot="number-input-suffix"
          aria-hidden="true"
          className={cn(
            `text-sm text-muted-foreground select-none`,
            v
              ? `order-last basis-full px-2.5 py-1.5 whitespace-normal wrap-anywhere`
              : `shrink-0 pe-2.5 whitespace-nowrap`,
          )}
        >
          {o}
        </span>
      )}
      <div
        data-slot="number-input-controls"
        className={cn(
          `flex w-5 shrink-0 flex-col justify-center self-stretch border-s border-input`,
          v ? `h-8` : `h-full`,
        )}
      >
        <NumberInputStepper label={messages.network.increaseNumber} disabled={h || g} onClick={() => y(1)}>
          <ChevronUpIcon className="size-3" />
        </NumberInputStepper>
        <NumberInputStepper label={messages.network.decreaseNumber} disabled={h || _} onClick={() => y(-1)}>
          <ChevronDownIcon className="size-3" />
        </NumberInputStepper>
      </div>
    </div>
  )
}
function NumberInputStepper({ label: e, ...t }) {
  return (
    <button
      type="button"
      tabIndex={-1}
      aria-label={e}
      data-slot="number-input-stepper"
      onMouseDown={(e) => e.preventDefault()}
      className="flex h-1/2 w-5 items-center justify-center text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-40"
      {...t}
    />
  )
}
const inputAddonVariants = cva(
  `flex h-auto cursor-text items-center justify-center gap-2 py-1.5 text-sm font-medium text-muted-foreground select-none group-data-[disabled=true]/input-group:opacity-50 [&>kbd]:rounded-[calc(var(--radius)-5px)] [&>svg:not([class*='size-'])]:size-4`,
  {
    variants: {
      align: {
        'inline-start': `order-first pl-2 has-[>button]:ml-[-0.3rem] has-[>kbd]:ml-[-0.15rem]`,
        'inline-end': `order-last pr-2 has-[>button]:mr-[-0.3rem] has-[>kbd]:mr-[-0.15rem]`,
        'block-start': `order-first w-full justify-start px-2.5 pt-2 group-has-[>input]/input-group:pt-2 [.border-b]:pb-2`,
        'block-end': `order-last w-full justify-start px-2.5 pb-2 group-has-[>input]/input-group:pb-2 [.border-t]:pt-2`,
      },
    },
    defaultVariants: {
      align: `inline-start`,
    },
  },
)
const inputButtonVariants = cva(`flex items-center gap-2 text-sm shadow-none`, {
  variants: {
    size: {
      xs: `h-6 gap-1 rounded-[calc(var(--radius)-3px)] px-1.5 [&>svg:not([class*='size-'])]:size-3.5`,
      sm: ``,
      'icon-xs': `size-6 rounded-[calc(var(--radius)-3px)] p-0 has-[>svg]:p-0`,
      'icon-sm': `size-8 p-0 has-[>svg]:p-0`,
    },
  },
  defaultVariants: {
    size: `xs`,
  },
})
function NumberFieldWithUnit({ unit: e, ...t }) {
  let n = unitParts(``, e)
  let r = n.prefix.trimEnd()
  let i = n.suffix.replace(/^\u00a0/, ``)
  let a = React.useRef(null)
  let [o, s] = React.useState(false)
  React.useLayoutEffect(() => {
    let e = a.current
    let n = e?.querySelector(`[data-slot="number-input-suffix"]`)
    if (!e || !n) return
    let r = document.createElement(`canvas`).getContext(`2d`)
    let o = () => {
      if (!r) return
      let a = getComputedStyle(n)
      r.font = `${a.fontWeight} ${a.fontSize} ${a.fontFamily}`
      let o = e.querySelector(`input`)
      let c = o ? getComputedStyle(o) : a
      let l = parseFloat(c.paddingLeft) + parseFloat(c.paddingRight)
      let u = parseFloat(a.paddingInlineEnd)
      let d = e.querySelector(`[data-slot=number-input-prefix]`)?.offsetWidth ?? 0
      let f = r.measureText(i).width + (u || 0)
      r.font = `${c.fontWeight} ${c.fontSize} ${c.fontFamily}`
      let p =
        Math.max(...roundValue(t.value, t.min, t.max, t.step).map((e) => r.measureText(e).width)) + (l || 0)
      let m = e.querySelector(`[data-slot=number-input-controls]`)?.offsetWidth ?? 20
      s(d + f + p + m + 2 > e.clientWidth)
    }
    let c = new ResizeObserver(o)
    c.observe(e)
    o()
    let l = false
    document.fonts.ready.then(() => {
      if (!l) {
        o()
      }
    })
    return () => {
      l = true
      c.disconnect()
    }
  }, [r, i, t.value, t.min, t.max, t.step])
  return (
    <NumberField
      {...t}
      containerRef={a}
      aria-valuetext={formattedValue(t.value, e)}
      prefix={r}
      suffix={i}
      suffixPlacement={i && o ? `below` : `inline`}
    />
  )
}
export {
  CardAction,
  CardDescription,
  CardFooter,
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  Field,
  FieldContent,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldNotice,
  FieldSet,
  FieldTitle,
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupControl,
  Label,
  LirkiMark,
  NoticeLabel,
  NumberField,
  NumberFieldWithUnit,
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverTitle,
  PopoverTrigger,
  ProtocolIndicator,
  ResponsiveField,
  ResponsiveOptions,
  Separator,
  Textarea,
  Toaster,
  ToggleGroup,
  ToggleGroupItem,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
  WorkspaceButton,
  WorkspaceCard,
  WorkspaceCardContent,
  WorkspaceCardHeader,
  WorkspaceCardTitle,
  WorkspaceInput,
  WorkspaceTooltip,
}
