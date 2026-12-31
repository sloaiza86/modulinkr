"use client"

// Modelo del selector de hora de ReUI. La licencia se conserva en LICENSE.txt.
import { createContext, useContext } from "react"

/* -------------------------------------------------------------------------- */
/*                                    Types                                   */
/* -------------------------------------------------------------------------- */

/** A time of day. `hour` runs from 0 to 23 whatever the hour cycle. */
export type TimePickerTime = { hour: number; minute: number; second: number }

/** The finest column, and the precision of the value the picker emits. */
export type TimePickerGranularity = "hour" | "minute" | "second"

export type TimePickerHourCycle = 12 | 24

export type TimePickerPeriod = "am" | "pm"

/** Where AM/PM goes: after the time in English, before it in Chinese, Japanese and Korean. */
export type TimePickerPeriodPosition = "start" | "end"

export type TimePickerUnit = "hour" | "minute" | "second"

export type TimePickerColumnType = TimePickerUnit | "period"

export type TimePickerLabels = {
  /** Trigger text while there is no value. */
  placeholder: string
  /** Column headers, which also name the listboxes. */
  hour: string
  minute: string
  second: string
  period: string
  am: string
  pm: string
  now: string
  clear: string
  confirm: string
  /** Names the popup and an inline panel. */
  panelLabel: string
  /** The clock button in `TimePickerInput`. */
  openPicker: string
}

export type TimePickerFormatContext = {
  hourCycle: TimePickerHourCycle
  granularity: TimePickerGranularity
  periodPosition: TimePickerPeriodPosition
  labels: TimePickerLabels
  /** The merged `formatSegment`, so an override reaches `formatValue` too. */
  formatSegment: TimePickerFunctions["formatSegment"]
}

export type TimePickerFunctions = {
  /** Option text in the columns. In 12-hour time the hour arrives as 1 to 12. */
  formatSegment: (value: number, unit: TimePickerUnit) => string
  /** The value as the trigger and the input show it. */
  formatValue: (
    time: TimePickerTime,
    context: TimePickerFormatContext
  ) => string
}

export type TimePickerI18nConfig = {
  labels: TimePickerLabels
  functions: TimePickerFunctions
}

/** One level deeper than `Partial`, so a single label can be overridden. */
export type TimePickerI18nOverrides = {
  labels?: Partial<TimePickerLabels>
  functions?: Partial<TimePickerFunctions>
}

export const DEFAULT_TIME_PICKER_I18N: TimePickerI18nConfig = {
  labels: {
    placeholder: "Select time",
    hour: "Hour",
    minute: "Minute",
    second: "Second",
    period: "AM/PM",
    am: "AM",
    pm: "PM",
    now: "Now",
    clear: "Clear",
    confirm: "OK",
    panelLabel: "Choose time",
    openPicker: "Open time picker",
  },
  functions: {
    formatSegment: (value) => String(value).padStart(2, "0"),
    formatValue: (time, context) => {
      const { hourCycle, granularity, periodPosition, labels } = context
      const hour = hourCycle === 12 ? time.hour % 12 || 12 : time.hour
      let text = `${context.formatSegment(hour, "hour")}:${context.formatSegment(time.minute, "minute")}`
      if (granularity === "second") {
        text += `:${context.formatSegment(time.second, "second")}`
      }
      if (hourCycle === 24) return text
      const period = time.hour < 12 ? labels.am : labels.pm
      return periodPosition === "start"
        ? `${period} ${text}`
        : `${text} ${period}`
    },
  },
}

/** Merges per section, so an override can carry one key without restating the rest. */
export function mergeTimePickerI18n(
  overrides?: TimePickerI18nOverrides
): TimePickerI18nConfig {
  if (!overrides?.labels && !overrides?.functions) {
    return DEFAULT_TIME_PICKER_I18N
  }
  return {
    labels: { ...DEFAULT_TIME_PICKER_I18N.labels, ...overrides.labels },
    functions: {
      ...DEFAULT_TIME_PICKER_I18N.functions,
      ...overrides.functions,
    },
  }
}

/* -------------------------------------------------------------------------- */
/*                                   Values                                   */
/* -------------------------------------------------------------------------- */

export const pad = (value: number) => String(value).padStart(2, "0")

export const toSeconds = (time: TimePickerTime) =>
  time.hour * 3600 + time.minute * 60 + time.second

export const periodOf = (hour: number): TimePickerPeriod => (hour < 12 ? "am" : "pm")

export const sameTime = (a: TimePickerTime | null, b: TimePickerTime | null) =>
  a === b || (!!a && !!b && toSeconds(a) === toSeconds(b))

