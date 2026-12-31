import { ArrowRight } from 'lucide-react';
import { useRef, useState } from 'react';
import { DownloadIcon, EyeIcon, EyeOffIcon } from 'lucide-react';
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@/components/ui/input-group.tsx";
import { Spinner } from "@/components/ui/spinner";
import { Toaster } from "@/interface/access/components/ui/toast.jsx";
import { createToastManager } from "@/components/ui/toast-manager";
import { useIsMobile } from "@/hooks/use-mobile";
import messages from "@/locales/messages.catalog.ts";
import identityCopy from "@/review/users-copy.catalog.ts";
export function LoginPreview({ logo, still = false, state, onEditPreview, onSubmitPreview, onCertificatePreview, onForgotPassword, copy }) {
    const t = { ...messages.login, forgotPassword: identityCopy.recovery.link, ...copy };
    const [username, setUsername] = useState('');
    const [passwordVisible, setPasswordVisible] = useState(false);
    const [missing, setMissing] = useState({ user: false, password: false });
    const [toastContainer, setToastContainer] = useState(null);
    const [fieldToast] = useState(() => createToastManager());
    const visibleError = useRef(null);
    const passwordGroupRef = useRef(null);
    const userRef = useRef(null);
    const passwordRef = useRef(null);
    const loading = state === 'loading';
    const isMobile = useIsMobile();
    function closeFieldError() {
        visibleError.current = null;
        fieldToast.close('login-required');
    }
    function showFieldError(field) {
        const anchor = field === 'user' ? userRef.current : passwordGroupRef.current;
        if (!anchor || visibleError.current === field)
            return;
        visibleError.current = field;
        fieldToast.add({
            id: 'login-required',
            title: field === 'user' ? t.usernameRequired : t.passwordRequired,
            type: 'error',
            priority: 'high',
            timeout: 0,
            data: { icon: null, variant: 'destructive' },
            positionerProps: {
                anchor,
                side: 'top',
                align: 'center',
                sideOffset: 12,
                collisionPadding: 16,
                positionMethod: 'fixed',
                collisionAvoidance: { side: 'flip', align: 'shift', fallbackAxisSide: 'start' },
            },
            onClose: () => { visibleError.current = null; },
        });
    }
    return (<div ref={setToastContainer} className="flex flex-col items-center gap-6" onBlur={(event) => {
            const viewport = toastContainer?.querySelector('[data-slot="toast-viewport"]');
            if (event.relatedTarget instanceof Node && viewport?.contains(event.relatedTarget))
                return;
            closeFieldError();
        }} onKeyDown={(event) => {
            if (event.key === 'Escape' && visibleError.current) {
                event.preventDefault();
                closeFieldError();
            }
        }}>
      <img src={logo} alt={t.brand} width={1342} height={531} className="mx-auto h-auto w-full max-w-56 md:max-w-64"/>
      <Card className="w-full max-w-sm [--card-spacing:--spacing(6)]">
        <form aria-labelledby="login-title" aria-busy={loading} noValidate className="flex min-w-0 flex-col gap-6" onSubmit={(event) => {
            event.preventDefault();
            if (loading)
                return;
            onEditPreview();
            const nextMissing = {
                user: !userRef.current?.value.trim(),
                password: !passwordRef.current?.value.length,
            };
            setMissing(nextMissing);
            if (nextMissing.user)
                setUsername('');
            if (nextMissing.user || nextMissing.password) {
                const field = nextMissing.user ? 'user' : 'password';
                if (field === 'user')
                    userRef.current?.focus();
                else
                    passwordRef.current?.focus();
                showFieldError(field);
                return;
            }
            closeFieldError();
            setPasswordVisible(false);
            onSubmitPreview(userRef.current.value, passwordRef.current.value);
        }}>
          <CardHeader className="gap-2 text-center">
            <CardTitle><h1 id="login-title" className="text-xl font-semibold tracking-tight">{t.title}</h1></CardTitle>
          </CardHeader>
          <CardContent>
            <FieldGroup>
              <Field data-invalid={missing.user || undefined} data-disabled={loading || undefined}>
                <FieldLabel htmlFor="user">{t.username}</FieldLabel>
                <Input ref={userRef} id="user" name="user" autoCapitalize="none" autoCorrect="off" spellCheck={false} value={username} autoComplete={still ? 'off' : 'username'} readOnly={still} controlSize="comfortable" required disabled={loading} aria-invalid={missing.user || undefined} aria-describedby={missing.user ? 'user-error' : undefined} onFocus={() => { if (missing.user)
        showFieldError('user'); }} onChange={(event) => {
            setUsername(event.currentTarget.value);
            if (event.currentTarget.value.trim()) {
                setMissing((previous) => ({ ...previous, user: false }));
                closeFieldError();
            }
            onEditPreview();
        }}/>
                {missing.user && <FieldError id="user-error" role={undefined} className="sr-only">{t.usernameRequired}</FieldError>}
              </Field>
              <Field data-invalid={missing.password || undefined} data-disabled={loading || undefined}>
                <FieldLabel htmlFor="pass">{t.password}</FieldLabel>
                <InputGroup ref={passwordGroupRef} controlSize="comfortable">
                  <InputGroupInput ref={passwordRef} id="pass" name="pass" type={passwordVisible ? 'text' : 'password'} autoComplete={still ? 'off' : 'current-password'} readOnly={still} required disabled={loading} aria-invalid={missing.password || undefined} aria-describedby={missing.password ? 'pass-error' : undefined} onFocus={() => { if (missing.password)
        showFieldError('password'); }} onChange={(event) => {
            if (event.currentTarget.value.length) {
                setMissing((previous) => ({ ...previous, password: false }));
                closeFieldError();
            }
            onEditPreview();
        }}/>
                  <InputGroupAddon align="inline-end">
                    <InputGroupButton type="button" size="icon-sm" aria-label={passwordVisible ? t.hidePassword : t.showPassword} title={passwordVisible ? t.hidePassword : t.showPassword} aria-controls="pass" disabled={loading} onClick={() => setPasswordVisible((visible) => !visible)}>
                      {passwordVisible ? <EyeOffIcon data-icon="inline-end" aria-hidden="true"/> : <EyeIcon data-icon="inline-end" aria-hidden="true"/>}
                    </InputGroupButton>
                  </InputGroupAddon>
                </InputGroup>
                {missing.password && <FieldError id="pass-error" role={undefined} className="sr-only">{t.passwordRequired}</FieldError>}
              </Field>
              <Field>
                <Button type="submit" size="comfortable" className="w-full" disabled={loading}>
                  {loading && <Spinner data-icon="inline-start" aria-hidden="true" role={undefined} aria-label={undefined} className="motion-reduce:animate-none"/>}
                  {loading ? t.submitting : state === 'connection' ? t.retry : t.submit}{!loading && <ArrowRight aria-hidden/>}
                </Button>
              </Field>
              {onForgotPassword && <Button type="button" variant="link" disabled={loading} onClick={onForgotPassword}>{t.forgotPassword}</Button>}
            </FieldGroup>
          </CardContent>
        </form>
      </Card>
      {onCertificatePreview && <div className="flex w-full max-w-sm flex-col items-center gap-1">
        <Button variant="link" type="button" onClick={onCertificatePreview}>
          <DownloadIcon data-icon="inline-start"/>{t.certificate}
        </Button>
        <FieldDescription className="max-w-80 text-center text-balance">{t.certificateHelp}</FieldDescription>
      </div>}
      <p role="status" aria-live="polite" className="sr-only">{loading ? t.loadingStatus : ''}</p>
      <Toaster mode={isMobile ? 'stacked' : 'anchored'} container={toastContainer} toastManager={fieldToast} timeout={0} limit={1} label={t.validationNotifications} closeLabel={t.closeError}/>
    </div>);
}
