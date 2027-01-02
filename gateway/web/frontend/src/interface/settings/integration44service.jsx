import { useSession } from '@/interface/session';
import { useCallback, useEffect, useLayoutEffect, useRef, useState, useMemo } from 'react';
import { Ban, Check, Plus, ChevronLeft, Server, Waypoints, Download } from 'lucide-react';
import { Card, CardContent } from "@/components/ui/card.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { pendingMcpRequest, clearMcpRequest } from '@/lib/mcp-request';
import { McpActions, McpDetails, McpPreview44, McpServer } from './integration44mcp.jsx';
import { AdminConfirmation } from "@/interface/controls/review/admin-primitives.jsx";
import admin from "@/review/admin-copy.catalog";
import { pointGrant } from "@/review/integration-model";
import { mcpAuthorization, mcpConnection, newMcpDraft, mcpGrant } from "@/review/mcp-model";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { Create44, PointText } from "@/interface/settings/integration44points.jsx";
import { IntegrationView, Facts44, AccessList44, Refresh44 } from "@/interface/settings/integration44shared.jsx";
import { useWork, warn } from "@/interface/settings/integration-task.js";
import { MqttClient44 } from './integration44mqtt.jsx';
import { endpointLabel, expiredMcpRequest, integrationError, integrationStatus, useIntegrationActions, useMqttPreview } from '@/interface/integrations';
import t from "@/locales/integrations.catalog.ts";
import messages from "@/locales/messages.catalog";
import { Switch } from '@/components/ui/switch';
import { Field, FieldLabel, FieldDescription } from '@/components/ui/field';
const m = t.mcp, c = messages.common;
function McpClient44({ client, points, directory, state, issued, agent }) {
    const indexed = useMemo(() => new Map(points.map(p => [p.key, p])), [points]);
    return <div className="client44 mcpClient44">
   <McpDetails client={client} directory={directory} state={state} issued={issued} agent={agent}/>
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
    const mcp = props.kind === 'external-mcp';
    const [request, setRequest] = useState(() => mcp ? pendingMcpRequest : '');
    useEffect(() => { if (mcp) clearMcpRequest(); }, [mcp]);
    return <IntegrationView {...props} service={mcp ? 'mcp' : 'mqtt'} render={ServiceForm} request={request} setRequest={setRequest}/>;
}

