import { useState, useSyncExternalStore as useSize47 } from 'react';
import interfaceText from '@/locales/interface.catalog';
import { localizedDateFormat } from '@/lib/locale';
import { Button } from "@/components/ui/button.tsx";
import { ChevronDown, ChevronRight as ExpandIcon, LockKeyhole, InfoIcon, TriangleAlertIcon } from 'lucide-react';
import { Alert, AlertTitle } from '@/components/ui/alert';
import { Empty, EmptyHeader, EmptyTitle } from '@/components/ui/empty';
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { campaignTimezone } from '@/lib/firmware-campaign';
import { ReviewLoading } from '@/interface/controls/review/review-state.jsx';
import { Badge } from "@/components/ui/badge.tsx";
import { FieldSet, FieldLegend } from "@/components/ui/field.tsx";
import { Table, TableHeader, TableBody, TableHead, TableRow, TableCell } from "@/components/ui/table.tsx";
import { ChevronLeft, ChevronRight, Pencil, UserRoundPlus, Plus } from 'lucide-react';
import { UserAvatar } from "@/interface/controls/components/identity/user-photo.jsx";
import { ReviewSearch } from "@/review/review-search.tsx";
import { previewPermissionGroups, permissionAllowed, permissionLocked, permissionDependency, factorSources } from "@/review/users-preview-model.ts";
import c from "@/review/users-copy.catalog.ts";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { ValueSelector44 } from "@/interface/settings/access44Value.jsx";
const directoryText = interfaceText.userDirectory;
const t = c.securityHistory;
const format = (text, values) => text.replace(/\{(\w+)\}/g, (_, k) => String(values[k] ?? ''));
export function Directory46({ rows, actorId, profiles, policy, openEditor }) {
    return <div data-user-directory=""><Table aria-label={c.title}>
  <TableHeader><TableRow>{['user', 'profile', 'status', 'policy', 'factor', 'actions'].map(k => <TableHead key={k} scope="col">{k === "policy" ? directoryText.requirement : k === "factor" ? directoryText.factor : c.columns[k]}</TableHead>)}</TableRow></TableHeader>
  <TableBody>{rows.map(a => {
            const profile = profiles.find(p => p.id === a.profileId);
            const required = profile ? factorSources(profile, a.factorRequirement, policy.twoFactorRequired).length > 0 : policy.twoFactorRequired || a.factorRequirement === 'required';
            return <TableRow key={a.id}>
    <TableCell><div className="person46">
      <UserAvatar name={a.name || a.username} photo={a.photo}/>
      <div className="identity47"><div className="personTitle46"><strong>{a.name || a.username}</strong>{a.id === actorId && <Badge variant="outline" className="wideSelf47">{c.self}</Badge>}</div>
      <span className="accountName47">{a.name && a.name !== a.username && <span>{a.username}</span>}{a.id === actorId && <Badge variant="outline" className="narrowSelf47">{c.self}</Badge>}</span>
      {a.email && <span className="mail47">{a.email.split(/(?=@)/).map((part, i) => <span key={i}>{i > 0 && <wbr />}{part}</span>)}</span>}
      </div>
    </div></TableCell>
    <TableCell><span className="mobile46">{c.columns.profile}</span><span className="profile47">{profile?.label || c.profileUnavailable}</span></TableCell>
    <TableCell><span className="mobile46">{c.columns.status}</span><Badge variant={a.enabled ? 'success' : 'secondary'}>{a.enabled ? c.active : c.disabled}</Badge></TableCell>
    <TableCell className="policyColumn47">{required ? c.required : directoryText.option}</TableCell><TableCell className="stateColumn47"><span className="mobile46">{required ? directoryText.requiredMobile : directoryText.optionalMobile}</span><div className="flag46"><Badge variant={a.factorConfigured ? 'success' : required ? 'warning' : 'secondary'}>{a.factorConfigured ? c.configured : required ? c.pending : c.notConfigured}</Badge>
      </div>
    </TableCell>
    <TableCell><Action43 id={"userEdit46-" + a.id} variant="outline" aria-label={format(c.editAccount, { username: a.username })} icon={Pencil} onClick={e => openEditor(a, e.currentTarget)}><span className="actionText47">{c.edit}</span></Action43></TableCell>
   </TableRow>;
        })}</TableBody>
 </Table></div>;
}
const narrow47 = matchMedia('(max-width:525px)');
const observe47 = fn => { narrow47.addEventListener('change', fn); return () => narrow47.removeEventListener('change', fn); };
export function Search46({ matches, query, setQuery, setPage, createButton, openEditor, editable }) {
    return <div className="directoryToolbar46">
   <ReviewSearch id="users-search" label={c.search} placeholder={useSize47(observe47, () => narrow47.matches) ? directoryText.search : c.searchHint} value={query} onValueChange={v => { setQuery(v); setPage(0); }}/>
   <Action43 ref={createButton} aria-label={c.create} icon={UserRoundPlus} disabled={!editable} onClick={e => openEditor(undefined, e.currentTarget)}><Plus className="create47" aria-hidden="true"/><span className="actionText47">{c.create}</span></Action43>
   <span role="status" className="sr-only">{format(c.resultCount, { count: matches.length })}</span>
 </div>;
}
export function Pages46({ currentPage, pages, setPage }) {
    return <div className="pages46">
  <span>{format(c.page, { page: currentPage + 1, pages })}</span>
  <div>
   <Action43 variant="outline" icon={ChevronLeft} disabled={!currentPage} onClick={() => setPage(currentPage - 1)}>{c.previous}</Action43>
   <Action43 variant="outline" disabled={currentPage + 1 >= pages} onClick={() => setPage(currentPage + 1)}>{c.next}<ChevronRight aria-hidden="true" data-icon="inline-end"/></Action43>
  </div>
 </div>;
}
export function PermissionGroup46({ group, children }) {
    const [expanded, setExpanded] = useState(false);
    if (!group.integration) return children(c.groups[group.id], true);
    const Icon = expanded ? ChevronDown : ExpandIcon;
    const heading = <Button type="button" variant="ghost" className="h-auto min-h-10 max-w-full justify-start whitespace-normal text-start" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        <Icon aria-hidden="true" data-icon="inline-start"/>
        {c.groups.integrations} · {c.groups[group.id]}
    </Button>;
    return children(heading, expanded);
}

