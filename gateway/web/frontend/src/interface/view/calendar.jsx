import { getDefaultClassNames, DayPicker } from 'react-day-picker'
import {
  ChevronDown as ChevronDownIcon,
  ChevronLeft as ChevronLeftIcon,
  ChevronRight as ChevronRightIcon,
} from 'lucide-react'
import * as React from 'react'
import { cn } from 'cn'
import { buttonVariants } from './variants.js'
import { WorkspaceButton } from './controls.jsx'
function Calendar({
  className: e,
  classNames: t,
  showOutsideDays: n = true,
  captionLayout: r = `label`,
  buttonVariant: i = `ghost`,
  locale: a,
  formatters: o,
  components: s,
  ...c
}) {
  let l = getDefaultClassNames()
  return (
    <DayPicker
      showOutsideDays={n}
      className={cn(
        `group/calendar bg-background p-2 [--cell-radius:var(--radius-md)] [--cell-size:--spacing(7)] in-data-[slot=card-content]:bg-transparent in-data-[slot=popover-content]:bg-transparent`,
        String.raw`rtl:**:[.rdp-button\_next>svg]:rotate-180`,
        String.raw`rtl:**:[.rdp-button\_previous>svg]:rotate-180`,
        e,
      )}
      captionLayout={r}
      locale={a}
      formatters={{
        formatMonthDropdown: (e) =>
          e.toLocaleString(a?.code, {
            month: `short`,
          }),
        ...o,
      }}
      classNames={{
        root: cn(`w-fit`, l.root),
        months: cn(`relative flex flex-col gap-4 md:flex-row`, l.months),
        month: cn(`flex w-full flex-col gap-4`, l.month),
        nav: cn(`absolute inset-x-0 top-0 flex w-full items-center justify-between gap-1`, l.nav),
        button_previous: cn(
          buttonVariants({
            variant: i,
          }),
          `size-(--cell-size) p-0 select-none aria-disabled:opacity-50`,
          l.button_previous,
        ),
        button_next: cn(
          buttonVariants({
            variant: i,
          }),
          `size-(--cell-size) p-0 select-none aria-disabled:opacity-50`,
          l.button_next,
        ),
        month_caption: cn(
          `flex h-(--cell-size) w-full items-center justify-center px-(--cell-size)`,
          l.month_caption,
        ),
        dropdowns: cn(
          `flex h-(--cell-size) w-full items-center justify-center gap-1.5 text-sm font-medium`,
          l.dropdowns,
        ),
        dropdown_root: cn(`relative rounded-(--cell-radius)`, l.dropdown_root),
        dropdown: cn(`absolute inset-0 bg-popover opacity-0`, l.dropdown),
        caption_label: cn(
          `font-medium select-none`,
          r === `label`
            ? `text-sm`
            : `flex items-center gap-1 rounded-(--cell-radius) text-sm [&>svg]:size-3.5 [&>svg]:text-muted-foreground`,
          l.caption_label,
        ),
        month_grid: cn(`w-full border-collapse`, l.month_grid),
        weekdays: cn(`flex`, l.weekdays),
        weekday: cn(
          `flex-1 rounded-(--cell-radius) text-[0.8rem] font-normal text-muted-foreground select-none`,
          l.weekday,
        ),
        week: cn(`mt-2 flex w-full`, l.week),
        week_number_header: cn(`w-(--cell-size) select-none`, l.week_number_header),
        week_number: cn(`text-[0.8rem] text-muted-foreground select-none`, l.week_number),
        day: cn(
          `group/day relative aspect-square h-full w-full rounded-(--cell-radius) p-0 text-center select-none [&:last-child[data-selected=true]_button]:rounded-r-(--cell-radius)`,
          c.showWeekNumber
            ? `[&:nth-child(2)[data-selected=true]_button]:rounded-l-(--cell-radius)`
            : `[&:first-child[data-selected=true]_button]:rounded-l-(--cell-radius)`,
          l.day,
        ),
        range_start: cn(
          `relative isolate z-0 rounded-l-(--cell-radius) bg-muted after:absolute after:inset-y-0 after:right-0 after:w-4 after:bg-muted`,
          l.range_start,
        ),
        range_middle: cn(`rounded-none`, l.range_middle),
        range_end: cn(
          `relative isolate z-0 rounded-r-(--cell-radius) bg-muted after:absolute after:inset-y-0 after:left-0 after:w-4 after:bg-muted`,
          l.range_end,
        ),
        today: cn(
          `rounded-(--cell-radius) bg-muted text-foreground data-[selected=true]:rounded-none`,
          l.today,
        ),
        outside: cn(`text-muted-foreground aria-selected:text-muted-foreground`, l.outside),
        disabled: cn(`text-muted-foreground opacity-50`, l.disabled),
        hidden: cn(`invisible`, l.hidden),
        ...t,
      }}
      components={{
        Root: ({ className: e, rootRef: t, ...n }) => (
          <div data-slot="calendar" ref={t} className={cn(e)} {...n} />
        ),
        Chevron: ({ className: e, orientation: t, ...n }) =>
          t === `left` ? (
            <ChevronLeftIcon className={cn(`size-4`, e)} {...n} />
          ) : t === `right` ? (
            <ChevronRightIcon className={cn(`size-4`, e)} {...n} />
          ) : (
            <ChevronDownIcon className={cn(`size-4`, e)} {...n} />
          ),
        DayButton: ({ ...e }) => <PeriodDayButton locale={a} {...e} />,
        WeekNumber: ({ children: e, ...t }) => (
          <td {...t}>
            <div className="flex size-(--cell-size) items-center justify-center text-center">{e}</div>
          </td>
        ),
        ...s,
      }}
      {...c}
    />
  )
}
function PeriodDayButton({ className: e, day: t, modifiers: n, locale: r, ...i }) {
  let a = getDefaultClassNames()
  let o = React.useRef(null)
  React.useEffect(() => {
    if (n.focused) {
      o.current?.focus()
    }
  }, [n.focused])
  return (
    <WorkspaceButton
      ref={o}
      variant="ghost"
      size="icon"
      data-day={t.date.toLocaleDateString(r?.code)}
      data-selected-single={n.selected && !n.range_start && !n.range_end && !n.range_middle}
      data-range-start={n.range_start}
      data-range-end={n.range_end}
      data-range-middle={n.range_middle}
      className={cn(
        `relative isolate z-10 flex aspect-square size-auto w-full min-w-(--cell-size) flex-col gap-1 border-0 leading-none font-normal group-data-[focused=true]/day:relative group-data-[focused=true]/day:z-10 group-data-[focused=true]/day:border-ring group-data-[focused=true]/day:ring-[3px] group-data-[focused=true]/day:ring-ring/50 data-[range-end=true]:rounded-(--cell-radius) data-[range-end=true]:rounded-r-(--cell-radius) data-[range-end=true]:bg-primary data-[range-end=true]:text-primary-foreground data-[range-middle=true]:rounded-none data-[range-middle=true]:bg-muted data-[range-middle=true]:text-foreground data-[range-start=true]:rounded-(--cell-radius) data-[range-start=true]:rounded-l-(--cell-radius) data-[range-start=true]:bg-primary data-[range-start=true]:text-primary-foreground data-[selected-single=true]:bg-primary data-[selected-single=true]:text-primary-foreground dark:hover:text-foreground [&>span]:text-xs [&>span]:opacity-70`,
        a.day,
        e,
      )}
      {...i}
    />
  )
}
export { Calendar }
