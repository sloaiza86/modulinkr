import { useState } from 'react';
import { gatewayPost } from '@/lib/workspace-api';
import { Network, Server, KeyRound, MessagesSquare, RefreshCw, Save } from 'lucide-react';
import { Card, CardContent } from "@/components/ui/card.tsx";
import { Field, FieldLabel, FieldDescription, FieldError } from "@/components/ui/field.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { Textarea } from "@/components/ui/textarea.tsx";
import proxy from "@/review/proxy-copy.catalog.ts";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { connectionsCopy as l } from "@/interface/settings/services43.catalog.js";
import { Header, Line43 } from "@/interface/settings/serviceForms43.jsx";
import { badPort, hostname, fieldProps, useTask, notify } from "@/interface/settings/service-form.js";
function proxyDraft(value) {
    return { mode: value.mode, host: value.host, port: value.port === null ? '' : String(value.port),
        username: value.username, authenticate: Boolean(value.username), password: '', bypass: value.bypass.join('\n') };
}
function changed(a, b) {
    return a.mode !== b.mode || a.mode === 'manual' && Object.keys(a).some(k => a[k] !== b[k]);
}
function validBypass(value) {
    if (value.startsWith('.'))
        return hostname(value.slice(1));
    if (!value.includes('/'))
        return hostname(value);
    const [ip, bits, ...rest] = value.split('/');
    if (rest.length || !/^\d+$/.test(bits))
        return false;
    if (ip.includes(':'))
        return hostname(ip) && +bits <= 128;
    return +bits <= 32 && ip.split('.').length === 4 && ip.split('.').every(part => /^\d{1,3}$/.test(part) && +part <= 255);
}
const icons = { proxy: Network, server: Server, identity: KeyRound, assistant: MessagesSquare };
export function Proxy43({ onDirty, initial, refresh }) {
    const [saved, setSaved] = useState(initial);
    const credentials = saved.password_configured;
    const t = useTask(() => proxyDraft(initial), onDirty, changed);
    const { base, draft, dirty, busy, response } = t;
    if (!dirty && !busy && initial.revision > saved.revision) {
        setSaved(initial);
        t.setSaved(proxyDraft(initial));
    }
    const manual = draft.mode === 'manual';
    const auth = manual && draft.authenticate;
    const keep = auth && credentials && !!draft.username.trim() && draft.username.trim() === base.username && draft.host.trim().toLowerCase() === base.host && draft.port === base.port;
    const bypass = draft.bypass.split(/\r?\n/).map(x => x.trim().toLowerCase()).filter(Boolean);
    const tests = Object.keys(icons).filter(key => key !== 'proxy' || manual);
    const run = task => {
        if (task === 'save' && !dirty)
            return;
        const issues = manual ? {
            'proxy-host': !hostname(draft.host.trim()) && l.hostHint,
            'proxy-port': badPort(draft.port) && l.portHint,
            'proxy-username': auth && (!draft.username.trim() || draft.username.includes(':')) && proxy.userRequired,
            'proxy-password': auth && !keep && !draft.password && l.passHint,
            'proxy-bypass': (bypass.length > 32 || !bypass.every(validBypass)) && l.exceptionsHint
        } : {};
        t.run(task, issues, async () => {
            const values = manual ? draft : base;
            const body = {
                revision: saved.revision, mode: draft.mode, host: values.host.trim(),
                port: values.port ? Number(values.port) : null,
                username: values.authenticate ? values.username.trim() : '',
                bypass: values.bypass.split('\n').map(value => value.trim()).filter(Boolean),
                ...(auth && draft.password ? { password: draft.password } : {}),
            };
            t.display(null);
            try {
                if (task === 'test') {
                    const { results } = await gatewayPost('/api/conexiones/proxy/test', body);
                    t.display(Object.fromEntries(results.map(result => [result.service, result])));
                    return results.length > 0 && results.every(result => result.available);
                }
                const result = await gatewayPost('/api/conexiones/proxy', body);
                setSaved(result);
                t.setSaved(proxyDraft(result));
                refresh();
                notify(proxy.saved);
            } catch (reason) {
                notify(proxy.errors[reason.message] ?? (task === 'test' ? proxy.testFailed : proxy.saveFailed), 'error');
                return false;
            }
        });
    };
    return <div className="services43"><Card className="svcPage43">
  <div className="svcGrid43">
   <form className="svcArea43" noValidate onSubmit={e => { e.preventDefault(); run('save'); }}>
    <Header title={proxy.mode}/>
    <CardContent className="svcStack43">
     <Field orientation="horizontal" className="svcCheck43">
      <Checkbox id="proxy-mode" checked={manual} onCheckedChange={v => t.change('mode', v ? 'manual' : 'direct')} disabled={!!busy}/>
      <FieldLabel htmlFor="proxy-mode">{proxy.enable}</FieldLabel>
     </Field>
     {manual ? <>
      <div className="svcHostPort43">
       <Line43 id="proxy-host" name="host" state={t} label={proxy.host} required/>
       <Line43 id="proxy-port" name="port" state={t} type="port" label={proxy.port} required/>
      </div>
      <Field orientation="horizontal" className="svcCheck43">
       <Checkbox id="proxy-authenticate" disabled={!!busy} checked={auth} onCheckedChange={v => t.change('authenticate', v, v ? {} : { username: '', password: '' })}/>
       <FieldLabel htmlFor="proxy-authenticate">{proxy.credentials}</FieldLabel>
      </Field>
      {auth && <div className="svcPair43">
       <Line43 id="proxy-username" name="username" state={t} limit={254} label={proxy.username} required/>
       <Line43 id="proxy-password" name="password" state={t} limit={1024} type="password" label={proxy.password} help={keep ? proxy.passwordSaved : undefined} required={!keep}/>
      </div>}
      <Field className="svcField43">
       <FieldLabel htmlFor="proxy-bypass">{proxy.bypass}</FieldLabel>
       <Textarea id="proxy-bypass" rows={3} disabled={!!busy} value={draft.bypass} onChange={e => t.change('bypass', e.target.value)} aria-invalid={!!t.errors['proxy-bypass']} aria-describedby="proxy-bypass-help" spellCheck={false} autoCapitalize="none"/>
       {t.errors['proxy-bypass'] && <FieldError>{t.errors['proxy-bypass']}</FieldError>}
       <FieldDescription id="proxy-bypass-help">{proxy.bypassHelp}</FieldDescription>
      </Field>
     </> : <p className="serviceHelp43">{l.directHint}</p>}
     <div className="actions43">
      <Action43 icon={RefreshCw} variant="outline" {...fieldProps(t, 'test')} onClick={() => run('test')}>{proxy.test}</Action43>
      <Action43 icon={Save} type="submit" {...fieldProps(t, 'save')} disabled={!dirty || !!busy}>{proxy.save}</Action43>
     </div>
    </CardContent>
   </form>
   <aside className="svcArea43">
    <Header title={proxy.testResults}/>
    <CardContent className="probeBody43">
     <ul className="probeList43" aria-live="polite" aria-busy={busy === 'test'}>{tests.map(key => {
            const Icon = icons[key];
            const result = response?.[key];
            const tested = result?.available ?? null;
            const route = key !== 'proxy' && result && proxy.routes[result.route];
            return <li key={key}><Icon aria-hidden="true"/><div><strong>{proxy.services[key]}</strong>
       {route && <small>{route}</small>}</div>
       <Badge variant={tested === null ? 'secondary' : tested ? 'success' : 'destructive'}>{tested === null ? (busy === 'test' ? proxy.testing : l.notTested) : tested ? proxy.available : proxy.unavailable}</Badge>
      </li>;
        })}</ul>
     <p className="serviceHelp43">{l.routeHint}</p>
    </CardContent>
   </aside>
  </div>
 </Card></div>;
}
