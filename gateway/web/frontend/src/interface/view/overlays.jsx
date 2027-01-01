import { Dialog as DialogPrimitive } from '@base-ui/react/dialog'
import { Menu as MenuPrimitive } from '@base-ui/react/menu'
import { Separator as SeparatorPrimitive } from '@base-ui/react/separator'
import { Search as SearchIcon, X as XIcon } from 'lucide-react'
import * as React from 'react'
import { cn } from 'cn'
import {
  Field,
  FieldLabel,
  InputGroup,
  InputGroupAddon,
  InputGroupControl,
  WorkspaceButton,
} from './controls.jsx'
import { messages } from './formatting.js'
function SheetTrigger({ ...e }) {
  return <DialogPrimitive.Trigger data-slot="sheet-trigger" {...e} />
}
function SheetClose({ ...e }) {
  return <DialogPrimitive.Close data-slot="sheet-close" {...e} />
}
function SheetPortal({ ...e }) {
  return <DialogPrimitive.Portal data-slot="sheet-portal" {...e} />
}
function SheetOverlay({ className: e, ...t }) {
  return (
    <DialogPrimitive.Backdrop
      data-slot="sheet-overlay"
      className={cn(
        `fixed inset-0 z-50 bg-black/10 transition-opacity duration-150 data-ending-style:opacity-0 data-starting-style:opacity-0 supports-backdrop-filter:backdrop-blur-xs`,
        e,
      )}
      {...t}
    />
  )
}
function SheetContent({
  className: e,
  children: t,
  side: n = `right`,
  showCloseButton: r = true,
  closeLabel: i = messages.common.close,
  ...a
}) {
  return (
    <SheetPortal>
      <SheetOverlay />
      <DialogPrimitive.Popup
        data-slot="sheet-content"
        data-side={n}
        className={cn(
          `fixed z-50 flex flex-col gap-4 bg-popover bg-clip-padding text-sm text-popover-foreground shadow-lg transition duration-200 ease-in-out data-ending-style:opacity-0 data-starting-style:opacity-0 data-[side=bottom]:inset-x-0 data-[side=bottom]:bottom-0 data-[side=bottom]:h-auto data-[side=bottom]:border-t data-[side=bottom]:data-ending-style:translate-y-[2.5rem] data-[side=bottom]:data-starting-style:translate-y-[2.5rem] data-[side=left]:inset-y-0 data-[side=left]:left-0 data-[side=left]:h-full data-[side=left]:w-3/4 data-[side=left]:border-r data-[side=left]:data-ending-style:translate-x-[-2.5rem] data-[side=left]:data-starting-style:translate-x-[-2.5rem] data-[side=right]:inset-y-0 data-[side=right]:right-0 data-[side=right]:h-full data-[side=right]:w-3/4 data-[side=right]:border-l data-[side=right]:data-ending-style:translate-x-[2.5rem] data-[side=right]:data-starting-style:translate-x-[2.5rem] data-[side=top]:inset-x-0 data-[side=top]:top-0 data-[side=top]:h-auto data-[side=top]:border-b data-[side=top]:data-ending-style:translate-y-[-2.5rem] data-[side=top]:data-starting-style:translate-y-[-2.5rem] data-[side=left]:sm:max-w-sm data-[side=right]:sm:max-w-sm`,
          e,
        )}
        {...a}
      >
        {t}
        {r && (
          <DialogPrimitive.Close
            data-slot="sheet-close"
            render={<WorkspaceButton variant="ghost" className="absolute top-3 right-3" size="icon-sm" />}
          >
            <XIcon />
            <span className="sr-only">{i}</span>
          </DialogPrimitive.Close>
        )}
      </DialogPrimitive.Popup>
    </SheetPortal>
  )
}
function SheetHeader({ className: e, ...t }) {
  return <div data-slot="sheet-header" className={cn(`flex flex-col gap-0.5 p-4`, e)} {...t} />
}
function SheetTitle({ className: e, ...t }) {
  return (
    <DialogPrimitive.Title
      data-slot="sheet-title"
      className={cn(`font-heading text-base font-medium text-foreground`, e)}
      {...t}
    />
  )
}
function SheetDescription({ className: e, ...t }) {
  return (
    <DialogPrimitive.Description
      data-slot="sheet-description"
      className={cn(`text-sm text-muted-foreground`, e)}
      {...t}
    />
  )
}
function DropdownMenu({ ...e }) {
  return <MenuPrimitive.Root data-slot="dropdown-menu" {...e} />
}
function DropdownMenuTrigger({ ...e }) {
  return <MenuPrimitive.Trigger data-slot="dropdown-menu-trigger" {...e} />
}
function DropdownMenuContent({
  align: e = `start`,
  alignOffset: t = 0,
  side: n = `bottom`,
  sideOffset: r = 4,
  className: i,
  ...a
}) {
  return (
    <MenuPrimitive.Portal>
      <MenuPrimitive.Positioner
        className="isolate z-50 outline-none"
        align={e}
        alignOffset={t}
        side={n}
        sideOffset={r}
      >
        <MenuPrimitive.Popup
          data-slot="dropdown-menu-content"
          className={cn(
            `z-50 max-h-(--available-height) w-(--anchor-width) min-w-32 origin-(--transform-origin) overflow-x-hidden overflow-y-auto rounded-lg bg-popover p-1 text-popover-foreground shadow-md ring-1 ring-foreground/10 duration-100 outline-none data-[side=bottom]:slide-in-from-top-2 data-[side=inline-end]:slide-in-from-left-2 data-[side=inline-start]:slide-in-from-right-2 data-[side=left]:slide-in-from-right-2 data-[side=right]:slide-in-from-left-2 data-[side=top]:slide-in-from-bottom-2 data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:overflow-hidden data-closed:fade-out-0 data-closed:zoom-out-95`,
            i,
          )}
          {...a}
        />
      </MenuPrimitive.Positioner>
    </MenuPrimitive.Portal>
  )
}
function DropdownMenuGroup({ ...e }) {
  return <MenuPrimitive.Group data-slot="dropdown-menu-group" {...e} />
}
function DropdownMenuLabel({ className: e, inset: t, ...n }) {
  return (
    <MenuPrimitive.GroupLabel
      data-slot="dropdown-menu-label"
      data-inset={t}
      className={cn(`px-1.5 py-1 text-xs font-medium text-muted-foreground data-inset:pl-7`, e)}
      {...n}
    />
  )
}
function DropdownMenuItem({ className: e, inset: t, variant: n = `default`, ...r }) {
  return (
    <MenuPrimitive.Item
      data-slot="dropdown-menu-item"
      data-inset={t}
      data-variant={n}
      className={cn(
        `group/dropdown-menu-item relative flex cursor-default items-center gap-1.5 rounded-md px-1.5 py-1 text-sm outline-hidden select-none focus:bg-accent focus:text-accent-foreground not-data-[variant=destructive]:focus:**:text-accent-foreground data-inset:pl-7 data-[variant=destructive]:text-destructive data-[variant=destructive]:focus:bg-destructive/10 data-[variant=destructive]:focus:text-destructive dark:data-[variant=destructive]:focus:bg-destructive/20 data-disabled:pointer-events-none data-disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4 data-[variant=destructive]:*:[svg]:text-destructive`,
        e,
      )}
      {...r}
    />
  )
}
function DropdownMenuSeparator({ className: e, ...t }) {
  return (
    <SeparatorPrimitive
      data-slot="dropdown-menu-separator"
      className={cn(`-mx-1 my-1 h-px bg-border`, e)}
      {...t}
    />
  )
}
function PickerField({ id: e, label: t, placeholder: n = t, value: r, onValueChange: i }) {
  let a = React.useRef(null)
  let [o, s] = React.useState(false)
  React.useLayoutEffect(() => {
    let e = a.current
    if (!e) return
    let t = document.createElement(`canvas`).getContext(`2d`)
    let r = () => {
      if (!t || !e.clientWidth) return
      let r = getComputedStyle(e)
      t.font = `${r.fontWeight} ${r.fontSize} ${r.fontFamily}`
      let i = parseFloat(r.paddingLeft) + parseFloat(r.paddingRight)
      let a = e.clientWidth - i - parseFloat(r.fontSize)
      s(t.measureText(n).width > a)
    }
    let i = new ResizeObserver(r)
    i.observe(e)
    r()
    let o = false
    document.fonts.ready.then(() => {
      if (!o) {
        r()
      }
    })
    return () => {
      o = true
      i.disconnect()
    }
  }, [n])
  return (
    <Field>
      <FieldLabel htmlFor={e} className={o ? `max-w-full wrap-anywhere` : `sr-only`}>
        {t}
      </FieldLabel>
      <InputGroup>
        <InputGroupAddon>
          <SearchIcon />
        </InputGroupAddon>
        <InputGroupControl
          ref={a}
          id={e}
          type="search"
          placeholder={o ? void 0 : n}
          value={r}
          onChange={(e) => i(e.target.value)}
        />
      </InputGroup>
    </Field>
  )
}
export {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  PickerField,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
}
