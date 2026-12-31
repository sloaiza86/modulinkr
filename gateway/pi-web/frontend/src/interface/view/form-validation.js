function validateNetworkFields(e, t, n, r) {
  let i = {}
  for (let a of n) {
    let n = t[a]
    if (!n || n.type === `checkbox`) continue
    let o = String(e[a] ?? ``).trim()
    if (!o) {
      if (n.required) {
        i[a] = r.required
      }
      continue
    }
    if (n.type !== `number`) continue
    let s = Number(o)
    let c = n.min === void 0 ? void 0 : Number(n.min)
    let l = n.max === void 0 ? void 0 : Number(n.max)
    if (!Number.isFinite(s)) {
      i[a] = r.number
      continue
    }
    if ((c !== void 0 && s < c) || (l !== void 0 && s > l)) {
      i[a] =
        c !== void 0 && l !== void 0
          ? r.range.replace(`{min}`, String(c)).replace(`{max}`, String(l))
          : c === void 0
            ? r.max.replace(`{max}`, String(l))
            : r.min.replace(`{min}`, String(c))
      continue
    }
    let u = n.step === `any` ? 0 : Number(n.step ?? 1)
    let d = (s - (c ?? 0)) / u
    if (u > 0 && Math.abs(d - Math.round(d)) > 1e-7) {
      i[a] = r.step.replace(`{step}`, String(u))
    }
  }
  return i
}
export { validateNetworkFields }
