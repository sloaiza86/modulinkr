import { useEffect, useRef, useState } from 'react';
import { Alert, AlertDescription } from "@/components/ui/alert.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Spinner } from "@/components/ui/spinner";
import messages from "@/locales/messages.catalog.ts";
import copy from "@/locales/wifi-recovery.catalog.ts";
const recoveryEndpoint = '/api/wifi-recovery';
const pollIntervalMs = 2_000;
const requestTimeoutMs = 8_000;
export function WifiRecovery({ logo }) {
    const [phase, setPhase] = useState('checking');
    const [ssid, setSsid] = useState('');
    const [password, setPassword] = useState('');
    const [error, setError] = useState('');
    const [invalidField, setInvalidField] = useState(null);
    const ssidInput = useRef(null);
    const passwordInput = useRef(null);
    const pending = phase === 'checking' || phase === 'submitting' || phase === 'connecting';
    const blocked = pending || phase === 'unavailable' || phase === 'unconfirmed';
    const notice = phase === 'failed' ? copy.failed
        : phase === 'unavailable' ? copy.unavailable
            : phase === 'unconfirmed' ? copy.unconfirmed
                : error;
    useEffect(() => {
        document.title = copy.pageTitle;
    }, []);
    useEffect(() => {
        if (invalidField === 'ssid')
            ssidInput.current?.focus();
        if (invalidField === 'password')
            passwordInput.current?.focus();
    }, [invalidField]);
    useEffect(() => {
        if (phase !== 'checking' && phase !== 'connecting')
            return;
        const controller = new AbortController();
        let timer;
        async function readStatus() {
            try {
                const response = await fetch(recoveryEndpoint, {
                    cache: 'no-store',
                    credentials: 'omit',
                    redirect: 'error',
                    signal: AbortSignal.any([controller.signal, AbortSignal.timeout(requestTimeoutMs)]),
                });
                if (!response.ok)
                    throw new Error('wifi_recovery_status_unavailable');
                const { state } = await response.json();
                if (controller.signal.aborted)
                    return;
                if (state === 'failed' || state === 'idle' || state === 'connecting')
                    setPhase(state);
                else
                    throw new Error('wifi_recovery_status_invalid');
                if (phase !== 'connecting' || state !== 'connecting')
                    return;
            }
            catch {
                if (controller.signal.aborted)
                    return;
                if (phase === 'checking') {
                    setPhase('unavailable');
                    return;
                }
            }
            timer = window.setTimeout(readStatus, pollIntervalMs);
        }
        if (phase === 'checking')
            void readStatus();
        else
            timer = window.setTimeout(readStatus, pollIntervalMs);
        return () => {
            controller.abort();
            window.clearTimeout(timer);
        };
    }, [phase]);
    async function submit(event) {
        event.preventDefault();
        if (blocked)
            return;
        setError('');
        setInvalidField(null);
        if (!ssid) {
            setPhase('idle');
            setInvalidField('ssid');
            ssidInput.current?.focus();
            return;
        }
        setPhase('submitting');
        try {
            const response = await fetch(recoveryEndpoint, {
                method: 'POST',
                cache: 'no-store',
                credentials: 'omit',
                redirect: 'error',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ ssid, password }),
                signal: AbortSignal.timeout(requestTimeoutMs),
            });
            if (response.status === 202) {
                setPassword('');
                setPhase('connecting');
                return;
            }
            const result = await response.json();
            if (result.error === 'busy') {
                setPassword('');
                setPhase('connecting');
            }
            else if (result.error === 'recovery_unavailable') {
                setPhase('unavailable');
            }
            else {
                setPhase('idle');
                if (result.error === 'invalid') {
                    if (result.field === 'ssid' || result.field === 'password')
                        setInvalidField(result.field);
                    else
                        setError(copy.invalid);
                }
                else
                    setError(copy.attemptUnavailable);
            }
        }
        catch {
            setPassword('');
            setPhase('unconfirmed');
        }
    }
    return (<div className="flex min-h-svh items-center justify-center bg-muted/40 p-6">
      <main className="flex w-full flex-col items-center gap-6">
        <img src={logo} alt={messages.login.brand} width={1342} height={531} className="mx-auto h-auto w-full max-w-56 md:max-w-64"/>
        <Card className="w-full max-w-sm [--card-spacing:--spacing(6)]">
          <form aria-labelledby="wifi-recovery-title" noValidate className="flex min-w-0 flex-col gap-6" onSubmit={(event) => { void submit(event); }}>
            <CardHeader className="gap-2 text-center">
              <CardTitle><h1 id="wifi-recovery-title" className="text-balance text-xl font-semibold tracking-tight">{copy.title}</h1></CardTitle>
              <CardDescription>{copy.connectionNotice}</CardDescription>
            </CardHeader>
            <CardContent>
              <FieldGroup>
                {notice && <Alert variant="destructive"><AlertDescription>{notice}</AlertDescription></Alert>}
                <Field data-invalid={invalidField === 'ssid' || undefined} data-disabled={blocked || undefined}>
                  <FieldLabel htmlFor="wifi-recovery-ssid">{copy.ssid}</FieldLabel>
                  <Input id="wifi-recovery-ssid" name="ssid" ref={ssidInput} value={ssid} autoComplete="off" autoCapitalize="none" autoCorrect="off" spellCheck={false} controlSize="comfortable" required disabled={blocked} aria-invalid={invalidField === 'ssid' || undefined} aria-describedby={invalidField === 'ssid' ? 'wifi-recovery-ssid-error' : undefined} onChange={(event) => {
            setSsid(event.currentTarget.value);
            if (invalidField === 'ssid')
                setInvalidField(null);
        }}/>
                  {invalidField === 'ssid' && <FieldError id="wifi-recovery-ssid-error">{copy.invalidSsid}</FieldError>}
                </Field>
                <Field data-invalid={invalidField === 'password' || undefined} data-disabled={blocked || undefined}>
                  <FieldLabel htmlFor="wifi-recovery-password">{copy.password}</FieldLabel>
                  <Input id="wifi-recovery-password" name="password" ref={passwordInput} type="password" value={password} autoComplete="off" controlSize="comfortable" disabled={blocked} aria-invalid={invalidField === 'password' || undefined} aria-describedby={invalidField === 'password' ? 'wifi-recovery-password-error' : 'wifi-recovery-password-help'} onChange={(event) => {
            setPassword(event.currentTarget.value);
            if (invalidField === 'password')
                setInvalidField(null);
        }}/>
                  {invalidField === 'password'
            ? <FieldError id="wifi-recovery-password-error">{copy.invalidPassword}</FieldError>
            : <FieldDescription id="wifi-recovery-password-help">{copy.passwordHelp}</FieldDescription>}
                </Field>
                <Button type="submit" size="comfortable" className="w-full" disabled={blocked}>
                  {pending && <Spinner data-icon="inline-start" aria-hidden="true" role={undefined} aria-label={undefined} className="motion-reduce:animate-none"/>}
                  {phase === 'checking' ? copy.checking : pending ? copy.connecting : copy.connect}
                </Button>
              </FieldGroup>
            </CardContent>
          </form>
        </Card>
        <p role="status" className="sr-only">{phase === 'checking' ? copy.checking : pending ? copy.connecting : ''}</p>
      </main>
    </div>);
}
