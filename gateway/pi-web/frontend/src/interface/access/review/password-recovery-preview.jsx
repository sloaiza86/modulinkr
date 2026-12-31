import { useState } from 'react';
import { MailIcon } from 'lucide-react';
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import messages from "@/locales/messages.catalog.ts";
import copy from "@/review/users-copy.catalog.ts";
// Adaptación del formulario y la confirmación de Cnippet Forgot Password.
export function PasswordRecoveryPreview({ logo, delivery, onBack, requestEmail }) {
    const [busy, setBusy] = useState(false);
    const [email, setEmail] = useState(''), [sent, setSent] = useState(false), [error, setError] = useState('');
    return <div className="flex flex-col items-center gap-6">
    <img src={logo} alt={messages.login.brand} width={1342} height={531} className="mx-auto h-auto w-full max-w-56 md:max-w-64"/>
    <Card className="w-full max-w-sm [--card-spacing:--spacing(6)]"><CardHeader className="gap-2"><CardTitle><h1 className="text-xl font-semibold tracking-tight">{copy.recovery.title}</h1></CardTitle><CardDescription>{copy.recovery.liveHelp}</CardDescription></CardHeader><CardContent className="flex flex-col gap-5">
      {delivery === 'unavailable' ? <p className="text-sm">{copy.recovery.noSmtp}</p> : sent ? <div role="status" className="flex flex-col gap-4"><MailIcon className="size-5" aria-hidden/><p className="text-sm">{copy.recovery.sent}</p><Button variant="outline" onClick={() => { setSent(false); setError(''); }}>{copy.recovery.resend}</Button></div> : <form className="flex flex-col gap-5" noValidate onSubmit={async (event) => { event.preventDefault(); if (busy)
            return; if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
            setError(copy.errors.invalidEmail);
            document.getElementById('recovery-email')?.focus();
            return;
        }
        setBusy(true);
        try {
            await requestEmail(email.trim());
            setError('');
            setSent(true);
        }
        catch {
            setError(copy.recovery.failed);
        }
        finally {
            setBusy(false);
        }
      }}>
        <FieldGroup><Field data-invalid={!!error || undefined}><FieldLabel htmlFor="recovery-email">{copy.recovery.email}</FieldLabel><Input id="recovery-email" type="email" required autoComplete="email" value={email} aria-invalid={!!error || undefined} aria-describedby={error ? 'recovery-help recovery-error' : 'recovery-help'} onChange={event => { setEmail(event.target.value); setError(''); }}/><FieldDescription id="recovery-help">{copy.recovery.help}</FieldDescription>{error && <FieldError id="recovery-error">{error}</FieldError>}</Field></FieldGroup><Button type="submit" disabled={busy} busy={busy} className="w-full">{copy.recovery.send}</Button>
      </form>}
      <Button variant="link" onClick={onBack}>{copy.recovery.back}</Button>
    </CardContent></Card>
  </div>;
}
