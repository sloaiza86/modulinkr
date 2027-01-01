import { useSession } from '@/interface/session';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Check, ChevronLeft, Plus, Ban, Server, UserRound, Network, Database, Fingerprint, TableProperties, KeyRound } from 'lucide-react';
import { Card, CardContent } from "@/components/ui/card.tsx";
import { AdminConfirmation } from "@/interface/controls/review/admin-primitives.jsx";
import { Button } from "@/components/ui/button.tsx";
import { Field, FieldLabel, FieldDescription } from "@/components/ui/field.tsx";
import { Textarea } from "@/components/ui/textarea.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { IntegrationView, Facts44, Refresh44, Name44, OneTime44, AccessList44 } from "@/interface/settings/integration44shared.jsx";
import { useWork } from "@/interface/settings/integration-task.js";
import { endpointLabel, integrationStatus, useIntegrationActions, integrationError } from '@/interface/integrations';
import t from "@/locales/integrations.catalog.ts";
import messages from "@/locales/messages.catalog";
import services from "@/locales/server-status.catalog.ts";
const c = messages.common;
export function Database45(props) {
    return <IntegrationView {...props} service="database" render={DatabaseForm}/>;
}

function DatabaseForm({ initial, refresh, refreshing, onDirty }) {
    const { access } = useSession();
    const credentials = access.allowed('integrations.database.credentials');
    const { status: db, create, revoke: revokeClient } = useIntegrationActions('database', initial.status);
    const [password, setPassword] = useState('');
    const details = [
        [t.ssh, endpointLabel(db.host, db.port), Server], [t.sshUser, db.username || services.unknown, UserRound],
        [t.tunnel, '127.0.0.1:5432', Network], [t.schema, [db.database, db.schema].filter(Boolean).join(' / ') || services.unknown, Database],
        [t.hostKey, db.host_key || services.unknown, Fingerprint], [t.views, db.views?.join(', ') || services.unknown, TableProperties]
    ];
    const [page, show] = useState('main'), [client, select] = useState(null);
    const [name, rename] = useState(''), [key, enter] = useState(''), [error, invalid] = useState('');
    const { busy: action, run } = useWork();
    const busy = refreshing ? 'refresh' : action;
    const main = page === 'main', creating = page === 'create', issued = page === 'credentials', summary = page === 'details';
    const locked = !!busy || issued;
    const heading = useRef(null), prior = useRef(null), origin = useRef(null), scroll = useRef(0), input = useRef(null);
    const title = main ? services.external_database : creating ? t.newAccess : page === 'revoke' ? t.revoke : client?.name;
    function reset() { setPassword(''); show('main'); select(null); rename(''); enter(''); invalid(''); }
    function add() {
        if (!db.available || !name.trim() || !key.trim() || busy || db.clients.length >= 64) return;
        if (!/^ssh-(ed25519|rsa)\s+[A-Za-z0-9+/=]{32,}(\s+.*)?$/.test(key.trim())) {
            invalid(t.keyHelp);
            input.current?.focus();
            return;
        }
        run('create', async signal => {
            try {
                const result = await create({name: name.trim(), public_key: key.trim()}, signal);
                if (!result) return;
                select(result.client);
                setPassword(result.password);
                enter('');
                show('credentials');
            } catch (reason) {
                if (signal.aborted) return;
                const text = integrationError(reason);
                if (text !== t.keyHelp && text !== t.keyDuplicate) throw reason;
                invalid(text);
                requestAnimationFrame(() => input.current?.focus());
            }
        });
    }
    const [confirm, ask] = useState(null);
    const dirty = creating && !!(name || key);
    useLayoutEffect(() => { onDirty(dirty); }, [dirty, onDirty]);
    useLayoutEffect(() => {
        if (page !== 'main') {
            window.scrollTo({ top: 0, behavior: 'instant' });
            if (page === 'details')
                heading.current?.focus({ preventScroll: true });
        }
        else if (prior.current) {
            const target = document.getElementById(prior.current) || document.getElementById('integration-create');
            window.scrollTo({ top: scroll.current, behavior: 'instant' });
            target?.focus({ preventScroll: true });
            target?.scrollIntoView({ block: 'nearest', behavior: 'instant' });
            prior.current = null;
        }
    }, [page]);
    useEffect(() => {
        if (!locked && !dirty)
            return;
        const warn = e => { e.preventDefault(); e.returnValue = true; };
        window.addEventListener('beforeunload', warn);
        return () => window.removeEventListener('beforeunload', warn);
    }, [locked, dirty]);
    function open(item = null) {
        prior.current = item ? 'integration-access-' + item.client_id : 'integration-create';
        scroll.current = window.scrollY;
        select(item);
        show(item ? 'details' : 'create');
    }
    function revoke(e) {
        origin.current = e.currentTarget;
        ask({ title: t.revoke, detail: client.name + ' · ' + t.revokeHelp, confirm: t.revoke, danger: true, execute: () => run('revoke', async signal => {
                await revokeClient(client.client_id, signal);
                if (!signal.aborted) reset();
            }) });
    }
    const badge = <Badge role="status" variant={!db.available ? 'destructive' : db.enabled ? 'success' : 'secondary'}>{integrationStatus(db)}</Badge>;
    const scope = <section className="scope45"><h3>{t.reader}</h3><div>{t.reads}</div><div>{t.events}</div><FieldDescription>{t.scope}</FieldDescription></section>;
    return <Card className="service44 database45" data-lock44={issued ? 'secret' : busy && busy !== 'refresh' ? 'busy' : undefined}>
  <CardContent>
   {main ? <div className="serviceOverview44">
     <section className="endpoint44">
       <div className="heading44"><h3>{t.reader}</h3><div className="dbState45">{badge}<Refresh44 busy={busy} refresh={refresh}/></div></div>
       <FieldDescription>{t.purposeDB}</FieldDescription>
       <Facts44 rows={details}/><FieldDescription>{t.scope}</FieldDescription>
     </section>
     {credentials && <AccessList44 clients={db.clients} blocked={!db.available} service="database" busy={busy} create={() => open()} open={open}/>}
    </div> : <>
     <div className="heading44 head44"><h3 ref={heading} tabIndex={-1}>{title}</h3>{badge}</div>
     <div className="dbEdit45"><div className="dbFields45">
     {creating ? <><Name44 name={name} busy={busy} setName={rename}/>
     <Field><FieldLabel htmlFor="access-key">{t.publicKey}</FieldLabel>
       <Textarea ref={input} rows={3} id="access-key" autoComplete="off" spellCheck={false} aria-describedby="db-help" aria-invalid={!!error} maxLength={8192} value={key} disabled={!!busy} onChange={e => { enter(e.target.value); invalid(''); }}/>
       <FieldDescription id="db-help">{t.keyHelp}</FieldDescription>
       {error && <p role="alert">{error}</p>}
     </Field></> : <>
     <Facts44 rows={[[t.username, client.client_id, UserRound], [t.publicKey, client.fingerprint, KeyRound]]}/>
     {issued && <OneTime44 password={password} db/>}</>}
     </div>{scope}</div>
     <div className="actions43 foot44">
      {issued ? <Action43 icon={Check} onClick={reset}>{t.saved}</Action43> : <>
       {summary ? <Action43 icon={ChevronLeft} variant="outline" disabled={!!busy} onClick={reset}>{t.back}</Action43> : <Button disabled={!!busy} variant="outline" onClick={reset}>{c.cancel}</Button>}
       {creating ? <Action43 icon={Plus} busy={!!busy} disabled={!name.trim() || !key.trim()} onClick={add}>{t.newAccess}</Action43>
                    : <Action43 icon={Ban} variant="destructive" busy={!!busy} onClick={revoke}>{t.revoke}</Action43>}
      </>}
     </div>
    </>}
  </CardContent>
  <AdminConfirmation confirmation={confirm} finalFocus={() => origin.current} close={() => ask(null)}/>
 </Card>;
}