export function PermissionHelp46({ group }) {
    const help = c.permissionHelp;
    return <p className="col-span-full max-w-prose pb-2 text-sm font-normal whitespace-normal text-muted-foreground">
        {group.id === 'database' ? help.database : help.service}
        {['mqtt', 'mcp'].includes(group.id) && ' ' + help.points}
    </p>;
}

export function PermissionLabel46({ operation }) {
    const requires = permissionDependency(operation);
    return <>
        {permissionLocked(operation) && <><LockKeyhole className="me-1 inline size-4" aria-hidden="true"/><span className="sr-only">{c.adminOnly} </span></>}
        {c.operations[operation]}
        {requires && !operation.startsWith('integrations.') && <span className="block text-xs font-normal text-muted-foreground">{format(c.permissionHelp.requires, { permission: c.operations[requires] })}</span>}
    </>;
}

function PermissionFields46({ children }) {
    return previewPermissionGroups.map(group => <PermissionGroup46 key={group.id} group={group}>
        {(heading, expanded) => <FieldSet>
            <FieldLegend variant="label">{heading}</FieldLegend>
            {expanded && group.integration && <PermissionHelp46 group={group}/>}
            {expanded && group.permissions.map(children)}
        </FieldSet>}
    </PermissionGroup46>);
}

