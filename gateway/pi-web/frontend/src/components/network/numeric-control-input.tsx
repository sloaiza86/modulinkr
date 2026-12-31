import { useLayoutEffect, useRef, useState } from 'react'
import { formatMeasurement, measurementParts } from '@/lib/measurement'
import { numericWidthSamples } from '@/lib/number-input'
import { NumberInput } from '@/components/vibra/number-input'
import type { NumberInputProps } from '@/components/vibra/number-input'

export function NumericControlInput({ unit, ...props }: NumberInputProps & { unit: string }) {
  const parts = measurementParts('', unit)
  const prefix = parts.prefix.trimEnd()
  const suffix = parts.suffix.replace(/^\u00a0/, '')
  const group = useRef<HTMLDivElement>(null)
  const [stacked, setStacked] = useState(false)
  useLayoutEffect(() => {
    const element = group.current, label = element?.querySelector<HTMLElement>('[data-slot="number-input-suffix"]')
    if (!element || !label) return
    const context = document.createElement('canvas').getContext('2d')
    const measure = () => {
      if (!context) return
      const font = getComputedStyle(label)
      context.font = `${font.fontWeight} ${font.fontSize} ${font.fontFamily}`
      const input = element.querySelector('input')
      const inputStyle = input ? getComputedStyle(input) : font
      const padding = parseFloat(inputStyle.paddingLeft) + parseFloat(inputStyle.paddingRight)
      const suffixPadding = parseFloat(font.paddingInlineEnd)
      const prefixWidth = element.querySelector<HTMLElement>('[data-slot=number-input-prefix]')?.offsetWidth ?? 0
      const suffixWidth = context.measureText(suffix).width + (suffixPadding || 0)
      context.font = `${inputStyle.fontWeight} ${inputStyle.fontSize} ${inputStyle.fontFamily}`
      const editorWidth = Math.max(...numericWidthSamples(props.value, props.min, props.max, props.step).map(value => context.measureText(value).width)) + (padding || 0)
      const controlsWidth = element.querySelector<HTMLElement>('[data-slot=number-input-controls]')?.offsetWidth ?? 20
      setStacked(prefixWidth + suffixWidth + editorWidth + controlsWidth + 2 > element.clientWidth)
    }
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    measure()
    let disposed = false
    void document.fonts.ready.then(() => { if (!disposed) measure() })
    return () => { disposed = true; observer.disconnect() }
  }, [prefix, suffix, props.value, props.min, props.max, props.step])
  return <NumberInput {...props} containerRef={group} aria-valuetext={formatMeasurement(props.value, unit)}
    prefix={prefix} suffix={suffix} suffixPlacement={suffix && stacked ? 'below' : 'inline'} />
}
