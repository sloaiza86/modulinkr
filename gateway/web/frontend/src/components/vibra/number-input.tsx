import type { ComponentProps, Ref } from 'react'
import { ChevronDownIcon, ChevronUpIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import { parseNumeric, stepNumeric } from '@/lib/number-input'
import { InputGroupInput } from '@/components/ui/input-group'
import messages from '@/locales/messages.catalog.ts'

// Adaptación de Number Input de Vibra UI. Procedencia y licencia en NOTICE.txt.
export type NumberInputProps = Omit<ComponentProps<'input'>, 'value' | 'defaultValue' | 'onChange' | 'min' | 'max' | 'step' | 'type' | 'size' | 'prefix'> & {
  value: string
  onValueChange: (value: string) => void
  min?: number
  max?: number
  step?: number
  prefix?: string
  suffix?: string
  suffixPlacement?: 'inline' | 'below'
  containerRef?: Ref<HTMLDivElement>
  stepLabels?: { increaseNumber: string; decreaseNumber: string }
}

export function NumberInput({ value, onValueChange, min, max, step, prefix, suffix, suffixPlacement = 'inline', containerRef, stepLabels = messages.network, disabled, readOnly, className, onKeyDown, ...props }: NumberInputProps) {
  const current = parseNumeric(value)
  const blocked = disabled || readOnly
  const atMax = max !== undefined && current !== null && current >= max
  const atMin = min !== undefined && current !== null && current <= min
  const below = suffixPlacement === 'below'
  const change = (direction: 1 | -1) => {
    if (!blocked) onValueChange(stepNumeric(value, direction, step, min, max))
  }
  return <div ref={containerRef} data-slot="number-input" data-disabled={disabled || undefined} data-unit-layout={below ? 'block' : 'inline'} className={cn(
    'flex w-full min-w-0 items-center rounded-lg border border-input transition-colors has-[input:disabled]:opacity-50 has-[input:disabled]:bg-input/50 has-[[data-slot=input-group-control]:focus-visible]:border-ring has-[[data-slot=input-group-control]:focus-visible]:ring-3 has-[[data-slot=input-group-control]:focus-visible]:ring-ring/50 has-[[aria-invalid=true]]:border-destructive has-[[aria-invalid=true]]:ring-3 has-[[aria-invalid=true]]:ring-destructive/20',
    below ? 'flex-wrap' : 'h-8',
  )}>
    {prefix && <span data-slot="number-input-prefix" aria-hidden="true" className="shrink-0 ps-2.5 text-sm whitespace-nowrap text-muted-foreground select-none">{prefix}</span>}
    <InputGroupInput {...props} type="text" inputMode="decimal" autoComplete="off" role="spinbutton" aria-valuenow={current ?? undefined} aria-valuetext={current === null ? undefined : props['aria-valuetext'] ?? [prefix, value, suffix].filter(Boolean).join(' ')} aria-valuemin={min} aria-valuemax={max} disabled={disabled} readOnly={readOnly} value={value} onChange={event => onValueChange(event.currentTarget.value.replace(',', '.'))} onKeyDown={event => {
      onKeyDown?.(event)
      if (event.defaultPrevented || blocked) return
      if (event.key === 'ArrowUp' || event.key === 'ArrowDown') { event.preventDefault(); change(event.key === 'ArrowUp' ? 1 : -1) }
    }} className={cn('min-w-0 flex-1 tabular-nums', below ? 'h-8' : 'h-full', className)} />
    {suffix && <span data-slot="number-input-suffix" aria-hidden="true" className={cn('text-sm text-muted-foreground select-none', below ? 'order-last basis-full px-2.5 py-1.5 whitespace-normal wrap-anywhere' : 'shrink-0 pe-2.5 whitespace-nowrap')}>{suffix}</span>}
    <div data-slot="number-input-controls" className={cn('flex w-5 shrink-0 flex-col justify-center self-stretch border-s border-input', below ? 'h-8' : 'h-full')}>
      <StepperButton label={stepLabels.increaseNumber} disabled={blocked || atMax} onClick={() => change(1)}><ChevronUpIcon className="size-3" /></StepperButton>
      <StepperButton label={stepLabels.decreaseNumber} disabled={blocked || atMin} onClick={() => change(-1)}><ChevronDownIcon className="size-3" /></StepperButton>
    </div>
  </div>
}

function StepperButton({ label, ...props }: ComponentProps<'button'> & { label: string }) {
  return <button type="button" tabIndex={-1} aria-label={label} data-slot="number-input-stepper" onMouseDown={event => event.preventDefault()} className="flex h-1/2 w-5 items-center justify-center text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-40" {...props} />
}
