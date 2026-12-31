export function parseNumeric(text: string): number | null {
  const normalized = text.trim().replace(',', '.')
  if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(normalized)) return null
  const value = Number(normalized)
  return Number.isFinite(value) ? value : null
}

function decimalPlaces(value: number): number {
  const [coefficient, exponent = '0'] = String(value).toLowerCase().split('e')
  return Math.max(0, (coefficient.split('.')[1]?.length ?? 0) - Number(exponent))
}

export function stepNumeric(text: string, direction: 1 | -1, step = 1, min?: number, max?: number): string {
  const current = parseNumeric(text) ?? 0
  const increment = Number.isFinite(step) && step > 0 ? step : 1
  const precision = Math.max(decimalPlaces(increment), decimalPlaces(current))
  const incremented = current + increment * direction
  if (!Number.isFinite(incremented)) return text
  const candidate = Number(precision <= 100 ? incremented.toFixed(precision) : incremented.toPrecision(15))
  return String(Math.min(max ?? Infinity, Math.max(min ?? -Infinity, candidate)))
}

export function numericWidthSamples(value: string, min?: number, max?: number, step?: number): string[] {
  const precision = Math.min(20, step !== undefined && Number.isFinite(step) && step > 0 ? decimalPlaces(step) : 0)
  return [value || '0', ...[min, max].filter((bound): bound is number => bound !== undefined && Number.isFinite(bound)).map(bound => bound.toFixed(precision))]
}
