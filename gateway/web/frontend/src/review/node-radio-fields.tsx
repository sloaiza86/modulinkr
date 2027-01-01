import { useId } from 'react'
import { Checkbox } from '@/components/ui/checkbox'
import { Field, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field'
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select'
import { nodeBaseVariants, radioIssue, type NodeRadioCheck } from '@/lib/node-radio'
import copy from '@/locales/node-radio.catalog'

export function NodeRadioFields({ check, disabled }: { check: NodeRadioCheck; disabled?: boolean }) {
  const id = useId()
  const { selected, deviceUid, region, change } = check
  const current = selected?.deviceUid === deviceUid && selected.region === region
    ? selected : { variant: '', antenna: false, deviceUid, region }
  const incompatible = radioIssue(current, deviceUid, region) === 'radio_variant_incompatible'
  return <FieldGroup className="min-w-0 gap-4">
    <Field data-invalid={incompatible}>
      <FieldLabel htmlFor={id}>{copy.label}</FieldLabel>
      <NativeSelect className="w-full min-w-0" id={id} disabled={disabled} required
        aria-invalid={incompatible} aria-describedby={incompatible ? id + '-error' : undefined}
        value={current.variant} onChange={event => change({ ...current, variant: event.target.value, antenna: false })}>
        <NativeSelectOption value="">{copy.choose}</NativeSelectOption>
        {Object.values(nodeBaseVariants).map(variant => <NativeSelectOption key={variant} value={variant}>
          {variant === 'AS923' ? copy.as923 : variant}
        </NativeSelectOption>)}
      </NativeSelect>
      {incompatible && <FieldError id={id + '-error'}>{copy.errors.radio_variant_incompatible}</FieldError>}
    </Field>
    <Field orientation="horizontal">
      <Checkbox id={id + '-antenna'} disabled={disabled || incompatible || !current.variant}
        checked={current.antenna} required onCheckedChange={antenna => change({ ...current, antenna })}/>
      <FieldLabel htmlFor={id + '-antenna'}>{copy.antenna.replace('{region}', region)}</FieldLabel>
    </Field>
  </FieldGroup>
}
