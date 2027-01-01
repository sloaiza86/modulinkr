import { Dialog as DialogPrimitive } from '@base-ui/react/dialog'
import { AlertDialog as AlertDialogPrimitive } from '@base-ui/react/alert-dialog'
import { Switch as SwitchPrimitive } from '@base-ui/react/switch'
import { mergeProps } from '@base-ui/react/merge-props'
import { useRender } from '@base-ui/react/use-render'
import { cn } from 'cn'
import { cva } from 'class-variance-authority'
import {
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverTitle,
  PopoverTrigger,
  Separator,
  TooltipContent,
  TooltipTrigger,
  WorkspaceButton,
  WorkspaceTooltip,
} from './controls.jsx'
import { messages } from './formatting.js'
import { activityPresentation } from '@/lib/activity-presentation'
function ControlHelp({ issue: e, label: t, description: n }) {
  if (!e) return null
  let r =
    n ??
    (e === `unverified`
      ? messages.network.pendingReading
      : e === `rejected`
        ? messages.network.rejectedState
        : messages.network.nodeDetail.activityStates[e])
  let i = messages.network.controlNotice.replace(`{control}`, t).replace(`{status}`, r)
  let Element = activityPresentation[e].icon
  return (
    <span data-control-notice className="inline-flex h-lh shrink-0 items-center">
      <Popover>
        <WorkspaceTooltip>
          <TooltipTrigger
            render={
              <PopoverTrigger render={<WorkspaceButton variant="ghost" size="icon-sm" aria-label={i} />} />
            }
          >
            <Element />
          </TooltipTrigger>
          <TooltipContent>{r}</TooltipContent>
        </WorkspaceTooltip>
        <PopoverContent side="top" className="w-64">
          <PopoverTitle>{t}</PopoverTitle>
          <PopoverDescription>{r}</PopoverDescription>
        </PopoverContent>
      </Popover>
    </span>
  )
}
function WorkspaceAlertDialog({ ...e }) {
  return <AlertDialogPrimitive.Root data-slot="alert-dialog" {...e} />
}
function WorkspaceAlertDialogTrigger({ ...e }) {
  return <AlertDialogPrimitive.Trigger data-slot="alert-dialog-trigger" {...e} />
}
function AlertDialogPortal({ ...e }) {
  return <DialogPrimitive.Portal data-slot="alert-dialog-portal" {...e} />
}
function AlertDialogOverlay({ className: e, ...t }) {
  return (
    <DialogPrimitive.Backdrop
      data-slot="alert-dialog-overlay"
      className={cn(
        `fixed inset-0 isolate z-50 bg-black/10 duration-100 supports-backdrop-filter:backdrop-blur-xs data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0`,
        e,
      )}
      {...t}
    />
  )
}
function WorkspaceAlertDialogContent({ className: e, size: t = `default`, forceBackdrop: n = false, ...r }) {
  return (
    <AlertDialogPortal>
      <AlertDialogOverlay forceRender={n} />
      <DialogPrimitive.Popup
        data-slot="alert-dialog-content"
        data-size={t}
        className={cn(alertDialogClasses, e)}
        {...r}
      />
    </AlertDialogPortal>
  )
}
function WorkspaceAlertDialogHeader({ className: e, ...t }) {
  return (
    <div
      data-slot="alert-dialog-header"
      className={cn(
        `grid grid-rows-[auto_1fr] place-items-center gap-1.5 text-center has-data-[slot=alert-dialog-media]:grid-rows-[auto_auto_1fr] has-data-[slot=alert-dialog-media]:gap-x-4 sm:group-data-[size=default]/alert-dialog-content:place-items-start sm:group-data-[size=default]/alert-dialog-content:text-left sm:group-data-[size=default]/alert-dialog-content:has-data-[slot=alert-dialog-media]:grid-rows-[auto_1fr]`,
        e,
      )}
      {...t}
    />
  )
}
function WorkspaceAlertDialogFooter({ className: e, ...t }) {
  return (
    <div
      data-slot="alert-dialog-footer"
      className={cn(
        `-mx-4 -mb-4 flex flex-col-reverse gap-2 rounded-b-xl border-t bg-muted/50 p-4 group-data-[size=sm]/alert-dialog-content:grid group-data-[size=sm]/alert-dialog-content:grid-cols-2 sm:flex-row sm:justify-end`,
        e,
      )}
      {...t}
    />
  )
}
function WorkspaceAlertDialogTitle({ className: e, ...t }) {
  return (
    <DialogPrimitive.Title
      data-slot="alert-dialog-title"
      className={cn(
        `font-heading text-base font-medium sm:group-data-[size=default]/alert-dialog-content:group-has-data-[slot=alert-dialog-media]/alert-dialog-content:col-start-2`,
        e,
      )}
      {...t}
    />
  )
}
function WorkspaceAlertDialogDescription({ className: e, ...t }) {
  return (
    <DialogPrimitive.Description
      data-slot="alert-dialog-description"
      className={cn(
        `text-sm text-balance text-muted-foreground md:text-pretty *:[a]:underline *:[a]:underline-offset-3 *:[a]:hover:text-foreground`,
        e,
      )}
      {...t}
    />
  )
}
function WorkspaceAlertDialogAction({ className: e, ...t }) {
  return <WorkspaceButton data-slot="alert-dialog-action" className={cn(e)} {...t} />
}
function WorkspaceAlertDialogCancel({ className: e, variant: t = `outline`, size: n = `default`, ...r }) {
  return (
    <DialogPrimitive.Close
      data-slot="alert-dialog-cancel"
      className={cn(e)}
      render={<WorkspaceButton variant={t} size={n} />}
      {...r}
    />
  )
}
const alertDialogClasses = `group/alert-dialog-content fixed top-1/2 left-1/2 z-50 grid w-full -translate-x-1/2 -translate-y-1/2 gap-4 rounded-xl bg-popover p-4 text-popover-foreground ring-1 ring-foreground/10 duration-100 outline-none data-[size=default]:max-w-xs data-[size=sm]:max-w-xs data-[size=default]:sm:max-w-sm data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95 motion-reduce:data-open:zoom-in-100 motion-reduce:data-closed:zoom-out-100`
function Switch({ className: e, size: t = `default`, ...n }) {
  return (
    <SwitchPrimitive.Root
      data-slot="switch"
      data-size={t}
      className={cn(
        `peer group/switch relative inline-flex shrink-0 items-center rounded-full border border-transparent transition-all outline-none group-has-[:focus-visible]/field-label:border-transparent group-has-[:focus-visible]/field-label:ring-0 after:absolute after:-inset-x-3 after:-inset-y-2 focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 data-[size=default]:h-[18.4px] data-[size=default]:w-[32px] data-[size=sm]:h-[14px] data-[size=sm]:w-[24px] dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40 data-checked:bg-primary data-unchecked:bg-input dark:data-unchecked:bg-input/80 data-disabled:cursor-not-allowed data-disabled:opacity-50`,
        e,
      )}
      {...n}
    >
      <SwitchPrimitive.Thumb
        data-slot="switch-thumb"
        className="pointer-events-none block rounded-full bg-background ring-0 transition-transform group-data-[size=default]/switch:size-4 group-data-[size=sm]/switch:size-3 group-data-[size=default]/switch:data-checked:translate-x-[calc(100%-2px)] group-data-[size=sm]/switch:data-checked:translate-x-[calc(100%-2px)] dark:data-checked:bg-primary-foreground group-data-[size=default]/switch:data-unchecked:translate-x-0 group-data-[size=sm]/switch:data-unchecked:translate-x-0 dark:data-unchecked:bg-foreground"
      />
    </SwitchPrimitive.Root>
  )
}
function WorkspaceItemGroup({ className: e, ...t }) {
  return (
    <div
      role="list"
      data-slot="item-group"
      className={cn(
        `group/item-group flex w-full flex-col gap-4 has-data-[size=sm]:gap-2.5 has-data-[size=xs]:gap-2`,
        e,
      )}
      {...t}
    />
  )
}
function ItemSeparator({ className: e, ...t }) {
  return <Separator data-slot="item-separator" orientation="horizontal" className={cn(`my-2`, e)} {...t} />
}
function Item({ className: e, variant: t = `default`, size: n = `default`, render: r, ...i }) {
  return useRender({
    defaultTagName: `div`,
    props: mergeProps(
      {
        className: cn(
          itemVariants({
            variant: t,
            size: n,
            className: e,
          }),
        ),
      },
      i,
    ),
    render: r,
    state: {
      slot: `item`,
      variant: t,
      size: n,
    },
  })
}
function ItemMedia({ className: e, variant: t = `default`, ...n }) {
  return (
    <div
      data-slot="item-media"
      data-variant={t}
      className={cn(
        itemMediaVariants({
          variant: t,
          className: e,
        }),
      )}
      {...n}
    />
  )
}
function ItemContent({ className: e, ...t }) {
  return (
    <div
      data-slot="item-content"
      className={cn(
        `flex flex-1 flex-col gap-1 group-data-[size=xs]/item:gap-0 [&+[data-slot=item-content]]:flex-none`,
        e,
      )}
      {...t}
    />
  )
}
function ItemTitle({ className: e, ...t }) {
  return (
    <div
      data-slot="item-title"
      className={cn(
        `line-clamp-1 flex w-fit items-center gap-2 text-sm leading-snug font-medium underline-offset-4`,
        e,
      )}
      {...t}
    />
  )
}
function ItemDescription({ className: e, ...t }) {
  return (
    <p
      data-slot="item-description"
      className={cn(
        `line-clamp-2 text-left text-sm leading-normal font-normal text-muted-foreground group-data-[size=xs]/item:text-xs [&>a]:underline [&>a]:underline-offset-4 [&>a:hover]:text-primary`,
        e,
      )}
      {...t}
    />
  )
}
function ItemActions({ className: e, ...t }) {
  return <div data-slot="item-actions" className={cn(`flex items-center gap-2`, e)} {...t} />
}
function Empty({ className: e, ...t }) {
  return (
    <div
      data-slot="empty"
      className={cn(
        `flex w-full min-w-0 flex-1 flex-col items-center justify-center gap-4 rounded-xl border-dashed p-6 text-center text-balance`,
        e,
      )}
      {...t}
    />
  )
}
function EmptyHeader({ className: e, ...t }) {
  return (
    <div data-slot="empty-header" className={cn(`flex max-w-sm flex-col items-center gap-2`, e)} {...t} />
  )
}
function EmptyTitle({ className: e, ...t }) {
  return (
    <div
      data-slot="empty-title"
      className={cn(`font-heading text-sm font-medium tracking-tight`, e)}
      {...t}
    />
  )
}
function EmptyDescription({ className: e, ...t }) {
  return (
    <div
      data-slot="empty-description"
      className={cn(
        `text-sm/relaxed text-muted-foreground [&>a]:underline [&>a]:underline-offset-4 [&>a:hover]:text-primary`,
        e,
      )}
      {...t}
    />
  )
}
function Alert({ className: e, variant: t, ...n }) {
  return (
    <div
      data-slot="alert"
      role="alert"
      className={cn(
        alertVariants({
          variant: t,
        }),
        e,
      )}
      {...n}
    />
  )
}
function AlertTitle({ className: e, ...t }) {
  return (
    <div
      data-slot="alert-title"
      className={cn(
        `font-medium group-has-[>svg]/alert:col-start-2 [&_a]:underline [&_a]:underline-offset-3 [&_a]:hover:text-foreground`,
        e,
      )}
      {...t}
    />
  )
}
function AlertDescription({ className: e, ...t }) {
  return (
    <div
      data-slot="alert-description"
      className={cn(
        `text-sm text-balance text-muted-foreground md:text-pretty [&_a]:underline [&_a]:underline-offset-3 [&_a]:hover:text-foreground [&_p:not(:last-child)]:mb-4`,
        e,
      )}
      {...t}
    />
  )
}
function AlertAction({ className: e, ...t }) {
  return (
    <div
      data-slot="alert-action"
      className={cn(
        `mt-1.5 flex justify-self-start text-foreground group-has-[>svg]/alert:col-start-2 @md/alert:mt-0 @md/alert:row-start-1 @md/alert:self-center @md/alert:col-start-2 @md/alert:group-has-[>svg]/alert:col-start-3 @md/alert:group-has-data-[slot=alert-description]/alert:row-end-3`,
        e,
      )}
      {...t}
    />
  )
}
const itemVariants = cva(
  `group/item flex w-full flex-wrap items-center rounded-lg border text-sm transition-colors duration-100 outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 [a]:transition-colors [a]:hover:bg-muted`,
  {
    variants: {
      variant: {
        default: `border-transparent`,
        outline: `border-border`,
        muted: `border-transparent bg-muted/50`,
      },
      size: {
        default: `gap-2.5 px-3 py-2.5`,
        sm: `gap-2.5 px-3 py-2.5`,
        xs: `gap-2 px-2.5 py-2 in-data-[slot=dropdown-menu-content]:p-0`,
      },
    },
    defaultVariants: {
      variant: `default`,
      size: `default`,
    },
  },
)
const itemMediaVariants = cva(
  `flex shrink-0 items-center justify-center gap-2 group-has-data-[slot=item-description]/item:translate-y-0.5 group-has-data-[slot=item-description]/item:self-start [&_svg]:pointer-events-none`,
  {
    variants: {
      variant: {
        default: `bg-transparent`,
        icon: `[&_svg:not([class*='size-'])]:size-4`,
        image: `size-10 overflow-hidden rounded-sm group-data-[size=sm]/item:size-8 group-data-[size=xs]/item:size-6 [&_img]:size-full [&_img]:object-cover`,
      },
    },
    defaultVariants: {
      variant: `default`,
    },
  },
)
const alertVariants = cva(
  `group/alert relative grid w-full gap-0.5 rounded-lg border px-2.5 py-2 text-left text-sm has-data-[slot=alert-action]:@container/alert has-[>svg]:grid-cols-[auto_1fr] has-[>svg]:gap-x-2 *:[svg]:row-span-2 *:[svg]:translate-y-0.5 *:[svg]:text-current *:[svg:not([class*='size-'])]:size-4`,
  {
    variants: {
      variant: {
        default: `bg-card text-card-foreground`,
        destructive: `bg-card text-destructive *:data-[slot=alert-description]:text-destructive/90 *:[svg]:text-current`,
      },
    },
    defaultVariants: {
      variant: `default`,
    },
  },
)
function OverviewTooltip({ label: e, children: t, side: n = `top` }) {
  return (
    <WorkspaceTooltip>
      <TooltipTrigger render={t} />
      <TooltipContent side={n}>{e}</TooltipContent>
    </WorkspaceTooltip>
  )
}
export {
  Alert,
  AlertAction,
  AlertDescription,
  AlertTitle,
  ControlHelp,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemMedia,
  ItemSeparator,
  ItemTitle,
  OverviewTooltip,
  Switch,
  WorkspaceAlertDialog,
  WorkspaceAlertDialogAction,
  WorkspaceAlertDialogCancel,
  WorkspaceAlertDialogContent,
  WorkspaceAlertDialogDescription,
  WorkspaceAlertDialogFooter,
  WorkspaceAlertDialogHeader,
  WorkspaceAlertDialogTitle,
  WorkspaceAlertDialogTrigger,
  WorkspaceItemGroup,
}
