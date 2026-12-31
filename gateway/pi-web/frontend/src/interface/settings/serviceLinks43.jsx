import { gatewayRequest, gatewayPost, gatewayErrorLabel, GatewayRequestError } from '@/lib/workspace-api';
import { SessionExpired } from '@/lib/api-session';
import { useState } from 'react';
import { Database, MessagesSquare, RefreshCw, Save, RotateCcw, Fingerprint, CalendarClock, FileCheck2 } from 'lucide-react';
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent } from "@/components/ui/card.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Glyph43 } from "@/interface/context.js";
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
function draftFrom(kind, config) {
    return kind === 'mqtt' ? { host: config.host ?? '', port: String(config.port ?? '') } : { url: config.url ?? '' };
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
function Flow43({ testing = false, revision = 0 }) {
    return <div className={'compactFlow flow43' + (testing ? ' test' : '')}>
   <div className="flowEnd43"><Glyph43 type={0}/><span>{l.gateway}</span></div>
   <div className="connector direct6" aria-hidden="true"><span><i key={revision} className="flowDot23"/></span></div>
   <div className="flowEnd43"><span>{l.server}</span><Glyph43 type={1}/></div>
 </div>;
}
export function Server43({ go, sources }) {
    return <div className="services43"><Card className="svcPage43">
  <CardContent><Flow43 /></CardContent>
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
    const t = useTask(() => draftFrom(kind, resource.data.config), onDirty);
    const { draft, dirty, busy } = t;
    const [rev, bump] = useState(0);
    const id = resource.data.identity ?? {};
    const identity = mqtt ? mqttIdentityRows(id) : cloudIdentityRows(id);
    const run = task => {
        const normalized = mqtt ? { host: draft.host.trim(), port: draft.port } : { url: draft.url.trim() };
        const issues = mqtt ? { 'admin-mqtt-host': !hostname(normalized.host) && l.hostHint, 'admin-mqtt-port': badPort(normalized.port) && l.portHint } : { 'admin-api-url': !apiUrl(normalized.url) && cloudCopy.errors.api_url_invalid };
        if (!Object.values(issues).some(Boolean) && task === 'test')
            bump(x => x + 1);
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
                    t.setSaved(draftFrom(kind, status.config));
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
   <CardContent><Flow43 testing={busy === 'test'} revision={rev}/></CardContent>
   <div className="svcGrid43">
    <form noValidate onSubmit={e => { e.preventDefault(); run('save'); }} className="svcArea43">
     <Header title={mqtt ? l.messageService : l.apiService}><Signal43 kind={kind} sources={sources}/></Header>
     <CardContent className="svcStack43">
      {mqtt ? <div className="svcHostPort43">
       <Line43 state={t} id="admin-mqtt-host" name="host" label={fields['mqtt-host'].label} placeholder={fields['mqtt-host'].placeholder}/>
       <Line43 state={t} id="admin-mqtt-port" name="port" type="port" label={fields['mqtt-port'].label} required/>
      </div> : <Line43 state={t} id="admin-api-url" name="url" type="url" limit={2048} label={fields['api-url'].label} required help={l.apiHint}/>}
      <div className="actions43 formActions43">
       <Action43 icon={RotateCcw} variant="ghost" className="reset43" onClick={t.reset} disabled={!dirty || !!busy}>{admin.actions.reset}</Action43>
       <Action43 icon={RefreshCw} variant="outline" className="probe" {...fieldProps(t, 'test')} onClick={() => run('test')}>{admin.actions.test}</Action43>
       <Action43 icon={Save} className="save" type="submit" {...fieldProps(t, 'save')}>{admin.actions.saveConnection}</Action43>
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
