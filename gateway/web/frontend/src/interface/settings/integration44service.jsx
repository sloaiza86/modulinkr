import { useSession } from '@/interface/session';
import { useEffect, useLayoutEffect, useRef, useState, useMemo } from 'react';
import { Ban, Check, Plus, ChevronLeft, Server, LockKeyhole, UserRound, Blocks, Waypoints, Download, Copy, History } from 'lucide-react';
import { Card, CardContent } from "@/components/ui/card.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { toast } from "@/interface/context.js";
import { AdminConfirmation } from "@/interface/controls/review/admin-primitives.jsx";
import admin from "@/review/admin-copy.catalog";
import { pointGrant } from "@/review/integration-model";
import { mcpAccountLabel, newMcpDraft, mcpGrant } from "@/review/mcp-model";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { Create44, PointText } from "@/interface/settings/integration44points.jsx";
import { IntegrationView, Facts44, AccessList44, Refresh44 } from "@/interface/settings/integration44shared.jsx";
import { useWork, warn } from "@/interface/settings/integration-task.js";
import { MqttClient44 } from './integration44mqtt.jsx';
import { endpointLabel, integrationStatus, useIntegrationActions, useMqttPreview } from '@/interface/integrations';
import t from "@/locales/integrations.catalog.ts";
import messages from "@/locales/messages.catalog";
import { Switch } from '@/components/ui/switch';
import { Field, FieldLabel, FieldDescription } from '@/components/ui/field';
const m = t.mcp, c = messages.common;
function Server44({ resource }) {
    async function copy() {
        try {
            await navigator.clipboard.writeText(resource);
            toast.add({ type: 'success', title: c.copied });
        }
        catch {
            warn(m.copyError);
        }
    }
    if (!resource) return <FieldDescription>{m.setup}</FieldDescription>;
    return <Facts44 rows={[
            [m.url, <div key="resource" className="resource44"><span>{resource}</span><Action43 icon={Copy} variant="outline" aria-label={c.copy} onClick={copy} className="refresh44"/></div>, Server],
            [m.authentication, m.oauth, LockKeyhole]
        ]}/>;
}
function McpClient44({ client, points, directory, resource }) {
    const app = directory?.applications.find(a => a.oauth_client_id === client.oauth_client_id);
    const user = directory?.accounts.find(a => a.subject === client.subject);
    const indexed = useMemo(() => new Map(points.map(p => [p.key, p])), [points]);
    return <div className="client44">
   <div className="grantFacts44">
    <Facts44 rows={[
                [m.application, app?.name || client.oauth_client_id, Blocks],
                [app?.subject ? m.agent : m.user, user ? mcpAccountLabel(user) : app?.subject ? m.serviceAccount : client.subject, UserRound],
                [m.historyLabel, client.allow_history ? m.allowed : m.denied, History]
            ]}/><Server44 resource={resource}/>
   </div>
   <div className="assigned44">
   {[client.read_points, client.write_points].map((keys, i) => keys.length > 0 && <section key={i}>
    <h3>{i ? t.commands : t.measurements}</h3>
    {!i && <p>{m.networkHelp}</p>}
    {keys.map(key => {
                const p = indexed.get(key);
                return <div className="assignedRow44" key={key}>
        {p ? <PointText p={p}/> : <strong>{t.missing}</strong>}
      </div>;
            })}
   </section>)}
   </div>
 </div>;
}
export function Service44(props) {
    return <IntegrationView {...props} service={props.kind === 'external-mcp' ? 'mcp' : 'mqtt'} render={ServiceForm}/>;
}

