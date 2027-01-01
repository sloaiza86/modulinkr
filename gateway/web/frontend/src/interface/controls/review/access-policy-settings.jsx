import { useUsersDirty46 } from "@/interface/settings/user-editor-state.js";
import { Save as Save46 } from 'lucide-react';
import { NumberInput as Number46 } from "@/interface/controls/components/vibra/number-input.jsx";
import { useIdentityConnection } from "@/review/identity-connection.tsx";
import { useState } from 'react';
import { Button } from "@/components/ui/button.tsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { AlertDialog, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/interface/controls/components/ui/alert-dialog.jsx";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field.tsx";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/interface/controls/components/ui/select.jsx";
import { Separator } from "@/components/ui/separator.tsx";
import { toast } from "@/interface/context.js";
import { useIdentityDraftGuard } from "@/interface/controls/review/identity-draft-guard.jsx";
import { validAccessPolicy } from "@/review/users-preview-model.ts";
import copy from "@/review/users-copy.catalog.ts";
export function AccessPolicySettings({ policy, editable, navigationRef }) {
    const remote = useIdentityConnection();
    editable = editable && !remote?.busy;
    const [draft, setDraft] = useState(policy);
    const [invalid, setInvalid] = useState(false), [confirm, setConfirm] = useState(false);
    const dirty = JSON.stringify(draft) !== JSON.stringify(policy);
    useUsersDirty46(dirty);
    const guard = useIdentityDraftGuard(dirty, navigationRef, () => { setDraft(policy); setInvalid(false); });
    return <>
    <form noValidate className="policy46" onSubmit={event => { event.preventDefault(); if (!editable)
        return; setInvalid(!validAccessPolicy(draft)); if (validAccessPolicy(draft))
        setConfirm(true);
    else
        document.getElementById('policy-idle')?.focus(); }}>
      <FieldSet><FieldLegend>{copy.policy.title}</FieldLegend><Field orientation="horizontal"><Checkbox id="policy-factor" disabled={!editable} checked={draft.twoFactorRequired} onCheckedChange={checked => setDraft({ ...draft, twoFactorRequired: checked })}/><FieldLabel htmlFor="policy-factor">{copy.policy.twoFactor}</FieldLabel></Field><FieldDescription>{copy.policy.twoFactorHelp}</FieldDescription></FieldSet>
      <Separator />
      <FieldSet><FieldLegend>{copy.policy.sessions}</FieldLegend><FieldDescription>{copy.policy.sessionHelp}</FieldDescription><FieldGroup className="grid max-w-xl gap-5 sm:grid-cols-2">{['idleMinutes', 'maximumHours'].map(key => <Field key={key} data-invalid={invalid || undefined}><FieldLabel htmlFor={key === 'idleMinutes' ? 'policy-idle' : 'policy-maximum'}>{key === 'idleMinutes' ? copy.policy.idle : copy.policy.maximum}</FieldLabel><Number46 id={key === 'idleMinutes' ? 'policy-idle' : 'policy-maximum'} min={1} step={1} value={String(draft[key] || "")} disabled={!editable} aria-invalid={invalid || undefined} aria-describedby={invalid ? 'policy-error' : undefined} onValueChange={v => { setDraft({ ...draft, [key]: Number(v) }); setInvalid(false); }}/></Field>)}</FieldGroup>{invalid && <FieldError id="policy-error">{copy.policy.invalid}</FieldError>}</FieldSet>
      <Separator />
      <FieldSet><FieldLegend>{copy.policy.delivery}</FieldLegend><Field className="max-w-lg"><FieldLabel htmlFor="policy-smtp">{copy.policy.liveSmtp}</FieldLabel><Select disabled items={['unavailable', 'available', 'failure'].map(value => ({ value, label: copy.policy[value] }))} value={draft.emailDelivery} onValueChange={value => { if (value)
        setDraft({ ...draft, emailDelivery: value }); }}><SelectTrigger id="policy-smtp" className="w-full" aria-describedby="policy-smtp-help"><SelectValue /></SelectTrigger><SelectContent><SelectGroup>{['unavailable', 'available', 'failure'].map(value => <SelectItem key={value} value={value}>{copy.policy[value]}</SelectItem>)}</SelectGroup></SelectContent></Select><FieldDescription id="policy-smtp-help">{copy.policy.liveSmtpHelp}</FieldDescription></Field></FieldSet>
      <Separator /><div className="flex justify-end gap-2"><Button type="button" variant="outline" disabled={!dirty} onClick={() => guard.requestLeave(() => { setDraft(policy); setInvalid(false); })}>{copy.cancel}</Button><Button type="submit" disabled={!editable || !dirty}><Save46 data-icon="inline-start" aria-hidden="true"/>{copy.save}</Button></div>
    </form>
    {guard.dialog}
    <AlertDialog open={confirm} onOpenChange={setConfirm}><AlertDialogContent className="usersDialog46"><AlertDialogHeader><AlertDialogTitle>{copy.policy.confirmTitle}</AlertDialogTitle><AlertDialogDescription>{copy.policy.confirmHelp}</AlertDialogDescription></AlertDialogHeader><dl className="grid grid-cols-2 gap-3 text-sm"><dt>{copy.policy.factorSummary}</dt><dd>{draft.twoFactorRequired ? copy.required : copy.optional}</dd><dt>{copy.policy.idle}</dt><dd>{draft.idleMinutes}</dd><dt>{copy.policy.maximum}</dt><dd>{draft.maximumHours}</dd><dt>{copy.policy.delivery}</dt><dd>{copy.policy[draft.emailDelivery]}</dd></dl><AlertDialogFooter><Button variant="outline" onClick={() => setConfirm(false)}>{copy.cancel}</Button><Button variant="destructive" disabled={!editable} onClick={async () => { if (!validAccessPolicy(draft))
        return;
        const { emailDelivery: _delivery, ...value } = draft;
        if (!await remote.mutate('policy', value))
            return;
        setConfirm(false);
        toast.add({ type: 'success', title: copy.policy.saved });
    }}><Save46 data-icon="inline-start" aria-hidden="true"/>{copy.save}</Button></AlertDialogFooter></AlertDialogContent></AlertDialog>
  </>;
}
