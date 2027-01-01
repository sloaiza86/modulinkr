import { CalendarDays as CalendarDaysIcon } from 'lucide-react'
import * as React from 'react'
import {
  dateValue,
  relativePeriods,
  timestampFromFields,
  periodRange,
  validInterval,
  calendarPeriods,
  timeValue,
} from './periods.js'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Field,
  FieldError,
  FieldGroup,
  FieldLabel,
  ToggleGroup,
  ToggleGroupItem,
  WorkspaceButton,
} from './controls.jsx'
import { calendarLocale, messages, resolveDateLocale } from './formatting.js'
import { networkText } from './labels.js'
import { useSmallViewport } from './context.js'
import { TimePicker, TimePickerInput, TimePickerPopup } from './clock.jsx'
import { Calendar } from './calendar.jsx'
import { ScrollArea, ScrollAreaScrollbar } from './history-chart.jsx'
const periodOptions = [...relativePeriods, ...calendarPeriods]
function HistoryPeriod({ period: e, onChange: t }) {
  let r = React.useId()
  let i = React.useRef(null)
  let [a, o] = React.useState(new Date(e.start))
  let s = useSmallViewport()
  let [c, l] = React.useState(false)
  let [u, d] = React.useState(Date.now)
  let [f, p] = React.useState(e.preset)
  let [m, h] = React.useState(dateValue(e.start))
  let [g, _] = React.useState(dateValue(e.end))
  let [v, y] = React.useState(timeValue(e.start))
  let [b, S] = React.useState(timeValue(e.end))
  let [C, w] = React.useState(null)
  let T = [
    ...periodOptions.map((e) => ({
      value: e,
      label: messages.network.historyPeriod.presets[e],
    })),
    {
      value: `custom`,
      label: networkText.visualization.custom,
    },
  ]
  function E(e, t) {
    o(new Date(e))
    h(dateValue(e))
    _(dateValue(t))
    y(timeValue(e))
    S(timeValue(t))
    w(null)
  }
  function D(t) {
    if (t) {
      d(Date.now())
      p(e.preset)
      E(e.start, e.end)
    }
    l(t)
  }
  function O(e) {
    if ((p(e), e !== `custom`)) {
      let t = periodRange(e, Date.now())
      E(t.start, t.end)
    }
  }
  function k(e) {
    e()
    p(`custom`)
    w(null)
  }
  let A = {
    from: m ? new Date(m + `T00:00:00`) : void 0,
    to: g ? new Date(g + `T00:00:00`) : void 0,
  }
  function j() {
    let e = timestampFromFields(m, v)
    let n = timestampFromFields(g, b)
    let r = validInterval(e, n, Date.now())
    if (r) {
      w(networkText.visualization.intervalErrors[r])
    } else {
      t(
        f === `custom`
          ? {
              preset: f,
              start: e,
              end: n,
            }
          : periodRange(f, Date.now()),
      )
      l(false)
    }
  }
  let M = (e) => {
    let t = e === `from`
    let n = t ? networkText.visualization.startTime : networkText.visualization.endTime
    return (
      <Field data-invalid={!!C}>
        <FieldLabel htmlFor={r + e + `-time`}>{n}</FieldLabel>
        <TimePicker
          id={r + e + `-time`}
          hourCycle={24}
          granularity="second"
          value={t ? v : b}
          invalid={!!C}
          aria-describedby={C ? r + `-error` : void 0}
          onValueChange={(e) => k(() => (t ? y : S)(e ?? ``))}
          i18n={{
            labels: networkText.visualization.timePicker,
          }}
        >
          <TimePickerInput />
          <TimePickerPopup />
        </TimePicker>
      </Field>
    )
  }
  return (
    <React.Fragment>
      <WorkspaceButton
        ref={i}
        id={r + `-trigger`}
        aria-label={networkText.visualization.choosePeriod}
        aria-haspopup="dialog"
        aria-expanded={c}
        variant="outline"
        size="sm"
        onClick={() => D(true)}
      >
        <CalendarDaysIcon data-icon="inline-start" />
        {networkText.visualization.choosePeriod}
      </WorkspaceButton>
      <Dialog open={c} onOpenChange={D}>
        <DialogContent
          finalFocus={i}
          showCloseButton={false}
          aria-describedby={void 0}
          className="review-period-dialog flex flex-col gap-0 overflow-hidden p-0"
        >
          <DialogHeader className="sr-only">
            <DialogTitle>{networkText.visualization.choosePeriod}</DialogTitle>
          </DialogHeader>
          <div className="review-period-editor grid min-h-0 overflow-y-auto sm:grid-cols-[12rem_minmax(0,1fr)]">
            <ScrollArea className="review-period-presets min-w-0 border-b p-3 sm:border-r sm:border-b-0">
              <ToggleGroup
                orientation={s ? `horizontal` : `vertical`}
                spacing={0}
                variant="outline"
                value={[f]}
                onValueChange={(e) => e[0] && O(e[0])}
                aria-label={networkText.visualization.quickPeriods}
                className={s ? `min-w-max pb-2` : `w-full items-stretch`}
              >
                {T.map((e) => (
                  <ToggleGroupItem
                    value={e.value}
                    className="h-auto min-h-8 justify-start whitespace-normal px-3 py-2 text-left"
                    key={e.value}
                  >
                    {e.label}
                  </ToggleGroupItem>
                ))}
              </ToggleGroup>
              {s && <ScrollAreaScrollbar orientation="horizontal" />}
            </ScrollArea>
            <div className="flex min-w-0 flex-col gap-5 p-4">
              <Calendar
                className="review-calendar mx-auto"
                locale={calendarLocale}
                mode="range"
                selected={A}
                month={a}
                onMonthChange={o}
                disabled={{
                  after: new Date(u),
                }}
                labels={{
                  labelNav: () => networkText.visualization.calendarNavigation,
                  labelPrevious: () => networkText.visualization.previousMonth,
                  labelNext: () => networkText.visualization.nextMonth,
                  labelDayButton: (e, t) =>
                    resolveDateLocale({
                      dateStyle: `full`,
                    }).format(e) +
                    (t.today ? `, ` + networkText.visualization.today : ``) +
                    (t.selected ? `, ` + networkText.visualization.selectedDay : ``),
                }}
                onSelect={(e) =>
                  k(() => {
                    h(e?.from ? dateValue(+e.from) : ``)
                    _(e?.to ? dateValue(+e.to) : ``)
                  })
                }
              />
              <FieldGroup className="grid grid-cols-2 gap-3">
                {M(`from`)}
                {M(`to`)}
              </FieldGroup>
              {C && (
                <FieldError id={r + `-error`} role="alert">
                  {C}
                </FieldError>
              )}
            </div>
          </div>
          <DialogFooter className="m-0">
            <WorkspaceButton variant="outline" onClick={() => l(false)}>
              {networkText.common.cancel}
            </WorkspaceButton>
            <WorkspaceButton onClick={j}>{networkText.visualization.showPeriod}</WorkspaceButton>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </React.Fragment>
  )
}
export { HistoryPeriod }
