type GaugeTone = 'positive' | 'caution' | 'critical' | 'neutral'

interface GaugeBand {
  from: number
  label: string
  to: number
  tone: GaugeTone
}

/** Posición de `value` entre `min` y `max`, limitada al intervalo 0-1. */
function getGaugeShare(value: number, min: number, max: number) {
  const range = max - min
  if (range <= 0) return 0
  return Math.min(1, Math.max(0, (value - min) / range))
}

function getGaugeBand(value: number, bands: GaugeBand[]) {
  if (bands.length === 0) return undefined
  const found = bands.find(
    (band, index) =>
      value >= band.from &&
      (value < band.to || (index === bands.length - 1 && value <= band.to)),
  )
  if (found) return found
  return value < bands[0].from ? bands[0] : bands[bands.length - 1]
}

function getWeightedScore(items: { score: number; weight: number }[]) {
  const total = items.reduce((sum, item) => sum + item.weight, 0)
  if (total <= 0) return 0
  return items.reduce((sum, item) => sum + item.score * item.weight, 0) / total
}

interface NpsResponses {
  /** Puntuaciones de 0 a 6. */
  detractors: number
  /** Puntuaciones de 7 a 8. */
  passives: number
  /** Puntuaciones de 9 a 10. */
  promoters: number
}

/** Net Promoter Score: diferencia entre promotores y detractores, de -100 a 100. */
function getNps({ detractors, passives, promoters }: NpsResponses) {
  const total = detractors + passives + promoters
  if (total === 0) {
    return { detractors: 0, passives: 0, promoters: 0, score: 0, total }
  }
  const shares = {
    detractors: detractors / total,
    passives: passives / total,
    promoters: promoters / total,
  }
  return {
    ...shares,
    score: Math.round((shares.promoters - shares.detractors) * 100),
    total,
  }
}

export { getGaugeBand, getGaugeShare, getNps, getWeightedScore }
export type { GaugeBand, GaugeTone, NpsResponses }
