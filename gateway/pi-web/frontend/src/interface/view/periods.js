import { intervalToDuration } from 'date-fns'
import { numericLocale, formatTimestamp, formattedValue, locale, messages } from './formatting.js'
const relativePeriods = [`now-1h`, `now-12h`, `now-24h`, `now-7d`, `now-30d`]
const calendarPeriods = [`today`, `yesterday`, `this-week`, `this-month`, `this-quarter`, `this-year`]
function floorMinute(e) {
  return Math.floor(e / 6e4) * 6e4
}
function periodRange(e, t) {
  let n = new Date(t)
  let r = (e = 0) => new Date(n.getFullYear(), n.getMonth(), n.getDate() + e).getTime()
  let i
  let a = t
  switch (e) {
    case `now-1h`:
      i = t - 36e5
      break
    case `now-12h`:
      i = t - 432e5
      break
    case `now-24h`:
      i = t - 864e5
      break
    case `today`:
      i = r()
      break
    case `yesterday`:
      i = r(-1)
      a = r() - 1
      break
    case `this-week`:
      i = r(1 - (n.getDay() || 7))
      break
    case `this-month`:
      i = new Date(n.getFullYear(), n.getMonth(), 1).getTime()
      break
    case `this-quarter`:
      i = new Date(n.getFullYear(), Math.floor(n.getMonth() / 3) * 3, 1).getTime()
      break
    case `this-year`:
      i = new Date(n.getFullYear(), 0, 1).getTime()
      break
    case `now-7d`:
      i = r(-6)
      break
    case `now-30d`:
      i = r(-29)
  }
  return {
    preset: e,
    start: i,
    end: a,
  }
}
function timeTicks(e, t) {
  let { start: n, end: r } = e
  if (!Number.isFinite(n) || !Number.isFinite(r) || r <= n) return []
  let i = Math.max(2, Math.min(8, Math.floor(t / 100)))
  let a = r - n
  let o = []
  let s = new Date(n)
  if (a <= 1728e5) {
    let e = [1, 5, 15, 30, 60, 120, 180, 240, 360, 720, 1440].find((e) => e * 6e4 >= a / i) ?? 1440
    s.setSeconds(0, 0)
    s.setMinutes(0)
    s.setHours(0)
    let t = +s
    let c = t + Math.ceil((n - t) / (e * 6e4)) * e * 6e4
    for (let t = c; t <= r; t += e * 6e4) o.push(t)
  } else if (a <= 5184e6) {
    let e = [1, 2, 7, 14, 30].find((e) => e * 864e5 >= a / i) ?? 30
    s.setHours(0, 0, 0, 0)
    if (+s < n) {
      s.setDate(s.getDate() + 1)
    }
    let t = new Date(s)
    for (
      t.setDate(t.getDate() + e), +t > r && (e = Math.max(1, Math.floor(a / i / 864e5)));
      +s <= r;
      s.setDate(s.getDate() + e)
    )
      o.push(+s)
  } else {
    let e = [1, 2, 3, 6, 12].find((e) => e * 30 * 864e5 >= a / i) ?? 12
    for (
      s.setDate(1), s.setHours(0, 0, 0, 0), +s < n && s.setMonth(s.getMonth() + 1);
      +s <= r;
      s.setMonth(s.getMonth() + e)
    )
      o.push(+s)
  }
  return o
}
const networkMessages = messages.network
const ageFormatter = new Intl.NumberFormat(locale, {
  maximumFractionDigits: 0,
})
function elapsedDuration(e, t = Date.now()) {
  if (e === void 0 || !Number.isFinite(e) || e < 0 || !Number.isFinite(t)) return null
  let n = new Date(t - Math.floor(e) * 1e3)
  let r = new Date(t)
  if (!Number.isFinite(+n) || !Number.isFinite(+r)) return null
  let i = intervalToDuration({
    start: n,
    end: r,
  })
  let a = {
    years: i.years ?? 0,
    months: i.months ?? 0,
    weeks: Math.floor((i.days ?? 0) / 7),
    days: (i.days ?? 0) % 7,
    hours: i.hours ?? 0,
    minutes: i.minutes ?? 0,
    seconds: i.seconds ?? 0,
  }
  let o = Object.entries(a)
    .filter(([, e]) => e > 0)
    .slice(0, 2)
    .map(([e, t]) => `${ageFormatter.format(t)} ${networkMessages.elapsedUnits[e][+!formatTimestamp(t)]}`)
  return o.length ? o.join(` `) : `0 ${networkMessages.elapsedUnits.seconds[1]}`
}
function lastReadingAge(e, t = Date.now()) {
  let n = elapsedDuration(e, t)
  return n === null ? null : networkMessages.elapsedAgo.replace(`{duration}`, n)
}
function formatAge(e) {
  if (e === void 0 || !Number.isFinite(e) || e < 0) return null
  let t = e >= 86400 ? `days` : e >= 3600 ? `hours` : `minutes`
  let n = Math.max(1, Math.floor(e / (t === `days` ? 86400 : t === `hours` ? 3600 : 60)))
  let r = `${ageFormatter.format(n)} ${networkMessages.elapsedUnits[t][+!formatTimestamp(n)]}`
  return networkMessages.elapsedAgo.replace(
    `{duration}`,
    e < 60 ? networkMessages.elapsedLessThan.replace(`{duration}`, r) : r,
  )
}
const sameValue = (e, t) => JSON.stringify(e) === JSON.stringify(t)
function booleanText(e, t) {
  if (t === null) return messages.bench.noData
  let n = messages.network
  return typeof t == `boolean`
    ? t
      ? n.on
      : n.off
    : Array.isArray(t)
      ? t
          .map(
            (t, r) =>
              `${e.labels[r] || messages.liveControls.outputIndex.replace(`{index}`, String(r + 1))}: ${t ? n.on : n.off}`,
          )
          .join(`, `)
      : (e.options.find((e) => e.value === t)?.label ??
        formattedValue(
          new Intl.NumberFormat(numericLocale, {
            maximumFractionDigits: 6,
          }).format(t),
          e.unit,
        ))
}
const dateDigits = (e) => String(e).padStart(2, `0`)
function dateValue(e) {
  let t = new Date(e)
  return t.getFullYear() + `-` + dateDigits(t.getMonth() + 1) + `-` + dateDigits(t.getDate())
}
function timeValue(e) {
  let t = new Date(e)
  return dateDigits(t.getHours()) + `:` + dateDigits(t.getMinutes()) + `:` + dateDigits(t.getSeconds())
}
function timestampFromFields(e, t) {
  if (!e || !t) return NaN
  let n = new Date(e + `T` + t).getTime()
  return Number.isFinite(n) && dateValue(n) === e ? n : NaN
}
function validInterval(e, t, n) {
  return !Number.isFinite(e) || !Number.isFinite(t)
    ? `incomplete`
    : e >= t
      ? `order`
      : t > n
        ? `future`
        : null
}
export {
  dateValue,
  relativePeriods,
  booleanText,
  sameValue,
  timestampFromFields,
  floorMinute,
  formatAge,
  lastReadingAge,
  periodRange,
  timeTicks,
  validInterval,
  calendarPeriods,
  timeValue,
}