function ServiceForm({ service, initial, refresh, refreshing, onDirty, request, setRequest }) {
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
    const [draft, change] = useState(() => request && !blocked && state.enabled
        ? {...newMcpDraft(), flow: 'direct', request} : null);
    const [client, pick] = useState(null);
    const [agents, setAgents] = useState([]);
    const [error, fail] = useState('');
    const expire = useCallback(() => {
        setRequest('');
        change(null);
        window.scrollTo({ top: 0, behavior: 'instant' });
        fail(m.expired);
    }, [setRequest]);
    const redirecting = useRef(false);
    const direct = draft?.flow === 'direct';
    const connecting = !!draft?.flow;
    const focusHeading = direct || (mcp && !!draft && !connecting && !directory?.applications.length);
    const heading = direct ? m.connect : draft?.flow === 'manual' ? m.manual : draft?.flow === 'agent' ? m.automation : t.newAccess;
    const [confirm, ask] = useState(null), [issued, issue] = useState('');
    const preview = useMqttPreview(!mcp && draft && !blocked ? draft.name.trim() : '');
    const grant = draft && !blocked && (connecting ? mcpConnection(draft, directory, points)
        : mcp ? mcpGrant(draft, directory, points) : preview.id && pointGrant(draft.name, draft.selection, points));
    const dirty = !!draft && !!(draft.name || draft.selection.length || draft.application || draft.redirect || draft.mode === 'agent');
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
        const warnBeforeLeave = e => {
            if (redirecting.current) return;
            e.preventDefault();
            e.returnValue = true;
        };
        window.addEventListener('beforeunload', warnBeforeLeave);
        return () => window.removeEventListener('beforeunload', warnBeforeLeave);
    }, [dirty, issued, pending]);
    useEffect(() => {
        if (!mcp || !issued) return;
        const forget = () => issue('');
        window.addEventListener('pagehide', forget);
        return () => window.removeEventListener('pagehide', forget);
    }, [mcp, issued]);
    useLayoutEffect(() => {
        if (screen !== 'main') {
            window.scrollTo({ top: 0, behavior: 'instant' });
            if ((screen === 'client' && !issued) || focusHeading)
                title.current?.focus({ preventScroll: true });
        }
        else if (prior.current) {
            const target = document.getElementById(prior.current) || document.getElementById('integration-create');
            window.scrollTo({ top: scroll.current, behavior: 'instant' });
            target?.focus({ preventScroll: true });
            prior.current = '';
        }
    }, [screen, issued, focusHeading]);
    function back() {
        issue(''); pick(null); change(null); fail(''); setRequest('');
        if (!mcp) preview.refresh();
    }
    function open(c = null, flow = '') {
        fail('');
        prior.current = c ? 'integration-access-' + c.client_id : mcp && document.activeElement?.id || 'integration-create';
        scroll.current = window.scrollY;
        if (c)
            pick(c);
        else if (flow && flow !== 'registered')
            change({...newMcpDraft(), flow, account: directory.current_subject, redirect: ''});
        else change(newMcpDraft());
    }
    function add() {
        if (!grant || busy || blocked || (!direct && state.clients.length >= 64)) return;
        if (mcp && !connecting && state.clients.some(item => item.subject === grant.subject && item.oauth_client_id === grant.oauth_client_id))
            return warn(m.duplicate);
        run('create', async signal => {
            let result;
            fail('');
            try {
                result = connecting ? await actions.connect(grant, signal)
                    : await actions.create(mcp ? grant : { ...grant, expected_client_id: preview.id }, signal);
            } catch (reason) {
                if (connecting && !signal.aborted) {
                    if (direct && expiredMcpRequest(reason)) expire();
                    else fail(integrationError(reason));
                    return;
                }
                if (!mcp && !signal.aborted) preview.refresh();
                throw reason;
            }
            if (!result) return;
            if (direct) {
                setRequest('');
                const target = mcpAuthorization(state.issuer, result.authorization);
                if (target) {
                    redirecting.current = true;
                    location.replace(target);
                    return;
                }
                fail(m.authorizationError);
            }
            if (draft.flow === 'agent') setAgents(ids => [...ids, result.client.client_id]);
            pick(result.client);
            change(null);
            issue(result.password || '');
        });
    }
    const toggleControl = useRef(null);
    function toggle() {
        if (!canToggle) return;
        if (!active) return run('enable', async signal => {
            await actions.toggle(true, signal);
            if (request && !blocked && !signal.aborted) change({...newMcpDraft(), flow: 'direct', request});
        });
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
   {!draft && error && <FieldDescription className="mcpError44" role="alert">{error}</FieldDescription>}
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
     {mcp ? state.installed && <McpServer resource={resource} viewerOrigin={state.viewer_origin} guide={available && canGrant && active && !!directory}/> : <Facts44 rows={[[t.tls, endpointLabel(state.host, state.port), Server], [t.mqtt.protocol, 'MQTT 5', Waypoints]]}/>}
     {mcp && !canGrant && <FieldDescription>{m.permission}</FieldDescription>}
     {request && canGrant && <div className="heading44">
        {!active && available && <FieldDescription>{m.enableFirst}</FieldDescription>}
        <Action43 variant="outline" disabled={!!busy} onClick={back}>{c.cancel}</Action43>
     </div>}
     {mcp && canGrant && state.configured && !directory && <FieldDescription role="alert">{m.directoryError}</FieldDescription>}
     {!mcp && state.server_ca && <Action43 icon={Download} className="download44" nativeButton={false} variant="outline" render={<a href={'data:application/x-pem-file;charset=utf-8,' + encodeURIComponent(state.server_ca)} download="modulinkr-mqtt-ca.pem"/>}>{t.download}</Action43>}
    </section>
    {credentials && <AccessList44 clients={state.clients} directory={directory} blocked={blocked} service={service} busy={busy} create={() => open()} open={open}>
       {mcp && <McpActions disabled={!!busy || blocked || !!request || state.clients.length >= 64} open={flow => open(null, flow)}/>}
    </AccessList44>}
   </div> : <>
    <div className="heading44 head44"><h3 ref={title} tabIndex={-1}>{draft ? heading : client.name}</h3>{badge}</div>
    {direct && !draft.preview ? <McpPreview44 request={request} change={change} expired={expire}/>
      : draft ? <Create44 directory={directory} draft={draft} change={change} points={points} busy={busy} mcp={mcp} preview={preview}/>
      : mcp ? <McpClient44 directory={directory} state={state} client={client} points={points} issued={issued} agent={agents.includes(client.client_id)}/>
      : <MqttClient44 state={state} client={client} points={points} issued={issued}/>}
    {draft && error && <FieldDescription className="mcpError44" role="alert">{error}</FieldDescription>}
    <div className="actions43 foot44">
     {issued ? <Action43 icon={Check} onClick={back}>{mcp ? m.saved : t.saved}</Action43> : <>
       {draft ? <Button variant="outline" disabled={!!busy} onClick={back}>{c.cancel}</Button> : <Action43 variant="outline" icon={ChevronLeft} disabled={!!busy} onClick={back}>{t.back}</Action43>}
       {draft ? <Action43 icon={mcp ? Check : Plus} disabled={!grant || (!direct && state.clients.length >= 64)} busy={!!busy} onClick={add}>{mcp ? m.authorize : t.newAccess}</Action43>
                    : <Action43 icon={Ban} variant="destructive" busy={!!busy} onClick={revoke}>{t.revoke}</Action43>}
     </>}
    </div>
   </>}
  </CardContent>
  <AdminConfirmation confirmation={confirm} finalFocus={() => origin.current} close={() => ask(null)}/>
 </Card>;
}
