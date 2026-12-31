import { Combobox as ComboboxPrimitive } from '@base-ui/react/combobox'
import { ComboboxItem } from '@/interface/controls/components/ui/combobox.jsx'
import {
  ChevronDown as ChevronDownIcon,
  Search as SearchIcon,
  X as XIcon,
} from 'lucide-react'
import * as React from 'react'
import { cn } from 'cn'
import * as navigationViews from './navigation-index.js'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupControl,
  WorkspaceButton,
} from './controls.jsx'
import { NoticeContext } from './context.js'
import { messages } from './formatting.js'
function OptionPicker(props36) {
  return <navigationViews.PickerRoot {...props36} />
}
function ComboboxTrigger({ className: e, children: t, ...n }) {
  return (
    <ComboboxPrimitive.Trigger
      data-slot="combobox-trigger"
      className={cn(`[&_svg:not([class*='size-'])]:size-4`, e)}
      {...n}
    >
      {t}
      <ChevronDownIcon className="pointer-events-none size-4 text-muted-foreground" />
    </ComboboxPrimitive.Trigger>
  )
}
function ComboboxClear({ className: e, ...t }) {
  return (
    <ComboboxPrimitive.Clear
      data-slot="combobox-clear"
      render={<InputGroupButton variant="ghost" size="icon-xs" />}
      className={cn(e)}
      {...t}
    >
      <XIcon className="pointer-events-none" />
    </ComboboxPrimitive.Clear>
  )
}
function PickerToggle({
  className: e,
  children: t,
  disabled: n = false,
  showTrigger: r = true,
  showClear: i = false,
  triggerLabel: a,
  ...o
}) {
  const field36 = React.useContext(navigationViews.Anchor)
  return (
    <InputGroup ref={r ? field36 : undefined} className={cn(`w-auto`, e)}>
      <ComboboxPrimitive.Input render={<InputGroupControl disabled={n} />} {...o} />
      <InputGroupAddon align="inline-end">
        {r && (
          <InputGroupButton
            size="icon-xs"
            variant="ghost"
            render={<ComboboxTrigger />}
            data-slot="input-group-button"
            className="group-has-data-[slot=combobox-clear]/input-group:hidden data-pressed:bg-transparent"
            disabled={n}
            aria-label={a}
          />
        )}
        {i && <ComboboxClear disabled={n} />}
      </InputGroupAddon>
      {t}
    </InputGroup>
  )
}
function ComboboxContent({
  className: e,
  side: t = `bottom`,
  sideOffset: n = 6,
  align: r = `start`,
  alignOffset: i = 0,
  anchor: a,
  ...o
}) {
  const field36 = React.useContext(navigationViews.Anchor)
  const main36 = React.useContext(NoticeContext)
  if (main36 || e?.split(' ').includes('anchored6')) {
    if (!a && r === 'start') a = field36
    e = cn(e, 'anchored6', r === 'start' ? 'query36' : 'searchMenu36')
  }
  return (
    <ComboboxPrimitive.Portal>
      <ComboboxPrimitive.Positioner
        side={t}
        sideOffset={n}
        align={r}
        alignOffset={i}
        anchor={a}
        className="isolate z-50"
      >
        <ComboboxPrimitive.Popup
          data-slot="combobox-content"
          data-chips={!!a}
          className={cn(
            `group/combobox-content relative max-h-(--available-height) w-(--anchor-width) max-w-(--available-width) min-w-[calc(var(--anchor-width)+--spacing(7))] origin-(--transform-origin) overflow-hidden rounded-lg bg-popover text-popover-foreground shadow-md ring-1 ring-foreground/10 duration-100 data-[chips=true]:min-w-(--anchor-width) data-[side=bottom]:slide-in-from-top-2 data-[side=inline-end]:slide-in-from-left-2 data-[side=inline-start]:slide-in-from-right-2 data-[side=left]:slide-in-from-right-2 data-[side=right]:slide-in-from-left-2 data-[side=top]:slide-in-from-bottom-2 *:data-[slot=input-group]:m-1 *:data-[slot=input-group]:mb-0 *:data-[slot=input-group]:h-8 *:data-[slot=input-group]:border-input/30 *:data-[slot=input-group]:bg-input/30 *:data-[slot=input-group]:shadow-none data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95`,
            e,
          )}
          {...o}
        />
      </ComboboxPrimitive.Positioner>
    </ComboboxPrimitive.Portal>
  )
}
function ComboboxList({ className: e, ...t }) {
  return (
    <ComboboxPrimitive.List
      data-slot="combobox-list"
      className={cn(
        `no-scrollbar max-h-[min(calc(--spacing(72)---spacing(9)),calc(var(--available-height)---spacing(9)))] scroll-py-1 overflow-y-auto overscroll-contain p-1 data-empty:p-0`,
        e,
      )}
      {...t}
    />
  )
}
function ComboboxEmpty({ className: e, ...t }) {
  return (
    <ComboboxPrimitive.Empty
      data-slot="combobox-empty"
      className={cn(
        `hidden w-full justify-center py-2 text-center text-sm text-muted-foreground group-data-empty/combobox-content:flex`,
        e,
      )}
      {...t}
    />
  )
}
function ChoiceList({ items: e, value: t, onSelect: n, disabled: r = false }) {
  let [i, a] = React.useState(false)
  let o = messages.network.nodeSearch
  return (
    <OptionPicker
      items={e}
      value={e.find((e) => e.value === t) ?? null}
      open={i}
      onOpenChange={a}
      autoHighlight
      itemToStringLabel={(e) => e.label}
      itemToStringValue={(e) => e.value}
      onValueChange={(e) => {
        if (e) {
          n(e.value)
          a(false)
        }
      }}
    >
      <ComboboxTrigger
        aria-label={o.trigger}
        disabled={r || !e.length}
        render={<WorkspaceButton variant="outline" size="sm" />}
      >
        <SearchIcon data-icon="inline-start" />
        {o.trigger}
      </ComboboxTrigger>
      <ComboboxContent align="end" className="w-72 max-w-[calc(100vw-2rem)]">
        <PickerToggle aria-label={o.input} placeholder={o.input} showTrigger={false} />
        <ComboboxEmpty>{o.empty}</ComboboxEmpty>
        <ComboboxList>
          {(e) => (
            <ComboboxItem
              value={e}
              disabled={e.disabled}
              onClick={() => {
                if (t === e.value) {
                  n(e.value)
                  a(false)
                }
              }}
              key={e.value}
            >
              {e.content ?? e.label}
            </ComboboxItem>
          )}
        </ComboboxList>
      </ComboboxContent>
    </OptionPicker>
  )
}
export { ChoiceList, ComboboxContent, ComboboxEmpty, ComboboxItem, ComboboxList, OptionPicker, PickerToggle }
