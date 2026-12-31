import { ProfileAccess46, PermissionGroup46, PermissionHelp46, PermissionLabel46 } from "@/interface/settings/users46Parts.jsx";
import { useUsersDirty46 } from "@/interface/settings/user-editor-state.js";
import { Save as Save46, Pencil as Edit46, Plus as Add46, Trash2 as Remove46 } from 'lucide-react';
import { operationUuid } from "@/lib/operation-uuid.ts";
import { usesSingular } from "@/lib/locale.ts";
import { useIdentityConnection } from "@/review/identity-connection.tsx";
import { useRef, useState } from 'react';
import { ArrowLeftIcon, CheckIcon, InfoIcon, MinusIcon } from 'lucide-react';
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { AlertDialog, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/interface/controls/components/ui/alert-dialog.jsx";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table.tsx";
import { Separator } from "@/components/ui/separator.tsx";
import { toast } from "@/interface/context.js";
import { useIdentityDraftGuard } from "@/interface/controls/review/identity-draft-guard.jsx";
import { canRemoveProfile, permissionAllowed, permissionLocked, previewPermissionGroups, profileImpact } from "@/review/users-preview-model.ts";
import copy from "@/review/users-copy.catalog.ts";
const identityText = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => String(values[key] ?? ''));
const permissionText = (operation) => operation.startsWith('integrations.') ? [copy.groups[operation.split('.')[1]], copy.operations[operation]].join(' · ') : copy.operations[operation];
const profileMembersText = (count) => identityText(usesSingular(count) ? copy.profileEditor.member : copy.profileEditor.members, { count });
// Matriz y agrupación adaptadas de Dashboardblocks Team 05 con los controles locales.
export function UserProfilesSettings({ profiles, accounts, installationRequired, editable, navigationRef }) {
    const remote = useIdentityConnection();
    editable = editable && !remote?.busy;
    const [draft, setDraft] = useState(null);
    const [baseline, setBaseline] = useState(null);
    const [error, setError] = useState('');
    const [confirmation, setConfirmation] = useState(null);
    const heading = useRef(null), create = useRef(null);
    const origin = useRef(null);
    const dirty = !!draft && (baseline
        ? JSON.stringify(draft) !== JSON.stringify(baseline)
        : Boolean(draft.label || draft.permissions.length || draft.twoFactorRequired));
    const clear = () => { setDraft(null); setBaseline(null); setError(''); };
    useUsersDirty46(dirty);
    const guard = useIdentityDraftGuard(dirty, navigationRef, clear);
    const back = () => { clear(); requestAnimationFrame(() => (origin.current?.isConnected ? origin.current : document.getElementById(origin.current?.id || "") ?? create.current)?.focus()); };
    const open = (profile, element) => {
        origin.current = element;
        setDraft(profile ? { ...profile, permissions: [...profile.permissions] } : { id: operationUuid(), label: '', administrator: false, permissions: [], twoFactorRequired: false });
        setBaseline(profile ?? null);
        setError('');
        requestAnimationFrame(() => heading.current?.focus());
    };
    const assigned = accounts.filter(account => account.profileId === draft?.id);
    const impact = draft && baseline ? profileImpact(baseline, draft, accounts, installationRequired) : null;
    const confirmationTitle = confirmation === 'remove' ? copy.profileEditor.remove : baseline ? copy.profileEditor.confirm : copy.profileEditor.create;
    const confirmationDescription = confirmation === 'remove'
        ? identityText(copy.profileEditor.removeConfirm, { name: draft?.label ?? '' })
        : impact ? identityText(copy.profileEditor.impact, { assigned: assigned.length, affected: impact.affected.length }) : copy.profileEditor.createHelp;
    const renderPermission = (operation, compact) => {
        if (!draft)
            return null;
        const label = permissionText(operation);
        const checked = draft.administrator || draft.permissions.includes(operation);
        const control = <Checkbox checked={checked} disabled={!editable || draft.administrator || permissionLocked(operation)} aria-label={label} onCheckedChange={selected => setDraft({
                ...draft, permissions: selected ? [...draft.permissions, operation] : draft.permissions.filter(value => value !== operation),
            })}/>;
        return <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
      <label className="flex min-w-0 items-center gap-3">
        {control}
        <span className="wrap-anywhere">{compact ? <PermissionLabel46 operation={operation}/> : checked ? copy.allowed : copy.denied}</span>
      </label>
      {permissionLocked(operation) && !draft.administrator && <span className="text-sm text-muted-foreground">{copy.adminOnly}</span>}
    </div>;
    };
    const apply = async () => {
        if (!draft || !editable || draft.administrator)
            return;
        const result = await remote.mutate(confirmation === 'remove' ? 'profile_delete' : baseline ? 'profile_update' : 'profile_create', confirmation === 'remove' ? {} : draft, baseline?.id);
        if (!result)
            return;
        setConfirmation(null);
        back();
        toast.add({ type: 'success', title: confirmation === 'remove' ? copy.profileEditor.removed : copy.profileEditor.saved });
    };
    return <div className={`flex min-w-0 flex-col ${draft ? 'gap-6' : 'gap-4'}`}>
    {!draft ? <>
      <div className="matrixHead46"><h3>{copy.profileEditor.matrix}</h3><Button ref={create} disabled={!editable} onClick={event => open(undefined, event.currentTarget)}><Add46 data-icon="inline-start" aria-hidden="true"/>{copy.profileEditor.create}</Button></div>
      <FieldSet className="min-w-0 matrix46 @container">
        <Table aria-label={copy.profileEditor.matrix} className="min-w-full">
          <TableHeader>
            <TableRow>
              <TableHead scope="col" className="sticky left-0 z-10 min-w-36 bg-card py-2 align-top whitespace-normal">{copy.columns.operation}</TableHead>
              {profiles.map(profile => {
                const count = accounts.filter(account => account.profileId === profile.id).length;
                return <TableHead key={profile.id} scope="col" className="min-w-32 max-w-52 py-2 align-top whitespace-normal">
                  <div className="flex flex-col items-start gap-1">
                    <span className="break-words font-medium">{profile.label}</span>
                    <span className="text-xs text-muted-foreground">{profileMembersText(count)}</span>
                    <Button id={"profileEdit46-" + profile.id} variant="outline" size="sm" aria-label={identityText(copy.profileEditor.edit, { name: profile.label })} onClick={event => open(profile, event.currentTarget)}><Edit46 data-icon="inline-start" aria-hidden="true"/>{copy.edit}</Button>
                  </div>
                </TableHead>;
            })}
            </TableRow>
          </TableHeader>
          {previewPermissionGroups.map(group => <PermissionGroup46 key={group.id} group={group}>
            {(heading, expanded) => <TableBody>
            <TableRow className="bg-muted/40">
              <TableHead scope="rowgroup" colSpan={profiles.length + 1} className="h-auto px-2 py-1.5 text-sm font-semibold">
                <div className="sticky left-2 w-fit whitespace-normal" style={{ maxWidth: "calc(100cqw - 1.25rem)" }}>{heading}
                  {expanded && group.integration && <PermissionHelp46 group={group}/>}
                </div>
              </TableHead>
            </TableRow>
            {expanded && group.permissions.map(operation => <TableRow key={operation}>
              <TableHead scope="row" className="sticky left-0 z-10 h-auto whitespace-normal bg-card px-2 py-2"><PermissionLabel46 operation={operation}/></TableHead>
              {profiles.map(profile => {
                        const allowed = permissionAllowed(profile, operation);
                        const Icon = allowed ? CheckIcon : MinusIcon;
                        return <TableCell key={profile.id}>
                  <span className={allowed ? 'inline-flex items-center gap-1.5' : 'inline-flex items-center gap-1.5 text-muted-foreground'}>
                    <Icon className={allowed ? 'size-4 text-status-success' : 'size-4'} aria-hidden="true"/>
                    {allowed ? copy.allowed : copy.denied}
                  </span>
                </TableCell>;
                    })}
            </TableRow>)}
          </TableBody>}
          </PermissionGroup46>)}
        </Table>
      </FieldSet>
    </> : <>
      <div className="editorHead46"><Button variant="ghost" onClick={() => guard.requestLeave(back)}><ArrowLeftIcon data-icon="inline-start"/>{copy.profileEditor.back}</Button><h3 ref={heading} tabIndex={-1} className="break-words font-medium outline-none">{baseline?.label ?? copy.profileEditor.new}</h3></div>
      {draft.administrator && <Alert><InfoIcon /><AlertTitle>{copy.administratorTitle}</AlertTitle><AlertDescription>{copy.profileEditor.protected}</AlertDescription></Alert>}
      <form className="userEditor46 profileEditor46" noValidate onSubmit={event => { event.preventDefault(); if (!editable || draft.administrator)
            return; const invalid = !draft.label.trim() ? copy.errors.required : profiles.some(profile => profile.id !== draft.id && profile.label.toLowerCase() === draft.label.trim().toLowerCase()) ? copy.profileEditor.duplicate : ''; setError(invalid); if (invalid)
            document.getElementById('profile-name')?.focus();
        else
            setConfirmation('save'); }}>
        <FieldGroup><Field data-invalid={!!error || undefined} className="max-w-lg"><FieldLabel htmlFor="profile-name">{copy.profileEditor.name}</FieldLabel><Input id="profile-name" value={draft.label} readOnly={draft.administrator} disabled={!editable} aria-invalid={!!error || undefined} aria-describedby={error ? 'profile-name-error' : undefined} onChange={event => { setDraft({ ...draft, label: event.target.value }); setError(''); }}/>{error && <FieldError id="profile-name-error">{error}</FieldError>}</Field></FieldGroup>
        <ProfileAccess46 renderPermission={renderPermission}/>




        <FieldSet><FieldLegend variant="label">{copy.columns.factor}</FieldLegend><Field orientation="horizontal"><Checkbox id="profile-factor" checked={draft.administrator || draft.twoFactorRequired} disabled={!editable || draft.administrator} onCheckedChange={checked => setDraft({ ...draft, twoFactorRequired: checked })}/><FieldLabel htmlFor="profile-factor">{copy.profileEditor.twoFactor}</FieldLabel></Field><FieldDescription>{copy.profileEditor.twoFactorHelp}</FieldDescription></FieldSet>
        <Separator /><div className="flex flex-wrap items-center justify-between gap-3"><div>{baseline && !draft.administrator && <Button type="button" variant="outline" disabled={!editable || dirty || !canRemoveProfile(draft, accounts)} aria-describedby={assigned.length ? 'profile-in-use' : undefined} onClick={() => setConfirmation('remove')}><Remove46 data-icon="inline-start" aria-hidden="true"/>{copy.profileEditor.remove}</Button>}{assigned.length > 0 && !draft.administrator && <p id="profile-in-use" className="mt-2 text-sm text-muted-foreground">{copy.profileEditor.inUse}</p>}</div><div className="flex gap-2"><Button type="button" variant="outline" onClick={() => guard.requestLeave(back)}>{copy.cancel}</Button><Button type="submit" disabled={!editable || !dirty || draft.administrator}><Save46 data-icon="inline-start" aria-hidden="true"/>{copy.profileEditor.save}</Button></div></div>
      </form>
    </>}
    {guard.dialog}
    <AlertDialog open={!!confirmation} onOpenChange={open => { if (!open)
        setConfirmation(null); }}><AlertDialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto"><AlertDialogHeader><AlertDialogTitle>{confirmationTitle}</AlertDialogTitle><AlertDialogDescription>{confirmationDescription}</AlertDialogDescription></AlertDialogHeader>
      {confirmation === 'save' && draft && <div className="flex flex-col gap-3 text-sm"><p className="break-words font-medium">{draft.label}</p>{(impact?.operations ?? draft.permissions).map(operation => <p key={operation}>{identityText(permissionAllowed(draft, operation) ? copy.profileEditor.allowed : copy.profileEditor.denied, { operation: permissionText(operation) })}</p>)}{baseline && baseline.twoFactorRequired !== draft.twoFactorRequired && <p>{copy.profileEditor.factorChanged}</p>}{impact && !impact.operations.length && baseline?.twoFactorRequired === draft.twoFactorRequired && <p>{copy.profileEditor.nameOnly}</p>}<Badge wrap variant="secondary">{identityText(copy.profileEditor.factorResult, { requirement: draft.twoFactorRequired ? copy.required : copy.optional })}</Badge></div>}
      <AlertDialogFooter><Button variant="outline" onClick={() => setConfirmation(null)}>{copy.cancel}</Button><Button variant={confirmation === 'remove' ? 'destructive' : 'default'} disabled={!editable} onClick={apply}>{confirmation === "remove" ? <Remove46 data-icon="inline-start" aria-hidden="true"/> : <Save46 data-icon="inline-start" aria-hidden="true"/>}{confirmation === 'remove' ? copy.profileEditor.remove : copy.profileEditor.save}</Button></AlertDialogFooter>
    </AlertDialogContent></AlertDialog>
  </div>;
}
