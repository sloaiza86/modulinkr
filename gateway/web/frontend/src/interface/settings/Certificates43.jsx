import { LoadingPanel } from '@/components/ui/workspace-loading'
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { Tabs, TabsTrigger, TabsList, TabsContent } from "@/interface/controls/components/ui/tabs.jsx";
import { Button } from "@/components/ui/button.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Field, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Select, SelectTrigger, SelectValue, SelectContent, SelectGroup, SelectItem } from "@/interface/controls/components/ui/select.jsx";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from "@/interface/controls/components/ui/dialog.jsx";
import { AlertDialog, AlertDialogContent, AlertDialogHeader, AlertDialogTitle, AlertDialogDescription, AlertDialogFooter } from "@/interface/controls/components/ui/alert-dialog.jsx";
import { toast } from "@/interface/context.js";
import { AdminAdvanced } from "@/interface/controls/review/admin-primitives.jsx";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { attentionPriority, badgeVariant, canRequest, formatDate, issuerModes, recoveryFor, renewalFor, useCertificates } from '@/interface/certificates';
import { SettingsNotice } from './Work52';
import { ArrowUpRight, ArrowLeftRight, RefreshCw, FileCheck2, FileUp, Download, Upload, FolderOpen, ShieldCheck, Network, Globe, Server, Monitor, RadioTower, LogIn, Router, Cloud, KeyRound, FileBadge, Link2, Ban, FilePlus2 } from 'lucide-react';
import C from '@/review/certificates-copy.catalog';
import text from '@/locales/interface.catalog';

