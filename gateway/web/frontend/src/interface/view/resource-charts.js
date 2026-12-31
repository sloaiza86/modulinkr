import { locale, resolveDateLocale } from './formatting.js'
const shortTimeFormat = new Intl.DateTimeFormat(locale, {
  hour: `2-digit`,
  minute: `2-digit`,
})
const shortDateFormat = resolveDateLocale({
  day: `numeric`,
  month: `short`,
})
const axisDateFormat = (e, t) =>
  t.end - t.start <= 1728e5 ? shortTimeFormat.format(e) : shortDateFormat.format(e)
const availabilityStates = {
  available: `operational`,
  interrupted: `partial`,
  unavailable: `major`,
  unknown: `unknown`,
}
export { availabilityStates, axisDateFormat }
