import { ServerAddress } from './ServerAddress.jsx';
import { apiPort, apiWithPort } from '@/lib/server-address';
import text from '@/locales/interface.catalog';
import { gatewayRequest, gatewayPost, gatewayErrorLabel, GatewayRequestError } from '@/lib/workspace-api';
import { SessionExpired } from '@/lib/api-session';
import { Database, MessagesSquare, RefreshCw, Save, RotateCcw, Fingerprint, CalendarClock, FileCheck2 } from 'lucide-react';
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent } from "@/components/ui/card.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { serviceStatus } from "@/review/settings-status";
import admin from "@/review/admin-copy.catalog";
import catalog from "@/review/admin-fields.catalog";
import { mqttIdentityRows } from "@/lib/mqtt-identity.ts";
import { cloudIdentityRows, cloudCopy, cloudObservationCurrent } from "@/lib/cloud-errors.ts";
import { connectionsCopy as l } from "@/interface/settings/services43.catalog.js";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { Header, Line43 } from "@/interface/settings/serviceForms43.jsx";
import { badPort, hostname, apiUrl, fieldProps, useTask, notify } from "@/interface/settings/service-form.js";
const fields = catalog.fields;
const options = { mqtt: MessagesSquare, database: Database };
function draftFrom(kind, config, shared = false) {
    if (kind === 'mqtt') return { host: config.host ?? '', port: String(config.port ?? '') };
    const url = config.url ?? '';
    return shared ? { url, port: apiPort(url) } : { url };
}
function endpoint(kind, values) {
    return kind === 'mqtt' ? [values.host, values.port].filter(Boolean).join(' · ') : values.url;
}
function Signal43({ kind, sources }) {
    const { data, error } = sources[kind];
    const system = sources.system;
    const remote = system.data?.cloud ?? {};
    const info = serviceStatus(kind, kind === 'mqtt' ? {
        current: !error && data.service_online !== false, configured: !!data.config.host,
        enabled: data.enabled, connected: data.connected,
    } : {
        current: !error && !system.error && cloudObservationCurrent(data, remote),
        configured: data.configured === true, connected: remote.connected,
    });
    return <Badge variant={info.variant}>{admin.statuses.labels[info.label]}</Badge>;
}
export function Server43({ go, sources, onDirty }) {
    return <div className="services43 svcStack43">
  <ServerAddress sources={sources} onDirty={onDirty}/>
  <Card className="svcPage43">
  <Header title={admin.serverSettings.services}/>
  <CardContent className="svcList43">
   {Object.entries(options).map(([kind, Icon]) => {
            const item = admin.pages.find(row => row.id === kind);
            return <Button key={kind} data-destination={kind} type="button" className="svcDestination43" variant="ghost" onClick={() => go(kind)}>
      <span className="setting-icon36 svcGlyph43"><Icon aria-hidden="true"/></span>
      <span className="svcName43"><strong>{item.title}</strong><span>{item.description}</span></span>
      <span className="svcHost43">{endpoint(kind, draftFrom(kind, sources[kind].data.config))}</span>
      <Signal43 kind={kind} sources={sources}/>
    </Button>;
        })}
  </CardContent>
 </Card></div>;
}
export function Link43({ kind, onDirty, sources }) {
    const mqtt = kind === 'mqtt', resource = sources[kind];
    const { address } = sources;
    const shared = !address.legacy;
    const t = useTask(() => draftFrom(kind, resource.data.config, shared), onDirty);
    const { draft, dirty, busy } = t;
    const id = resource.data.identity ?? {};
    const identity = mqtt ? mqttIdentityRows(id) : cloudIdentityRows(id);
    const endpointHost = mqtt ? draft.host : apiUrl(draft.url) && new URL(draft.url).hostname;
    const blocked = shared && (!address.data?.can_change || !!address.data.pending ||
        endpointHost !== address.data.host);
    const target = !mqtt && shared && endpointHost && !badPort(draft.port) ? apiWithPort(draft.url, draft.port) : draft.url;
    const hint = address.loading ? admin.serverSettings.checking :
        address.error ? (text.serverAddress.errors[address.error] ?? text.serverAddress.errors.server_address_unavailable) :
        !address.data?.can_change ? text.serverAddress.errors.server_address_forbidden :
        address.data.pending ? text.serverAddress.errors.server_address_pending : text.serverAddress.shared;
    const run = task => {
        if (task === 'save' && blocked) return;
        const normalized = mqtt ? { host: draft.host.trim(), port: draft.port } : { url: target.trim() };
        const issues = mqtt ? { 'admin-mqtt-host': !hostname(normalized.host) && l.hostHint, 'admin-mqtt-port': badPort(normalized.port) && l.portHint } : { 'admin-api-url': !apiUrl(normalized.url) && cloudCopy.errors.api_url_invalid };
        if (!mqtt && shared) issues['admin-api-port'] = badPort(draft.port) && l.portHint;
        t.run(task, issues, async () => {
            const save = task === 'save';
            const url = mqtt ? (save ? '/api/mqtt/guardar' : '/api/mqtt/probar')
                : (save ? '/api/cloud/connection' : '/api/cloud/connection/test');
            const data = mqtt ? { host: normalized.host, port: Number(normalized.port) } : normalized;
            try {
                const result = await gatewayPost(url, data);
                if (!result?.ok) throw new Error('connection_result_unknown');
                if (save) {
                    const status = await gatewayRequest(mqtt ? '/api/mqtt/estado' : '/api/cloud/connection');
                    t.setSaved(draftFrom(kind, status.config, shared));
                }
                resource.refresh();
                if (!mqtt) sources.system.refresh();
                notify(save ? l.saved : l.verified);
            } catch (reason) {
                if (reason instanceof SessionExpired) return false;
                const rejected = !mqtt && reason instanceof GatewayRequestError &&
                    reason.status === 400 && reason.code === 'api_url_untrusted';
                notify(rejected ? cloudCopy.addressRejected : gatewayErrorLabel(reason, save ? l.saveFailed : l.invalidTarget), 'error');
                resource.refresh();
                return false;
            }
        });
    };
    return <div className="services43">
  <Card className="svcPage43">
   <div className="svcGrid43">
    <form noValidate onSubmit={e => { e.preventDefault(); run('save'); }} className="svcArea43">
     <Header title={mqtt ? l.messageService : l.apiService}><Signal43 kind={kind} sources={sources}/></Header>
     <CardContent className="svcStack43">
      {mqtt || shared ? <div className="svcHostPort43">
       {shared ? <div className="svcName43">
         <strong>{fields[mqtt ? 'mqtt-host' : 'api-url'].label}</strong>
         <span id={mqtt ? 'admin-mqtt-host' : 'admin-api-url'}>{mqtt ? draft.host : target}</span>
       </div> : <Line43 state={t} id="admin-mqtt-host" name="host" label={fields['mqtt-host'].label} placeholder={fields['mqtt-host'].placeholder}/>}
       <Line43 state={t} id={mqtt ? 'admin-mqtt-port' : 'admin-api-port'} name="port" type="port" label={fields['mqtt-port'].label} disabled={blocked} required/>
      </div> : <Line43 state={t} id="admin-api-url" name="url" type="url" limit={2048} label={fields['api-url'].label} required help={l.apiHint}/>}
      {shared && <p className="serviceHelp43">{hint}</p>}
      <div className="actions43 formActions43">
       <Action43 icon={RotateCcw} variant="ghost" className="reset43" onClick={t.reset} disabled={!dirty || !!busy}>{admin.actions.reset}</Action43>
       <Action43 icon={RefreshCw} variant="outline" className="probe" {...fieldProps(t, 'test')} onClick={() => run('test')}>{admin.actions.test}</Action43>
       <Action43 icon={Save} className="save" type="submit" {...fieldProps(t, 'save')} disabled={blocked || !!busy}>{admin.actions.saveConnection}</Action43>
      </div>
     </CardContent>
    </form>
    <aside className="svcArea43">
     <Header title={l.identityLabel}/>
     <CardContent><dl className="svcFacts43">{identity.map(([key, value], i) => {
            const Icon = i === 0 ? Fingerprint : i === identity.length - 1 ? CalendarClock : FileCheck2;
            return <div key={key}><dt><Icon aria-hidden="true"/>{key}</dt><dd>{value}</dd></div>;
        })}</dl></CardContent>
    </aside>
   </div>
  </Card>
 </div>;
}
