import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { PhoneInput } from "@/interface/controls/components/identity/phone-input.jsx";
import { UserPhoto } from "@/interface/controls/components/identity/user-photo.jsx";
import copy from "@/review/users-copy.catalog.ts";
export function UserContactFields({ draft, errors, disabled, fixedUsername, onChange, onPhotoBusy, emailVerification, ownAccount = false }) {
    const fields = [
        { key: 'username', label: copy.fields.username, help: copy.usernameHelp, type: 'text', required: true },
        { key: 'name', label: copy.fields.name, type: 'text' },
        { key: 'email', label: copy.fields.email, help: copy.emailHelp, type: 'email', required: true },
        { key: 'mobile', label: copy.fields.mobile, help: copy.mobileHelp, type: 'tel', required: true },
    ];
    const renderField = (field) => {
        const error = errors[field.key];
        const locked = field.key === 'username' && fixedUsername;
        return <Field key={field.key} data-invalid={!!error || undefined} data-disabled={locked || undefined}>
      <FieldLabel htmlFor={`users-${field.key}`}>{field.label}</FieldLabel>
      {field.key === 'mobile' ? <PhoneInput id="users-mobile" name="mobile" required disabled={disabled} value={draft.mobile || undefined} onValueChange={value => onChange('mobile', value ?? '')} aria-invalid={!!error || undefined} aria-describedby={error ? 'users-mobile-help users-mobile-error' : 'users-mobile-help'}/> : <Input id={`users-${field.key}`} name={field.key} type={field.type} autoComplete="off" required={field.required && !locked} value={draft[field.key]} disabled={locked} aria-invalid={!!error || undefined} aria-describedby={[field.help && `users-${field.key}-help`, error && `users-${field.key}-error`, field.key === 'email' && emailVerification && 'users-email-verification'].filter(Boolean).join(' ') || undefined} onChange={event => onChange(field.key, event.target.value)}/>}
      {field.help && <FieldDescription id={`users-${field.key}-help`}>{field.help}</FieldDescription>}
      {error && <FieldError id={`users-${field.key}-error`}>{copy.errors[error]}</FieldError>}
      {field.key === 'email' && emailVerification}
    </Field>;
    };
    return <fieldset disabled={disabled} className="flex min-w-0 flex-col gap-5 border-0 p-0">
    <UserPhoto name={draft.name || draft.username} username={ownAccount ? draft.username : undefined} value={draft.photo ?? ''} disabled={disabled} onChange={photo => onChange('photo', photo)} onBusyChange={onPhotoBusy}/>
    {ownAccount ? <>
      <FieldGroup className="max-w-lg">{fields.filter(field => field.key === 'name').map(renderField)}</FieldGroup>
      <FieldSet className="gap-3">
        <FieldLegend variant="label">{copy.myAccountContact}</FieldLegend>
        <FieldGroup className="grid gap-5 sm:grid-cols-2">
          {fields.filter(field => field.key === 'email' || field.key === 'mobile').map(renderField)}
        </FieldGroup>
      </FieldSet>
    </> : <>
      <FieldDescription>{copy.contactRequired}</FieldDescription>
      <FieldGroup className="grid gap-5 sm:grid-cols-2">{fields.map(renderField)}</FieldGroup>
    </>}
  </fieldset>;
}
