import { LoadingPanel } from '@/components/ui/workspace-loading'
import { useLayoutEffect, useRef } from 'react';
import { toast } from '@/interface/context.js'
import { warn } from './integration-task.js'
import messages from '@/locales/messages.catalog'
import { Copy, ChevronRight, RefreshCw, Plus, UserRound, Blocks, Database, RadioTower } from 'lucide-react';
import { Badge } from "@/components/ui/badge.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Field, FieldLabel, FieldDescription } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { useIntegration } from '@/interface/integrations';
import { SettingsNotice } from './Work52.jsx';
import t from "@/locales/integrations.catalog.ts";
export function IntegrationView({ service, render: View, ...props }) {
    const resource = useIntegration(service);
    if (!resource.data || resource.error)
        return resource.loading ? <LoadingPanel /> : <SettingsNotice kind={props.kind} state={resource}/>;
    return <View key={service + resource.receivedAt} {...props} service={service}
        initial={resource.data} refresh={resource.refresh} refreshing={resource.loading}/>;
}

export function Copy44({ label, value }) {
    async function copy() {
        try {
            await navigator.clipboard.writeText(String(value))
            toast.add({ type: 'success', title: messages.common.copied })
        } catch {
            warn(t.mqtt.copyError)
        }
    }
    return <Action43 icon={Copy} variant="outline" aria-label={messages.common.copy + ' · ' + label}
        className="refresh44" onClick={copy}/>
}

export function Facts44({ rows }) {
    return <dl className="facts44">{rows.map(([label, value, Icon]) => <div key={label}>
  {Icon && <Icon aria-hidden="true"/>}
  <dt>{label}</dt><dd>{value}</dd></div>)}</dl>;
}
export function Refresh44({ busy, refresh }) {
    return <Action43 icon={RefreshCw} variant="outline" aria-label={t.refresh} className="refresh44" disabled={!!busy} busy={busy === 'refresh'} onClick={refresh}/>;
}
export function AccessList44({ clients, directory, service, open, create, busy, blocked, children, maxClients = 64 }) {
    const limit = clients.length >= maxClients;
    return <section className="grants44">
   <div className="heading44"><h3>{t.registered}</h3>
   {!children && <Action43 id="integration-create" icon={Plus} disabled={!!busy || limit || !!blocked} onClick={create}>{t.newAccess}</Action43>}</div>
   {children}
   {limit && <FieldDescription>{t.limit}</FieldDescription>}
   {!clients.length ? <FieldDescription>{t.disabled}</FieldDescription> : <ul>
   {clients.map(c => {
                const account = directory?.accounts.find(a => a.subject === c.subject);
                const Icon = service === 'database' ? Database : service === 'mqtt' ? RadioTower : account ? UserRound : Blocks;
                const subtitle = service === 'mcp' ? (directory?.applications.find(a => a.oauth_client_id === c.oauth_client_id)?.name ?? c.oauth_client_id) : c.client_id;
                const kind = c.write_points?.length ? c.read_points.length ? t.mcp.both : t.mcp.writer
                    : service === 'database' ? t.reader : service === 'mqtt' && !c.read_points.length ? 'MQTT' : t.mqtt.reader;
                return <li key={c.client_id}>
     <Button type="button" className="grant44" variant="ghost" id={'integration-access-' + c.client_id} disabled={!!busy} onClick={() => open(c)}>
       <span className="glyph44"><Icon aria-hidden="true"/></span>
       <span className="grantText44"><strong>{c.name}</strong><small>{subtitle}</small></span>
       <Badge variant={c.write_points?.length ? 'outline' : 'secondary'}>{kind}</Badge>
       <ChevronRight className="into44" aria-hidden="true"/>
     </Button>
    </li>;
            })}
   </ul>}
 </section>;
}
export function Name44({ name, setName, busy, label = t.name }) {
    const field = useRef(null);
    useLayoutEffect(() => { field.current?.focus({ preventScroll: true }); }, []);
    return <Field><FieldLabel htmlFor="access-name">{label}</FieldLabel>
  <Input id="access-name" value={name} ref={field} disabled={!!busy} autoComplete="off" maxLength={64} onChange={e => setName(e.target.value)}/>
 </Field>;
}
export function OneTime44({ password, db = false, copy, label = t.secret, warning }) {
    const field = useRef(null);
    useLayoutEffect(() => { field.current?.focus({ preventScroll: true }); }, []);
    const input = <Input id="issued-secret" ref={field} readOnly autoComplete="off" value={password}
        onFocus={e => e.currentTarget.select()} aria-describedby="secret-warning"/>;
    return <Field className="key44"><FieldLabel htmlFor="issued-secret">{label}</FieldLabel>
  {copy ? <div className="resource44">{input}{copy}</div> : input}
  <FieldDescription id="secret-warning">{warning ?? (db ? t.once : t.mqttOnce)}</FieldDescription>
 </Field>;
}
