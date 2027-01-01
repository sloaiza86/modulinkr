import { Clock as ClockIcon } from 'lucide-react'
import networkCopy from '@/review/review-copy.catalog'
import * as React from 'react'
import { cn } from 'cn'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupControl,
  Popover,
  PopoverContent,
  PopoverTrigger,
  WorkspaceButton,
} from './controls.jsx'
import { domRenderer } from './context.js'
const timePickerDefaults = {
  labels: {
    ...networkCopy.visualization.timePicker,
    am: 'AM',
    pm: 'PM',
  },
  functions: {
    formatSegment: (e) => String(e).padStart(2, `0`),
    formatValue: (e, t) => {
      let { hourCycle: n, granularity: r, periodPosition: i, labels: a } = t
      let o = n === 12 ? e.hour % 12 || 12 : e.hour
      let s = `${t.formatSegment(o, `hour`)}:${t.formatSegment(e.minute, `minute`)}`
      if ((r === `second` && (s += `:${t.formatSegment(e.second, `second`)}`), n === 24)) return s
      let c = e.hour < 12 ? a.am : a.pm
      return i === `start` ? `${c} ${s}` : `${s} ${c}`
    },
  },
}
function mergeTimeLabels(e) {
  return !e?.labels && !e?.functions
    ? timePickerDefaults
    : {
        labels: {
          ...timePickerDefaults.labels,
          ...e.labels,
        },
        functions: {
          ...timePickerDefaults.functions,
          ...e.functions,
        },
      }
}
const timeDigits = (e) => String(e).padStart(2, `0`)
const secondsInDay = (e) => e.hour * 3600 + e.minute * 60 + e.second
const meridiem = (e) => (e < 12 ? `am` : `pm`)
const sameTime = (e, t) => e === t || (!!e && !!t && secondsInDay(e) === secondsInDay(t))
function parseTime(e) {
  let t = /^\s*(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*$/.exec(e ?? ``)
  if (!t) return null
  let n = {
    hour: Number(t[1]),
    minute: Number(t[2]),
    second: Number(t[3] ?? 0),
  }
  return n.hour < 24 && n.minute < 60 && n.second < 60 ? n : null
}
function formatTime(e, t = `minute`) {
  let n = `${timeDigits(e.hour)}:${timeDigits(e.minute)}`
  return t === `second` ? `${n}:${timeDigits(e.second)}` : n
}
function normalizeTimeText(e) {
  return e
    .normalize(`NFKC`)
    .replace(/[٠-٩]/g, (e) => String(e.charCodeAt(0) - 1632))
    .replace(/[۰-۹]/g, (e) => String(e.charCodeAt(0) - 1776))
    .replace(/[  ]/g, ` `)
    .toLowerCase()
}
function parseTimeInput(e, t = {}) {
  let n = t.labels ?? timePickerDefaults.labels
  let r = normalizeTimeText(e).trim()
  let i
  for (let [e, t] of [
    [n.pm, `pm`],
    [n.am, `am`],
  ]) {
    let n = normalizeTimeText(e).trim()
    if (n && r.includes(n)) {
      i = t
      r = r.replace(n, ` `).trim()
      break
    }
  }
  if (!i) {
    let e = /\s*([ap])\.?\s*(?:m\.?)?$/.exec(r)
    if (e) {
      i = e[1] === `a` ? `am` : `pm`
      r = r.slice(0, e.index)
    }
  }
  if (/[^\d\s:.h]/.test(r)) return null
  let a = r.split(/[^\d]+/).filter(Boolean)
  let o = a
  if (a.length === 1 && a[0].length > 2) {
    let e = a[0]
    if (e.length > 6) return null
    let t = e.length % 2 == 1 ? 1 : 2
    o = [e.slice(0, t)]
    for (let n = t; n < e.length; n += 2) o.push(e.slice(n, n + 2))
  }
  if (o.length === 0 || o.length > 3 || o.slice(1).some((e) => e.length !== 2)) return null
  let s = Number(o[0])
  let c = Number(o[1] ?? 0)
  let l = Number(o[2] ?? 0)
  if (c > 59 || l > 59) return null
  let u = i ?? (t.hourCycle === 12 && s >= 1 && s <= 12 ? (t.period ?? `am`) : void 0)
  if (u) {
    if (s < 1 || s > 12) return null
    s = (s % 12) + (u === `pm` ? 12 : 0)
  }
  return s < 24
    ? {
        hour: s,
        minute: c,
        second: l,
      }
    : null
}
function steppedValues(e, t) {
  let n = Math.floor(e ?? 1)
  if (!Number.isFinite(n)) return [0]
  let r = []
  for (let e = 0; e < t; e += Math.max(1, n)) r.push(e)
  return r
}
const gridLength = (e) => e.hours.length * e.minutes.length * e.seconds.length
function gridItem(e, t) {
  let n = e.seconds.length
  let r = e.minutes.length
  return {
    hour: e.hours[Math.floor(t / (r * n))],
    minute: e.minutes[Math.floor(t / n) % r],
    second: e.seconds[t % n],
  }
}
function slotIndex(e, t) {
  let n = 0
  for (let r = 0; r < e.length; r++)
    if (e[r] <= t) {
      n = r
    }
  return n
}
function gridIndex(e, t) {
  let n = slotIndex(e.hours, t / 3600)
  let r = t - e.hours[n] * 3600
  let i = slotIndex(e.minutes, r / 60)
  let a = slotIndex(e.seconds, r - e.minutes[i] * 60)
  return (n * e.minutes.length + i) * e.seconds.length + a
}
function inTimeRange(e, t, n) {
  let { min: r, max: i } = e
  return r !== null && i !== null && r > i
    ? n >= r || t <= i
    : (r === null || n >= r) && (i === null || t <= i)
}
function allowedTime(e, t) {
  let n = secondsInDay(t)
  return inTimeRange(e, n, n) && !e.isTimeDisabled?.(formatTime(t, e.granularity), t)
}
function matchesTime(e, t) {
  return (
    (t.hour === void 0 || e.hour === t.hour) &&
    (t.minute === void 0 || e.minute === t.minute) &&
    (t.second === void 0 || e.second === t.second) &&
    (t.period === void 0 || meridiem(e.hour) === t.period)
  )
}
function hasTimeOption(e, t) {
  for (let n of e.hours)
    if (
      (t.hour === void 0 || n === t.hour) &&
      (t.period === void 0 || meridiem(n) === t.period) &&
      inTimeRange(e, n * 3600, n * 3600 + 3599)
    ) {
      for (let r of e.minutes)
        if (t.minute === void 0 || r === t.minute) {
          for (let i of e.seconds)
            if (
              (t.second === void 0 || i === t.second) &&
              allowedTime(e, {
                hour: n,
                minute: r,
                second: i,
              })
            )
              return true
        }
    }
  return false
}
function nearestTime(e, t, n = {}) {
  let r = secondsInDay(t)
  let i = gridLength(e)
  let a = gridIndex(e, r)
  let o = a + 1
  for (; a >= 0 || o < i;) {
    let t = a >= 0 ? gridItem(e, a) : null
    let s = o < i ? gridItem(e, o) : null
    let c = !!t && (!s || r - secondsInDay(t) <= secondsInDay(s) - r)
    let l = c ? t : s
    if (matchesTime(l, n) && allowedTime(e, l)) return l
    if (c) {
      a--
    } else {
      o++
    }
  }
  return null
}
function findTime(e, t, n, r) {
  let i = gridLength(e)
  let a = t
  for (let t = 0; t < i; t++) {
    if (a < 0 || a >= i) {
      if (!r) return null
      a = (a + i) % i
    }
    let t = gridItem(e, a)
    if (allowedTime(e, t)) return t
    a += n
  }
  return null
}
function stepTime(e, t, n) {
  let r = gridIndex(e, secondsInDay(t))
  let i = sameTime(gridItem(e, r), t)
  return findTime(e, n === 1 ? r + 1 : i ? r - 1 : r, n, true)
}
function firstTime(e) {
  if (e.min === null) return findTime(e, 0, 1, true)
  let t = gridIndex(e, e.min)
  return findTime(e, secondsInDay(gridItem(e, t)) < e.min ? t + 1 : t, 1, true)
}
const TimePickerContext = React.createContext(null)
const TimePickerLayoutContext = React.createContext(`inline`)
function useTimePicker(e) {
  let t = React.useContext(TimePickerContext)
  if (!t) throw Error(`${e} must be used within a TimePicker`)
  return t
}
function currentTime(e) {
  let t = new Date()
  let { grid: n } = e
  let r = gridIndex(
    n,
    t.getHours() * 3600 +
      (e.granularity === `hour` ? 0 : t.getMinutes() * 60) +
      (e.granularity === `second` ? t.getSeconds() : 0),
  )
  let i = findTime(n, r, 1, false) ?? findTime(n, r - 1, -1, false)
  if (i) {
    e.select(i)
  }
}
function setRef(e, t) {
  if (typeof e == `function`) {
    e(t)
  } else {
    if (e) {
      e.current = t
    }
  }
}
function TimePicker({
  value: e,
  defaultValue: t = null,
  onValueChange: n,
  open: r,
  defaultOpen: i = false,
  onOpenChange: a,
  hourCycle: o = 24,
  granularity: s = `minute`,
  periodPosition: c = `end`,
  hourStep: l,
  minuteStep: u,
  secondStep: d,
  min: f,
  max: p,
  isTimeDisabled: m,
  requireConfirm: h = false,
  fade: g = true,
  disabled: _ = false,
  readOnly: v = false,
  invalid: y = false,
  name: b,
  form: S,
  required: C = false,
  inputRef: w,
  id: T,
  'aria-label': E,
  'aria-labelledby': D,
  'aria-describedby': O,
  i18n: k,
  placeholder: A,
  className: j,
  children: M,
}) {
  let N = React.useId()
  let P = T ?? N
  let [F, I] = React.useState(t)
  let [L] = React.useState(t)
  let [R, z] = React.useState(i)
  let [B, V] = React.useState(null)
  let H = r ?? R
  let [ee, te] = React.useState(H)
  if (ee !== H) {
    te(H)
    V(null)
  }
  let ne = React.useRef(null)
  let re = React.useRef(null)
  let ie = React.useRef(null)
  let ae = React.useRef(null)
  let oe = React.useRef(() => {})
  let se = (e === void 0 ? F : e) || null
  let ce = parseTime(se)
  let le = React.useMemo(() => mergeTimeLabels(k), [k])
  let ue = React.useMemo(
    () => ({
      hours: steppedValues(l, 24),
      minutes: s === `hour` ? [0] : steppedValues(u, 60),
      seconds: s === `second` ? steppedValues(d, 60) : [0],
      min: readSeconds(f),
      max: readSeconds(p),
      granularity: s,
      isTimeDisabled: m,
    }),
    [l, u, d, s, f, p, m],
  )
  let de = React.useMemo(() => firstTime(ue), [ue])
  let fe = (e) => {
    if (!(e && _)) {
      if (r === void 0) {
        z(e)
      }
      a?.(e)
    }
  }
  let pe = (t) => {
    V(null)
    let r = t ? formatTime(t, s) : null
    if (r !== se) {
      if (e === void 0) {
        I(r)
      }
      n?.(r)
    }
  }
  let me = {
    id: P,
    time: ce,
    display: B ? B.time : ce,
    grid: ue,
    firstEnabled: de,
    hourCycle: o,
    granularity: s,
    periodPosition: c,
    i18n: le,
    disabled: _,
    readOnly: v,
    invalid: y,
    requireConfirm: h,
    required: C,
    fade: g,
    label: E,
    labelledBy: D,
    describedBy: O,
    open: H,
    setOpen: fe,
    select: (e) => {
      if (!(_ || v)) {
        if (h) {
          V({
            time: e,
          })
        } else {
          pe(e)
        }
      }
    },
    commit: pe,
    confirm: () => {
      if (B) {
        pe(B.time)
      }
      if (H) {
        fe(false)
      }
    },
    hasDraft: B !== null,
    discardDraft: () => V(null),
    format: (e) =>
      le.functions.formatValue(e, {
        hourCycle: o,
        granularity: s,
        periodPosition: c,
        labels: le.labels,
        formatSegment: le.functions.formatSegment,
      }),
    getGoal: () => ne.current,
    setGoal: (e) => {
      ne.current = e
    },
    registerFocusTarget: (e) => {
      if (e) {
        re.current = e
      }
    },
    registerColumns: (e) => {
      ie.current = e
    },
    getColumns: () => ie.current,
  }
  React.useEffect(() => {
    oe.current = () => pe(parseTime(L))
  })
  let he = !!b || C
  React.useEffect(() => {
    let e = ae.current?.getRootNode()
    if (!e) return
    let t = 0
    let n = (e) => {
      if (e.target === ae.current?.form) {
        t = window.setTimeout(() => {
          if (!e.defaultPrevented) {
            oe.current()
          }
        })
      }
    }
    e.addEventListener(`reset`, n, true)
    return () => {
      e.removeEventListener(`reset`, n, true)
      window.clearTimeout(t)
    }
  }, [he])
  return (
    <TimePickerContext.Provider value={me}>
      <Popover open={H} onOpenChange={(e) => fe(e)}>
        {M === void 0 ? (
          <React.Fragment>
            <TimePickerTrigger className={j} placeholder={A} />
            <TimePickerPopup />
          </React.Fragment>
        ) : (
          M
        )}
      </Popover>
      {he && (
        <input
          ref={(e) => {
            ae.current = e
            setRef(w, e)
          }}
          type="text"
          name={b}
          form={S}
          required={C}
          disabled={_}
          value={ce ? formatTime(ce, s) : ``}
          onChange={() => {}}
          tabIndex={-1}
          aria-hidden="true"
          data-slot="time-picker-field"
          onFocus={(e) => {
            let t = re.current ?? ie.current?.querySelector(columnSelector)
            if (t) {
              t.focus()
            } else {
              e.currentTarget.blur()
            }
          }}
          className="pointer-events-none absolute size-px max-w-px opacity-0"
        />
      )}
    </TimePickerContext.Provider>
  )
}
function readSeconds(e) {
  let t = parseTime(e)
  return t ? secondsInDay(t) : null
}
const clockIndicator = <ClockIcon aria-hidden="true" />
function TimePickerValue({ placeholder: e, className: t, ...n }) {
  let r = useTimePicker(`TimePickerValue`)
  return (
    <span
      id={`${r.id}-value`}
      data-slot="time-picker-value"
      data-placeholder={r.time ? void 0 : ``}
      className={cn(`truncate`, t)}
      {...n}
    >
      {r.time ? r.format(r.time) : (e ?? r.i18n.labels.placeholder)}
    </span>
  )
}
function TimePickerTrigger({
  className: e,
  variant: t = `outline`,
  placeholder: n,
  children: r,
  ref: i,
  ...a
}) {
  let o = useTimePicker(`TimePickerTrigger`)
  let s = a[`aria-labelledby`] ?? o.labelledBy
  let c = {
    variant: t,
    disabled: o.disabled,
    'aria-label': o.label,
    'aria-describedby': o.describedBy,
    ...(o.invalid && {
      'aria-invalid': true,
      'data-invalid': ``,
    }),
    ...a,
    'aria-labelledby': s ? `${s} ${o.id}-value` : void 0,
    id: o.id,
    ref: (e) => {
      o.registerFocusTarget(e)
      setRef(i, e)
    },
    'data-slot': `time-picker-trigger`,
    'data-placeholder': o.time ? void 0 : ``,
    className: cn(
      `justify-between font-normal normal-case tracking-normal tabular-nums data-placeholder:text-muted-foreground`,
      e,
    ),
  }
  let l =
    r === void 0 ? (
      <React.Fragment>
        <TimePickerValue placeholder={n} />
        <span data-icon="inline-end" aria-hidden="true" className="text-muted-foreground flex">
          {clockIndicator}
        </span>
      </React.Fragment>
    ) : (
      r
    )
  return (
    <PopoverTrigger id={o.id} render={<WorkspaceButton {...c} />}>
      {l}
    </PopoverTrigger>
  )
}
function TimePickerInput({
  className: e,
  placeholder: t,
  onBlur: n,
  onKeyDown: r,
  onChange: i,
  ref: a,
  ...o
}) {
  let s = useTimePicker(`TimePickerInput`)
  let { grid: c, time: l } = s
  let [u, d] = React.useState(null)
  let f = u ?? (l ? s.format(l) : ``)
  let p =
    s.hourCycle === 12
      ? s.periodPosition === `start`
        ? `-- --:--`
        : `--:-- --`
      : s.granularity === `second`
        ? `--:--:--`
        : `--:--`
  let m = (e) => {
    if (s.hourCycle === 24)
      return parseTimeInput(e, {
        labels: s.i18n.labels,
      })
    let t = l ? meridiem(l.hour) : s.firstEnabled ? meridiem(s.firstEnabled.hour) : `am`
    let n = {
      hourCycle: 12,
      labels: s.i18n.labels,
    }
    let r = parseTimeInput(e, {
      ...n,
      period: t,
    })
    let i = parseTimeInput(e, {
      ...n,
      period: t === `am` ? `pm` : `am`,
    })
    if (!r || !i || sameTime(r, i)) return r
    let a = (e) => inTimeRange(c, secondsInDay(e), secondsInDay(e))
    return a(r) ? r : a(i) ? i : r
  }
  let h = () => {
    if (u === null) return
    if ((d(null), !u.trim())) return s.commit(null)
    if (u === (l ? s.format(l) : ``)) return
    let e = m(u)
    if (!e) return
    let t = {
      hour: e.hour,
      minute: s.granularity === `hour` ? 0 : e.minute,
      second: s.granularity === `second` ? e.second : 0,
    }
    let n = nearestTime(c, t)
    if (n) {
      s.commit(n)
    }
  }
  let g = {
    size: `icon-xs`,
    disabled: s.disabled,
    'aria-label': s.i18n.labels.openPicker,
    'data-slot': `time-picker-input-trigger`,
  }
  return (
    <InputGroup data-slot="time-picker-input" data-disabled={s.disabled ? `` : void 0} className={e}>
      <InputGroupControl
        value={f}
        placeholder={t ?? p}
        disabled={s.disabled}
        readOnly={s.readOnly}
        required={s.required}
        autoComplete="off"
        autoCorrect="off"
        autoCapitalize="off"
        spellCheck={false}
        aria-keyshortcuts="Alt+ArrowDown"
        aria-label={s.label}
        aria-labelledby={s.labelledBy}
        aria-describedby={s.describedBy}
        aria-invalid={s.invalid || void 0}
        className="tabular-nums"
        onChange={(e) => {
          i?.(e)
          d(e.target.value)
        }}
        onBlur={(e) => {
          n?.(e)
          h()
        }}
        onKeyDown={(e) => {
          if ((r?.(e), !e.defaultPrevented)) {
            if (e.key === `Enter`) domRenderer.flushSync(() => h())
            else if (e.key === `Escape` && u !== null) {
              e.preventDefault()
              d(null)
            } else if (e.altKey && e.key === `ArrowDown`) {
              e.preventDefault()
              h()
              s.setOpen(true)
            } else if ((e.key === `ArrowUp` || e.key === `ArrowDown`) && !e.altKey && !s.readOnly) {
              e.preventDefault()
              let t = e.key === `ArrowUp` ? 1 : -1
              let n = (u !== null && m(u)) || l
              let r = n
                ? stepTime(c, n, t)
                : t === 1
                  ? s.firstEnabled
                  : findTime(c, gridLength(c) - 1, -1, true)
              d(null)
              if (r) {
                s.commit(r)
              }
            }
          }
        }}
        {...o}
        id={s.id}
        ref={(e) => {
          s.registerFocusTarget(e)
          setRef(a, e)
        }}
      />
      <InputGroupAddon align="inline-end">
        <PopoverTrigger render={<InputGroupButton {...g} />}>{clockIndicator}</PopoverTrigger>
      </InputGroupAddon>
    </InputGroup>
  )
}
function TimePickerPopup({ className: e, align: t = `start`, onKeyDown: n, children: r, ...i }) {
  let a = useTimePicker(`TimePickerContent`)
  return (
    <PopoverContent
      align={t}
      aria-labelledby={a.labelledBy}
      aria-label={a.labelledBy ? void 0 : (a.label ?? a.i18n.labels.panelLabel)}
      className={cn(`w-auto gap-0 overflow-hidden p-0`, e)}
      onKeyDown={(e) => {
        if ((n?.(e), e.defaultPrevented || e.key !== `Tab` || e.altKey || e.ctrlKey || e.metaKey)) return
        let t = Array.from(
          e.currentTarget.querySelectorAll(
            `button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])`,
          ),
        )
        let r = e.currentTarget.ownerDocument.activeElement
        let i = t[0]
        let a = t[t.length - 1]
        if (!e.shiftKey && r === a) {
          e.preventDefault()
          i?.focus()
        } else {
          if (e.shiftKey && r === i) {
            e.preventDefault()
            a?.focus()
          }
        }
      }}
      {...i}
    >
      <TimePickerLayoutContext.Provider value="popup">
        {r === void 0 ? (
          <React.Fragment>
            <TimePickerColumns />
            <TimePickerFooter />
          </React.Fragment>
        ) : (
          r
        )}
      </TimePickerLayoutContext.Provider>
    </PopoverContent>
  )
}
function TimePickerColumns({ className: e, children: t, ref: n, ...r }) {
  let i = useTimePicker(`TimePickerColumns`)
  let { display: a, granularity: o } = i
  let s = i.hourCycle === 12 && <TimePickerColumn type="period" />
  return (
    <div
      dir="ltr"
      data-slot="time-picker-columns"
      className={cn(`flex divide-x`, e)}
      {...r}
      ref={(e) => {
        i.registerColumns(e)
        setRef(n, e)
      }}
    >
      <span id={`${i.id}-current`} hidden>
        {a ? i.format(a) : i.i18n.labels.placeholder}
      </span>
      {t === void 0 ? (
        <React.Fragment>
          {i.periodPosition === `start` && s}
          <TimePickerColumn type="hour" />
          {o !== `hour` && <TimePickerColumn type="minute" />}
          {o === `second` && <TimePickerColumn type="second" />}
          {i.periodPosition === `end` && s}
        </React.Fragment>
      ) : (
        t
      )}
    </div>
  )
}
const columnSelector = `[data-slot="time-picker-column-list"]:not([aria-disabled="true"])`
function updateScrollState(e) {
  e.toggleAttribute(`data-overflow-start`, e.scrollTop > 1)
  e.toggleAttribute(`data-overflow-end`, e.scrollTop + e.clientHeight < e.scrollHeight - 1)
}
function TimePickerColumn({ type: e, label: t, className: n, ...r }) {
  let i = useTimePicker(`TimePickerColumn`)
  let { display: a, grid: o, hourCycle: s, i18n: c, firstEnabled: l } = i
  let u = React.useId()
  let d = React.useRef(null)
  let f = React.useRef({
    text: ``,
    at: 0,
  })
  let p = a ? meridiem(a.hour) : l ? meridiem(l.hour) : `am`
  let m = a?.hour
  let h = a?.minute
  let g = formatTimeSegment(
    e,
    o,
    React.useMemo(
      () =>
        e === `period`
          ? [
              hasTimeOption(o, {
                period: `am`,
              }),
              hasTimeOption(o, {
                period: `pm`,
              }),
            ]
          : e === `hour`
            ? o.hours.map((e) =>
                hasTimeOption(o, {
                  hour: e,
                }),
              )
            : (e === `minute` ? o.minutes : o.seconds).map((t) =>
                hasTimeOption(o, {
                  hour: m,
                  minute: e === `second` ? h : t,
                  second: e === `second` ? t : void 0,
                }),
              ),
      [e, o, m, h],
    ),
    s,
    p,
    c,
  )
  let _ = a ? (e === `period` ? meridiem(a.hour) : a[e]) : void 0
  let v = g.findIndex((e) => e.value === _)
  let y = g.flatMap((e, t) => (e.disabled ? [] : [t]))
  let b = columnIndex(g, y, v, _, l && !a ? segmentValue(l, e) : void 0)
  let S = b === -1 ? void 0 : g[b]
  let C = (e) => `${u}-${e.value}`
  let w = S ? C(S) : void 0
  let T = !i.disabled
  let E = T && !i.readOnly
  if (
    (React.useLayoutEffect(() => {
      let e = d.current
      if (!e) return
      let t = () => {
        let t = w ? e.ownerDocument.getElementById(w) : null
        if (t) {
          e.scrollTop = t.offsetTop - (e.clientHeight - t.offsetHeight) / 2
        }
        updateScrollState(e)
      }
      if ((t(), typeof ResizeObserver === 'undefined')) return
      let n = new ResizeObserver(t)
      n.observe(e)
      return () => n.disconnect()
    }, [w]),
    (e === `period` && s !== 12) ||
      (e === `minute` && i.granularity === `hour`) ||
      (e === `second` && i.granularity !== `second`))
  )
    return null
  let D = (t) => {
    if (t.disabled || !E) return
    let n = i.getGoal()
    let r =
      n && sameTime(n.result, a)
        ? n.goal
        : (a ?? {
            hour: 0,
            minute: 0,
            second: 0,
          })
    let s =
      t.value === `am` || t.value === `pm`
        ? {
            ...r,
            hour: (r.hour % 12) + (t.value === `pm` ? 12 : 0),
          }
        : {
            ...r,
            [e]: t.value,
          }
    let c =
      e === `period`
        ? {
            period: t.value,
          }
        : {
            [e]: t.value,
          }
    let l = nearestTime(o, s, c)
    if (l) {
      i.setGoal({
        goal: s,
        result: l,
      })
      i.select(l)
    }
  }
  let O = (t) => {
    if (t.ctrlKey || t.metaKey || t.nativeEvent.isComposing) return
    if (t.altKey) {
      if (t.key === `ArrowUp` && i.open) {
        t.preventDefault()
        i.confirm()
      }
      return
    }
    let n = t.key === `ArrowDown` || t.key === `PageDown`
    let r = v
    if (r === -1) {
      let e = typeof _ == `number` ? g.findIndex((e) => typeof e.value == `number` && e.value > _) : -1
      r = typeof _ == `number` ? (e === -1 ? g.length : e) - 0.5 : b === -1 ? -0.5 : b + (n ? -0.5 : 0.5)
    }
    let a = (e) => {
      t.preventDefault()
      if (e !== void 0) {
        D(g[e])
      }
    }
    let o = y[y.length - 1]
    switch (t.key) {
      case `ArrowDown`:
        return a(y.find((e) => e > r))
      case `ArrowUp`:
        return a(lastMatchingIndex(y, (e) => e < r))
      case `Home`:
        return a(y[0])
      case `End`:
        return a(o)
      case `PageDown`:
        return a(y.find((e) => e >= r + 5) ?? o)
      case `PageUp`:
        return a(lastMatchingIndex(y, (e) => e <= r - 5) ?? y[0])
      case `ArrowLeft`:
      case `ArrowRight`: {
        t.preventDefault()
        let e = Array.from(i.getColumns()?.querySelectorAll(columnSelector) ?? [])
        e[e.indexOf(t.currentTarget) + (t.key === `ArrowRight` ? 1 : -1)]?.focus()
        return
      }
      case ` `:
        t.preventDefault()
        if (S && b !== v) {
          D(S)
        }
        return
      case `Enter`:
        t.preventDefault()
        if (S && b !== v) {
          D(S)
        }
        return i.confirm()
      case `Escape`:
        if (!i.open && i.hasDraft) {
          t.preventDefault()
          t.stopPropagation()
          i.discardDraft()
        }
        return
    }
    let s = normalizeTimeText(t.key)
    if (s.length !== 1) return
    if (e === `period`) {
      let e = y.filter((e) => {
        let t = g[e]
        return (
          t.value === (s === `a` ? `am` : s === `p` ? `pm` : ``) || normalizeTimeText(t.label).startsWith(s)
        )
      })
      if (e.length === 0) return
      a(e[(e.indexOf(b) + 1) % e.length])
      return
    }
    if (!/\d/.test(s)) return
    let c = f.current
    let l = !(t.timeStamp - c.at > 1e3) && c.text.length === 1 ? c.text + s : s
    let u = (e) => g.findIndex((t) => !t.disabled && t.typed === Number(e))
    let d = u(l)
    if (d === -1 && l.length === 2) {
      l = s
      d = u(l)
    }
    if (d === -1) {
      d = g.findIndex((e) => !e.disabled && e.typed !== null && timeDigits(e.typed).startsWith(l))
    }
    f.current = {
      text: l,
      at: t.timeStamp,
    }
    if (d !== -1) {
      a(d)
    }
  }
  let k = `${u}-label`
  return (
    <div
      data-slot="time-picker-column"
      data-type={e}
      className={cn(
        `group/time-picker-column flex min-w-16 flex-1 flex-col [--time-picker-option-height:calc(var(--spacing)*7)] [--time-picker-list-padding:calc(var(--spacing)*1)]`,
        n,
      )}
      {...r}
    >
      <div
        id={k}
        data-slot="time-picker-column-label"
        className="text-muted-foreground text-center text-xs whitespace-nowrap transition-colors select-none group-has-focus-visible/time-picker-column:text-foreground px-1.5 pt-2 pb-1"
      >
        {t ?? c.labels[e]}
      </div>
      <div
        ref={d}
        role="listbox"
        aria-labelledby={k}
        aria-describedby={`${i.id}-current`}
        aria-activedescendant={w}
        aria-disabled={i.disabled || void 0}
        aria-readonly={i.readOnly || void 0}
        tabIndex={T ? 0 : -1}
        data-slot="time-picker-column-list"
        data-empty={S ? void 0 : ``}
        data-fade={i.fade ? `` : void 0}
        onKeyDown={T ? O : void 0}
        onScroll={(e) => updateScrollState(e.currentTarget)}
        className={`group/time-picker-list relative flex h-[calc(var(--time-picker-option-height)*var(--time-picker-rows,5)+var(--spacing)*(var(--time-picker-rows,5)-1)+var(--time-picker-list-padding)*2)] flex-col gap-1 overflow-y-auto overscroll-contain px-2 py-(--time-picker-list-padding) outline-none [scrollbar-width:none] data-empty:focus-visible:outline-solid data-empty:focus-visible:outline-2 data-empty:focus-visible:-outline-offset-2 data-empty:focus-visible:outline-ring data-fade:[mask-image:linear-gradient(to_bottom,transparent,#000_var(--time-picker-fade-start,0px),#000_calc(100%-var(--time-picker-fade-end,0px)),transparent)] data-overflow-start:[--time-picker-fade-start:var(--time-picker-fade-size,var(--time-picker-option-height))] data-overflow-end:[--time-picker-fade-end:var(--time-picker-fade-size,var(--time-picker-option-height))] [&::-webkit-scrollbar]:hidden`}
      >
        {g.map((e, t) => (
          <div
            id={C(e)}
            role="option"
            aria-selected={t === v}
            aria-disabled={e.disabled || void 0}
            data-highlighted={t === b ? `` : void 0}
            data-slot="time-picker-option"
            onClick={E ? () => D(e) : void 0}
            className="flex h-(--time-picker-option-height) shrink-0 cursor-default items-center justify-center tabular-nums transition-[color,background-color,box-shadow] duration-100 select-none not-aria-selected:hover:bg-accent not-aria-selected:hover:text-accent-foreground aria-selected:bg-primary aria-selected:font-medium aria-selected:text-primary-foreground aria-disabled:pointer-events-none aria-disabled:opacity-50 forced-colors:aria-selected:bg-[Highlight] forced-colors:aria-selected:text-[HighlightText] forced-colors:group-focus-visible/time-picker-list:data-highlighted:outline-solid forced-colors:group-focus-visible/time-picker-list:data-highlighted:outline-2 group-focus-visible/time-picker-list:data-highlighted:ring-3 ring-ring/50 rounded-md text-sm"
            key={e.value}
          >
            {e.label}
          </div>
        ))}
      </div>
    </div>
  )
}
function segmentValue(e, t) {
  return t === `period` ? meridiem(e.hour) : e[t]
}
function formatTimeSegment(e, t, n, r, i, a) {
  let { formatSegment: o } = a.functions
  return e === `period`
    ? [`am`, `pm`].map((e, t) => ({
        value: e,
        label: a.labels[e],
        typed: null,
        disabled: !n[t],
      }))
    : e === `hour`
      ? t.hours.flatMap((e, t) => {
          if (r === 12 && meridiem(e) !== i) return []
          let a = r === 12 ? e % 12 || 12 : e
          return [
            {
              value: e,
              label: o(a, `hour`),
              typed: a,
              disabled: !n[t],
            },
          ]
        })
      : (e === `minute` ? t.minutes : t.seconds).map((t, r) => ({
          value: t,
          label: o(t, e),
          typed: t,
          disabled: !n[r],
        }))
}
function columnIndex(e, t, n, r, i) {
  return n === -1
    ? typeof r == `number`
      ? (lastMatchingIndex(t, (t) => {
          let n = e[t].value
          return typeof n == `number` && n < r
        }) ??
        t[0] ??
        -1)
      : (t.find((t) => e[t].value === i) ?? t[0] ?? -1)
    : n
}
function lastMatchingIndex(e, t) {
  for (let n = e.length - 1; n >= 0; n--) if (t(e[n])) return e[n]
}
function TimePickerFooter({ className: e, children: t, ...n }) {
  let r = useTimePicker(`TimePickerFooter`)
  let i = React.useContext(TimePickerLayoutContext) === `popup`
  return (
    <div
      data-slot="time-picker-footer"
      className={cn(`flex items-center justify-between gap-2 border-t p-1.5`, e)}
      {...n}
    >
      {t === void 0 ? (
        <React.Fragment>
          <TimePickerNow />
          <TimePickerClear />
          {(i || r.requireConfirm) && <TimePickerConfirm />}
        </React.Fragment>
      ) : (
        t
      )}
    </div>
  )
}
function TimePickerNow({ variant: e = `ghost`, size: t = `sm`, onClick: n, children: r, ...i }) {
  let a = useTimePicker(`TimePickerNow`)
  return (
    <WorkspaceButton
      type="button"
      variant={e}
      size={t}
      disabled={a.disabled || a.readOnly}
      data-slot="time-picker-now"
      onClick={(e) => {
        n?.(e)
        if (!e.defaultPrevented) {
          currentTime(a)
        }
      }}
      {...i}
    >
      {r === void 0 ? a.i18n.labels.now : r}
    </WorkspaceButton>
  )
}
function TimePickerClear({
  variant: e = `ghost`,
  size: t = `sm`,
  className: n,
  onClick: r,
  children: i,
  ...a
}) {
  let o = useTimePicker(`TimePickerClear`)
  return (
    <WorkspaceButton
      type="button"
      variant={e}
      size={t}
      disabled={o.disabled || o.readOnly}
      data-slot="time-picker-clear"
      className={cn(`text-muted-foreground`, n)}
      onClick={(e) => {
        r?.(e)
        if (!e.defaultPrevented) {
          o.select(null)
          o.getColumns()?.querySelector(columnSelector)?.focus({
            preventScroll: true,
          })
        }
      }}
      {...a}
    >
      {i === void 0 ? o.i18n.labels.clear : i}
    </WorkspaceButton>
  )
}
function TimePickerConfirm({ variant: e, size: t = `sm`, onClick: n, children: r, ...i }) {
  let a = useTimePicker(`TimePickerConfirm`)
  return (
    <WorkspaceButton
      type="button"
      variant={e ?? (a.requireConfirm ? `default` : `secondary`)}
      size={t}
      disabled={a.disabled}
      data-slot="time-picker-confirm"
      onClick={(e) => {
        n?.(e)
        if (!e.defaultPrevented) {
          a.confirm()
        }
      }}
      {...i}
    >
      {r === void 0 ? a.i18n.labels.confirm : r}
    </WorkspaceButton>
  )
}
export { TimePicker, TimePickerInput, TimePickerPopup }
