import { AccountPasswordInput } from "@/interface/access/components/identity/account-password-input.jsx";
import { newPasswordIssue } from "@/lib/account-password.ts";
import { useEffect, useRef, useState } from 'react';
import { EyeIcon, EyeOffIcon } from 'lucide-react';
import { REGEXP_ONLY_DIGITS } from 'input-otp';
import { InputOTP, InputOTPSlot } from "@/components/ui/input-otp.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@/components/ui/input-group.tsx";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea.tsx";
import messages from "@/locales/messages.catalog.ts";
const t = messages.access;
const recoveryCopy = {
    verify_email: t.verifyEmail,
    invitation: t.invitation,
    password_reset: { confirmTitle: t.confirmRecovery, confirmHelp: t.confirmRecoveryHelp,
        completeTitle: t.recoveryComplete, completeHelp: t.recoveryCompleteHelp },
};
function PasswordPair({ loading, invalid, mismatch }) {
    const [visible, setVisible] = useState(false);
    const [value, setValue] = useState('');
    const [confirmation, setConfirmation] = useState('');
    if (loading && visible)
        setVisible(false);
    return <>
    <Field data-invalid={invalid || undefined}>
      <FieldLabel htmlFor="password-new">{t.newPassword}</FieldLabel>
      <AccountPasswordInput comfortable name="password-new" id="password-new" disabled={loading} required aria-invalid={invalid || undefined} aria-describedby={invalid ? 'access-error' : undefined} value={value} confirmation={confirmation} helpId="password-help" onChange={event => setValue(event.target.value)}/>
    </Field>
    <Field data-invalid={mismatch || undefined}>
      <FieldLabel htmlFor="password-confirm">{t.confirmPassword}</FieldLabel>
      <InputGroup controlSize="comfortable">
        <InputGroupInput id="password-confirm" name="password-confirm" type={visible ? 'text' : 'password'} value={confirmation} onChange={event => setConfirmation(event.target.value)} autoComplete="new-password" required disabled={loading} aria-invalid={mismatch || undefined} aria-describedby={mismatch ? 'access-error' : undefined}/>
        <InputGroupAddon align="inline-end"><InputGroupButton type="button" size="icon-sm" disabled={loading} aria-controls="password-confirm" aria-label={visible ? messages.login.hidePassword : messages.login.showPassword} onClick={() => setVisible(v => !v)}>
          {visible ? <EyeOffIcon /> : <EyeIcon />}</InputGroupButton></InputGroupAddon>
      </InputGroup>
    </Field>
  </>;
}
export function AccessSteps({ state, logo, loading, error, onSubmit, onRestart, embedded = false, cancelLabel, reviewCopy, submitLabel, submitSize = 'comfortable', inlineHelp, centerVerification = false }) {
    const t = { ...messages.access, ...reviewCopy };
    const [verificationCode, setVerificationCode] = useState('');
    const [confirmed, setConfirmed] = useState(false);
    const [validation, setValidation] = useState('');
    const [pendingChoice, setPendingChoice] = useState(null);
    const verifying = loading && pendingChoice === null;
    function chooseFactor(choice) {
        setPendingChoice(choice);
        onSubmit(choice);
    }
    const form = useRef(null);
    const { step } = state;
    const recovery = recoveryCopy[state.purpose ?? 'password_reset'] ?? recoveryCopy.password_reset;
    const passwordTitle = state.purpose === 'invitation' ? t.invitation.passwordTitle
        : state.purpose === 'password_reset' ? t.resetPasswordTitle : t.passwordTitle;
    const otpStep = step === "otp" || step === "configure_totp";
    const centered = centerVerification && otpStep;
    const compactRecovery = embedded && !!reviewCopy && step === 'configure_recovery_codes';
    const otpField = step === "configure_totp" ? "totp" : "otp";
    useEffect(() => {
        const target = form.current?.querySelector('input[required]') ?? form.current?.querySelector('textarea, button');
        target?.focus();
    }, [step]);
    const titles = {
        confirm_action: recovery.confirmTitle, recovery_complete: recovery.completeTitle, credentials: messages.login.password, update_password: passwordTitle, configure_totp: t.setupTitle, configure_recovery_codes: t.recoverySetupTitle,
        otp: t.otpTitle, recovery_code: t.recoveryTitle, select_factor: t.factorTitle, error: t.expiredTitle, expired: t.expiredTitle,
    };
    const failure = validation || (otpStep && verificationCode ? '' : error || (state.errors?.length ? t.invalidInput : ''));
    const invalidPassword = failure === t.passwordTooShort || failure === t.passwordTooLong || failure === t.passwordCharacters;
    useEffect(() => {
        if (otpStep && !loading && failure)
            form.current?.querySelector('#verification-code')?.focus();
    }, [otpStep, loading, failure]);
    const content = <form ref={form} onInput={() => { if (step === 'update_password')
        setValidation(''); }} aria-labelledby="access-title" aria-busy={loading} noValidate className="flex min-w-0 flex-col gap-6" onSubmit={event => {
            event.preventDefault();
            if (loading)
                return;
            const data = new FormData(event.currentTarget);
            const fields = {};
            for (const [key, value] of data)
                fields[key] = String(value);
            const missing = event.currentTarget.querySelector('input[required]:invalid');
            if (missing) {
                setValidation(t.required);
                missing.focus();
                return;
            }
            if (otpStep && !/^[0-9]{6}$/.test(String(fields[otpField] ?? ''))) {
                setValidation(t.otpInvalidLength);
                event.currentTarget.querySelector('#verification-code')?.focus();
                return;
            }
            if (step === 'update_password') {
                const issue = newPasswordIssue(String(fields['password-new'] ?? ''), String(fields['password-confirm'] ?? ''));
                if (issue) {
                    setValidation(issue === 'mismatch' ? t.passwordMismatch : t[issue]);
                    form.current?.querySelector(issue === 'mismatch' ? '#password-confirm' : '#password-new')?.focus();
                    return;
                }
            }
            if (step === 'configure_recovery_codes')
                fields.confirm = confirmed;
            if (step === 'confirm_action')
                fields.confirm = true;
            if (otpStep)
                setVerificationCode('');
            setValidation('');
            setPendingChoice(null);
            onSubmit(fields);
        }}>
        <CardHeader className={centered || !embedded || !reviewCopy ? 'gap-2 text-center' : 'gap-2'}><CardTitle><h1 id="access-title" className="text-xl font-semibold tracking-tight">{titles[step]}</h1></CardTitle></CardHeader>
        <CardContent><FieldGroup className={compactRecovery ? "gap-3" : undefined}>
          {step === 'confirm_action' && <FieldDescription>{recovery.confirmHelp}</FieldDescription>}
          {step === 'recovery_complete' && <FieldDescription>{recovery.completeHelp}</FieldDescription>}
          {step === 'credentials' && <Field><FieldLabel htmlFor="security-password">{messages.login.password}</FieldLabel><Input id="security-password" name="password" type="password" autoComplete="current-password" required disabled={loading}/></Field>}
          {step === 'update_password' && <>{!state.purpose && <FieldDescription>{t.passwordHelp}</FieldDescription>}<PasswordPair invalid={invalidPassword} mismatch={failure === t.passwordMismatch} loading={loading}/></>}
          {step === 'configure_totp' && <>
            <FieldDescription className={centered ? "text-center" : undefined}>{t.setupHelp}</FieldDescription>
            {state.totp_qr && /^[A-Za-z0-9+/=]+$/.test(state.totp_qr) && <img src={`data:image/png;base64,${state.totp_qr}`} alt={t.qrAlt} className="mx-auto size-48 max-w-full"/>}
            <Field className={centered ? "mx-auto max-w-64" : undefined}>
              <FieldLabel htmlFor="setup-key" className={centered ? "justify-center" : undefined}>{t.manualKey}</FieldLabel>
              {centered ? <Input id="setup-key" value={state.totp_secret_encoded ?? ''} readOnly className="text-center font-mono"/>
                : <Textarea id="setup-key" value={state.totp_secret_encoded ?? ''} readOnly rows={2} className="break-all font-mono"/>}
            </Field>
          </>}
          {otpStep && <Field data-invalid={!!failure || undefined} className={centered ? 'items-center' : undefined}>
            <FieldLabel htmlFor="verification-code" className={centered ? "justify-center text-center" : undefined}>{t.otpCode}</FieldLabel>
            <InputOTP id="verification-code" name={otpField} maxLength={6} pattern={REGEXP_ONLY_DIGITS} autoComplete="one-time-code" inputMode="numeric" required disabled={loading} aria-describedby={['verification-code-help', inlineHelp && 'review-otp-help', failure && 'access-error'].filter(Boolean).join(' ')} aria-invalid={!!failure || undefined} value={verificationCode} onChange={value => { setVerificationCode(value); setValidation(''); }} containerClassName="slots47">
              {Array.from({ length: 6 }, (_, index) => <InputOTPSlot key={index} index={index} className="h-11 w-full min-w-0 rounded-lg border bg-background text-base tabular-nums" aria-hidden="true" aria-invalid={!!failure || undefined}/>)}
            </InputOTP>
            <FieldDescription id="verification-code-help" className={centered ? "text-center" : undefined}>{t.otpHelp}</FieldDescription>
            {inlineHelp && <FieldDescription id="review-otp-help" className={centered ? "text-center" : undefined}>{inlineHelp}</FieldDescription>}
          </Field>}
          {step === 'recovery_code' && <Field>
            <FieldLabel htmlFor="verification-code">{t.recoveryCode}</FieldLabel>
            <Input id="verification-code" name="recovery_code" autoComplete="one-time-code" inputMode="text" required disabled={loading} controlSize="comfortable"/>
          </Field>}
          {step === 'configure_recovery_codes' && <>
            <FieldDescription>{t.recoverySetupHelp}</FieldDescription>
            <Field><FieldLabel htmlFor="recovery-codes">{t.recoveryCodes}</FieldLabel><Textarea id="recovery-codes" readOnly value={state.recovery_codes?.join('\n') ?? ''} rows={8} className="font-mono"/></Field>
            <Field orientation="horizontal"><Checkbox id="saved-codes" checked={confirmed} onCheckedChange={setConfirmed} disabled={loading}/><FieldLabel htmlFor="saved-codes">{t.codesSaved}</FieldLabel></Field>
          </>}
          {step === 'select_factor' && state.factors?.map(factor => <Button key={factor.id} type="button" variant="outline" disabled={loading} busy={loading && pendingChoice?.factor === factor.id} onClick={() => chooseFactor({ factor: factor.id })}>{factor.label.toLowerCase().includes('recovery') ? t.recoveryOption : t.otpOption}</Button>)}
          {failure && <FieldError id="access-error" role="alert" className={centered ? 'text-center' : undefined}>{failure}</FieldError>}
          {!['select_factor', 'error', 'expired', 'recovery_complete'].includes(step) && <Button type="submit" size={submitSize} className={centered ? "w-full max-w-80 self-center" : undefined} disabled={loading || (step === 'configure_recovery_codes' && !confirmed)}>{verifying && <Spinner data-icon="inline-start"/>}{verifying ? t.verifying : submitLabel ?? t.continue}</Button>}
          {step === 'otp' && state.can_select_factor && <Button type="button" variant="link" disabled={loading} busy={loading && pendingChoice?.try_another_way === true} onClick={() => chooseFactor({ try_another_way: true })}>{t.recoveryOption}</Button>}
          <Button type="button" variant="link" disabled={loading} onClick={onRestart}>{cancelLabel ?? t.backToLogin}</Button>
        </FieldGroup></CardContent>
      </form>;
    return embedded ? content : <div className="flex flex-col items-center gap-6"><img src={logo} alt={messages.login.brand} width={1471} height={256} className="mx-auto h-auto w-full max-w-56 md:max-w-64"/><Card className="w-full max-w-sm [--card-spacing:--spacing(6)]">{content}</Card></div>;
}
