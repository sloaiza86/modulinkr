import { Field, FieldLabel, FieldDescription, FieldError } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { NumberInput } from "@/interface/controls/components/vibra/number-input.jsx";
import { CardHeader, CardTitle, CardAction, CardDescription } from "@/components/ui/card.tsx";
export function Header({ title, description, children }) {
    return <CardHeader className="svcHeader43">
    <CardTitle>{title}</CardTitle>
    {description && <CardDescription>{description}</CardDescription>}
    {children && <CardAction>{children}</CardAction>}
  </CardHeader>;
}
export function Line43({ state, id, name, label, help, limit = 253, disabled = false, type = 'text', placeholder, required = false }) {
    const value = state.draft[name], error = state.errors[id];
    const attrs = { id, disabled: !!state.busy || disabled, value, required, placeholder, 'aria-invalid': !!error || undefined, 'aria-describedby': error ? id + '-error' : help ? id + '-help' : undefined };
    return <Field data-invalid={!!error || undefined} className="svcField43">
  <FieldLabel htmlFor={id}>{label}</FieldLabel>
  {type === 'port' ? <NumberInput {...attrs} onValueChange={v => state.change(name, v)} min={1} max={65535} step={1}/> :
            <Input {...attrs} maxLength={limit} type={type} onChange={event => state.change(name, event.target.value)} autoCapitalize="none" spellCheck={false} autoComplete={type === 'password' ? 'new-password' : 'off'}/>}
  {error ? <FieldError id={id + '-error'}>{error}</FieldError> : help ? <FieldDescription id={id + '-help'}>{help}</FieldDescription> : null}
 </Field>;
}
