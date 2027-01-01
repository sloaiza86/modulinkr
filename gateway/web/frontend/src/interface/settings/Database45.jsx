import { useSession } from '@/interface/session';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Check, ChevronLeft, Plus, Ban, Server, UserRound, Network, Database, Fingerprint, TableProperties, KeyRound, Download } from 'lucide-react';
import { Card, CardContent } from "@/components/ui/card.tsx";
import { AdminConfirmation } from "@/interface/controls/review/admin-primitives.jsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { generateDatabaseKey, publicKeyLine, saveDatabaseKey } from "@/lib/database-access";
import { DatabaseConnection } from "./DatabaseConnection.jsx";
import "./database-access.css";
import { Button } from "@/components/ui/button.tsx";
import { Field, FieldLabel, FieldDescription } from "@/components/ui/field.tsx";
import { Textarea } from "@/components/ui/textarea.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { IntegrationView, Facts44, Refresh44, Name44, AccessList44 } from "@/interface/settings/integration44shared.jsx";
import { useWork } from "@/interface/settings/integration-task.js";
import { endpointLabel, integrationStatus, useIntegrationActions, integrationError } from '@/interface/integrations';
import t from "@/locales/integrations.catalog.ts";
import messages from "@/locales/messages.catalog";
import services from "@/locales/server-status.catalog.ts";
const c = messages.common;
const d = t.database;
const maxClients = 32;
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
    const generated = useRef(null);
    const [existing, setExisting] = useState(false);
    const [filename, setFilename] = useState('');
    const [saved, confirmSaved] = useState(false);
    const { busy: action, run } = useWork();
    const busy = refreshing ? 'refresh' : action;
    const main = page === 'main', creating = page === 'create', issued = page === 'credentials', summary = page === 'details';
    const locked = !!busy || issued;
    const heading = useRef(null), prior = useRef(null), origin = useRef(null), scroll = useRef(0), input = useRef(null);
    const title = main ? services.external_database : creating ? t.newAccess : page === 'revoke' ? t.revoke : client?.name;
    function clearKey(keepFilename = false) {
        generated.current = null;
        if (!keepFilename) setFilename('');
        confirmSaved(false);
        setExisting(false);
        enter('');
        invalid('');
    }
    function reset() { setPassword(''); show('main'); select(null); rename(''); clearKey(); }
    function save() {
        run('key', async signal => {
            invalid('');
            confirmSaved(false);
            setFilename('');
            try {
                const pair = generated.current ?? await generateDatabaseKey();
                if (signal.aborted) return;
                generated.current = pair;
                await saveDatabaseKey(pair);
                if (!signal.aborted) setFilename(pair.filename);
            } catch {
                if (!signal.aborted) invalid(d.saveFailed);
            }
        });
    }
    function switchKey() {
        setExisting(!existing);
        invalid('');
        confirmSaved(false);
    }
    const ready = db.available && name.trim() && db.clients.length < maxClients
        && (existing ? key.trim() : filename && saved);
    function add() {
        if (!ready || busy) return;
        const publicKey = existing ? publicKeyLine(key) : generated.current?.publicKey;
        if (!publicKey) {
            invalid(t.keyHelp);
            input.current?.focus();
            return;
        }
        run('create', async signal => {
            try {
                const result = await create({name: name.trim(), public_key: publicKey}, signal);
                if (!result) return;
                select(result.client);
                setPassword(result.password);
                clearKey(!existing);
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
    const dirty = creating && !!(name || key || filename);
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
     {credentials && <AccessList44 maxClients={maxClients} clients={db.clients} blocked={!db.available} service="database" busy={busy} create={() => open()} open={open}/>}
    </div> : <>
     <div className="heading44 head44"><h3 ref={heading} tabIndex={-1}>{title}</h3>{badge}</div>
     {creating ? <div className="dbEdit45"><div className="dbFields45">
       <Name44 label={d.tool} name={name} busy={busy} setName={rename}/>
       {existing ? <Field>
         <FieldLabel htmlFor="access-key">{t.publicKey}</FieldLabel>
         <Textarea ref={input} rows={3} id="access-key" autoFocus autoComplete="off" spellCheck={false}
           aria-describedby="db-help" aria-invalid={!!error} maxLength={8192} value={key} disabled={!!busy}
           onChange={e => {
               const value = e.target.value;
               const secret = value.includes('PRIVATE KEY');
               enter(secret ? '' : value);
               invalid(secret ? d.onlyPublic : '');
           }}/>
         {!error && <FieldDescription id="db-help">{t.keyHelp}</FieldDescription>}
       </Field> : <>
         <FieldDescription id="db-save-help">{d.saveHelp}</FieldDescription>
         <Action43 icon={Download} busy={action === 'key'} disabled={!!busy} variant="outline"
           aria-describedby="db-save-help" onClick={save}>{filename ? d.saveAgain : d.saveKey}</Action43>
         {filename && <div className="dbSaved45">
           <strong role="status" id="db-file">{filename}</strong>
           <Field orientation="horizontal" className="dbConfirm45">
             <Checkbox id="db-saved" checked={saved} onCheckedChange={confirmSaved} disabled={!!busy} aria-describedby="db-file"/>
             <FieldLabel htmlFor="db-saved">{d.savedKey}</FieldLabel>
           </Field>
         </div>}
       </>}
       {error && <p id="db-help" role="alert">{error}</p>}
       <Action43 variant="ghost" icon={existing ? ChevronLeft : KeyRound} disabled={!!busy}
         onClick={switchKey}>{existing ? t.back : d.existing}</Action43>
     </div>{scope}</div> :
       <DatabaseConnection db={db} client={client} filename={filename} password={issued ? password : ''}/>}
     <div className="actions43 foot44">
      {issued ? <Action43 icon={Check} onClick={reset}>{t.saved}</Action43> : <>
       {summary ? <Action43 icon={ChevronLeft} variant="outline" disabled={!!busy} onClick={reset}>{t.back}</Action43> : <Button disabled={!!busy} variant="outline" onClick={reset}>{c.cancel}</Button>}
       {creating ? <Action43 icon={Plus} busy={action === 'create'} disabled={!!busy || !ready} onClick={add}>{t.newAccess}</Action43>
                    : <Action43 icon={Ban} variant="destructive" busy={!!busy} onClick={revoke}>{t.revoke}</Action43>}
      </>}
     </div>
    </>}
  </CardContent>
  <AdminConfirmation confirmation={confirm} finalFocus={() => origin.current} close={() => ask(null)}/>
 </Card>;
}
