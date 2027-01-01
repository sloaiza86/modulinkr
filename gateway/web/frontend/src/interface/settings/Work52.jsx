import { LoadingPanel } from '@/components/ui/workspace-loading'
import interfaceText from '@/locales/interface.catalog';
import messages from '@/locales/messages.catalog';
import { actionTitle } from '@/review/lirki-labels';
import { useSettingsPage } from '@/interface/session';
import integrations from '@/locales/integrations.catalog';
import operations from '@/locales/operations.catalog';
import { cloneElement, useEffect, useRef, useState } from 'react';
import { Alert, AlertDescription, AlertTitle, AlertAction } from "@/components/ui/alert.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Info, TriangleAlert, RefreshCw } from 'lucide-react';
import { Nodes39 } from "@/interface/settings/Nodes39.jsx";
import { Backups45 } from "@/interface/settings/Backups45.jsx";
import admin from '@/review/admin-copy.catalog';
import lirki from '@/review/lirki.catalog';
import comparison from '@/review/modbus-catalog.catalog';
import fields from "@/review/admin-fields.catalog";

const c = interfaceText.nodeChanges;
export function Status52({ kind, children }) {
    const { state, canOpen, network, proxy, access } = useSettingsPage(kind);
    const [editing, setEditing] = useState(false);
    if (editing && (!network.data || network.data.management === 'host')) setEditing(false);
    if (state.loading && !state.data) return <LoadingPanel />;
    if (kind === 'proxy' && canOpen(kind))
        return proxy.data ? cloneElement(children, { proxy }) : <SettingsNotice kind={kind} state={state}/>;
    if (kind === 'wifi' || kind === 'ethernet') {
        if (!access.canOpen(kind) || !network.data || network.data.management === 'host' ||
            (!editing && (network.error || !canOpen(kind)))) return <SettingsNotice kind={kind} state={state}/>;
        return cloneElement(children, { network, onDirty: value => {
            setEditing(value);
            children.props.onDirty(value);
        } });
    }
    if (canOpen(kind)) return kind === 'bacnet' ? cloneElement(children, { network }) : children;
    return <SettingsNotice kind={kind} state={state}/>;
}
export function SettingsNotice({ kind, state }) {
    const failure = !!state.error;
    const Icon = failure ? TriangleAlert : Info;
    return <div className={kind === "mesh" ? "network39 meshNotice52" : "stateWrap52"}>
     <div className="notice52" tabIndex={-1}>
      <Alert role={failure ? 'alert' : 'status'} aria-busy={state.loading}>
       <Icon aria-hidden/><AlertTitle>{failure ? c.unavailable : operations.permissionTitle}</AlertTitle>
       {!failure && kind === 'external-mcp' && <AlertDescription>{integrations.mcp.permission}</AlertDescription>}
       {failure && <AlertDescription>{state.error}</AlertDescription>}
       {failure && <AlertAction><Button variant="outline" type="button" busy={state.loading} onClick={state.refresh}>
        <RefreshCw aria-hidden/>{state.loading ? c.check : messages.login.retry}
       </Button></AlertAction>}
      </Alert>
     </div>
    </div>;
}
function changes(values, initial, definitions, prefix = '') {
    const lines = [];
    for (const key of new Set([...Object.keys(initial), ...Object.keys(values)])) {
        const a = initial[key], b = values[key];
        if (a === b || ['f-fuente', 'f-lora-nodo'].includes(key))
            continue;
        const meta = definitions[key];
        const show = v => v == null || v === '' ? c.none : /pass|key|user|apn|broker|secret|token/i.test(key) ? c.protected : typeof v === 'boolean' ? (v ? lirki.tasks.labels.yes : lirki.tasks.labels.no) : meta?.options?.find(o => o.value === v)?.label || String(v);
        const name = meta?.label || prefix;
        if (name)
            lines.push([prefix && name !== prefix ? prefix + ' · ' + name : name, show(a), show(b)]);
    }
    return lines;
}
export function Changes52({ entry }) {
    const [before, devices] = JSON.parse(entry.baseline);
    const lines = changes(entry.values, before, fields.fields);
    const visit = (a, b, key, group) => {
        for (let i = 0; i < Math.max(a.length, b.length); i++) {
            const prev = a[i], next = b[i], title = next?.values?.[key] || prev?.values?.[key] || group;
            if (!prev || !next)
                lines.push([group, prev ? title : c.none, next ? title : c.none]);
            else {
                lines.push(...changes(next.values, prev.values, fields.fields, title));
                if (key === 'device-name')
                    visit(prev.operations || [], next.operations || [], 'operation-name', title);
            }
        }
    };
    visit(devices.devices, entry.draft.devices, 'device-name', admin.node.devices);
    return <section className="changes52"><h3>{c.review}</h3>{!lines.length ? <p>{c.unchanged}</p> : lines.map(([label, first, last], i) => <div key={i}><strong>{label}</strong><dl><div><dt>{comparison.before}</dt><dd>{first}</dd></div><div><dt>{comparison.after}</dt><dd>{last}</dd></div></dl></div>)}</section>;
}
export function Task52({ live, answer, chat, claimed, onBusy, finish, navigate, confirm }) {
    const restore = answer.kind === 'restore';
    const root = useRef(null);
    const [busy, lock] = useState(false);
    useEffect(() => { onBusy(busy); return () => onBusy(false); }, [busy, onBusy]);
    useEffect(() => {
        const observer = new MutationObserver(() => {
            const el = root.current;
            if (!el)
                return;
            const box = el.closest('[data-chat-body47]');
            if (!box)
                return;
            const delta = el.getBoundingClientRect().top - box.getBoundingClientRect().top;
            if (Math.abs(delta) > 15)
                box.scrollTop += delta - 8;
        });
        const panel = root.current.querySelector('.nodes39,.backups45');
        if (panel)
            observer.observe(panel, { subtree: true, attributes: true, attributeFilter: ['data-current-step', 'data-stage52'] });
        return () => observer.disconnect();
    }, []);
    return <section ref={root} tabIndex={-1} data-lirki-step="" data-lirki-equipment="" className="work52">
      {!restore && <h3>{answer.action === 'node_edit' ? interfaceText.chat.nodeLabel : actionTitle(answer.action)}</h3>}
      <p>{restore ? interfaceText.chat.restoreHint : interfaceText.chat.nodeHint}</p>
      <div className="network39" data-section39={restore ? 'backups' : 'nodes'}>
        {restore ? <Backups45 inline52 onBusy52={lock} server={live.server} beforeRestore={() => confirm('restore')} onDirty={() => {}}/> :
            <Nodes39 equipment={{ live, answer, chat, confirm }} onBusy52={lock}
                go={id => { finish(); navigate({type: 'settings', section: id}); }}/>}
      </div>
      <div className="taskFoot52"><Button variant="outline" type="button" disabled={busy} onClick={finish}>
        {claimed ? messages.common.close : messages.common.cancel}
      </Button></div>
    </section>;
}
