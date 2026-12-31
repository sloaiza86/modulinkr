import { LoadingPanel } from '@/components/ui/workspace-loading';
import { ShieldCheck, LockKeyhole } from 'lucide-react';
import { useState, useRef, useLayoutEffect, useEffect } from 'react';
import { Save, Mail, Smartphone, KeyRound, ShieldOff, RefreshCw, Trash2 } from 'lucide-react';
import { SettingsCategoryList } from "@/interface/controls/review/settings-category-list.jsx";
import { Tabs, TabsContent, TabsTrigger } from "@/interface/controls/components/ui/tabs.jsx";
import { Card, CardContent } from "@/components/ui/card.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Field, FieldLabel, FieldError, FieldDescription } from "@/components/ui/field.tsx";
import { Item, ItemGroup, ItemContent, ItemTitle, ItemActions, ItemDescription } from "@/components/ui/item.tsx";
import { AlertDialog, AlertDialogContent, AlertDialogHeader, AlertDialogTitle, AlertDialogDescription, AlertDialogFooter } from "@/interface/controls/components/ui/alert-dialog.jsx";
import { Input } from "@/components/ui/input.tsx";
import { AccountPasswordInput } from "@/interface/controls/components/identity/account-password-input.jsx";
import { newPasswordIssue } from "@/lib/account-password.ts";
import { toast } from "@/interface/context.js";
import { UserContactFields } from "@/interface/controls/review/user-contact-fields.jsx";
import { accountDraft, validateContactDraft, factorSources } from "@/review/users-preview-model.ts";
import { useLiveIdentity, identityError } from "@/review/identity-connection.tsx";
import { securityStep } from "@/lib/login-api";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { Challenge46 } from "@/interface/settings/account46Challenge.jsx";
import copy from "@/review/users-copy.catalog.ts";
const c = copy.ownSecurity, v = copy.emailVerification;
const empty = { current: '', new: '', confirmation: '' };
export function Account46({ onDirty }) {
    const client = useLiveIdentity(true, false);
    const record = client.snapshot;
    const account = record?.accounts.find(item => item.id === record.actorId);
    if (!account)
        return <Card className="account46"><CardContent role={client.loading ? undefined : "status"}>{client.loading ? <LoadingPanel label={copy.loadingAccount}/> : <>
            {client.error || copy.myAccountUnavailable}
            <Action43 icon={RefreshCw} onClick={client.reload}>{copy.retry}</Action43>
        </>}</CardContent></Card>;
    return <Editor46 key={account.id} client={client} account={account} profiles={record.profiles} policy={record.policy} onDirty={onDirty}/>;
}
function Editor46({ onDirty, client, account, profiles, policy }) {
    const [attempt, startAttempt] = useState(0);
    const [tab, select] = useState('data'), [revision, renew] = useState(0);
    const [draft, setDraft] = useState(() => accountDraft(account)), [photoBusy, setPhotoBusy] = useState(false);
    const [values, setValues] = useState(empty), [errors, validate] = useState({}), [passwordRevision, mask] = useState(0);
    const [pending, leave] = useState(null), [task, run] = useState('');
    const [challengeState, show] = useState(null), [kind, act] = useState('');
    const step = challengeState?.step;
    const returnTo = useRef(null), anchor = useRef(null);
    const lock = useRef(false), nextPassword = useRef(''), active = useRef(false);
    const profile = profiles.find(p => p.id === account.profileId);
    const required = !profile || factorSources(profile, account.factorRequirement, policy.twoFactorRequired).length > 0;
    const dirty = ['name', 'email', 'mobile', 'photo'].some(k => (draft[k] || '') !== (account[k] || ''));
    const typing = Object.values(values).some(Boolean);
    const editable = !client.busy && !client.loading && !task;
    const changed = draft.email !== account.email, verified = !changed && !!account.emailVerified;
    const canSend = !changed && account.email && !verified && policy.emailDelivery === 'available';
    const hint = changed ? v.saveAddress : !account.email ? v.missing : !verified && !canSend ? v.unavailable : null;
    const guard = dirty || typing || photoBusy;
    useLayoutEffect(() => { onDirty(guard); }, [guard, onDirty]);
    useEffect(() => () => {
        nextPassword.current = '';
        if (active.current) void securityStep({ cancel: true }).catch(() => {});
    }, []);
    const reset = target => {
        setDraft(accountDraft(account));
        setPhotoBusy(false);
        validate({});
        setValues(empty);
        mask(n => n + 1);
        leave(null);
        renew(n => n + 1);
        select(target);
    };
    const request = target => {
        if (task)
            return;
        if (!guard) {
            if (target !== tab)
                reset(target);
            return;
        }
        returnTo.current = document.activeElement;
        leave(target);
    };
    const work = async (label, operation) => {
        if (lock.current) return;
        lock.current = true;
        run(label);
        try {
            await operation();
        } catch (error) {
            toast.add({ type: 'error', title: identityError(error.message), timeout: 10000 });
        } finally {
            lock.current = false;
            run('');
        }
    };
    const message = title => toast.add({ type: 'success', title });
    const save = event => {
        event.preventDefault();
        if (!dirty || task || photoBusy || !editable)
            return;
        const invalid = validateContactDraft(draft);
        validate(invalid);
        if (Object.keys(invalid).length) {
            document.getElementById('users-' + (invalid.email ? 'email' : 'mobile'))?.focus();
            return;
        }
        void work('save', async () => {
            const { name, email, mobile, photo } = draft;
            const result = await client.mutate('account', { name, email, mobile, photo });
            const saved = result?.accounts.find(value => value.id === account.id);
            if (!saved) return;
            setDraft(accountDraft(saved));
            renew(n => n + 1);
            message(copy.myAccountSaved);
        });
    };
    const sendLink = () => work('email', async () => {
        if (await client.mutate('verify_email', {})) message(v.sent);
    });
    const close = () => {
        active.current = false;
        nextPassword.current = '';
        show(null);
        validate({});
        setValues(empty);
        mask(n => n + 1);
    };
    const cancel = () => {
        if (lock.current) return;
        const started = active.current;
        close();
        if (started) void work('cancel', () => securityStep({ cancel: true }));
    };
    const advance = (label, request, action = kind) => work(label, async () => {
        active.current = true;
        try {
            let next = await securityStep(request);
            if (request.action === 'password' && next.step === 'credentials')
                next = await securityStep({ fields: { password: values.current } });
            if (next.step === 'update_password' && nextPassword.current) {
                const secret = nextPassword.current;
                nextPassword.current = '';
                next = await securityStep({ fields: { 'password-new': secret, 'password-confirm': secret } });
            }
            if (next.step === 'security_complete') {
                close();
                await client.reload();
                message(action === 'password' ? c.changed : action === 'setup' ? c.factorSaved : action === 'codes' ? c.codesSaved : c.removeSaved);
            } else if (['credentials', 'otp', 'select_factor', 'configure_totp', 'configure_recovery_codes', 'recovery_code', 'confirm_action'].includes(next.step)) {
                show(next);
            } else {
                const error = next.errors?.[0]?.code;
                close();
                toast.add({ type: 'error', title: identityError(error) });
            }
        } catch (error) {
            close();
            throw error;
        }
    });
    const challenge = (action, el) => {
        startAttempt(n => n + 1);
        act(action);
        anchor.current = el;
        if (action === 'password') {
            nextPassword.current = values.new;
            setValues(empty);
            mask(n => n + 1);
            void advance('password', { action }, action);
        } else {
            show({ step: 'confirm' });
        }
    };
    const password = event => {
        event.preventDefault();
        if (!editable || !typing || step)
            return;
        const next = {};
        for (const key of Object.keys(values))
            if (!values[key])
                next[key] = copy.errors.required;
        const issue = newPasswordIssue(values.new, values.confirmation);
        if (issue)
            next[issue === 'mismatch' ? 'confirmation' : 'new'] = copy.errors[issue];
        validate(next);
        if (Object.keys(next).length) {
            document.getElementById('own-password-' + Object.keys(next)[0])?.focus();
            return;
        }
        challenge('password', event.nativeEvent.submitter);
    };
    const update = (key, value) => {
        setValues(s => ({ ...s, [key]: value }));
        validate(s => ({ ...s, [key]: null, ...(key === 'new' && s.confirmation === copy.errors.mismatch ? { confirmation: null } : {}) }));
    };
    const mailStatus = <div className="mail46" id="users-email-verification" role="status">
   {!changed && account.email && <Badge variant={verified ? 'success' : 'secondary'}>{verified ? v.verified : v.pending}</Badge>}
   {hint && <FieldDescription>{hint}</FieldDescription>}
   {canSend && <Action43 icon={Mail} variant="outline" busy={task === 'email'} disabled={!editable || guard || !!task} onClick={sendLink}>{v.send}</Action43>}
 </div>;
    return <Card className="account46" data-my-account-settings="">
  <Tabs value={tab} onValueChange={target => { if (target !== tab)
        request(target); }}>
    <div className="tabs44-head"><SettingsCategoryList aria-label={copy.myAccount}>
     {['data', 'security'].map(key => <TabsTrigger key={key} value={key} disabled={!!task}>{copy.ownSections[key]}</TabsTrigger>)}
    </SettingsCategoryList></div>
    <TabsContent value="data">
     <CardContent>
      <form className="contact46" onSubmit={save} noValidate>
       <UserContactFields key={revision} draft={draft} errors={errors} disabled={!editable || !!task} fixedUsername ownAccount onPhotoBusy={setPhotoBusy} emailVerification={mailStatus} onChange={(key, value) => { if (key !== 'username') {
        setDraft(d => ({ ...d, [key]: value }));
        validate(s => ({ ...s, [key]: null }));
    } }}/>
       <div className="actions43 end46">
        <Action43 variant="outline" disabled={!dirty || !!task} onClick={() => request(tab)}>{copy.cancel}</Action43>
        <Action43 type="submit" icon={Save} busy={task === 'save'} disabled={!editable || !dirty || photoBusy || !!task}>{copy.save}</Action43>
       </div>
      </form>
     </CardContent>
    </TabsContent>
    <TabsContent value="security">
     <CardContent className="secure46">
      <form noValidate autoComplete="off" onSubmit={password} className="password46">
       <h3><LockKeyhole aria-hidden/>{c.password}</h3>
       <FieldDescription>{c.livePasswordHelp}</FieldDescription>
       {['current', 'new', 'confirmation'].map(key => {
            const id = 'own-password-' + key;
            const props = { id, value: values[key], disabled: !editable, required: true, autoComplete: 'off', onChange: e => update(key, e.target.value), 'aria-invalid': !!errors[key] || undefined, 'aria-describedby': errors[key] ? id + '-error' : undefined };
            return <Field key={key} className={'pwd46-' + key} data-invalid={!!errors[key] || undefined}>
          <FieldLabel htmlFor={id}>{c[key]}</FieldLabel>
          {key === 'new' ? <AccountPasswordInput key={passwordRevision} {...props} helpId="own-password-help" confirmation={values.confirmation}/> : <Input {...props} type="password"/>}
          {errors[key] && <FieldError id={id + '-error'}>{errors[key]}</FieldError>}
        </Field>;
        })}
       <div className="actions43"><Action43 type="submit" icon={KeyRound} busy={task === "password"} disabled={!typing || !editable}>{c.password}</Action43></div>
      </form>
      <section className="factors46">
        <h3><ShieldCheck aria-hidden/>{c.factorTitle}</h3>
        <div className="badges46">
          <Badge variant="secondary">{required ? copy.required : copy.optional}</Badge>
          <Badge variant={account.factorConfigured ? 'success' : 'outline'}>{account.factorConfigured ? copy.configured : copy.pending}</Badge>
        </div>
        <FieldDescription>{copy.factorHelp}</FieldDescription>
        <ItemGroup>
         <Item>
          <ItemContent>
           <ItemTitle>{c.authenticator}</ItemTitle>
           <ItemDescription>{c.authenticatorHelp}</ItemDescription>
           {required && <ItemDescription id="own-factor-required">{c.requiredHelp}</ItemDescription>}
          </ItemContent>
          <ItemActions>
           <Action43 id="account46-factor" variant="outline" icon={Smartphone} disabled={!editable} onClick={e => challenge('setup', e.currentTarget)}>{account.factorConfigured ? c.replace : c.setup}</Action43>
           {account.factorConfigured && <Action43 variant="outline" icon={ShieldOff} disabled={!editable || required} aria-describedby={required ? 'own-factor-required' : undefined} onClick={e => challenge('remove', e.currentTarget)}>{c.remove}</Action43>}
          </ItemActions>
         </Item>
         <Item>
          <ItemContent><ItemTitle>{c.recovery}</ItemTitle><ItemDescription>{c.recoveryHelp}</ItemDescription></ItemContent>
          <ItemActions><Action43 variant="outline" icon={RefreshCw} disabled={!editable || !account.factorConfigured} onClick={e => challenge('codes', e.currentTarget)}>{c.newCodes}</Action43></ItemActions>
         </Item>
        </ItemGroup>
      </section>
     </CardContent>
    </TabsContent>
   </Tabs>
   <AlertDialog open={!!pending} onOpenChange={open => { if (!open)
        leave(null); }}>
    <AlertDialogContent className="account46Confirm" finalFocus={() => returnTo.current?.isConnected ? returnTo.current : false}>
      <AlertDialogHeader><AlertDialogTitle>{copy.discardTitle}</AlertDialogTitle><AlertDialogDescription>{copy.discardHelp}</AlertDialogDescription></AlertDialogHeader>
      <AlertDialogFooter>
        <Action43 variant="outline" onClick={() => leave(null)}>{copy.cancel}</Action43>
        <Action43 variant="destructive" icon={Trash2} onClick={() => reset(pending)}>{copy.discard}</Action43>
      </AlertDialogFooter>
    </AlertDialogContent>
   </AlertDialog>
   <Challenge46 key={attempt} kind={kind} state={challengeState} required={required} origin={anchor} cancel={cancel} advance={advance} busy={task}/>
 </Card>;
}
