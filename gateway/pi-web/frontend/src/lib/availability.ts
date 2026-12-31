export type AvailabilityInterval = { startMs: number; endMs: number; available: boolean | null }

export function availabilityPercentage(intervals: readonly AvailabilityInterval[], startMs: number, endMs: number): number | null {
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs <= startMs) return null
  if (intervals.some((interval) => !Number.isFinite(interval.startMs) || !Number.isFinite(interval.endMs) || interval.endMs <= interval.startMs)) return null

  const windowIntervals = intervals
    .filter((interval) => interval.endMs > startMs && interval.startMs < endMs)
    .map((interval) => ({ ...interval, startMs: Math.max(startMs, interval.startMs), endMs: Math.min(endMs, interval.endMs) }))
    .sort((a, b) => a.startMs - b.startMs)
  let cursor = startMs
  let availableMs = 0
  for (const interval of windowIntervals) {
    if (interval.startMs < cursor) return null
    if (interval.available) availableMs += interval.endMs - interval.startMs
    cursor = interval.endMs
  }
  return availableMs / (endMs - startMs) * 100
}
