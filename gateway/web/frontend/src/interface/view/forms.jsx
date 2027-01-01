import { Accordion as AccordionPrimitive } from '@base-ui/react/accordion'
import { Select as SelectPrimitive } from '@base-ui/react/select'
import { Tabs as TabsPrimitive } from '@base-ui/react/tabs'
import { mergeProps } from '@base-ui/react/merge-props'
import { useRender } from '@base-ui/react/use-render'
import { Check as CheckIcon, ChevronDown as ChevronDownIcon, ChevronUp as ChevronUpIcon } from 'lucide-react'
import * as React from 'react'
import { cn } from 'cn'
import { cva } from 'class-variance-authority'
import { NoticeContext } from './context.js'
function AccordionTrigger({ className: e, children: t, ...n }) {
  return (
    <AccordionPrimitive.Header className="flex">
      <AccordionPrimitive.Trigger
        data-slot="accordion-trigger"
        className={cn(
          `group/accordion-trigger relative flex flex-1 items-start justify-between rounded-lg border border-transparent py-2.5 text-left text-sm font-medium transition-all outline-none hover:underline focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:after:border-ring aria-disabled:pointer-events-none aria-disabled:opacity-50 **:data-[slot=accordion-trigger-icon]:ml-auto **:data-[slot=accordion-trigger-icon]:size-4 **:data-[slot=accordion-trigger-icon]:text-muted-foreground`,
          e,
        )}
        {...n}
      >
        {t}
        <ChevronDownIcon
          data-slot="accordion-trigger-icon"
          className="pointer-events-none shrink-0 group-aria-expanded/accordion-trigger:hidden"
        />
        <ChevronUpIcon
          data-slot="accordion-trigger-icon"
          className="pointer-events-none hidden shrink-0 group-aria-expanded/accordion-trigger:inline"
        />
      </AccordionPrimitive.Trigger>
    </AccordionPrimitive.Header>
  )
}
function AccordionContent({ className: e, children: t, ...n }) {
  return (
    <AccordionPrimitive.Panel
      data-slot="accordion-content"
      className="overflow-hidden text-sm data-open:animate-accordion-down data-closed:animate-accordion-up"
      {...n}
    >
      <div
        className={cn(
          `h-(--accordion-panel-height) pt-0 pb-2.5 data-ending-style:h-0 data-starting-style:h-0 [&_a]:underline [&_a]:underline-offset-3 [&_a]:hover:text-foreground [&_p:not(:last-child)]:mb-4`,
          e,
        )}
      >
        {t}
      </div>
    </AccordionPrimitive.Panel>
  )
}
function SelectGroup({ className: e, ...t }) {
  return <SelectPrimitive.Group data-slot="select-group" className={cn(`scroll-my-1 p-1`, e)} {...t} />
}
function SelectValue({ className: e, ...t }) {
  return <SelectPrimitive.Value data-slot="select-value" className={cn(`flex flex-1 text-left`, e)} {...t} />
}
function SelectTrigger({ className: e, size: t = `default`, children: n, ...r }) {
  return (
    <SelectPrimitive.Trigger
      data-slot="select-trigger"
      data-size={t}
      className={cn(
        `data-[size=comfortable]:h-(--control-height-comfortable)`,
        `flex w-fit items-center justify-between gap-1.5 rounded-lg border border-input bg-transparent py-2 pr-2 pl-2.5 text-sm whitespace-nowrap transition-colors outline-none select-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 data-placeholder:text-muted-foreground data-[size=default]:h-8 data-[size=sm]:h-7 data-[size=sm]:rounded-[min(var(--radius-md),10px)] *:data-[slot=select-value]:line-clamp-1 *:data-[slot=select-value]:flex *:data-[slot=select-value]:items-center *:data-[slot=select-value]:gap-1.5 dark:bg-input/30 dark:hover:bg-input/50 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4`,
        e,
      )}
      {...r}
    >
      {n}
      <SelectPrimitive.Icon
        render={<ChevronDownIcon className="pointer-events-none size-4 text-muted-foreground" />}
      />
    </SelectPrimitive.Trigger>
  )
}
function SelectContent({
  className: e,
  children: t,
  side: n = `bottom`,
  sideOffset: r = 4,
  align: i = `center`,
  alignOffset: a = 0,
  alignItemWithTrigger: o = true,
  ...s
}) {
  if (React.useContext(NoticeContext)) {
    e = cn(e, 'anchored6 min-w-0')
    i = 'start'
    r = 6
    o = false
  }
  return (
    <SelectPrimitive.Portal>
      <SelectPrimitive.Positioner
        side={n}
        sideOffset={r}
        align={i}
        alignOffset={a}
        alignItemWithTrigger={o}
        className="isolate z-50"
      >
        <SelectPrimitive.Popup
          data-slot="select-content"
          data-align-trigger={o}
          className={cn(
            `relative isolate z-50 max-h-(--available-height) w-(--anchor-width) min-w-36 origin-(--transform-origin) overflow-x-hidden overflow-y-auto rounded-lg bg-popover text-popover-foreground shadow-md ring-1 ring-foreground/10 duration-100 data-[align-trigger=true]:animate-none data-[side=bottom]:slide-in-from-top-2 data-[side=inline-end]:slide-in-from-left-2 data-[side=inline-start]:slide-in-from-right-2 data-[side=left]:slide-in-from-right-2 data-[side=right]:slide-in-from-left-2 data-[side=top]:slide-in-from-bottom-2 data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95`,
            e,
          )}
          {...s}
        >
          <SelectScrollUpButton />
          <SelectPrimitive.List>{t}</SelectPrimitive.List>
          <SelectScrollDownButton />
        </SelectPrimitive.Popup>
      </SelectPrimitive.Positioner>
    </SelectPrimitive.Portal>
  )
}
function SelectItem({ className: e, children: t, ...n }) {
  return (
    <SelectPrimitive.Item
      data-slot="select-item"
      className={cn(
        `relative flex w-full cursor-default items-center gap-1.5 rounded-md py-1 pr-8 pl-1.5 text-sm outline-hidden select-none focus:bg-accent focus:text-accent-foreground not-data-[variant=destructive]:focus:**:text-accent-foreground data-disabled:pointer-events-none data-disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4 *:[span]:last:flex *:[span]:last:items-center *:[span]:last:gap-2`,
        e,
      )}
      {...n}
    >
      <SelectPrimitive.ItemText className="flex flex-1 shrink-0 gap-2 whitespace-nowrap">
        {t}
      </SelectPrimitive.ItemText>
      <SelectPrimitive.ItemIndicator
        render={
          <span className="pointer-events-none absolute right-2 flex size-4 items-center justify-center" />
        }
      >
        <CheckIcon className="pointer-events-none" />
      </SelectPrimitive.ItemIndicator>
    </SelectPrimitive.Item>
  )
}
function SelectScrollUpButton({ className: e, ...t }) {
  return (
    <SelectPrimitive.ScrollUpArrow
      data-slot="select-scroll-up-button"
      className={cn(
        `top-0 z-10 flex w-full cursor-default items-center justify-center bg-popover py-1 [&_svg:not([class*='size-'])]:size-4`,
        e,
      )}
      {...t}
    >
      <ChevronUpIcon />
    </SelectPrimitive.ScrollUpArrow>
  )
}
function SelectScrollDownButton({ className: e, ...t }) {
  return (
    <SelectPrimitive.ScrollDownArrow
      data-slot="select-scroll-down-button"
      className={cn(
        `bottom-0 z-10 flex w-full cursor-default items-center justify-center bg-popover py-1 [&_svg:not([class*='size-'])]:size-4`,
        e,
      )}
      {...t}
    >
      <ChevronDownIcon />
    </SelectPrimitive.ScrollDownArrow>
  )
}
const SelectRoot = SelectPrimitive.Root
function WorkspaceTabs({ className: e, orientation: t = `horizontal`, ...n }) {
  return (
    <TabsPrimitive.Root
      data-slot="tabs"
      data-orientation={t}
      className={cn(`group/tabs flex gap-2 data-horizontal:flex-col`, e)}
      {...n}
    />
  )
}
function WorkspaceTabsList({ className: e, variant: t = `default`, ...n }) {
  let r = React.useContext(NoticeContext)
  return (
    <TabsPrimitive.List
      data-slot="tabs-list"
      data-variant={t}
      className={cn(
        tabVariants({
          variant: t,
        }),
        e,
      )}
      {...n}
    >
      {n.children}
      {r && <TabsPrimitive.Indicator className="track31" />}
    </TabsPrimitive.List>
  )
}
function WorkspaceTabsTrigger({ className: e, ...t }) {
  return (
    <TabsPrimitive.Tab
      data-slot="tabs-trigger"
      className={cn(
        `relative inline-flex h-[calc(100%-1px)] flex-1 items-center justify-center gap-1.5 rounded-md border border-transparent px-1.5 py-0.5 text-sm font-medium whitespace-nowrap text-foreground/60 transition-all group-data-vertical/tabs:w-full group-data-vertical/tabs:justify-start hover:text-foreground focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-1 focus-visible:outline-ring disabled:pointer-events-none disabled:opacity-50 has-data-[icon=inline-end]:pr-1 has-data-[icon=inline-start]:pl-1 aria-disabled:pointer-events-none aria-disabled:opacity-50 dark:text-muted-foreground dark:hover:text-foreground group-data-[variant=default]/tabs-list:data-active:shadow-sm group-data-[variant=line]/tabs-list:data-active:shadow-none [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4`,
        `group-data-[variant=line]/tabs-list:bg-transparent group-data-[variant=line]/tabs-list:data-active:bg-transparent dark:group-data-[variant=line]/tabs-list:data-active:border-transparent dark:group-data-[variant=line]/tabs-list:data-active:bg-transparent`,
        `data-active:bg-background data-active:text-foreground dark:data-active:border-input dark:data-active:bg-input/30 dark:data-active:text-foreground`,
        `after:absolute after:bg-foreground after:opacity-0 after:transition-opacity group-data-horizontal/tabs:after:inset-x-0 group-data-horizontal/tabs:after:bottom-[-5px] group-data-horizontal/tabs:after:h-0.5 group-data-vertical/tabs:after:inset-y-0 group-data-vertical/tabs:after:-right-1 group-data-vertical/tabs:after:w-0.5 group-data-[variant=line]/tabs-list:data-active:after:opacity-100`,
        e,
      )}
      {...t}
    />
  )
}
function WorkspaceTabsContent({ className: e, ...t }) {
  return (
    <TabsPrimitive.Panel data-slot="tabs-content" className={cn(`flex-1 text-sm outline-none`, e)} {...t} />
  )
}
const tabVariants = cva(
  `group/tabs-list inline-flex w-fit items-center justify-center rounded-lg p-[3px] text-muted-foreground group-data-horizontal/tabs:h-8 group-data-vertical/tabs:h-fit group-data-vertical/tabs:flex-col data-[variant=line]:rounded-none`,
  {
    variants: {
      variant: {
        default: `bg-muted`,
        line: `gap-1 bg-transparent`,
      },
    },
    defaultVariants: {
      variant: `default`,
    },
  },
)
function WorkspaceBadge({ className: e, wrap: t = false, variant: n = `default`, render: r, ...i }) {
  return useRender({
    defaultTagName: `span`,
    props: mergeProps(
      {
        className: cn(
          badgeVariants({
            variant: n,
          }),
          t && `h-auto min-h-5 max-w-full py-px leading-4 wrap-anywhere whitespace-normal`,
          e,
        ),
      },
      i,
    ),
    render: r,
    state: {
      slot: `badge`,
      variant: n,
    },
  })
}
const badgeVariants = cva(
  `group/badge inline-flex h-5 w-fit shrink-0 items-center justify-center gap-1 overflow-hidden rounded-4xl border border-transparent px-2 py-0.5 text-xs font-medium whitespace-nowrap transition-all focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 has-data-[icon=inline-end]:pr-1.5 has-data-[icon=inline-start]:pl-1.5 aria-invalid:border-destructive aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40 [&>svg]:pointer-events-none [&>svg]:size-3!`,
  {
    variants: {
      variant: {
        default: `bg-primary text-primary-foreground [a]:hover:bg-primary/80`,
        secondary: `bg-secondary text-secondary-foreground [a]:hover:bg-secondary/80`,
        success: `bg-status-success/10 text-status-success`,
        warning: `bg-status-warning/10 text-status-warning`,
        destructive: `bg-destructive/10 text-destructive focus-visible:ring-destructive/20 dark:bg-destructive/20 dark:focus-visible:ring-destructive/40 [a]:hover:bg-destructive/20`,
        outline: `border-border text-foreground [a]:hover:bg-muted [a]:hover:text-muted-foreground`,
        ghost: `hover:bg-muted hover:text-muted-foreground dark:hover:bg-muted/50`,
        link: `text-primary underline-offset-4 hover:underline`,
      },
    },
    defaultVariants: {
      variant: `default`,
    },
  },
)
export {
  AccordionContent,
  AccordionTrigger,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  SelectRoot,
  WorkspaceBadge,
  WorkspaceTabs,
  WorkspaceTabsContent,
  WorkspaceTabsList,
  WorkspaceTabsTrigger,
}
