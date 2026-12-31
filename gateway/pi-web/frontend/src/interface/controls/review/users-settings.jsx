import { Search46, Directory46, Pages46, Exceptions46, FactorChoice46, History46 } from "@/interface/settings/users46Parts.jsx";
import { useUsersDirty46 } from "@/interface/settings/user-editor-state.js";
import { ArrowRight as Next46, ArrowLeft as Prev46, Save as Save46, KeyRound as Password46, UserRoundPlus as New46, UserRoundCheck as Open46, UserRoundX as Close46, LogOut as Leave46, LockOpen as Unlock46, Trash2 as Remove46, Mail as Send46 } from 'lucide-react';
import { operationUuid } from "@/lib/operation-uuid.ts";
import { AccountPasswordInput } from "@/interface/controls/components/identity/account-password-input.jsx";
import { newPasswordIssue } from "@/lib/account-password.ts";
import { useIdentityConnection } from "@/review/identity-connection.tsx";
import { useEffect, useImperativeHandle, useRef, useState } from 'react';
import { ArrowLeftIcon, InfoIcon } from 'lucide-react';
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/interface/controls/components/ui/dialog.jsx";
import { AlertDialog, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/interface/controls/components/ui/alert-dialog.jsx";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty.tsx";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Item, ItemActions, ItemContent, ItemDescription, ItemGroup } from "@/components/ui/item.tsx";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/interface/controls/components/ui/select.jsx";
import { Separator } from "@/components/ui/separator.tsx";
import { Tabs, TabsContent, TabsTrigger } from "@/interface/controls/components/ui/tabs.jsx";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group.tsx";
import { toast } from "@/interface/context.js";
import { activeLocale, localizedDateFormat, usesSingular } from "@/lib/locale.ts";
import { AccessPolicySettings } from "@/interface/controls/review/access-policy-settings.jsx";
import { UserProfilesSettings } from "@/interface/controls/review/user-profiles-settings.jsx";
import { ReviewLoading } from "@/interface/controls/review/review-state.jsx";
import { SettingsCategoryList, SettingsTabsList } from "@/interface/controls/review/settings-category-list.jsx";
import { accountDraft, draftChanged, factorSources, filteredAccounts, lastAdministrator, validateAccountDraft } from "@/review/users-preview-model.ts";
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { UserContactFields } from "@/interface/controls/review/user-contact-fields.jsx";
import copy from "@/review/users-copy.catalog.ts";
function showAccountResult(account, editing) {
    if (editing)
        return toast.add({ type: 'success', title: copy.saved });
    if (account.initialDelivery === 'failed') {
        return; // La ficha conserva el aviso junto a la acción de reenvío.
    }
    const sent = copy.wizard.emailSent;
    return toast.add({ type: 'success', title: account.initialDelivery === 'sent' ? sent : copy.created });
}
const pageSize = 20;
const format = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => String(values[key] ?? ''));
const operationLabel = (operation) => operation.startsWith('integrations.') ? [copy.groups[operation.split('.')[1]], copy.operations[operation]].join(' · ') : copy.operations[operation];
const errorSection = (errors) => errors.username || errors.email || errors.mobile ? 'data' : errors.profileId ? 'permissions' : 'security';
const errorField = (errors) => ['username', 'email', 'mobile', 'profileId', 'password', 'confirmation'].find(field => errors[field]);
export function UsersSettings(props) {
    const remote = useIdentityConnection();
    if (remote?.loading)
        return <ReviewLoading label={copy.loading}/>;
    return !remote?.snapshot?.canManage ? <UnavailableUsers navigationRef={props.navigationRef}/> : <UsersAccess {...props}/>;
}
function UsersAccess(props) {
    const remote = useIdentityConnection();
    const [section, setSection] = useState('users');
    const child = useRef(null);
    const historyTab = useRef(null);
    const navigate = (proceed) => child.current ? child.current.requestLeave(proceed) : proceed();
    useImperativeHandle(props.navigationRef, () => ({ requestLeave: navigate }));
    const editable = !remote.busy;
    const canViewHistory = remote.snapshot.canManage;
    const sections = canViewHistory ? ['users', 'profiles', 'security', 'history'] : ['users', 'profiles', 'security'];
    useEffect(() => {
        if (!props.active || section !== 'history')
            return;
        const scroller = historyTab.current?.closest('[role="tablist"]')?.parentElement;
        if (!scroller)
            return;
        const frame = requestAnimationFrame(() => { scroller.scrollLeft = scroller.scrollWidth; });
        return () => cancelAnimationFrame(frame);
    }, [props.active, section]);
    return <Tabs value={section} onValueChange={value => navigate(() => setSection(value))} className="min-w-0 userTabs46">
    <div className="tabs44-head"><SettingsCategoryList aria-label={copy.accessTitle}>{sections.map(value => <TabsTrigger key={value} value={value} ref={value === 'history' ? historyTab : undefined} aria-label={copy.accessSections[value]} className="max-md:px-1.5 max-[23rem]:px-1 max-[23rem]:text-[0.8125rem]">
      {value === 'users' ? copy.accessSections[value] : <>
        <span className="shortLabel46">{copy.compactAccessSections[value]}</span>
        <span className="longLabel46">{copy.accessSections[value]}</span>
      </>}
    </TabsTrigger>)}</SettingsCategoryList></div>

      <TabsContent value="users"><UserDirectory {...props} navigationRef={child}/></TabsContent>
      <TabsContent value="profiles"><UserProfilesSettings {...props} installationRequired={props.policy.twoFactorRequired} editable={editable} navigationRef={child}/></TabsContent>
      <TabsContent value="security"><AccessPolicySettings {...props} editable={editable} navigationRef={child}/></TabsContent>
      {canViewHistory && <TabsContent value="history">
        {props.active && section === 'history' && <History46 accounts={props.accounts} profiles={props.profiles}/>}
      </TabsContent>}
  </Tabs>;
}
function UnavailableUsers({ navigationRef }) {
    const remote = useIdentityConnection();
    useImperativeHandle(navigationRef, () => ({ requestLeave: proceed => proceed() }));
    return <Empty><EmptyHeader><EmptyTitle>{copy.unavailableTitle}</EmptyTitle><EmptyDescription>{remote?.error || copy.apiErrors.user_administration_required}</EmptyDescription></EmptyHeader>{remote?.error && <Button variant="outline" onClick={() => void remote.reload()}>{copy.retry}</Button>}</Empty>;
}
function UserDirectory({ navigationRef, accounts, profiles, policy }) {
    const remote = useIdentityConnection();
    const actorId = remote.snapshot.actorId;
    const requestId = useRef(operationUuid());
    const [pendingCreation, setPendingCreation] = useState(false);
    const [creationError, setCreationError] = useState('');
    const outcome = useRef(null);
    useEffect(() => {
        if (creationError || pendingCreation) outcome.current?.scrollIntoView({ block: 'center' });
    }, [creationError, pendingCreation]);
    const [query, setQuery] = useState(''), [page, setPage] = useState(0);
    const [editor, setEditor] = useState(null);
    const [draft, setDraft] = useState(() => accountDraft());
    const [tab, setTab] = useState('data');
    const [step, setStep] = useState(0), [photoBusy, setPhotoBusy] = useState(false);
    const [delivery, setDelivery] = useState('manual'), [resetMethod, setResetMethod] = useState('manual');
    const [password, setPassword] = useState(''), [passwordConfirmation, setPasswordConfirmation] = useState('');
    const [errors, setErrors] = useState({});
    const [confirmation, setConfirmation] = useState(null);
    const [dialogOpen, setDialogOpen] = useState(false);
    const [modalPassword, setModalPassword] = useState(''), [modalConfirmation, setModalConfirmation] = useState('');
    const [modalError, setModalError] = useState('');
    const heading = useRef(null), createButton = useRef(null);
    const editorOrigin = useRef(null);
    const dialogOrigin = useRef(null), discarded = useRef(false);
    const content = useRef(null);
    const editing = editor?.accountId ? accounts.find(account => account.id === editor.accountId) : undefined;
    const loginLock = useGatewayResource(editing && tab === 'security'
        ? '/api/identity/users/' + encodeURIComponent(editing.id) + '/login-lock' : null);
    const profile = profiles.find(item => item.id === draft.profileId);
    const dirty = !!editor && (draftChanged(draft, editor.baseline) || !!password || !!passwordConfirmation);
    useUsersDirty46(dirty || photoBusy);
    const editable = !remote.busy;
    const matches = filteredAccounts(accounts, query);
    const pages = Math.max(1, Math.ceil(matches.length / pageSize)), currentPage = Math.min(page, pages - 1);
    const rows = matches.slice(currentPage * pageSize, (currentPage + 1) * pageSize);
    const sources = profile ? factorSources(profile, draft.factorRequirement, policy.twoFactorRequired) : [];
    const clearSecrets = () => { setPassword(''); setPasswordConfirmation(''); setModalPassword(''); setModalConfirmation(''); };
    const resetEditor = () => { setPendingCreation(false); setCreationError(''); clearSecrets(); setErrors({}); setEditor(null); setDraft(accountDraft()); setTab('data'); setStep(0); setPhotoBusy(false); setDelivery('manual'); };
    const returnToList = () => { resetEditor(); requestAnimationFrame(() => (editorOrigin.current?.isConnected ? editorOrigin.current : document.getElementById(editorOrigin.current?.id || "") ?? createButton.current)?.focus()); };
    const requestLeave = (proceed) => {
        if (remote?.busy)
            return;
        if (dirty) {
            dialogOrigin.current = document.activeElement;
            discarded.current = false;
            setConfirmation({ kind: 'discard', proceed: () => { resetEditor(); proceed(); } });
            setDialogOpen(true);
        }
        else {
            resetEditor();
            proceed();
        }
    };
    useImperativeHandle(navigationRef, () => ({ requestLeave }));
    useEffect(() => {
        if (!dirty)
            return;
        const protect = (event) => { event.preventDefault(); event.returnValue = ''; };
        window.addEventListener('beforeunload', protect);
        return () => window.removeEventListener('beforeunload', protect);
    }, [dirty]);
    const update = (field, value) => {
        setDraft(previous => ({ ...previous, [field]: value }));
        setErrors(previous => { const next = { ...previous }; delete next[field]; return next; });
    };
    const openEditor = (account, origin) => {
        const next = accountDraft(account);
        requestId.current = operationUuid();
        editorOrigin.current = origin;
        setDraft(next);
        setEditor({ accountId: account?.id ?? null, baseline: next });
        setErrors({});
        clearSecrets();
        setTab('data');
        setStep(0);
        setPhotoBusy(false);
        setDelivery(policy.emailDelivery === 'unavailable' ? 'manual' : 'email');
        requestAnimationFrame(() => heading.current?.focus());
    };
    const save = async (event) => {
        event.preventDefault();
        if (!editable || !editor || photoBusy)
            return;
        setCreationError('');
        const invalid = pendingCreation ? {} : validateAccountDraft(draft, accounts, profiles, editing, password, passwordConfirmation, delivery);
        const fields = step === 0 ? ['username', 'email', 'mobile'] : step === 1 ? ['profileId'] : step === 2 ? ['password', 'confirmation'] : Object.keys(invalid);
        const relevant = editing ? invalid : Object.fromEntries(Object.entries(invalid).filter(([field]) => fields.includes(field)));
        if (Object.keys(relevant).length) {
            setErrors(relevant);
            setTab(errorSection(relevant));
            if (!editing)
                setStep(errorSection(relevant) === 'data' ? 0 : errorSection(relevant) === 'permissions' ? 1 : 2);
            requestAnimationFrame(() => content.current?.querySelector(`[id="users-${errorField(relevant)}"]`)?.focus());
            return;
        }
        if (!editing && step < 3) {
            setStep(step + 1);
            setErrors({});
            requestAnimationFrame(() => document.getElementById('users-step-heading')?.focus());
            return;
        }
        if (!editing && Object.keys(invalid).length) {
            setErrors(invalid);
            setStep(errorSection(invalid) === 'data' ? 0 : errorSection(invalid) === 'permissions' ? 1 : 2);
            return;
        }
        const result = editing ? await remote.mutate('edit', draft, editing.id, requestId.current)
            : await remote.mutate(pendingCreation ? 'create_status' : 'create',
                pendingCreation ? {} : { ...draft, delivery, ...(delivery === 'manual' ? { password } : {}) },
                undefined, requestId.current, setCreationError);
        if (!result) return;
        const saved = result.accounts.find(item => item.id === (editing?.id ?? result.createdAccountId));
        if (!saved || result.creationPending) {
            if (!editing) {
                clearSecrets();
                setPendingCreation(true);
            }
            return;
        }
        setPendingCreation(false);
        clearSecrets();
        setErrors({});
        setDraft(accountDraft(saved));
        setEditor({ accountId: saved.id, baseline: accountDraft(saved) });
        if (!editing) {
            setTab(saved.initialDelivery === 'failed' ? 'security' : 'data');
            requestAnimationFrame(() => heading.current?.focus());
        }
        showAccountResult(saved, Boolean(editing));
    };
    const openAction = (kind, account) => {
        dialogOrigin.current = document.activeElement;
        discarded.current = false;
        clearSecrets();
        setModalError('');
        setConfirmation({ kind, account });
        setResetMethod(policy.emailDelivery === 'unavailable' ? 'manual' : 'email');
        setDialogOpen(true);
    };
    const closeConfirmation = () => { setDialogOpen(false); setModalPassword(''); setModalConfirmation(''); setModalError(''); };
    const confirmAction = async () => {
        if (!confirmation)
            return;
        if (confirmation.kind === 'discard') {
            discarded.current = true;
            const proceed = confirmation.proceed;
            closeConfirmation();
            proceed();
            return;
        }
        if (!editable)
            return;
        const account = accounts.find(item => item.id === confirmation.account.id);
        if (!account)
            return;
        const currentProfile = profiles.find(item => item.id === account.profileId);
        if (confirmation.kind === 'deactivate' && (account.id === actorId || lastAdministrator(accounts, account, currentProfile, false, profiles))) {
            setModalError(account.id === actorId ? copy.selfProtected : copy.lastAdministrator);
            return;
        }
        if (confirmation.kind === 'password' && resetMethod === 'manual') {
            const issue = newPasswordIssue(modalPassword, modalConfirmation);
            if (issue) {
                setModalError(copy.errors[issue]);
                requestAnimationFrame(() => document.getElementById(issue === 'mismatch' ? 'users-reset-confirmation' : 'users-reset-password')?.focus());
                return;
            }
        }
        const kind = confirmation.kind;
        const operation = kind === 'activate' || kind === 'deactivate' ? 'state' : kind;
        const data = operation === 'state' ? { enabled: kind === 'activate' } : kind === 'password' ? { delivery: resetMethod, ...(resetMethod === 'manual' ? { password: modalPassword } : {}) } : {};
        const result = await remote.mutate(operation, data, account.id);
        if (!result) {
            if (kind === 'unlock')
                loginLock.refresh();
            return;
        }
        if (kind === 'password' && resetMethod === 'email' && result.accounts.find(item => item.id === account.id)?.resetEmailStatus !== 'sent') {
            setModalError(copy.reset.failed);
            return;
        }
        if (kind === 'unlock' || kind === 'activate' || kind === 'deactivate')
            loginLock.refresh();
        closeConfirmation();
        toast.add({ type: 'success', title: kind === 'unlock' ? copy.loginLock.unlocked : kind === 'password' ? resetMethod === 'email' ? copy.reset.sent : copy.passwordReset : kind === 'activate' ? copy.activated : kind === 'deactivate' ? copy.deactivated : copy.sessionsClosed });
    };
    const input = (field, label, value, onChange) => {
        const invalid = errors[field];
        return <Field data-invalid={!!invalid || undefined}>
      <FieldLabel htmlFor={`users-${field}`}>{label}</FieldLabel>
      {field === 'password' ? <AccountPasswordInput id="users-password" name={field} value={value} required disabled={!editable} confirmation={passwordConfirmation} helpId="users-password-help" aria-invalid={!!invalid || undefined} aria-describedby={invalid ? 'users-password-error' : undefined} onChange={event => onChange(event.target.value)}/>
                : <Input id="users-confirmation" name={field} value={value} type="password" required autoComplete="new-password" aria-invalid={!!invalid || undefined} aria-describedby={invalid ? 'users-confirmation-error' : undefined} onChange={event => onChange(event.target.value)}/>}
      {invalid && <FieldError id={`users-${field}-error`}>{copy.errors[invalid]}</FieldError>}
    </Field>;
    };
    const restoreFocus = () => discarded.current ? false : dialogOrigin.current?.isConnected && !dialogOrigin.current.matches(':disabled') ? dialogOrigin.current : document.querySelector('[data-settings-base="06"] [role="tab"][aria-selected="true"]') ?? heading.current;
    const dialogProps = {
        open: dialogOpen,
        onOpenChange: (open) => { if (!open)
            closeConfirmation(); },
        onOpenChangeComplete: (open) => { if (!open)
            setConfirmation(null); },
    };
    const manualReset = confirmation?.kind === 'password' && resetMethod === 'manual';
    const resetPasswordError = manualReset && (modalError === copy.errors.required || modalError === copy.errors.passwordTooShort || modalError === copy.errors.passwordTooLong || modalError === copy.errors.passwordCharacters);
    const resetConfirmationError = manualReset && modalError === copy.errors.mismatch;
    const actionLabel = confirmation?.kind === 'unlock' ? copy.loginLock.unlock : confirmation?.kind === 'discard' ? copy.discard : confirmation?.kind === 'activate' ? copy.activate : confirmation?.kind === 'deactivate' ? copy.deactivate : confirmation?.kind === 'password' ? resetMethod === 'email' ? copy.reset.send : copy.reset.set : copy.closeSessions;
    const actionDescription = !confirmation || confirmation.kind === 'discard' ? copy.discardHelp : format(confirmation.kind === 'unlock' ? copy.loginLock.confirm : confirmation.kind === 'activate' ? copy.activateConfirm : confirmation.kind === 'deactivate' ? copy.deactivateConfirm : confirmation.kind === 'password' ? copy.reset.confirm : copy.sessionsConfirm, { username: confirmation.account.username });
    const invitationSent = copy.wizard.deliverySent;
    return <div ref={content} className="flex min-w-0 flex-col gap-6" data-users-settings>
    {!editor ? <>
      {remote.snapshot.pendingAccountCleanup > 0 && <Alert role="status">
        <InfoIcon aria-hidden="true"/>
        <AlertTitle>{copy.deletion.pending}</AlertTitle>
        <AlertDescription>{copy.deletion.pendingHelp}
          <Button type="button" variant="outline" size="sm" onClick={remote.reload} disabled={!editable}>{copy.deletion.refresh}</Button>
        </AlertDescription>
      </Alert>}
      <Search46 {...{ matches, query, setQuery, setPage, createButton, openEditor, editable }}/>
      {rows.length ? <Directory46 {...{ rows, actorId, profiles, policy, openEditor }}/> : <Empty><EmptyHeader><EmptyTitle>{query ? copy.emptyTitle : copy.emptyAccounts}</EmptyTitle><EmptyDescription>{query ? copy.emptyHelp : copy.emptyAccountsHelp}</EmptyDescription></EmptyHeader>{query && <Button variant="outline" onClick={() => setQuery('')}>{copy.clearSearch}</Button>}</Empty>}
























      {matches.length > pageSize && <Pages46 {...{ currentPage, pages, setPage }}/>}
    </> : <>
      <div className="editorHead46"><Button variant="ghost" onClick={() => requestLeave(returnToList)}><ArrowLeftIcon data-icon="inline-start"/>{copy.back}</Button><h3 ref={heading} tabIndex={-1} className="min-w-0 break-all outline-none">{editing?.username ?? copy.newAccount}</h3></div>
      <form noValidate onSubmit={save} className="userEditor46">
        <Tabs value={editing ? tab : step === 0 ? 'data' : step === 1 ? 'permissions' : step === 2 ? 'security' : 'review'} onValueChange={value => setTab(value)} className="min-w-0">
          {editing ? <div className="tabs44-head editorTabs46"><SettingsTabsList aria-label={editing.username}>{['data', 'permissions', 'security'].map(section => <TabsTrigger id={`users-section-${section}`} key={section} value={section}>{copy.tabs[section]}</TabsTrigger>)}</SettingsTabsList></div> : <div className="flex flex-col gap-3"><p id="users-step-heading" tabIndex={-1} className="font-medium outline-none">{format(copy.wizard.progress, { step: step + 1 })} · {copy.wizard.steps[step]}</p><ol className="steps46" aria-label={copy.newAccount}>{copy.wizard.steps.map((label, index) => <li key={label} aria-current={index === step ? 'step' : undefined} className={index === step ? 'border-b-2 border-primary pb-2 font-medium' : 'border-b border-border pb-2 text-muted-foreground'}>{label}</li>)}</ol></div>}
          <TabsContent value="data" role={editing ? 'tabpanel' : 'region'} aria-labelledby={editing ? 'users-section-data' : 'users-step-heading'}><UserContactFields draft={draft} errors={errors} disabled={!editable} fixedUsername={!!editing} onPhotoBusy={setPhotoBusy} onChange={update}/></TabsContent>
          <TabsContent value="permissions" role={editing ? 'tabpanel' : 'region'} aria-labelledby={editing ? 'users-section-permissions' : 'users-step-heading'} className="flex min-w-0 flex-col gap-6">
            <Field data-invalid={!!errors.profileId || undefined} className="max-w-lg"><FieldLabel htmlFor="users-profileId">{copy.fields.profile}</FieldLabel>
              <Select required value={draft.profileId} onValueChange={value => { if (value)
            update('profileId', value); }} disabled={!editable} items={profiles.map(item => ({ value: item.id, label: item.label }))}><SelectTrigger id="users-profileId" className="w-full" aria-invalid={!!errors.profileId || undefined} aria-describedby={errors.profileId ? 'users-profile-error users-profile-help' : 'users-profile-help'}><SelectValue placeholder={copy.selectProfile}/></SelectTrigger><SelectContent><SelectGroup>{profiles.map(item => <SelectItem key={item.id} value={item.id}>{item.label}</SelectItem>)}</SelectGroup></SelectContent></Select>
              <FieldDescription id="users-profile-help">{copy.profileHelp}</FieldDescription>{errors.profileId && <FieldError id="users-profile-error">{copy.errors[errors.profileId]}</FieldError>}
            </Field>
            {profile?.administrator && <Alert><InfoIcon /><AlertTitle>{copy.administratorTitle}</AlertTitle><AlertDescription>{copy.administratorHelp}</AlertDescription></Alert>}
            {profile && <Exceptions46 {...{ profile, draft, update, editable }} account={editing}/>}








          </TabsContent>
          <TabsContent value="security" role={editing ? 'tabpanel' : 'region'} aria-labelledby={editing ? 'users-section-security' : 'users-step-heading'} className="flex min-w-0 flex-col gap-6">
            <FieldSet className="gap-4">
              <FieldLegend variant="label">{copy.securityLayout.factorTitle}</FieldLegend>
              <dl className="grid min-w-0 gap-4 text-sm sm:grid-cols-2">
                <div className="grid content-start gap-1">
                  <dt className="text-muted-foreground">{copy.securityLayout.requirement}</dt>
                  <dd role="status" className="grid gap-1">
                    <span className="font-medium">{!profile ? copy.selectProfile : sources.length ? copy.securityLayout.required : copy.securityLayout.optional}</span>
                    {sources.length > 0 && <span className="text-muted-foreground">{format(usesSingular(sources.length) ? copy.securityLayout.requiredBy : copy.securityLayout.requiredByMany, { sources: new Intl.ListFormat(activeLocale).format(sources.map(source => source === 'profile' ? format(copy.securityLayout.profile, { name: profile?.label ?? '' }) : copy.securityLayout.sources[source])) })}</span>}
                  </dd>
                </div>
                <div className="grid content-start gap-1">
                  <dt className="text-muted-foreground">{copy.ownSecurity.authenticator}</dt>
                  <dd>
                    <Badge wrap variant={editing?.factorConfigured ? 'success' : sources.length ? 'warning' : 'secondary'}>
                      {editing?.factorConfigured ? copy.securityLayout.configured : sources.length ? copy.pending : copy.notConfigured}
                    </Badge>
                  </dd>
                </div>
              </dl>
              {profile && !profile.administrator && <Field>
                <FieldLabel id="users-factor-label">{copy.securityLayout.accountRule}</FieldLabel>
                <FactorChoice46 {...{ draft, update, editable }}/>





                <FieldDescription id="users-factor-help">{copy.securityLayout.help}</FieldDescription>
              </Field>}
            </FieldSet>
            {!editing ? <><DeliveryChoice method={delivery} onChange={value => { setDelivery(value); clearSecrets(); setErrors({}); }} available={policy.emailDelivery !== 'unavailable'} disabled={!editable}/>{delivery === 'manual' && <FieldSet className="gap-4"><FieldLegend variant="label">{copy.fields.password}</FieldLegend><FieldDescription>{copy.passwordHelp}</FieldDescription><fieldset disabled={!editable} className="border-0 p-0"><FieldGroup className="grid gap-5 sm:grid-cols-2">{input('password', copy.fields.password, password, value => { setPassword(value); setErrors(previous => ({ ...previous, password: undefined })); })}{input('confirmation', copy.fields.confirmation, passwordConfirmation, value => { setPasswordConfirmation(value); setErrors(previous => ({ ...previous, confirmation: undefined })); })}</FieldGroup></fieldset></FieldSet>}</> : <>
              {editing.initialDelivery && <Alert><InfoIcon /><AlertTitle>{editing.initialDelivery === 'failed' ? copy.wizard.emailFailed : copy.wizard.delivery}</AlertTitle><AlertDescription>{editing.initialDelivery === 'manual' ? copy.wizard.deliveryManual : editing.initialDelivery === 'sent' ? invitationSent : null}{editing.initialDelivery === 'failed' && <Button type="button" className="h-auto min-h-9 max-w-full whitespace-normal text-start"  variant="outline" disabled={!editable || dirty || policy.emailDelivery === 'unavailable'} onClick={async () => {
                            const result = await remote.mutate('invitation', {}, editing.id);
                            if (!result)
                                return;
                            const sent = result.accounts.find(item => item.id === editing.id)?.initialDelivery === 'sent';
                            toast.add({ type: sent ? 'success' : 'error', title: sent ? invitationSent : copy.wizard.deliveryFailed });
                        }}><Send46 data-icon="inline-start" aria-hidden="true"/>{copy.wizard.resend}</Button>}</AlertDescription></Alert>}
              {dirty && <FieldDescription>{copy.saveBeforeAction}</FieldDescription>}
              {['password', 'sessions', 'account'].map(action => {
                    const protectedSelf = action === 'account' && editing.enabled && editing.id === actorId;
                    const protectedLast = action === 'account' && editing.enabled && lastAdministrator(accounts, editing, profile, false, profiles);
                    const title = action === 'account' ? editing.enabled ? copy.deactivate : copy.activate : action === 'password' ? copy.resetPassword : copy.closeSessions;
                    const help = action === 'account' ? protectedSelf ? copy.selfProtected : protectedLast ? copy.lastAdministrator : editing.enabled ? copy.deactivateHelp : copy.activateHelp : action === 'password' ? copy.newPasswordHelp : editing.sessions ? format(copy.sessionsHelp, { count: editing.sessions }) : copy.noSessions;
                    return <FieldSet key={action} className="securityAction46">
                  <FieldLegend variant="label">{copy.securityLayout[action]}</FieldLegend>
                  {action === 'password' && editing.passwordChangeRequired && <FieldDescription>{copy.passwordPending}</FieldDescription>}
                  <ItemGroup>
                    {action === 'account' && <LoginLockItem status={loginLock} canAct={editable && !dirty && editing.enabled} onUnlock={() => openAction('unlock', editing)}/>}
                    <Item className="flex-col items-stretch px-0 sm:flex-row sm:items-center">
                    <ItemContent><ItemDescription id={`users-${action}-help`}>{help}</ItemDescription></ItemContent>
                    <ItemActions>
                      <Button type="button" variant="outline" aria-describedby={`users-${action}-help`} disabled={!editable || dirty || protectedSelf || protectedLast || action === 'sessions' && !editing.sessions} onClick={() => openAction(action === 'account' ? editing.enabled ? 'deactivate' : 'activate' : action, editing)}>{action === "password" ? <Password46 data-icon="inline-start" aria-hidden="true"/> : action === "sessions" ? <Leave46 data-icon="inline-start" aria-hidden="true"/> : editing.enabled ? <Close46 data-icon="inline-start" aria-hidden="true"/> : <Open46 data-icon="inline-start" aria-hidden="true"/>}{title}</Button>
                    </ItemActions>
                  </Item>
                  {action === 'account' && <DeleteUser key={editing.id} account={editing} dirty={dirty || photoBusy} onDeleted={returnToList}/>}
                  </ItemGroup>
                </FieldSet>;
                })}
            </>}
          </TabsContent>
          <TabsContent value="review" role={editing ? 'tabpanel' : 'region'} aria-labelledby={editing ? 'users-section-review' : 'users-step-heading'} className="flex flex-col gap-4"><h4 className="font-medium">{copy.wizard.reviewTitle}</h4><dl className="divide-y border-y text-sm">{[
                [copy.fields.username, draft.username], [copy.fields.name, draft.name], [copy.fields.email, draft.email], [copy.fields.mobile, draft.mobile], [copy.photo.title, draft.photo ? copy.wizard.photoReady : copy.wizard.noPhoto], [copy.fields.profile, profile?.label], [copy.columns.factor, sources.length ? copy.required : copy.optional], [copy.wizard.delivery, delivery === 'email' ? copy.wizard.email : copy.wizard.manual],
            ].map(([label, value]) => <div key={label} className="grid gap-1 py-3 sm:grid-cols-[12rem_minmax(0,1fr)]"><dt className="text-muted-foreground">{label}</dt><dd className="break-words">{value || '—'}</dd></div>)}</dl><FieldSet><FieldLegend variant="label">{copy.columns.exception}</FieldLegend>{Object.entries(draft.overrides).filter(([, value]) => value !== 'inherit').map(([operation, value]) => <p key={operation}>{operationLabel(operation)}: {copy[value]}</p>)}{!Object.values(draft.overrides).some(value => value !== 'inherit') && <FieldDescription>{copy.wizard.noExceptions}</FieldDescription>}</FieldSet>{sources.length > 0 && <p className="text-sm text-muted-foreground">{copy.wizard.pendingFactor}</p>}</TabsContent>
        </Tabs>
        {creationError && <Alert ref={outcome} variant="destructive" role="alert"><AlertTitle>{copy.wizard.rejected}</AlertTitle><AlertDescription>{creationError}</AlertDescription></Alert>}
        {pendingCreation && <Alert ref={outcome} role="status"><InfoIcon/><AlertTitle>{copy.wizard.pendingCreation}</AlertTitle></Alert>}
        <Separator /><div className="editorFoot46"><Button type="button" variant="outline" onClick={() => requestLeave(returnToList)}>{copy.cancel}</Button><Button type="button" variant="outline" disabled={!!editing || step === 0 || pendingCreation || !editable} className={editing ? 'hidden' : undefined} onClick={() => { setStep(step - 1); setErrors({}); setCreationError(''); }}><Prev46 data-icon="inline-start"/>{copy.wizard.back}</Button><Button type="submit" className="h-auto min-h-9 whitespace-normal" disabled={!editable || photoBusy || !!editing && !dirty}>{editing ? <><Save46 data-icon="inline-start" aria-hidden="true"/>{copy.save}</> : pendingCreation ? copy.wizard.checkCreation : step < 3 ? <>{copy.wizard.next}<Next46 data-icon="inline-end"/></> : <><New46 data-icon="inline-start" aria-hidden="true"/>{copy.create}</>}</Button></div>
      </form>
    </>}
    {confirmation?.kind === 'password' ? (<Dialog {...dialogProps}>
        <DialogContent finalFocus={restoreFocus} className="usersDialog46 max-h-[calc(100dvh-2rem)] overflow-y-auto">
          <form noValidate onSubmit={event => { event.preventDefault(); void confirmAction(); }} className="flex flex-col gap-4">
            <DialogHeader><DialogTitle>{copy.resetPassword}</DialogTitle><DialogDescription>{actionDescription}</DialogDescription></DialogHeader>
            <DeliveryChoice reset method={resetMethod} onChange={value => { setResetMethod(value); setModalError(''); setModalPassword(''); setModalConfirmation(''); }} available={policy.emailDelivery !== 'unavailable' && (!remote || confirmation.account.emailVerified === true)} unavailableHelp={remote && policy.emailDelivery !== 'unavailable' ? copy.emailVerification.passwordFallback : undefined} manualHelp={remote ? copy.reset.manualLiveHelp : undefined} disabled={!editable}/>
            {resetMethod === 'manual' && <FieldGroup>
              <Field data-invalid={!!resetPasswordError || undefined}>
                <FieldLabel htmlFor="users-reset-password">{copy.fields.password}</FieldLabel>
                <AccountPasswordInput id="users-reset-password" required value={modalPassword} confirmation={modalConfirmation} helpId="reset-password-help" aria-invalid={!!resetPasswordError || undefined} aria-describedby={resetPasswordError ? 'users-modal-error' : undefined} onChange={event => { setModalPassword(event.target.value); setModalError(''); }}/>
                {resetPasswordError && <FieldError id="users-modal-error" role="alert">{modalError}</FieldError>}
              </Field>
              <Field data-invalid={resetConfirmationError || undefined}>
                <FieldLabel htmlFor="users-reset-confirmation">{copy.fields.confirmation}</FieldLabel>
                <Input id="users-reset-confirmation" type="password" autoComplete="new-password" value={modalConfirmation} aria-invalid={resetConfirmationError || undefined} aria-describedby={resetConfirmationError ? 'users-modal-error' : undefined} onChange={event => { setModalConfirmation(event.target.value); setModalError(''); }}/>
                {resetConfirmationError && <FieldError id="users-modal-error" role="alert">{modalError}</FieldError>}
              </Field>
            </FieldGroup>}
            {modalError && !resetPasswordError && !resetConfirmationError && <FieldError id="users-modal-error" role="alert">{modalError}</FieldError>}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={closeConfirmation}>{copy.cancel}</Button>
              <Button type="submit" variant={manualReset ? 'destructive' : 'default'} disabled={!editable}>{manualReset ? <Password46 data-icon="inline-start" aria-hidden="true"/> : <Send46 data-icon="inline-start" aria-hidden="true"/>}{actionLabel}</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>) : (<AlertDialog {...dialogProps}>
        <AlertDialogContent className="usersDialog46" finalFocus={restoreFocus}>
          <AlertDialogHeader>
            <AlertDialogTitle>{confirmation?.kind === 'discard' ? copy.discardTitle : actionLabel}</AlertDialogTitle>
            <AlertDialogDescription>{actionDescription}</AlertDialogDescription>
          </AlertDialogHeader>
          {modalError && <FieldError role="alert">{modalError}</FieldError>}
          <AlertDialogFooter>
            <Button variant="outline" onClick={closeConfirmation}>{copy.cancel}</Button>
            <Button variant={confirmation?.kind === 'deactivate' || confirmation?.kind === 'discard' || confirmation?.kind === 'sessions' ? 'destructive' : 'default'} disabled={confirmation?.kind !== 'discard' && !editable} onClick={() => void confirmAction()}>{confirmation?.kind === "sessions" ? <Leave46 data-icon="inline-start" aria-hidden="true"/> : confirmation?.kind === "unlock" ? <Unlock46 data-icon="inline-start" aria-hidden="true"/> : confirmation?.kind === "activate" ? <Open46 data-icon="inline-start" aria-hidden="true"/> : confirmation?.kind === "deactivate" ? <Close46 data-icon="inline-start" aria-hidden="true"/> : <Remove46 data-icon="inline-start" aria-hidden="true"/>}{actionLabel}</Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>)}
  </div>;
}
function DeleteUser({ account, dirty, onDeleted }) {
    const remote = useIdentityConnection();
    const [requestId, setRequestId] = useState(null);
    const [username, setUsername] = useState('');
    const [error, setError] = useState('');
    const trigger = useRef(null), input = useRef(null);
    const protection = account.id === remote.snapshot.actorId ? 'self' : account.deletionProtection;
    const reason = protection === 'last' ? copy.lastAdministrator : protection === 'self' ? copy.deletion.self
        : protection === 'initial' ? copy.deletion.initial : copy.deletion.unavailable;
    const allowed = protection === null && !dirty && !!account.username;
    const matches = allowed && username === account.username;
    const close = () => {
        if (!remote.busy) setRequestId(null);
    };
    const remove = async () => {
        if (!requestId || !matches || remote.busy) return;
        setError('');
        const result = await remote.mutate('delete', { username }, account.id, requestId, setError);
        if (!result) return;
        if (result.accounts.some(item => item.id === account.id)) {
            setError(copy.apiErrors.user_request_failed);
            return;
        }
        onDeleted();
        toast.add({ type: 'success', title: copy.deletion.done });
    };
    return <>
      <Item className="flex-col items-stretch px-0 sm:flex-row sm:items-center">
        <ItemContent><ItemDescription id="users-delete-help">{protection === null ? copy.deletion.help : reason}</ItemDescription></ItemContent>
        <ItemActions>
          <Button ref={trigger} type="button" variant="destructive" aria-describedby="users-delete-help" disabled={!allowed || remote.busy}
            onClick={() => { setUsername(''); setError(''); setRequestId(operationUuid()); }}>
            <Remove46 data-icon="inline-start" aria-hidden="true"/>{copy.deletion.action}
          </Button>
        </ItemActions>
      </Item>
      <AlertDialog open={!!requestId} onOpenChange={open => { if (!open) close(); }}>
        <AlertDialogContent className="usersDialog46" initialFocus={input} finalFocus={trigger}>
          <AlertDialogHeader>
            <AlertDialogTitle className="break-words">{format(copy.deletion.title, { username: account.username })}</AlertDialogTitle>
            <AlertDialogDescription>{copy.deletion.help} {copy.deletion.description}</AlertDialogDescription>
          </AlertDialogHeader>
          <Field>
            <FieldLabel htmlFor="users-delete-confirm">{format(copy.deletion.label, { username: account.username })}</FieldLabel>
            <Input ref={input} id="users-delete-confirm" value={username} required autoComplete="off" autoCapitalize="none" autoCorrect="off" spellCheck={false}
              disabled={!allowed || remote.busy} onChange={event => { setUsername(event.target.value); setError(''); }}/>
            {(!allowed || error) && <FieldError role="alert">{allowed ? error : reason}</FieldError>}
          </Field>
          <AlertDialogFooter>
            <Button type="button" variant="outline" onClick={close} disabled={remote.busy}>{copy.cancel}</Button>
            <Button type="button" variant="destructive" disabled={!matches} busy={remote.busy} onClick={remove}>
              <Remove46 data-icon="inline-start" aria-hidden="true"/>{copy.deletion.action}
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>;
}
function LoginLockItem({ status, canAct, onUnlock }) {
    if (status.loading)
        return <FieldDescription role="status">{copy.loginLock.checking}</FieldDescription>;
    const lock = status.error ? null : status.data;
    if (!lock || lock.state === 'unavailable')
        return <FieldDescription role="status">{copy.loginLock.unavailable}</FieldDescription>;
    if (lock.state === 'unprotected')
        return <FieldDescription>{copy.loginLock.unprotected}</FieldDescription>;
    if (lock.state === 'clear')
        return null;
    const temporary = lock.state === 'temporary';
    const until = lock.until ? new Date(lock.until * 1000) : null;
    const detail = temporary && until && Number.isFinite(until.getTime())
        ? format(copy.loginLock.until, { date: localizedDateFormat({ dateStyle: 'medium', timeStyle: 'short' }).format(until) })
        : temporary ? null : copy.loginLock.permanentHelp;
    return <Item role="listitem" className="flex-col items-stretch px-0 sm:flex-row sm:items-center">
    <ItemContent>
      <Badge wrap variant={temporary ? 'warning' : 'destructive'}>{copy.loginLock[lock.state]}</Badge>
      {detail && <ItemDescription id="users-login-lock-help" className="line-clamp-none">{detail}</ItemDescription>}
    </ItemContent>
    {lock.can_unlock && temporary && <ItemActions>
      <Button type="button" variant="outline" disabled={!canAct} aria-describedby={detail ? 'users-login-lock-help' : undefined} onClick={onUnlock}><Unlock46 data-icon="inline-start" aria-hidden="true"/>{copy.loginLock.unlock}</Button>
    </ItemActions>}
  </Item>;
}
// Selección común para el alta y el restablecimiento administrativo.
function DeliveryChoice({ method, onChange, available, disabled, reset = false, unavailableHelp = copy.wizard.noSmtp, manualHelp }) {
    const methodHelp = method === 'email'
        ? reset ? copy.reset.emailHelp : copy.wizard.emailHelp
        : manualHelp ?? (reset ? copy.reset.manualHelp : copy.wizard.manualHelp);
    return <Field><FieldLabel id={reset ? 'reset-method-label' : 'create-method-label'}>{reset ? copy.reset.method : copy.wizard.delivery}</FieldLabel><ToggleGroup className="valueSelector44 delivery46" variant="default" spacing={2} disabled={disabled} aria-labelledby={reset ? 'reset-method-label' : 'create-method-label'} value={[method]} onValueChange={values => { if (values[0])
        onChange(values[0]); }}><ToggleGroupItem value="email" disabled={!available}>{reset ? copy.reset.email : copy.wizard.email}</ToggleGroupItem><ToggleGroupItem value="manual">{reset ? copy.reset.manual : copy.wizard.manual}</ToggleGroupItem></ToggleGroup><FieldDescription>{!available ? unavailableHelp : methodHelp}</FieldDescription>{!available && method === 'manual' && manualHelp && <FieldDescription>{manualHelp}</FieldDescription>}</Field>;
}
