import { measurementParts } from '@/lib/measurement'

export function MeasurementValue({ value, unit, unitClassName }: { value: string; unit: string; unitClassName: string }) {
  const parts = measurementParts(value, unit)
  return <>
    {parts.prefix && <span className={unitClassName}>{parts.prefix}</span>}
    {parts.value}
    {parts.suffix && <span className={unitClassName}>{parts.suffix}</span>}
  </>
}