export function Exceptions46({ draft, profile, update, editable, account }) {
    return <div className="exceptions46">
      {account?.effectivePermissions?.includes('updates.gateway') && <Alert><InfoIcon/><AlertTitle>{c.permissionHelp.legacyGateway}</AlertTitle></Alert>}
      <PermissionFields46>{key => {
          const allowed = permissionAllowed(profile, key, draft.overrides[key], draft.overrides);
          const locked = permissionLocked(key);
          const service = key.startsWith('integrations.') ? c.groups[key.split('.')[1]] : '';
          const label = [service, c.operations[key]].filter(Boolean).join(' · ');
          return <div key={key} className="exception46">
            <div><strong><PermissionLabel46 operation={key}/></strong><p>{c.columns.base} · {permissionAllowed(profile, key) ? c.allowed : c.denied}</p></div>
            {locked || profile.administrator ? <span>{locked && c.adminOnly}</span> : <ValueSelector44 id={'exception46-' + key} disabled={!editable} label={format(c.exceptionLabel, { operation: label })} value={draft.overrides[key] ?? 'inherit'} options={['inherit', 'allow', 'deny'].map(value => ({ value, label: c[value] }))} onChange={value => update('overrides', { ...draft.overrides, [key]: value })}/>}
            <div className="result46"><span className="sr-only">{c.columns.effective} </span><Badge variant={allowed ? 'success' : 'destructive'}>{allowed ? c.allowed : c.denied}</Badge></div>
          </div>;
      }}</PermissionFields46>
    </div>;
}
export function FactorChoice46({ draft, update, editable }) {
    const s = c.securityLayout;
    return <ValueSelector44 id="users-factor" label={s.accountRule} disabled={!editable} value={draft.factorRequirement} options={[{ value: 'inherit', label: s.keepRule }, { value: 'required', label: s.require }]} onChange={v => update('factorRequirement', v)}/>;
}
export function ProfileAccess46({ renderPermission }) {
    return <div className="groups46"><PermissionFields46>{key =>
        <div key={key} className="perm46">{renderPermission(key, true)}</div>
    }</PermissionFields46></div>;
}
export function History46({ accounts, profiles }) {
  const history = useGatewayResource('/api/identity/history')
  const settings = useGatewayResource('/api/ajustes')
  if (history.error) return <Alert variant="destructive"><TriangleAlertIcon /><AlertTitle>{t.loadError}</AlertTitle></Alert>
  if (history.loading || settings.loading) return <ReviewLoading label={t.loading} />
  const data = history.data
  if (!data) return <Alert variant="destructive"><TriangleAlertIcon /><AlertTitle>{t.loadError}</AlertTitle></Alert>
  const timezone = campaignTimezone(settings.data?.timezone) ?? 'UTC'
  const fmt = localizedDateFormat({timeZone: timezone, timeZoneName: 'short',
    year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit'})
    const names = new Map([...accounts.map(a => [a.id, a.username]), ...profiles.map(p => [p.id, p.label])]);
    return <section className="ledger46">
    {data.access_state === 'disabled' && <Alert><InfoIcon /><AlertTitle>{t.disabled}</AlertTitle></Alert>}
    {data.access_state === 'unavailable' && <Alert><TriangleAlertIcon /><AlertTitle>{t.unavailable}</AlertTitle></Alert>}
    {data.limited && <p className="text-sm text-muted-foreground">{t.limited.replace('{limit}', String(data.limit))}</p>}
  {data.items.length ? <>
  <Table aria-label={c.accessSections.history}>
   <TableHeader><TableRow>{['time', 'action', 'actor', 'target', 'source'].map(key => <TableHead key={key} scope="col">{t.columns[key]}</TableHead>)}</TableRow></TableHeader>
   <TableBody>{data.items.map(r => {
            const time = new Date(r.time_ms);
            return <TableRow key={r.id}>
     <TableCell><time dateTime={time.toISOString()}>{fmt.format(time)}</time></TableCell>
     <TableCell><strong>{t.actions[r.action] || t.unknownAction}</strong></TableCell>
     <TableCell><span className="mobile46">{t.columns.actor}</span>{names.get(r.actor_id) || t.unknownIdentity}</TableCell>
     <TableCell><span className="mobile46">{t.columns.target}</span>{r.source === 'access' ? t.notApplicable : r.target_id === 'installation' ? t.installation : names.get(r.target_id) || t.unknownIdentity}</TableCell>
     <TableCell><span className="mobile46">{t.columns.source}</span><Badge variant="secondary">{t.sources[r.source]}</Badge></TableCell>
    </TableRow>;
        })}</TableBody>
  </Table>
  </>: <Empty><EmptyHeader><EmptyTitle>{data.access_state === 'available' ? t.empty : t.emptyAdministration}</EmptyTitle></EmptyHeader></Empty>}
 </section>;
}
