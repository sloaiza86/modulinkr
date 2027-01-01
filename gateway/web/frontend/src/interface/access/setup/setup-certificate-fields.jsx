import { useState } from 'react';
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/interface/access/components/ui/select.jsx";
import { localCertificate } from "@/setup/setup-client";
const modes = ['local', 'public_acme', 'organization'];
const gatewayModes = modes.filter(mode => mode !== 'public_acme');
const material = ['certificate', 'key', 'authority'];
export function SetupCertificateFields({ role, copy, value, fallbackHost, helpBelowAddress = false, onChange }) {
    const [invalid, setInvalid] = useState('');
    const labels = copy.certificateSetup;
    const prefix = `setup-${role}-tls`;
    const modeHelp = <FieldDescription id={`${prefix}-mode-help`}>
    {value.mode === 'public_acme' ? labels[role].acme : labels.help[value.mode]}
  </FieldDescription>;
    return (<FieldGroup className={helpBelowAddress ? 'gap-4' : undefined}>
      <Field>
        <FieldLabel htmlFor={`${prefix}-mode`}>{labels.source}</FieldLabel>
        <Select value={value.mode} items={labels.modes} onValueChange={mode => {
            if (!mode)
                return;
            setInvalid('');
            onChange({ ...localCertificate, mode, host: value.host });
        }}>
          <SelectTrigger id={`${prefix}-mode`} aria-describedby={`${prefix}-mode-help`} className="w-full">
            <SelectValue />
          </SelectTrigger>
          <SelectContent align="start" alignItemWithTrigger={false}>
            <SelectGroup>
              {(role === 'gateway' ? gatewayModes : modes).map(mode => <SelectItem key={mode} value={mode}>{labels.modes[mode]}</SelectItem>)}
            </SelectGroup>
          </SelectContent>
        </Select>
        {(role === 'server' || !helpBelowAddress) && modeHelp}
      </Field>
      {role === 'gateway' && <Field>
        <FieldLabel htmlFor={`${prefix}-host`}>{labels.gateway.host}</FieldLabel>
        <Input id={`${prefix}-host`} value={value.host} placeholder={fallbackHost} autoCapitalize="none" autoComplete="off" spellCheck={false} onChange={event => onChange({ ...value, host: event.target.value })}/>
        {helpBelowAddress && modeHelp}
      </Field>}
      {value.mode === 'organization' && material.map(name => (<Field key={name} data-invalid={invalid === name || undefined}>
          <FieldLabel htmlFor={`${prefix}-${name}`}>{labels[name]}</FieldLabel>
          <Input id={`${prefix}-${name}`} type="file" accept=".pem,.crt,.cer,.key" required={name !== 'authority' && !value[name]} aria-invalid={invalid === name || undefined} onChange={event => {
                const file = event.target.files?.[0];
                const input = event.target;
                if (!file || file.size > 32768) {
                    setInvalid(file ? name : '');
                    input.setCustomValidity(file ? labels.invalidFile : '');
                    onChange(current => ({ ...current, [name]: '' }));
                    return;
                }
                input.setCustomValidity(labels.readingFile);
                void file.text().then(content => {
                    if (input.files?.[0] !== file)
                        return;
                    setInvalid('');
                    input.setCustomValidity('');
                    onChange(current => ({ ...current, [name]: content }));
                }).catch(() => {
                    input.setCustomValidity(labels.invalidFile);
                    setInvalid(name);
                    onChange(current => ({ ...current, [name]: '' }));
                });
            }}/>
          {invalid === name ? <FieldDescription role="alert">{labels.invalidFile}</FieldDescription>
                : name === 'authority' && <FieldDescription>{labels.authorityHelp}</FieldDescription>}
        </Field>))}
    </FieldGroup>);
}
