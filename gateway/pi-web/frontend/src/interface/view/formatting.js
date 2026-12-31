import {
  ca as caCalendarLocale,
  enGB as enGBCalendarLocale,
  es as esCalendarLocale,
  eu as euCalendarLocale,
  gl as glCalendarLocale,
  oc as ocCalendarLocale,
} from 'date-fns/locale'
import { historyGroups as deviceLabels } from '@/lib/history-selection'
import settingsCopy from '@/review/admin-copy.catalog'
import interfaceMessages from '@/locales/messages.catalog'
function mergeLocaleMessages(e, t) {
  if (t == null || t === e) return e
  if (!e || typeof e != `object` || Array.isArray(e) || typeof t != `object`) return t
  let n = t
  return Object.fromEntries(
    Object.entries(e).map(([e, t]) => [e, mergeLocaleMessages(t, Object.hasOwn(n, e) ? n[e] : void 0)]),
  )
}
function localize(e, t = locale) {
  return mergeLocaleMessages(e.es, e[t])
}
function resolveDateLocale(e) {
  if (Intl.DateTimeFormat.supportedLocalesOf(locale).length) return new Intl.DateTimeFormat(locale, e)
  let { dateStyle: t, timeStyle: n, ...r } = e
  if (t) {
    r.year = `numeric`
    r.month = `2-digit`
    r.day = `2-digit`
  } else {
    r.month &&= `2-digit`
  }
  if (n) {
    r.hour = `2-digit`
    r.minute = `2-digit`
    if (n !== `short`) {
      r.second = `2-digit`
    }
  }
  return new Intl.DateTimeFormat(locale, r)
}
function formatTimestamp(e, t = locale) {
  let n = timeFormats.get(t)
  if (!n) {
    n = new Intl.PluralRules(t)
    timeFormats.set(t, n)
  }
  return n.select(e) === `one`
}
function formatRelativeTime(e, t, n = ``) {
  if (t === `eu`) {
    let t = e.match(/^[+−-]/)?.[0] ?? ``
    return {
      prefix: t + `%\xA0`,
      value: e.slice(t.length),
      suffix: n,
    }
  }
  return {
    prefix: ``,
    value: e,
    suffix: (t === `en` ? `` : t === `oc-aranes` ? ` ` : `\xA0`) + `%` + n,
  }
}
function humidityLabel(e) {
  return isHumidityUnit(e) ? `% ` + messages.network.relativeHumiditySymbol : e
}
function unitParts(e, t) {
  let n = isHumidityUnit(t)
  if (t !== `%` && !n)
    return {
      prefix: ``,
      value: e,
      suffix: t ? `\xA0` + t : ``,
    }
  let r = n ? `\xA0` + messages.network.relativeHumiditySymbol : ``
  return formatRelativeTime(e, locale, r)
}
function formattedValue(e, t) {
  let n = unitParts(e, t)
  return n.prefix + n.value + n.suffix
}
const availableLocales = [`es`, `en`, `ca`, `ca-valencia`, `eu`, `gl`, `oc-aranes`]
const isSupportedLocale = (e) => availableLocales.some((t) => t === e)
const documentLocale = typeof document === 'undefined' ? `es` : document.documentElement.lang
const locale = isSupportedLocale(documentLocale) ? documentLocale : `es`
const timeFormats = new Map()
const messages = interfaceMessages
const numericLocale = Intl.NumberFormat.supportedLocalesOf(locale).length ? locale : `ca`
const isHumidityUnit = (e) => e === `%RH` || e === `% HR`
const settingsLabels = settingsCopy
function parseNumber(e) {
  let t = e.trim().replace(`,`, `.`)
  if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(t)) return null
  let n = Number(t)
  return Number.isFinite(n) ? n : null
}
function decimalPlaces(e) {
  let [t, n = `0`] = String(e).toLowerCase().split(`e`)
  return Math.max(0, (t.split(`.`)[1]?.length ?? 0) - Number(n))
}
function stepValue(e, t, n = 1, r, i) {
  let a = parseNumber(e) ?? 0
  let o = Number.isFinite(n) && n > 0 ? n : 1
  let s = Math.max(decimalPlaces(o), decimalPlaces(a))
  let c = a + o * t
  if (!Number.isFinite(c)) return e
  let l = Number(s <= 100 ? c.toFixed(s) : c.toPrecision(15))
  return String(Math.min(i ?? 1 / 0, Math.max(r ?? -1 / 0, l)))
}
function roundValue(e, t, n, r) {
  let i = Math.min(20, r !== void 0 && Number.isFinite(r) && r > 0 ? decimalPlaces(r) : 0)
  return [e || `0`, ...[t, n].filter((e) => e !== void 0 && Number.isFinite(e)).map((e) => e.toFixed(i))]
}
function displayValue(e, t) {
  return (
    e?.trim() || (t == null ? `` : settingsLabels.operationDefaults.device.replace(`{index}`, String(t + 1)))
  )
}
function displayIdentity(e) {
  return [e.node, e.device].filter(Boolean).join(` · `)
}
function normalizeUnits(e) {
  return e === `C` ? `°C` : e === `%RH` ? `% HR` : e
}
function encodedValue(e) {
  let t = new TextEncoder().encode(e)
  return (
    t.length <= 8 &&
    Array.from(e).every((e) => e.codePointAt(0) >= 32 && e.codePointAt(0) !== 127) &&
    new TextDecoder().decode(t) === e
  )
}
const isWriteRecord = (e) => e.startsWith(`write:`)
function download(e, t, n) {
  let r = URL.createObjectURL(
    new Blob([t], {
      type: n,
    }),
  )
  let i = document.createElement(`a`)
  i.href = r
  i.download = e
  i.click()
  window.setTimeout(() => URL.revokeObjectURL(r), 1e3)
}
const calendarLocale = localize({
  es: esCalendarLocale,
  en: enGBCalendarLocale,
  ca: caCalendarLocale,
  'ca-valencia': caCalendarLocale,
  eu: euCalendarLocale,
  gl: glCalendarLocale,
  'oc-aranes': ocCalendarLocale,
})
export {
  numericLocale,
  settingsLabels,
  calendarLocale,
  deviceLabels,
  displayIdentity,
  displayValue,
  download,
  encodedValue,
  formatTimestamp,
  formattedValue,
  humidityLabel,
  locale,
  messages,
  normalizeUnits,
  parseNumber,
  resolveDateLocale,
  roundValue,
  stepValue,
  unitParts,
  isWriteRecord,
}
