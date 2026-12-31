import { useLayoutEffect, useRef, useState } from 'react';
import { ArrowRight, KeyRound, Smartphone, CircleCheck, RefreshCw, ShieldOff } from 'lucide-react';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from "@/interface/controls/components/ui/dialog.jsx";
import { AlertDialog, AlertDialogContent, AlertDialogHeader, AlertDialogTitle, AlertDialogDescription, AlertDialogFooter } from "@/interface/controls/components/ui/alert-dialog.jsx";
import { Field, FieldLabel, FieldError, FieldDescription } from "@/components/ui/field.tsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { Input } from "@/components/ui/input.tsx";
import { InputOTP, InputOTPSlot } from "@/components/ui/input-otp.tsx";
import { Textarea } from "@/components/ui/textarea.tsx";
import { REGEXP_ONLY_DIGITS } from 'input-otp';
import { Action43 } from "@/interface/settings/Shared43.jsx";
import messages from "@/locales/messages.catalog";
import interfaceText from "@/locales/interface.catalog";
import copy from "@/review/users-copy.catalog.ts";
const security = interfaceText.accountSecurity;
const c = copy.ownSecurity, t = messages.access;
const actionLabels = { setup: c.setupTitle, codes: c.codesTitle, remove: c.remove, password: c.password };
const titles = { confirm_action: c.verifyTitle, credentials: c.verifyTitle, otp: t.otpTitle, select_factor: t.factorTitle, recovery_code: t.recoveryTitle, configure_totp: t.setupTitle, configure_recovery_codes: t.recoverySetupTitle };
const help = { credentials: c.verifyHelp, otp: t.otpHelp, configure_totp: t.setupHelp, configure_recovery_codes: t.recoverySetupHelp };
export function Challenge46({ kind, state, required, origin, cancel, busy, advance }) {
    const active = state?.step;
    const [previous, remember] = useState(active);
    const [displayed, setDisplayed] = useState(state);
    const step = active || previous;
    const form = useRef(null);
    const [value, setValue] = useState(''), [saved, setSaved] = useState(false), [error, setError] = useState(state?.errors?.length ? t.invalidInput : '');
    if (state !== displayed) {
        setDisplayed(state);
        if (active) remember(active);
        setValue('');
        setError(state?.errors?.length ? t.invalidInput : '');
        setSaved(false);
    }
    const isCode = step === 'otp' || step === 'configure_totp', isRecovery = step === 'configure_recovery_codes';
    const disabled = !!busy || kind === 'remove' && required;
    const finishFocus = () => origin.current?.isConnected ? origin.current : false;
    const focus = () => form.current?.querySelector('#verification-code,#security-password,#recovery-codes,button[type=button]');
    useLayoutEffect(() => {
        if (!active || step === 'confirm')
            return;
        const frame = requestAnimationFrame(() => { form.current?.closest('[data-slot=dialog-content]')?.scrollTo(0, 0); focus()?.focus({ preventScroll: true }); });
        return () => cancelAnimationFrame(frame);
    }, [state, active, step]);
    const submit = event => {
        event.preventDefault();
        if (disabled || isRecovery && !saved)
            return;
        if (step === 'confirm_action') return advance('submit', { fields: { confirm: true } });
        if (isCode ? value.length !== 6 : !isRecovery && !value.trim()) {
            setError(isCode ? t.otpInvalidLength : t.required);
            focus()?.focus();
            return;
        }
        const field = step === 'credentials' ? 'password' : step === 'configure_totp' ? 'totp' : step;
        return advance('submit', { fields: isRecovery ? { confirm: saved } : { [field]: value } });
    };
    const leave = (open, details) => { if (!open) {
        if (busy)
            details.cancel();
        else
            cancel();
    } };
    const bind = { value, disabled: !!busy, required: true, autoComplete: 'off', 'aria-invalid': !!error || undefined, 'aria-describedby': error ? 'account46-error' : undefined };
    const update = v => { setValue(v); setError(''); };
    const last = step === 'configure_totp' || isRecovery || ['otp', 'recovery_code'].includes(step) && ['password', 'remove'].includes(kind);
    return <>
  <AlertDialog open={active === 'confirm'} onOpenChange={leave}>
    <AlertDialogContent className="account46Confirm" finalFocus={() => !active ? finishFocus() : false}>
     <AlertDialogHeader><AlertDialogTitle>{actionLabels[kind]}</AlertDialogTitle>
      <AlertDialogDescription>{kind === 'remove' ? security.removeConfirm : kind === 'codes' ? c.liveCodesConfirm : c.liveActionHelp}</AlertDialogDescription>
     </AlertDialogHeader>
     <AlertDialogFooter>
      <Action43 variant="outline" onClick={cancel}>{copy.cancel}</Action43>
      <Action43 icon={ArrowRight} disabled={disabled} busy={busy === 'start'} onClick={() => advance('start', { action: kind })}>{c.continue}</Action43>

     </AlertDialogFooter>
    </AlertDialogContent>
  </AlertDialog>
  <Dialog open={!!active && active !== 'confirm'} onOpenChange={leave}>
   <DialogContent className="account46Dialog" data-phase={step} initialFocus={() => focus() || false} finalFocus={finishFocus} showCloseButton={!busy}>
    <DialogHeader>
     <DialogTitle>{titles[step]}</DialogTitle>
     <DialogDescription>{isRecovery || step === 'configure_totp' ? help[step] : actionLabels[kind]}</DialogDescription>
    </DialogHeader>
    <form ref={form} onSubmit={submit} noValidate autoComplete="off" aria-busy={!!busy}>
     <div className="challengeBody46" key={step}>
      {step === 'select_factor' ? state?.factors?.map(factor => {
        const recovery = factor.label.toLowerCase().includes('recovery');
        return <Action43 key={factor.id} icon={recovery ? KeyRound : Smartphone} disabled={!!busy}
          variant="outline" busy={busy === factor.id} onClick={() => advance(factor.id, { fields: { factor: factor.id } })}>
          {recovery ? t.recoveryOption : t.otpOption}
        </Action43>;
      }) : step === 'confirm_action' ? <FieldDescription>{actionLabels[kind]}</FieldDescription> : <>
       {!isRecovery && step !== 'configure_totp' && <FieldDescription>{help[step]}</FieldDescription>}
       {step === 'configure_totp' && <div className="manual46">
        {state?.totp_qr && /^[A-Za-z0-9+/=]+$/.test(state.totp_qr) &&
          <img src={'data:image/png;base64,' + state.totp_qr} width={142} height={142} alt={t.qrAlt}/>}

        <Field><FieldLabel htmlFor="setup-key">{t.manualKey}</FieldLabel><Input id="setup-key" readOnly value={state?.totp_secret_encoded ?? ''}/></Field>
       </div>}
       {isRecovery ? <><Field>
         <FieldLabel htmlFor="recovery-codes">{t.recoveryCodes}</FieldLabel>
         <Textarea id="recovery-codes" rows={6} readOnly value={state?.recovery_codes?.join('\n') ?? ''}/>
        </Field>
        <Field orientation="horizontal">
         <Checkbox id="saved-codes" disabled={!!busy} checked={saved} onCheckedChange={setSaved}/>
         <FieldLabel htmlFor="saved-codes">{t.codesSaved}</FieldLabel>
        </Field></> :
                <Field data-invalid={!!error || undefined}>
        <FieldLabel htmlFor={step === 'credentials' ? 'security-password' : 'verification-code'}>{step === 'credentials' ? messages.login.password : isCode ? t.otpCode : t.recoveryCode}</FieldLabel>
        {isCode ? <InputOTP {...bind} autoComplete="one-time-code" id="verification-code" maxLength={6} pattern={REGEXP_ONLY_DIGITS} inputMode="numeric" containerClassName="slots46" onChange={update}>
          {Array.from({ length: 6 }, (_, index) => <InputOTPSlot key={index} index={index} aria-hidden="true" aria-invalid={!!error || undefined}/>)}
         </InputOTP> :
                        <Input {...bind} id={step === 'credentials' ? 'security-password' : 'verification-code'} type={step === 'credentials' ? 'password' : 'text'} onChange={event => update(event.target.value)}/>}
        {error && <FieldError id="account46-error" role="alert">{error}</FieldError>}
       </Field>}
       {step === 'otp' && state?.can_select_factor && <Action43 icon={KeyRound} variant="ghost" disabled={!!busy} busy={busy === 'select_factor'} onClick={() => advance('select_factor', { fields: { try_another_way: true } })}>{security.tryAnother}</Action43>}
      </>}
     </div>
     <DialogFooter>
      <Action43 variant="outline" disabled={!!busy} onClick={cancel}>{copy.cancel}</Action43>
      {step !== 'select_factor' && <Action43 icon={last ? (kind === 'remove' ? ShieldOff : kind === 'codes' ? RefreshCw : CircleCheck) : ArrowRight} busy={busy === 'submit'} variant={last && ['codes', 'remove'].includes(kind) ? 'destructive' : 'default'} type="submit" disabled={disabled || isRecovery && !saved}>{last ? (kind === 'password' ? c.password : kind === 'setup' ? c.setup : kind === 'codes' ? security.saveCodes : c.remove) : t.continue}</Action43>}
     </DialogFooter>
    </form>
   </DialogContent>
  </Dialog>
 </>;
}
