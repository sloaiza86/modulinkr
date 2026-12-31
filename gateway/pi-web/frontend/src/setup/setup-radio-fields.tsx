import { Checkbox } from '@/components/ui/checkbox'
import { Field, FieldDescription, FieldError, FieldLabel } from '@/components/ui/field'
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { NumberInput } from '@/components/vibra/number-input'
import type { SetupCopy } from './setup-copy'
import { bandwidths, frequencyRange, radioDefaults, radioLimits, radioRegions, type RadioDraft } from './setup-radio'

export function SetupRadioFields({ draft, copy, busy, restore, invalid, onChange }: {
  draft: RadioDraft
  copy: SetupCopy
  busy: boolean
  restore: boolean
  invalid?: keyof RadioDraft
  onChange: (draft: RadioDraft) => void
}) {
  const text = copy.radio
  const selected = draft.region && radioRegions[draft.region]
  const mismatch = Boolean(selected && draft.band && draft.band !== selected.band)
  function numberField(field: keyof typeof radioLimits | 'frequency_hz', [min, max]: readonly [number, number]) {
    const id = 'setup-radio-' + field
    return <Field data-invalid={invalid === field || undefined}>
      <FieldLabel htmlFor={id}>{text[field]}</FieldLabel>
      <NumberInput id={id} min={min} max={max} step={1} value={draft[field]} disabled={busy}
        stepLabels={text} aria-invalid={invalid === field || undefined}
        onValueChange={value => onChange({ ...draft, [field]: value })} />
    </Field>
  }
  return <>
    <div className={restore ? 'min-w-0' : 'setup-radio-grid'}>
      {!restore && <Field>
        <FieldLabel htmlFor="setup-radio-region">{text.region}</FieldLabel>
        <Select<RadioDraft['region']> value={draft.region || null} disabled={busy}
          onValueChange={value => { if (value && value !== draft.region) onChange(radioDefaults(value)) }}>
          <SelectTrigger id="setup-radio-region" className="w-full"
            aria-describedby={selected ? 'setup-radio-guidance' : undefined}>
            <SelectValue placeholder={text.chooseRegion} />
          </SelectTrigger>
          <SelectContent align="start" alignItemWithTrigger={false}>
            <SelectGroup>{Object.keys(radioRegions).map(value => <SelectItem key={value} value={value}>{value}</SelectItem>)}</SelectGroup>
          </SelectContent>
        </Select>
      </Field>}
      <Field data-invalid={mismatch || undefined}>
        <FieldLabel htmlFor="setup-radio-band">{text.band}</FieldLabel>
        <Select<RadioDraft['band']> value={draft.band || null} disabled={(!restore && !selected) || busy}
          onValueChange={band => { if (band) onChange({ ...draft, band, confirmed: false }) }}>
          <SelectTrigger id="setup-radio-band" className="w-full" aria-invalid={mismatch || undefined}
            aria-describedby={mismatch ? 'setup-radio-mismatch' : selected ? 'setup-radio-guidance' : undefined}>
            <SelectValue placeholder={text.chooseBand} />
          </SelectTrigger>
          <SelectContent align="start" alignItemWithTrigger={false}>
            <SelectGroup>{['HF', 'LF'].map(value => <SelectItem key={value} value={value}>{value}</SelectItem>)}</SelectGroup>
          </SelectContent>
        </Select>
      </Field>
      {selected && <FieldDescription id="setup-radio-guidance" className="col-span-full" aria-live="polite">
        {text.hardware.replace('{min}', String(selected.min / 1000000)).replace('{max}', String(selected.max / 1000000))
          .replace('{band}', selected.band)}{' '}
        {selected.base ? text.nodeBase.replace('{base}', selected.base) : text.checkVariant}
      </FieldDescription>}
      {mismatch && <FieldError id="setup-radio-mismatch" className="col-span-full" role="alert">{copy.errors.setup_radio_band_mismatch}</FieldError>}
    </div>
    {!restore && draft.region &&
      <div className="setup-radio-grid">
        {numberField('frequency_hz', frequencyRange(draft.region, draft.bw_khz))}
        <Field>
          <FieldLabel htmlFor="setup-radio-bw">{text.bw_khz}</FieldLabel>
          <Select<RadioDraft['bw_khz']> value={draft.bw_khz} disabled={busy}
            onValueChange={value => { if (value) onChange({ ...draft, bw_khz: value }) }}>
            <SelectTrigger id="setup-radio-bw" className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent align="start" alignItemWithTrigger={false}>
              <SelectGroup>{bandwidths.map(value => <SelectItem key={value} value={value}>{value}</SelectItem>)}</SelectGroup>
            </SelectContent>
          </Select>
        </Field>
        {numberField('sf', radioLimits.sf)}
        {numberField('tx_power_dbm', radioLimits.tx_power_dbm)}
        {numberField('network_id', radioLimits.network_id)}
        {numberField('max_ttl', radioLimits.max_ttl)}
      </div>}
    {(restore || draft.region) &&
      <Field orientation="horizontal">
        <Checkbox id="setup-radio-confirmed" checked={draft.confirmed} disabled={busy || !draft.band || mismatch}
          onCheckedChange={checked => onChange({ ...draft, confirmed: checked === true })} />
        <FieldLabel htmlFor="setup-radio-confirmed">{restore ? text.restoreConfirmed : text.confirmed}</FieldLabel>
      </Field>}
  </>
}