/**
 * Reads the value format, the one `<input type="time">` uses: `HH:mm` or
 * `HH:mm:ss` in 24-hour time. A fraction of a second is dropped. Anything
 * else, `""` and `24:00` included, reads as no value.
 */
export function parseTimeValue(
  value: string | null | undefined
): TimePickerTime | null {
  const match = /^\s*(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*$/.exec(
    value ?? ""
  )
  if (!match) return null
  const time = {
    hour: Number(match[1]),
    minute: Number(match[2]),
    second: Number(match[3] ?? 0),
  }
  return time.hour < 24 && time.minute < 60 && time.second < 60 ? time : null
}

/** Writes the value format: `HH:mm`, or `HH:mm:ss` at `second` granularity. */
export function formatTimeValue(
  time: TimePickerTime,
  granularity: TimePickerGranularity = "minute"
): string {
  const value = `${pad(time.hour)}:${pad(time.minute)}`
  return granularity === "second" ? `${value}:${pad(time.second)}` : value
}

/* NFKC folds full-width digits and colons; Arabic-Indic and Persian digits
   need their own map. */
export function normalizeTyped(text: string) {
  return text
    .normalize("NFKC")
    .replace(/[٠-٩]/g, (digit) => String(digit.charCodeAt(0) - 0x660))
    .replace(/[۰-۹]/g, (digit) => String(digit.charCodeAt(0) - 0x6f0))
    .replace(/[  ]/g, " ")
    .toLowerCase()
}

/**
 * Reads what a person types into `TimePickerInput`: `9`, `930`, `0930`,
 * `9:30`, `14.30`, `14h30`, `2:30 pm`, `2p`, a localized period on either
 * side, and full-width, Arabic-Indic or Persian digits. A 12-hour time typed
 * without a period takes `period`.
 */
export function parseTimeInput(
  text: string,
  options: {
    hourCycle?: TimePickerHourCycle
    period?: TimePickerPeriod
    labels?: Pick<TimePickerLabels, "am" | "pm">
  } = {}
): TimePickerTime | null {
  const labels = options.labels ?? DEFAULT_TIME_PICKER_I18N.labels
  let source = normalizeTyped(text).trim()
  let period: TimePickerPeriod | undefined
  /* Localized labels first: a lone "a" would also match inside "am". */
  for (const [label, value] of [
    [labels.pm, "pm"],
    [labels.am, "am"],
  ] as const) {
    const needle = normalizeTyped(label).trim()
    if (needle && source.includes(needle)) {
      period = value
      source = source.replace(needle, " ").trim()
      break
    }
  }
  if (!period) {
    const suffix = /\s*([ap])\.?\s*(?:m\.?)?$/.exec(source)
    if (suffix) {
      period = suffix[1] === "a" ? "am" : "pm"
      source = source.slice(0, suffix.index)
    }
  }
  if (/[^\d\s:.h]/.test(source)) return null
  const parts = source.split(/[^\d]+/).filter(Boolean)
  let fields = parts
  if (parts.length === 1 && parts[0].length > 2) {
    /* Packed digits: 930, 0930, 93015, 093015. */
    const digits = parts[0]
    if (digits.length > 6) return null
    const hourLength = digits.length % 2 === 1 ? 1 : 2
    fields = [digits.slice(0, hourLength)]
    for (let index = hourLength; index < digits.length; index += 2) {
      fields.push(digits.slice(index, index + 2))
    }
  }
  if (fields.length === 0 || fields.length > 3) return null
  if (fields.slice(1).some((field) => field.length !== 2)) return null
  let hour = Number(fields[0])
  const minute = Number(fields[1] ?? 0)
  const second = Number(fields[2] ?? 0)
  if (minute > 59 || second > 59) return null
  const resolved =
    period ??
    (options.hourCycle === 12 && hour >= 1 && hour <= 12
      ? (options.period ?? "am")
      : undefined)
  if (resolved) {
    if (hour < 1 || hour > 12) return null
    hour = (hour % 12) + (resolved === "pm" ? 12 : 0)
  }
  return hour < 24 ? { hour, minute, second } : null
}

/* -------------------------------------------------------------------------- */
/*                                    Grid                                    */
/* -------------------------------------------------------------------------- */

/**
 * The selectable times: step-aligned values, a window and a predicate. Times
 * are walked by index, second fastest, so every search is bounded by the grid.
 */
export type TimeGrid = {
  hours: number[]
  minutes: number[]
  seconds: number[]
  min: number | null
  max: number | null
  granularity: TimePickerGranularity
  isTimeDisabled?: (value: string, time: TimePickerTime) => boolean
}

export type TimeFilter = Partial<TimePickerTime> & { period?: TimePickerPeriod }

export function stepValues(step: number | undefined, limit: number) {
  const size = Math.floor(step ?? 1)
  if (!Number.isFinite(size)) return [0]
  const values: number[] = []
  for (let value = 0; value < limit; value += Math.max(1, size)) {
    values.push(value)
  }
  return values
}

export const gridSize = (grid: TimeGrid) =>
  grid.hours.length * grid.minutes.length * grid.seconds.length

function timeAt(grid: TimeGrid, index: number): TimePickerTime {
  const seconds = grid.seconds.length
  const minutes = grid.minutes.length
  return {
    hour: grid.hours[Math.floor(index / (minutes * seconds))],
    minute: grid.minutes[Math.floor(index / seconds) % minutes],
    second: grid.seconds[index % seconds],
  }
}

function lastAtOrBelow(values: number[], limit: number) {
  let found = 0
  for (let index = 0; index < values.length; index++) {
    if (values[index] <= limit) found = index
  }
  return found
}

/** The latest grid time at or before `seconds`. Always exists: 00:00:00 is on the grid. */
function floorIndex(grid: TimeGrid, seconds: number) {
  const hour = lastAtOrBelow(grid.hours, seconds / 3600)
  const inHour = seconds - grid.hours[hour] * 3600
  const minute = lastAtOrBelow(grid.minutes, inHour / 60)
  const second = lastAtOrBelow(grid.seconds, inHour - grid.minutes[minute] * 60)
  return (hour * grid.minutes.length + minute) * grid.seconds.length + second
}

/* `min` after `max` is an overnight window, 22:00 to 02:00. */
export function spanInWindow(grid: TimeGrid, from: number, to: number) {
  const { min, max } = grid
  if (min !== null && max !== null && min > max) return to >= min || from <= max
  return (min === null || to >= min) && (max === null || from <= max)
}

function isEnabled(grid: TimeGrid, time: TimePickerTime) {
  const seconds = toSeconds(time)
  return (
    spanInWindow(grid, seconds, seconds) &&
    !grid.isTimeDisabled?.(formatTimeValue(time, grid.granularity), time)
  )
}

function matches(time: TimePickerTime, filter: TimeFilter) {
  return (
    (filter.hour === undefined || time.hour === filter.hour) &&
    (filter.minute === undefined || time.minute === filter.minute) &&
    (filter.second === undefined || time.second === filter.second) &&
    (filter.period === undefined || periodOf(time.hour) === filter.period)
  )
}

/** Whether any enabled time matches `filter`. Hours outside the window cost O(1). */
export function hasEnabled(grid: TimeGrid, filter: TimeFilter) {
  for (const hour of grid.hours) {
    if (filter.hour !== undefined && hour !== filter.hour) continue
    if (filter.period !== undefined && periodOf(hour) !== filter.period)
      continue
    if (!spanInWindow(grid, hour * 3600, hour * 3600 + 3599)) continue
    for (const minute of grid.minutes) {
      if (filter.minute !== undefined && minute !== filter.minute) continue
      for (const second of grid.seconds) {
        if (filter.second !== undefined && second !== filter.second) continue
        if (isEnabled(grid, { hour, minute, second })) return true
      }
    }
  }
  return false
}

/**
 * The enabled time closest to `target` among those matching `filter`,
 * walking outwards from it. A tie goes to the earlier time.
 */
export function nearestEnabled(
  grid: TimeGrid,
  target: TimePickerTime,
  filter: TimeFilter = {}
): TimePickerTime | null {
  const goal = toSeconds(target)
  const total = gridSize(grid)
  let back = floorIndex(grid, goal)
  let ahead = back + 1
  while (back >= 0 || ahead < total) {
    const behind = back >= 0 ? timeAt(grid, back) : null
    const next = ahead < total ? timeAt(grid, ahead) : null
    const useBack =
      !!behind && (!next || goal - toSeconds(behind) <= toSeconds(next) - goal)
    const time = (useBack ? behind : next) as TimePickerTime
    if (matches(time, filter) && isEnabled(grid, time)) return time
    if (useBack) back--
    else ahead++
  }
  return null
}

/** The first enabled time from `start` in `direction`, optionally wrapping round the day. */
export function walkEnabled(
  grid: TimeGrid,
  start: number,
  direction: 1 | -1,
  wrap: boolean
): TimePickerTime | null {
  const total = gridSize(grid)
  let index = start
  for (let step = 0; step < total; step++) {
    if (index < 0 || index >= total) {
      if (!wrap) return null
      index = (index + total) % total
    }
    const time = timeAt(grid, index)
    if (isEnabled(grid, time)) return time
    index += direction
  }
  return null
}

/** The next enabled time after `from`, or before it with -1, wrapping at midnight. */
export function stepEnabled(grid: TimeGrid, from: TimePickerTime, direction: 1 | -1) {
  const index = floorIndex(grid, toSeconds(from))
  const onGrid = sameTime(timeAt(grid, index), from)
  const start = direction === 1 ? index + 1 : onGrid ? index - 1 : index
  return walkEnabled(grid, start, direction, true)
}

/** The earliest enabled time, counted from `min` so a night shift starts at 22:00. */
export function firstEnabledTime(grid: TimeGrid) {
  if (grid.min === null) return walkEnabled(grid, 0, 1, true)
  const index = floorIndex(grid, grid.min)
  const start = toSeconds(timeAt(grid, index)) < grid.min ? index + 1 : index
  return walkEnabled(grid, start, 1, true)
}

/* -------------------------------------------------------------------------- */
/*                                   Context                                  */
/* -------------------------------------------------------------------------- */

export type TimePickerContextValue = {
  id: string
  /** The committed value. */
  time: TimePickerTime | null
  /** What the columns show: a pending draft under `requireConfirm`, else the value. */
  display: TimePickerTime | null
  grid: TimeGrid
  firstEnabled: TimePickerTime | null
  hourCycle: TimePickerHourCycle
  granularity: TimePickerGranularity
  periodPosition: TimePickerPeriodPosition
  i18n: TimePickerI18nConfig
  disabled: boolean
  readOnly: boolean
  invalid: boolean
  requireConfirm: boolean
  required: boolean
  fade: boolean
  label: string | undefined
  labelledBy: string | undefined
  describedBy: string | undefined
  open: boolean
  setOpen: (open: boolean) => void
  /** Commits, or writes the draft under `requireConfirm`. */
  select: (time: TimePickerTime | null) => void
  /** Commits and bypasses the draft. */
  commit: (time: TimePickerTime | null) => void
  confirm: () => void
  hasDraft: boolean
  discardDraft: () => void
  format: (time: TimePickerTime) => string
  /** What a column pick aimed at, kept while the value is the time it produced. */
  getGoal: () => ColumnGoal | null
  setGoal: (goal: ColumnGoal) => void
  /** The trigger or the input: where a failed `required` check sends focus. */
  registerFocusTarget: (node: HTMLElement | null) => void
  registerColumns: (node: HTMLElement | null) => void
  getColumns: () => HTMLElement | null
}

export type ColumnGoal = { goal: TimePickerTime; result: TimePickerTime }

export const TimePickerContext = createContext<TimePickerContextValue | null>(null)

/** "inline" unless a part renders inside `TimePickerContent`. */
export const SurfaceContext = createContext<"inline" | "popup">("inline")

export function useTimePickerContext(part: string) {
  const context = useContext(TimePickerContext)
  if (!context) throw new Error(`${part} must be used within a TimePicker`)
  return context
}

export type TimePickerApi = {
  /** The committed value in the value format, or `null`. */
  value: string | null
  time: TimePickerTime | null
  open: boolean
  setOpen: (open: boolean) => void
  /** Commits a value as given, with no snapping and no draft. */
  setValue: (value: string | null) => void
  /** Same as `TimePickerNow`. */
  now: () => void
  /** Same as `TimePickerClear`. */
  clear: () => void
  /** Commits a pending draft and closes the popover. */
  confirm: () => void
}

/** The picker's state and actions, inside a `TimePicker`. */
export function useTimePicker(): TimePickerApi {
  const context = useTimePickerContext("useTimePicker")
  return {
    value: context.time
      ? formatTimeValue(context.time, context.granularity)
      : null,
    time: context.time,
    open: context.open,
    setOpen: context.setOpen,
    setValue: (value) => context.commit(parseTimeValue(value)),
    now: () => pickNow(context),
    clear: () => context.select(null),
    confirm: context.confirm,
  }
}

/* The only clock read, inside an action: reading it while rendering would
   differ between the server and the client. It floors to the steps, so 14:38
   on a 15 minute step is 14:30, then looks forward before back. */
export function pickNow(context: TimePickerContextValue) {
  const now = new Date()
  const { grid } = context
  const seconds =
    now.getHours() * 3600 +
    (context.granularity === "hour" ? 0 : now.getMinutes() * 60) +
    (context.granularity === "second" ? now.getSeconds() : 0)
  const index = floorIndex(grid, seconds)
  const time =
    walkEnabled(grid, index, 1, false) ??
    walkEnabled(grid, index - 1, -1, false)
  if (time) context.select(time)
}
