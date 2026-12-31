import { useContext } from 'react';
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/interface/controls/components/ui/select.jsx";
import { AdminSection } from "@/interface/controls/review/admin-primitives.jsx";
import { ReviewValidationContext } from "@/review/review-validation-context.ts";
import copy from "@/locales/node-map.catalog.ts";
export function NodeLocationFields({ values, set, devices, idPrefix = 'admin-' }) {
    const errors = useContext(ReviewValidationContext), t = copy.form;
    const source = String(values['f-location-source'] ?? 'none');
    const device = devices.find(item => item.values['device-address'] === values['f-location-device']);
    const reads = device?.operations.filter(item => item.kind === 'read' && ['read_holding_registers', 'read_input_registers'].includes(item.family)) ?? [];
    const select = (key, label, choices, change) => <Field data-invalid={!!errors[key]}><FieldLabel htmlFor={idPrefix + key}>{label}</FieldLabel>
      <Select items={choices} value={String(values[key] ?? (key === 'f-location-source' ? 'none' : key === 'f-location-fix-read' ? 'none' : '')) || null} onValueChange={value => { if (value !== null) {
        set(key, String(value));
        change?.(String(value));
    } }}>
        <SelectTrigger id={idPrefix + key} className="w-full" aria-invalid={!!errors[key]}><SelectValue placeholder={key === 'f-location-device' ? t.chooseDevice : t.choose}/></SelectTrigger>
        <SelectContent><SelectGroup>{choices.map(choice => <SelectItem key={choice.value} value={choice.value}>{choice.label}</SelectItem>)}</SelectGroup></SelectContent>
      </Select><FieldError>{errors[key]}</FieldError></Field>;
    const input = (key, label, min, max) => <Field data-invalid={!!errors[key]}><FieldLabel htmlFor={idPrefix + key}>{label}</FieldLabel>
      <Input id={idPrefix + key} type={key.endsWith('fix-values') ? 'text' : 'number'} step={key.endsWith('max-age') ? 1 : 'any'} min={min} max={max} value={String(values[key] ?? (key.endsWith('max-age') ? 60 : ''))} onChange={event => set(key, event.target.value)} aria-invalid={!!errors[key]}/>
      <FieldError>{errors[key]}</FieldError></Field>;
    const readingChoices = reads.map(item => ({ value: String(item.values['operation-id']), label: `${item.values['operation-name']} (${item.values['operation-id']})` }));
    return <AdminSection title={t.title}>
    {select('f-location-source', t.source, [{ value: 'none', label: t.none }, { value: 'fixed', label: t.fixed }, { value: 'modbus', label: t.modbus }], value => {
            if (value === 'modbus') {
                if (!values['f-location-max-age'])
                    set('f-location-max-age', '60');
                if (!values['f-location-fix-read'])
                    set('f-location-fix-read', 'none');
            }
        })}
    {source !== 'none' && <>
      <FieldGroup className="grid grid-cols-1 sm:grid-cols-2">
        {input('f-location-latitude', t.latitude, -90, 90)}{input('f-location-longitude', t.longitude, -180, 180)}
      </FieldGroup>
      <FieldDescription>{t.degrees}</FieldDescription>
      {source === 'modbus' && <>
        {select('f-location-device', t.device, devices.map(item => ({ value: String(item.values['device-address']), label: String(item.values['device-name']) })), () => {
                    set('f-location-latitude-read', '');
                    set('f-location-longitude-read', '');
                    set('f-location-fix-read', 'none');
                    set('f-location-fix-values', '');
                })}
        {!devices.length && <FieldDescription>{t.noDevices}</FieldDescription>}
        {device && !reads.length && <FieldDescription>{t.noReads}</FieldDescription>}
        <FieldGroup className="grid grid-cols-1 sm:grid-cols-2">
          {select('f-location-latitude-read', t.latitudeRead, readingChoices)}
          {select('f-location-longitude-read', t.longitudeRead, readingChoices)}
        </FieldGroup>
        {select('f-location-fix-read', t.fixRead, [{ value: 'none', label: t.noFix }, ...readingChoices])}
        {values['f-location-fix-read'] && values['f-location-fix-read'] !== 'none'
                    ? input('f-location-fix-values', t.validFixValues)
                    : <FieldDescription>{t.noFixHelp}</FieldDescription>}
        {input('f-location-max-age', t.maxAge, 1, 86400)}
      </>}
    </>}
  </AdminSection>;
}