function ServiceForm({ service, initial, refresh, refreshing, onDirty }) {
    const { access } = useSession();
    const prefix = 'integrations.' + service + '.';
    const credentials = access.allowed(prefix + 'credentials');
    const canGrant = credentials && access.allowed(prefix + 'configure');
    const mcp = service === 'mcp';
    const { directory } = initial;
    const actions = useIntegrationActions(service, initial.status);
    const state = actions.status;
    const { resource } = state;
    const points = access.admin ? state.points : state.points.filter(point => point.direction === 'read');
    const retained = state.has_writes || state.clients.some(client => client.write_points?.length);
    const canToggle = access.allowed(prefix + 'toggle') && (access.admin || state.enabled || !retained);
    const available = state.installed && state.available && (!mcp || state.configured);
    const blocked = !canGrant || !available || mcp && !directory;
    const { busy: action, run } = useWork();
    const busy = refreshing ? 'refresh' : action;
    const [draft, change] = useState(null), [client, pick] = useState(null);
    const [confirm, ask] = useState(null), [issued, issue] = useState('');
    const preview = useMqttPreview(!mcp && draft && !blocked ? draft.name.trim() : '');
    const grant = draft && (mcp || preview.id) && (mcp ? mcpGrant(draft, directory, points) : pointGrant(draft.name, draft.selection, points));
    const dirty = !!draft && !!(draft.name || draft.selection.length || draft.application || draft.mode === 'agent');
    const screen = draft ? 'create' : client ? 'client' : 'main';
    const prior = useRef(''), origin = useRef(null), title = useRef(null), scroll = useRef(0);
    const enable = mcp ? m.enable : t.enable, disable = mcp ? m.disable : t.disable;
    const pending = Boolean(busy && busy !== 'refresh');
    const changing = action === 'enable' || action === 'disable';
    const active = state.enabled;
    const status = integrationStatus(state);
    const variant = !available || active && !mcp && !state.connected ? 'destructive'
        : active && available ? 'success' : 'secondary';
    useLayoutEffect(() => { onDirty(dirty); }, [dirty, onDirty]);
    useEffect(() => {
        if (!dirty && !issued && !pending)
            return;
        const warnBeforeLeave = e => { e.preventDefault(); e.returnValue = true; };
        window.addEventListener('beforeunload', warnBeforeLeave);
        return () => window.removeEventListener('beforeunload', warnBeforeLeave);
    }, [dirty, issued, pending]);
    useLayoutEffect(() => {
        if (screen !== 'main') {
            window.scrollTo({ top: 0, behavior: 'instant' });
            if (screen === 'client' && !issued)
                title.current?.focus({ preventScroll: true });
        }
        else if (prior.current) {
            const target = document.getElementById(prior.current) || document.getElementById('integration-create');
            window.scrollTo({ top: scroll.current, behavior: 'instant' });
            target?.focus({ preventScroll: true });
            prior.current = '';
        }
    }, [screen, issued]);
    function back() { issue(''); pick(null); change(null); if (!mcp) preview.refresh(); }
    function open(c = null) {
        prior.current = c ? 'integration-access-' + c.client_id : 'integration-create';
        scroll.current = window.scrollY;
        if (c)
            pick(c);
        else
            change(newMcpDraft());
    }
    function add() {
        if (!grant || busy || blocked || state.clients.length >= 64) return;
        if (mcp && state.clients.some(item => item.subject === grant.subject && item.oauth_client_id === grant.oauth_client_id))
            return warn(m.duplicate);
        run('create', async signal => {
            let result;
            try {
                result = await actions.create(mcp ? grant : { ...grant, expected_client_id: preview.id }, signal);
            } catch (reason) {
                if (!mcp && !signal.aborted) preview.refresh();
                throw reason;
            }
            if (!result) return;
            pick(result.client);
            change(null);
            issue(result.password);
        });
    }
    const toggleControl = useRef(null);
    function toggle() {
        if (!canToggle) return;
        if (!active) return run('enable', signal => actions.toggle(true, signal));
        origin.current = toggleControl.current;
        ask({ title: disable, detail: mcp ? m.disableHelp : t.disableHelp, danger: true, confirm: disable,
              execute: () => run('disable', signal => actions.toggle(false, signal)) });
    }
    function revoke(e) {
        origin.current = e.currentTarget;
        ask({ title: t.revoke, detail: mcp ? m.revokeHelp.replace('{name}', () => client.name) : t.revokeHelp, danger: true, confirm: t.revoke,
            execute: () => run('revoke', async signal => {
                await actions.revoke(client.client_id, signal);
                if (!signal.aborted) back();
            }) });
    }
    const badge = <Badge variant={variant} role="status">{status}</Badge>;
    return <Card className="service44" data-lock44={issued ? 'secret' : pending ? 'busy' : undefined}>
  <CardContent>
   {screen === 'main' ? <div className="serviceOverview44">
    <section className="endpoint44">
     <div className="heading44"><h3>{admin.connection}</h3>
      <div className="connectionActions44">{badge}<Refresh44 busy={busy} refresh={refresh}/></div></div>
     <Field orientation="horizontal" className="svcCheck43 newToggle">
      <FieldLabel htmlFor="external-service">{enable}</FieldLabel>
      <Switch ref={toggleControl} id="external-service" checked={!!active} disabled={!canToggle || !!busy || !active && !available}
        aria-busy={changing} data-wait={changing || undefined} onCheckedChange={toggle}/>
     </Field>
     {(!state.installed || !available && (!mcp || state.configured)) &&
       <FieldDescription role="status">{state.installed ? t.unavailableHelp : t.installHelp}</FieldDescription>}
     {mcp ? state.installed && <Server44 resource={resource}/> : <Facts44 rows={[[t.tls, endpointLabel(state.host, state.port), Server], [t.mqtt.protocol, 'MQTT 5', Waypoints]]}/>}
     {mcp && canGrant && state.configured && !directory && <FieldDescription role="alert">{m.directoryError}</FieldDescription>}
     {!mcp && state.server_ca && <Action43 icon={Download} className="download44" nativeButton={false} variant="outline" render={<a href={'data:application/x-pem-file;charset=utf-8,' + encodeURIComponent(state.server_ca)} download="modulinkr-mqtt-ca.pem"/>}>{t.download}</Action43>}
    </section>
    {credentials && <AccessList44 clients={state.clients} directory={directory} blocked={blocked} service={service} busy={busy} create={() => open()} open={open}/>}
   </div> : <>
    <div className="heading44 head44"><h3 ref={title} tabIndex={-1}>{draft ? t.newAccess : client.name}</h3>{badge}</div>
    {draft ? <Create44 directory={directory} draft={draft} change={change} points={points} busy={busy} mcp={mcp} preview={preview}/>
      : mcp ? <McpClient44 directory={directory} resource={resource} client={client} points={points}/>
      : <MqttClient44 state={state} client={client} points={points} issued={issued}/>}
    <div className="actions43 foot44">
     {issued ? <Action43 icon={Check} onClick={back}>{t.saved}</Action43> : <>
       {draft ? <Button variant="outline" disabled={!!busy} onClick={back}>{c.cancel}</Button> : <Action43 variant="outline" icon={ChevronLeft} disabled={!!busy} onClick={back}>{t.back}</Action43>}
       {draft ? <Action43 icon={Plus} disabled={!grant || state.clients.length >= 64} busy={!!busy} onClick={add}>{t.newAccess}</Action43>
                    : <Action43 icon={Ban} variant="destructive" busy={!!busy} onClick={revoke}>{t.revoke}</Action43>}
     </>}
    </div>
   </>}
  </CardContent>
  <AdminConfirmation confirmation={confirm} finalFocus={() => origin.current} close={() => ask(null)}/>
 </Card>;
}
