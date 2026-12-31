import { Checkbox } from '@/components/ui/checkbox'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import type { Locale } from '@/lib/locale'
import { setupCopy } from '@/setup/setup-copy'
import { backupSettingsLabels } from '@/review/backup-settings-copy'
import type { ServerAddress } from './server-address'

type Props = {
  id: string
  locale: Locale
  value: ServerAddress
  onChange: (value: ServerAddress) => void
  disabled: boolean
  invalid?: 'host' | 'ssh'
  help?: string
}

export function ServerAddressFields({ id, locale, value, onChange, disabled, invalid, help }: Props) {
  const labels = backupSettingsLabels(locale)
  const separate = value.ssh !== null
  const input = { disabled, autoComplete: 'off', autoCapitalize: 'none', autoCorrect: 'off', spellCheck: false, required: true }
  return (
    <div className="grid min-w-0 gap-3">
      <Field data-invalid={invalid === 'host' || undefined}>
        <FieldLabel htmlFor={id}>{labels.serverHost}</FieldLabel>
        <Input {...input} id={id} placeholder={setupCopy[locale].flowReview.host} value={value.host} aria-invalid={invalid === 'host' || undefined}
          aria-describedby={help ? id + '-help' : undefined}
          onChange={event => onChange({ ...value, host: event.currentTarget.value })}/>
        {help && <FieldDescription id={id + '-help'}>{help}</FieldDescription>}
      </Field>
      <Field orientation="horizontal" className="relative" data-disabled={disabled || undefined}>
        <Checkbox id={id + '-separate'} checked={separate} disabled={disabled}
          onCheckedChange={checked => onChange({ ...value, ssh: checked ? '' : null })}/>
        <FieldLabel className="after:absolute after:inset-x-0 after:-inset-y-2 after:content-['']" htmlFor={id + '-separate'}>{labels.useOtherSshAddress}</FieldLabel>
      </Field>
      {separate && (
        <Field data-invalid={invalid === 'ssh' || undefined}>
          <FieldLabel htmlFor={id + '-ssh'}>{labels.sshAddress}</FieldLabel>
          <Input {...input} id={id + '-ssh'} value={value.ssh ?? ''} aria-invalid={invalid === 'ssh' || undefined}
            onChange={event => onChange({ ...value, ssh: event.currentTarget.value })}/>
        </Field>
      )}
    </div>
  )
}
