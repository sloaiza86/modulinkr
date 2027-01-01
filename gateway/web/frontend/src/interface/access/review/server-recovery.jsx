import { useEffect, useRef, useState } from 'react';
import messages from "@/locales/messages.catalog.ts";
import { Button } from "@/components/ui/button.tsx";
import { buttonVariants } from "@/components/ui/button-variants.ts";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Spinner } from "@/components/ui/spinner";
import { backupPost } from "@/lib/backup-api.ts";
import { ServerRestore } from "@/interface/access/review/backup-settings.jsx";
import { backupError, copy, labels } from "@/review/backup-settings-copy";
export default function ServerRecovery({ logo }) {
    const [recovery, setRecovery] = useState(null);
    const [code, setCode] = useState('');
    const [checking, setChecking] = useState(false);
    const [error, setError] = useState('');
    const pending = useRef(false);
    useEffect(() => { document.title = copy.recoverServer; }, []);
    async function unlock(event) {
        event.preventDefault();
        if (pending.current || !code.trim())
            return;
        pending.current = true;
        setChecking(true);
        setError('');
        try {
            const result = await backupPost('local', '/unlock', { recovery_code: code.trim() });
            if (result.authorized !== true)
                throw new Error();
            setCode('');
            setRecovery({ server: result.server });
        }
        catch (value) {
            setError(backupError(value));
        }
        finally {
            pending.current = false;
            setChecking(false);
        }
    }
    return <main className="flex min-h-svh items-center justify-center bg-muted/40 p-4 sm:p-6">
    <div className="flex w-full max-w-lg flex-col gap-6">
      <img src={logo} alt={messages.login.brand} width={1471} height={256} className="mx-auto h-auto w-full max-w-56 md:max-w-64"/>
      <Card className="min-w-0">
        <CardHeader><CardTitle><h1>{copy.recoverServer}</h1></CardTitle></CardHeader>
        <CardContent className="flex flex-col gap-5">
          {recovery ? <ServerRestore access="local" server={recovery.server} onExpired={() => {
                setRecovery(null);
                setError(copy.errors.backup_session_expired);
            }}/> : <form onSubmit={unlock}>
            <FieldGroup>
              <Field>
                <FieldLabel htmlFor="server-recovery-code">{labels.recoveryCode}</FieldLabel>
                <Input id="server-recovery-code" type="password" autoComplete="off" required value={code} disabled={checking} onChange={event => { setCode(event.currentTarget.value); setError(''); }}/>
              </Field>
              {error && <FieldError role="alert">{error}</FieldError>}
              <div className="flex justify-end">
                <Button type="submit" disabled={checking || !code.trim()}>{checking && <Spinner data-icon="inline-start" aria-label={labels.checkingAccess}/>}{labels.continue}</Button>
              </div>
            </FieldGroup>
          </form>}
        </CardContent>
        <CardFooter><a href="/login" className={buttonVariants({ variant: 'ghost' })}>{labels.backToLogin}</a></CardFooter>
      </Card>
    </div>
  </main>;
}
