import { numericLocale } from './formatting.js'
import { networkText } from './labels.js'

export const radioDashes = '2 4'
export const historyNumber = new Intl.NumberFormat(numericLocale, { maximumSignificantDigits: 10 })

export function radioLegend() {
  return [
    { value: networkText.common.lora, color: 'var(--foreground)', payload: { strokeWidth: 2 } },
    { value: networkText.common.nbiot, color: 'var(--foreground)', payload: { strokeWidth: 2, strokeDasharray: radioDashes } },
  ]
}

function appendAvailabilitySlice(e, t, n) {
  if (
    !Number.isFinite(t) ||
    !Number.isFinite(n) ||
    n <= t ||
    e.some((e) => !Number.isFinite(e.startMs) || !Number.isFinite(e.endMs) || e.endMs <= e.startMs)
  )
    return null
  let r = e
    .filter((e) => e.endMs > t && e.startMs < n)
    .map((e) => ({
      ...e,
      startMs: Math.max(t, e.startMs),
      endMs: Math.min(n, e.endMs),
    }))
    .sort((e, t) => e.startMs - t.startMs)
  let i = t
  let a = 0
  for (let e of r) {
    if (e.startMs < i) return null
    if (e.available) {
      a += e.endMs - e.startMs
    }
    i = e.endMs
  }
  return (a / (n - t)) * 100
}
const resourceThresholds = {
  cpu: {
    warning: 80,
    critical: 95,
  },
  memory: {
    warning: 80,
    critical: 90,
  },
  storage: {
    warning: 80,
    critical: 95,
  },
  dutyCycle: {
    warning: 8,
    critical: 9.5,
  },
}
function connectionSegments(e, t) {
  let n = []
  let r
  for (let i of e) {
    let e = i[t]
    let a = e !== null && e > 0 && i.total !== null ? (t === `lora` ? e : i.total) : null
    if (r?.value != null && i.timestamp > r.timestamp) {
      n.push({
        timestamp: i.timestamp,
        value: r.value,
      })
    }
    let o = {
      timestamp: i.timestamp,
      value: a,
    }
    n.push(o)
    r = o
  }
  return n
}
function availabilitySegments(e, t) {
  let n = t.end - t.start
  if (!Number.isFinite(t.start) || !Number.isFinite(t.end) || n <= 0) return []
  let r = 6e4
  let i = 60 * r
  let a = 24 * i
  let o = n <= i ? r : n <= a ? 15 * r : n <= 7 * a ? 6 * i : n <= 92 * a ? a : 7 * a
  let s = []
  for (let n = t.start; n < t.end; n += o) {
    let r = Math.min(n + o, t.end)
    let i = appendAvailabilitySlice(e, n, r)
    let a = i === null ? `unknown` : i === 100 ? `available` : i === 0 ? `unavailable` : `interrupted`
    s.push({
      startMs: n,
      endMs: r,
      percentage: i,
      state: a,
    })
  }
  return s
}
function normalizeProgress(e) {
  return [
    ...new Set([
      `UTC`,
      Intl.DateTimeFormat().resolvedOptions().timeZone,
      ...Intl.supportedValuesOf(`timeZone`),
      ...(e ? [e] : []),
    ]),
  ].map((e) => ({
    value: e,
    label: e,
  }))
}
const clampProgress = (e) => Math.min(1, Math.max(0, e))
const gridOptions = {
  vertical: false,
  verticalCoordinatesGenerator: () => [],
}
export {
  availabilitySegments,
  clampProgress,
  connectionSegments,
  resourceThresholds,
  gridOptions,
  normalizeProgress,
}