const L = text.certificateView, A = C.authorities, D = C.certificates;
const tabs = ['services', 'identities', 'authorities'];
const glyphs = { viewer_https: Monitor, api_server: Server, mqtt_server: Globe, mqtt_local_server: Network, keycloak_server: LogIn };
const showDate = value => formatDate(value).replace(/, /g, ",\u00a0");
const good = r => r.state === 'active' || r.state === 'valid';
const renewalAction = r => r.viewer ? 'stage_viewer' : 'renew';
const optionFor = (r, action) => r.actions.find(entry => entry.id === action);
const allowed = (r, action) => optionFor(r, action)?.available === true;
function renewalSummary(record, job, unavailable) {
    if (job?.retry && !unavailable) return C.retryOperation;
    if (job?.phase === 'staged' && job.fingerprint && canRequest(record, job, 'validate') && !unavailable) return D.validate;
    if (job?.phase === 'validated' && job.fingerprint && canRequest(record, job, 'install') && !unavailable) return D.install;
    if (job?.phase === 'awaiting_certificate' && canRequest(record, job, 'upload') && !unavailable) return D.importSigned;
    if (job?.waiting || ['issued', 'staged', 'validated', 'awaiting_certificate', 'failed'].includes(job?.phase))
        return C.operations[job.phase] ?? C.unknown;
    if (!job && record.request?.request_id)
        return C.evidence[record.request.evidence] ?? C.operations[record.request.state] ?? C.unknown;
    if (!unavailable && allowed(record, 'enroll')) return C.actions.enroll.label;
    if (record.automatic_renewal) return renewalFor(record);
    if (!unavailable && allowed(record, renewalAction(record))) return record.authority ? A.prepare : C.renewNow;
    return renewalFor(record);
}
function priority(a, b) {
    return attentionPriority(a.state) - attentionPriority(b.state) || (a.expiry ?? Infinity) - (b.expiry ?? Infinity);
}
function inventory(model) {
    const records = model.certificates.map(row => {
        const { id, purpose, device_uid: uid } = row;
        const viewer = purpose === 'viewer_https';
        const authority = purpose === 'equipment_mqtt_issuer' || purpose === 'consumer_mqtt_issuer';
        const modes = issuerModes(row, model);
        const initial = viewer ? model.viewer_modes?.current : row.mode;
        const defaultMode = modes.includes(initial) ? initial : modes[0];
        const root = row.chain?.find(member => member.role === 'root');
        return { ...row, key: id, title: C.services[purpose] || C.purposes[purpose] || C.unknown,
            modes, defaultMode, viewer, authority, uid, expiry: row.not_after,
            shared: row.renewal_group === 'shared_public', root,
            request: viewer ? model.vm?.viewer_request : null };
    });
    const matches = purpose => records.filter(r => r.purpose === purpose);
    const group = (id, title, icon, items) => ({ id, title, icon, items: items.sort(priority) });
    const services = Object.entries(glyphs).map(([id, icon]) => group(id, C.services[id], icon, matches(id)));
    const gateway = records.filter(r => ['gateway_api','gateway_mqtt','gateway_probe_mqtt'].includes(r.purpose));
    const nodes = matches('supernode_mqtt');
    const consumer = matches('consumer_mqtt');
    const identities = [
        group('gateway', C.identityGroups.gateway, Router, gateway),
        ...nodes.map(node => group(node.id, C.identityGroups.supernode, RadioTower, [node])),
        group('consumer', C.identityGroups.consumer, Cloud, consumer),
    ];
    const authority = (id, icon, coverage) => ({
        ...group(id, A[id], icon, matches(id + '_mqtt_issuer')), scope: A[id + 'Scope'], coverage: coverage.sort(priority),
    });
    return {
        services: services.filter(group => group.items.length),
        identities: identities.filter(group => group.items.length),
        authorities: [authority('equipment', Router, [...gateway, ...nodes]), authority('consumer', KeyRound, consumer)]
            .filter(group => group.items.length || group.coverage.length),
    };
}
function Status({ r }) {
    return <Badge variant={badgeVariant(r.state)} wrap>{C.states[r.state] ?? C.unknown}</Badge>;
}
function Facts({ rows }) {
    return <dl className="cert43Facts">{rows.filter(row => row && row[1] != null).map(([name, value, wide]) => <div key={name} className={wide ? 'cert43Full' : ''}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>;
}
function File43({ id, label, file, change, optional = false }) {
    const ref = useRef(null);
    return <Field className="cert43File">
   <FieldLabel htmlFor={id}>{label}{optional && <span>{L.optional}</span>}</FieldLabel>
   <Input hidden aria-hidden="true" tabIndex={-1} ref={ref} type="file" accept=".crt,.pem,.cer" onChange={event => { const f = event.target.files?.[0]; if (f)
        change(f); event.currentTarget.value = ''; }}/>
   <Action43 id={id} icon={FolderOpen} variant="outline" aria-label={label} onClick={() => ref.current?.click()}>{file?.name || L.select}</Action43>
 </Field>;
}
// Al partir la etiqueta, el ancho de la caja incluye espacio a ambos lados de la línea más larga.
function alignDownload(label) {
    const range = document.createRange();
    range.selectNodeContents(label);
    const observer = new ResizeObserver(() => {
        const space = label.getBoundingClientRect().width - range.getBoundingClientRect().width;
        label.parentElement.style.setProperty('--download-inset', Math.max(0, space / 4) + 'px');
    });
    observer.observe(label);
    return () => observer.disconnect();
}
function material(path, title) {
    return path && <Action43 icon={Download} variant="outline" nativeButton={false} render={<a download href={path}/>}><span ref={alignDownload}>{title}</span></Action43>;
}
function chain(items, authority = false) {
    const entries = new Map();
    for (const record of items) {
        for (const member of record.chain ?? []) {
            if (authority && member.role === 'leaf') continue;
            const label = member.role === 'root' ? A.root : member.role === 'issuer' ? A.issuer : record.title;
            entries.set(member.fingerprint, [label, member.subject, member.not_after, member.role, member.fingerprint]);
        }
    }
    const order = { root: 0, issuer: 1, leaf: 2 };
    return [...entries.values()].sort((a,b) => order[a[3]] - order[b[3]]);
}
function Chain43({ rows }) {
    return <ol className="cert43Chain" aria-label={A.chainTitle}>{rows.map(([role, name, expiry, type, fingerprint]) => {
            const Glyph = type === 'root' ? ShieldCheck : type === 'issuer' ? Link2 : FileBadge;
            return <li key={fingerprint}><Glyph aria-hidden/><div><strong>{role === name ? name : role}</strong>{name !== role && <span>{name}</span>}</div><time>{C.expiresOn.replace('{date}', showDate(expiry))}</time></li>;
        })}</ol>;
}
function Technical({ r }) {
    const recovery = recoveryFor(r);
    const rows = chain([r]);
    return <div className="cert43Technical">
   <Facts rows={[
            r.warning_at && [C.fields.warning, showDate(r.warning_at)],
            r.critical_at && [C.fields.critical, showDate(r.critical_at)],
            r.mode && [C.fields.mode, r.mode === 'local' && r.shared ? C.localServerAuthority : C.modes[r.mode] ?? C.unknown],
            r.authority && r.root && [A.root, r.root.subject],
            r.authority && r.root && [A.rootFingerprint, r.root.fingerprint, true]
        ]}/>
   {rows.length > 1 && !r.authority && <Chain43 rows={rows}/>}
   {r.evidence && <p>{C.evidence[r.evidence] ?? C.evidence.unknown}</p>}
   <div><h4>{C.fields.recovery}</h4><p>{recovery}</p></div>
 </div>;
}
function detailFor(r, op, mode, job) {
    const target = (C.purposes[r.purpose] || r.title) + (r.uid ? ' · ' + r.uid : '');
    const title = r.authority ? A.prepare : C.renewNow;
    const details = {
        upload: [D.importSigned, r.viewer ? D.importDetail : L.rootNeeded, FileUp],
        validate: [A.validateRoot, A.validateRootDetail, FileCheck2],
        install: [D.install, r.viewer ? D.installDetail : r.authority ? r.purpose === 'consumer_mqtt_issuer' ? A.installDetail : A.installEquipmentDetail : D.installServiceDetail, ShieldCheck],
        retry: [C.retryOperation, C.retryDetail, RefreshCw],
        renew: [title, r.authority ? r.purpose === 'consumer_mqtt_issuer' ? A.prepareDetail : A.prepareEquipmentDetail : C.actions.renew.detail, RefreshCw],
        stage_viewer: [title, C.actions.stage_viewer.detail, RefreshCw],
        enroll: [C.actions.enroll.label, C.actions.enroll.detail, FilePlus2],
        revoke: [C.actions.revoke.label, C.actions.revoke.detail, Ban]
    };
    const [heading, text, icon] = details[op];
    return { r, op, heading, icon, mode, job, detail: text.replace('{target}', target) + (r.shared && ['renew', 'install'].includes(op) ? ' ' + C.sharedRenewal : '') };
}
function Operations43({ r, job, busy, ask, run, mode, changeMode, unavailable }) {
    const supernode = r.purpose === 'supernode_mqtt';
    const gateway = ['gateway_api', 'gateway_mqtt', 'gateway_probe_mqtt'].includes(r.purpose);
    const pending = job?.waiting || ['awaiting_certificate', 'staged', 'validated'].includes(job?.phase);
    const candidate = !!job?.fingerprint && ['staged', 'validated'].includes(job?.phase);
    const approve = job?.phase === 'validated';
    const staged = job?.phase === 'staged';
    const restricted = r.state === 'revoked';
    const onAction = (op, caption, Icon, props = {}) => <Action43 data-cert-action={op} icon={Icon} disabled={!!busy || unavailable} busy={busy === op} onClick={event => {
            if (op === 'validate' && !job?.needsRoot)
                run(detailFor(r, op, mode, job));
            else
                ask(detailFor(r, op, mode, job), event.currentTarget);
        }} {...props}>{caption}</Action43>;
    const request = r.request?.request_id && !job ? r.request : null;
    const action = renewalAction(r);
    const renewal = optionFor(r, action);
    const policy = r.modes.length > 1 && renewal?.available ? r.modes.map(value => ({ value, label: C.modes[value] })) : null;
    const noIssuerChoice = !policy && ['viewer_https', 'mqtt_local_server'].includes(r.purpose);
    const waiting = job?.phase === 'awaiting_certificate';
    const renew = onAction(action, r.authority ? A.prepare : C.renewNow, RefreshCw, {
        disabled: !!busy || unavailable || !renewal?.available, variant: gateway ? 'outline' : 'default'
    });
    return <section className="cert43Record" data-certificate={r.id}>
  <header><h3>{gateway ? r.title : r.authority ? A.issuer : restricted ? L.revokedTitle : D.active}</h3><Status r={r}/></header>
  <Facts rows={[
            [C.fields.issuer, r.issuer || C.unknown], [C.fields.expiry, showDate(r.expiry)],
            [C.fields.equipment, (C.locations[r.location] ?? (supernode ? C.locations.node : C.unknown)) + (r.uid ? ' · ' + r.uid : '')],
            [C.fields.renewal, renewalFor(r)]
        ]}/>
  <div className="disclosure44"><AdminAdvanced title={C.technicalDetails}><Technical r={r}/></AdminAdvanced></div>
  {r.shared && <p className="cert43Note">{C.sharedRenewal}</p>}
  {renewal && !renewal.available && <p className="cert43Note">{C.reasons[renewal.reason] || C.renewUnavailable}</p>}
  {request && <p className="cert43Note">{C.evidence[request.evidence] ?? C.operations[request.state] ?? C.unknown}</p>}
  {job && <section className="cert43Request" data-phase={job.phase} data-trust={job.needsRoot && r.shared ? true : undefined} aria-live="polite">
    <h4>{staged ? L.pendingValidation : C.operations[job.phase] ?? C.unknown}</h4>
    {job.reason && <p>{C.reasons[job.reason] ?? C.requestError}</p>}
    {waiting && <p>{L.signedRequired}</p>}
    {candidate && <Facts rows={[
                    [D.active, showDate(r.expiry)], [D.candidate, showDate(job.expiry)],
                    [C.fields.issuer, job.issuer, true], [D.fingerprint, job.fingerprint, true],
                    job.needsRoot && [A.rootFingerprint, job.rootFingerprint, true]
                ]}/>}
    {job.phase === 'recorded' && r.uid && <p>{L.endAccess.replace('{name}', r.uid)}</p>}
   </section>}
  {policy && !pending && <Field className="cert43Mode"><FieldLabel htmlFor={'issuer-' + r.id}>{C.modeLabel}</FieldLabel>
    <Select items={policy} value={mode} disabled={!!busy} onValueChange={value => { if (value)
            changeMode(value); }}>
      <SelectTrigger id={'issuer-' + r.id}><SelectValue /></SelectTrigger>
      <SelectContent><SelectGroup>{policy.map(item => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}</SelectGroup></SelectContent>
    </Select>
   </Field>}
  {noIssuerChoice && <p className="cert43Note">{C.changeIssuerUnavailable}</p>}
  <div className="actions43 cert43Actions">
   {r.trust_download === '/cert' && material('/cert', C.download)}
   {material(job?.csr, C.downloadCsr)}
   {material(job?.trust, job?.mode === 'public_acme' ? C.downloadCandidate : C.downloadRoot)}
   {noIssuerChoice && <Action43 icon={ArrowLeftRight} variant="outline" disabled>{C.changeIssuer}</Action43>}
   {waiting && job.actions.upload && onAction('upload', D.importSigned, Upload)}
   {candidate && job.actions.validate && onAction('validate', D.validate, FileCheck2, { variant: 'outline', disabled: !!busy || unavailable || !staged })}
   {candidate && onAction('install', D.install, ShieldCheck, { disabled: !!busy || unavailable || !approve || !job.actions.install })}
   {job?.retry && onAction('retry', C.retryOperation, RefreshCw)}
   {supernode && !restricted && !pending && allowed(r,'revoke') && onAction('revoke', C.actions.revoke.label, Ban, { variant: 'outline' })}
   {!pending && (allowed(r,'enroll') ? onAction('enroll', C.actions.enroll.label, FilePlus2) : renewal && renew)}
  </div>
 </section>;
}
export function Certificates43({ kind }) {
    const { resource, jobs, unavailable, submit } = useCertificates();
    const data = useMemo(() => resource.data && inventory(resource.data), [resource.data]);
    const [modes, changeModes] = useState({});
    const [tab, setTab] = useState('services');
    const [selection, choose] = useState(null);
    const [confirm, setConfirm] = useState(null);
    const [signed, setSigned] = useState(null), [root, setRoot] = useState(null);
    const [busy, setBusy] = useState(null);
    const locked = useRef(false), activeRef = useRef(true);
    const [error, setError] = useState('');
    const source = useRef(null), trigger = useRef(null), cancel = useRef(null), heading = useRef(null), body = useRef(null);
    useEffect(() => { activeRef.current = true; return () => { activeRef.current = false; }; }, []);
    const group = data?.[tab].find(row => row.id === selection?.id);
    const chainOnly = selection?.chain;
    const question = confirm?.op !== 'revoke' ? confirm : null;
    const block = !!busy;
    const opening = (event, row, chain = false) => { source.current = event.currentTarget; choose({ id: row.id, chain }); };
    const ask = (info, node) => { trigger.current = node; setError(''); setSigned(null); setRoot(null); setConfirm(info); };
    function returnToDetail() {
        setConfirm(null);
        setError('');
        setSigned(null);
        setRoot(null);
        requestAnimationFrame(() => requestAnimationFrame(() => { if (trigger.current?.isConnected && !trigger.current.disabled)
            trigger.current.focus();
        else
            heading.current?.focus(); }));
    }
    useLayoutEffect(() => {
        if (!question)
            return;
        if (body.current)
            body.current.scrollTop = 0;
        cancel.current?.focus({ preventScroll: true });
    }, [question]);
    const setMode = (key, value) => changeModes(current => ({ ...current, [key]: value }));
    function fresh(info) {
        if (!info || unavailable) return false;
        const current = group?.items.find(rec => rec.id === info.r.id);
        const job = jobs[info.r.id];
        if (!current || current.fingerprint !== info.r.fingerprint || info.job?.request_id !== job?.request_id) return false;
        if (info.job?.fingerprint !== job?.fingerprint || info.job?.rootFingerprint !== job?.rootFingerprint) return false;
        if (info.mode && !current.modes.includes(info.mode)) return false;
        return canRequest(current, job, info.op);
    }
    const upload = question?.op === 'upload';
    const missing = upload && (!signed || (!question.r.viewer && !root));
    async function run(info) {
        if (locked.current || missing)
            return;
        const { op, r, mode } = info, key = r.key;
        if (!fresh(info)) {
            setError(C.reasons.certificate_fingerprint_changed);
            return;
        }
        if (op === 'upload') {
            const files = [signed, root].filter(Boolean);
            const issue = files.some(file => file.size > 32768) ? C.reasons.certificate_material_too_large :
                files.some(file => !file.size || !/[.](pem|crt|cer)$/i.test(file.name)) ? L.fileError : '';
            if (issue) {
                setError(issue);
                toast.add({ type: 'error', title: issue, timeout: 3800 });
                return;
            }
        }
        locked.current = true;
        setBusy({ op, key });
        let result;
        try {
            if (op === 'upload' && root && (await signed.text()).trim() === (await root.text()).trim()) {
                setError(L.invalidRoot);
                return;
            }
            result = await submit(r, op, mode, signed, root);
        } catch (reason) {
            if (activeRef.current) {
                const message = C.reasons[reason.code ?? reason.message] ?? C.requestError;
                setError(message);
                toast.add({ type: 'error', title: message });
            }
            return;
        } finally {
            locked.current = false;
            if (activeRef.current) setBusy(null);
        }
        if (activeRef.current) {
            setConfirm(null);
            setError('');
            setSigned(null);
            setRoot(null);
            requestAnimationFrame(() => {
                if (heading.current)
                    heading.current.focus({ preventScroll: true });
                if (body.current) {
                    body.current.scrollTop = 0;
                    const section = Array.from(body.current.querySelectorAll('[data-certificate]')).find(el => el.dataset.certificate === r.id);
                    if (section && group?.items.length > 1)
                        body.current.scrollTop = section.offsetTop - body.current.offsetTop;
                }
            });
            if (result.state === 'failed') {
                toast.add({ type: 'error', title: C.reasons[result.reason] ?? C.requestError });
            } else {
                toast.add({ type: 'success', title: C.requestAccepted, timeout: 2600 });
            }
        }
    }
    if (!data || resource.errorStatus === 403) return resource.loading ? <LoadingPanel /> : <SettingsNotice kind={kind} state={resource}/>;
    const summary = row => row.items[0] ?? row.coverage[0];
    const bucket = [...data[tab]].sort((a, b) => priority(summary(a), summary(b)));
    const alerts = bucket.filter(row => !good(summary(row))).length;
    const authorities = tab === 'authorities';
    const title = question?.heading || (chainOnly ? A.chainTitle : group?.title);
    const rootRows = chainOnly && group ? chain(group.items, true) : [];
    const retained = chainOnly && group ? chain(group.coverage, true).filter(row => !rootRows.some(item => item[4] === row[4])) : [];
    const allowAction = question && !missing && !block && fresh(question);
    return <div className="cert43" data-screen43={kind}>
   <Tabs value={tab} onValueChange={setTab}>
    <Card>
     <CardHeader>
      <CardTitle className="cert43Hidden">{L.summary}</CardTitle>
      <div className="cert43Heading">
       <TabsList aria-label={C.sectionLabel}>{tabs.map(key => <TabsTrigger key={key} value={key}>{C.tabs[key]}</TabsTrigger>)}</TabsList>
       <div className="cert43Summary" role="status">
        <span><b>{bucket.length - alerts}</b>{authorities ? L.authoritiesValid : bucket.length - alerts === 1 ? L.oneActive : L.active}</span>
        {alerts > 0 && <span><b>{alerts}</b>{L.attention}</span>}
       </div>
      </div>
     </CardHeader>
     <CardContent>
      <TabsContent value={tab}>
       {resource.error && <SettingsNotice kind={kind} state={resource}/>}
       {resource.data.operations_available === false && <p role="status">{C.operationsUnavailable}</p>}
       {resource.data.vm?.state === 'unavailable' && <p role="status">{C.vmUnavailable}</p>}
       {!bucket.length && <p>{C.empty}</p>}
       {authorities && bucket.some(row => !row.items.some(r => allowed(r, 'renew'))) && <p>{A.changeUnavailable}</p>}
       <div className="cert43Rows" role="list" aria-label={C.tabs[tab]}>
        {!authorities && <div className="cert43Row cert43Columns" aria-hidden="true">
         <span>{tab === 'services' ? L.service : L.group}</span><span>{C.fields.renewal}</span><span>{L.expiry}</span><span>{L.status}</span><span />
        </div>}
        {bucket.map(row => {
            const r = summary(row), Glyph = row.icon;
            const count = row.coverage?.filter(rec => rec.fingerprint).length;
            const detail = r.expiry ? showDate(r.expiry) : C.unknown;
            const renewal = renewalSummary(r, jobs[r.key], unavailable);
            const countLabel = (count === 1 ? A.oneCertificate : A.certificateCount.replace('{count}', String(count))).replace(' ', '\u00a0');
            return <div key={row.id} data-cert-group={row.id} role="listitem" className={'cert43Row' + (authorities ? ' cert43Auth' : '')}>
           <div className="cert43Name"><Glyph aria-hidden/><div><strong id={'cert43-title-' + row.id}>{row.title}</strong>
             {authorities ? <span>{row.scope} · {countLabel}</span> :
                    <span>{r.uid || C.locations[r.location] || C.unknown}<span className="cert43MobileRenewal">{C.fields.renewal} · {renewal}</span></span>}
           </div></div>
           <span className="cert43Renewal">{authorities ? <><Status r={r}/><span>{detail}</span></> : renewal}</span>
           {authorities ? <div className="actions43 cert43Actions">
            <Action43 icon={Link2} variant="outline" aria-describedby={'cert43-title-' + row.id} onClick={event => opening(event, row, true)}>{A.chain}</Action43>
            <Action43 icon={ArrowLeftRight} variant="outline" aria-describedby={'cert43-title-' + row.id} disabled={unavailable || !row.items.some(record => allowed(record, 'renew'))} onClick={event => opening(event, row)}>{A.change}</Action43>
           </div> : <>
             <span className="cert43Expiry">{detail}</span>
             <div className="cert43State"><Status r={r}/></div>
             <Action43 icon={ArrowUpRight} variant="outline" aria-describedby={'cert43-title-' + row.id} onClick={event => opening(event, row)}>{C.openDetail}</Action43>
            </>}
         </div>;
        })}
       </div>
      </TabsContent>
     </CardContent>
    </Card>
   </Tabs>
   <Dialog open={!!group} onOpenChange={(open, meta) => {
            if (open)
                return;
            if (block || confirm?.op === 'revoke') {
                meta.cancel();
                return;
            }
            if (question) {
                meta.cancel();
                returnToDetail();
                return;
            }
            choose(null);
        }}>
    <DialogContent className={'cert43Dialog' + (question ? ' cert43Confirm' : '') + (chainOnly ? ' cert43ChainDialog' : '')} initialFocus={heading} data-cert-revoking={confirm?.op === 'revoke' || undefined} finalFocus={() => source.current} showCloseButton={!question}>
     <DialogHeader>
       <DialogTitle tabIndex={-1} ref={heading}>{title}</DialogTitle>
       <DialogDescription>{question ? question.r.title : chainOnly ? group?.title : group?.scope || C.detailDescription}</DialogDescription>
     </DialogHeader>
     <div className="cert43Body" ref={body}>
       {question ? <div className="cert43Question">
        <p>{question.detail}</p>
        {!fresh(question) && <p role="alert">{C.reasons.certificate_fingerprint_changed}</p>}
        {upload ? <>
         <File43 id="cert43-signed" label={D.signedCertificate} file={signed} change={f => { setSigned(f); setError(''); }}/>
         <File43 id="cert43-root" label={D.rootCertificate} optional={question.r.viewer} file={root} change={f => { setRoot(f); setError(''); }}/>
         <p className="cert43Note">{L.fileHint}</p>
         {error && <p role="alert">{error}</p>}
        </> : <Facts rows={[
                    question.r.issuer && [C.fields.issuer, question.r.issuer],
                    question.mode && [C.preparedWith, C.modes[question.mode]],
                    question.op === 'validate' && [A.rootFingerprint, question.job?.rootFingerprint, true],
                    question.op === 'renew' && question.r.purpose === 'equipment_mqtt_issuer' && [A.rootFingerprint, question.r.root?.fingerprint, true]
                ]}/>}
       </div> : null}
       <div hidden={!!question} className="cert43Previous">{chainOnly ? <>
          {rootRows.length > 0 && retained.length > 0 && <h3>{L.currentChain}</h3>}
          {rootRows.length > 0 && <Chain43 rows={rootRows}/>}
          {retained.length > 0 && <>{rootRows.length > 0 && <h3>{L.retainedChain}</h3>}<Chain43 rows={retained}/></>}
          {!retained.length && !rootRows.length && <p>{A.chainUnavailable}</p>}
        </> : group?.items.map(rec => {
            const r = rec;
            const mode = r.modes.includes(modes[r.key]) ? modes[r.key] : r.defaultMode;
            return <Operations43 key={r.id} r={r} job={jobs[r.key]} unavailable={unavailable} busy={busy ? (busy.key === r.key ? busy.op : 'other') : null} ask={ask} run={run}
                mode={mode} changeMode={value => setMode(r.key, value)}/>;
        })}</div>
       {block && <span className="cert43Hidden" role="status">{C.operations[busy.op === 'install' ? 'installing' : 'running']}</span>}
     </div>
     {question && <DialogFooter className="actions43">
       <Button variant="outline" disabled={block} ref={cancel} onClick={returnToDetail}>{C.cancel}</Button>
       <Action43 icon={question.icon} busy={block} disabled={!allowAction} data-cert-submit={question.op} onClick={() => run(question)}>{question.op === 'validate' ? D.validate : question.heading}</Action43>
     </DialogFooter>}
     {chainOnly && <DialogFooter className="actions43"><Button variant="outline" onClick={() => choose(null)}>{C.close}</Button></DialogFooter>}
     <AlertDialog open={confirm?.op === 'revoke'} onOpenChange={open => { if (!open && !block)
        returnToDetail(); }}>
       <AlertDialogContent className="cert43Revoke" finalFocus={() => trigger.current?.isConnected ? trigger.current : heading.current}>
        <AlertDialogHeader>
         <AlertDialogTitle>{C.actions.revoke.label}</AlertDialogTitle>
          <AlertDialogDescription>{confirm?.detail}</AlertDialogDescription>
          {confirm && !fresh(confirm) && <p role="alert">{C.reasons.certificate_fingerprint_changed}</p>}
        </AlertDialogHeader>
        <AlertDialogFooter className="actions43">
         <Button variant="outline" disabled={block} onClick={returnToDetail}>{C.cancel}</Button>
         <Action43 variant="destructive" busy={block} disabled={!fresh(confirm)} icon={Ban} data-cert-submit="revoke" onClick={() => run(confirm)}>{C.actions.revoke.label}</Action43>
        </AlertDialogFooter>
       </AlertDialogContent>
     </AlertDialog>
    </DialogContent>
   </Dialog>
 </div>;
}
