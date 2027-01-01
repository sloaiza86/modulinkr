import type { HistoryPoint } from './demo-reading-history.ts'

// En WebKit las curvas de Bézier entre puntos a menos de un píxel pueden sobresalir
// del intervalo de la muestra. El tramo recto conserva sus instantes y sus valores.
export function historyInterpolation(points: readonly { timestamp: number }[], millisecondsPerPixel: number) {
  const dense = points.some((point, index) =>
    index > 0 && point.timestamp - points[index - 1].timestamp < millisecondsPerPixel)
  return dense ? 'linear' : 'monotoneX'
}

export function minMaxHistory(data: readonly HistoryPoint[], width: number): HistoryPoint[] {
  data = data.map((point) => point.value !== null && !Number.isFinite(point.value) ? { ...point, value: null } : point)
  if (data.length < 3 || !Number.isFinite(width) || width <= 0) return [...data]
  const buckets = Math.max(1, Math.floor(width / 4))
  if (data.length <= buckets * 2 + 2) return [...data]
  const start = data[0].timestamp
  const span = data.at(-1)!.timestamp - start
  if (span <= 0) return [...data]
  const keep = new Set<number>([0, data.length - 1])
  let bucket = -1
  let min = -1
  let max = -1
  let previousValid = -1
  const flush = () => {
    if (min >= 0) keep.add(min)
    if (max >= 0) keep.add(max)
    min = max = -1
  }
  for (let index = 0; index < data.length; index++) {
    const point = data[index]
    if (point.value === null || !Number.isFinite(point.value)) {
      flush()
      if (previousValid >= 0) keep.add(previousValid)
      if (index === 0 || data[index - 1].value !== null || index === data.length - 1 || data[index + 1].value !== null) keep.add(index)
      previousValid = -1
      bucket = -1
      continue
    }
    if (previousValid < 0) keep.add(index)
    const nextBucket = Math.min(buckets - 1, Math.floor((point.timestamp - start) / span * buckets))
    if (bucket !== nextBucket) {
      flush()
      bucket = nextBucket
    }
    if (min < 0 || point.value < data[min].value!) min = index
    if (max < 0 || point.value > data[max].value!) max = index
    previousValid = index
  }
  flush()
  if (previousValid >= 0) keep.add(previousValid)
  return [...keep].sort((a, b) => a - b).map((index) => data[index])
}
