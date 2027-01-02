import { useState } from 'react';
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from '@/components/ui/accordion';
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { Field, FieldLabel, FieldDescription } from "@/components/ui/field.tsx";
import { pointGroup, pointLimit, pointLabel } from "@/review/integration-model";
import { mcpApplications, mcpAccountLabel, newMcpDraft } from "@/review/mcp-model";
import { ReviewSearch } from "@/review/review-search.tsx";
import { DirectoryField } from "@/interface/controls/review/mcp-settings.jsx";
import { ValueSelector44 } from "@/interface/settings/access44Value.jsx";
import { McpFields44 } from './integration44mcp.jsx';
import { Name44, Refresh44 } from "@/interface/settings/integration44shared.jsx";
import t from "@/locales/integrations.catalog.ts";
import messages from "@/locales/messages.catalog";
import './integration44points.css';
const m = t.mcp;
export function PointText({ p, grouped = false }) {
    const head = messages.network.nodeLabel.replace('{id}', String(p.origin));
    return <span className="pointText44">
   <strong>{p.name}{p.unit && <small> {p.unit}</small>}</strong>
   <span>{[!grouped && head, !grouped && p.node_name, p.device_name, p.entry_id !== p.name && p.entry_id].filter(Boolean).join(' · ')}</span>
 </span>;
}
function PointSelect({ points, draft, change, disabled, mcp, readOnly }) {
    const [query, filter] = useState('');
    const [expanded, setExpanded] = useState({});
    const term = query.trim();
    const selected = new Set(draft.selection);
    const select = selection => change({ ...draft, selection, history: draft.history && points.some(p => p.direction === 'read' && selection.includes(p.key)) });
    const hasReads = points.some(p => p.direction === 'read' && selected.has(p.key));
    function group(direction) {
        const writing = direction === 'write', unavailable = writing && readOnly;
        const label = writing ? t.commands : t.measurements, id = 'integration-' + direction;
        const { matching, nodes, count, all, partial, tooMany, toggle, hasPoints } = pointGroup(points, direction, draft.selection, term);
        const initial = nodes.length === 1 ? [String(nodes[0].origin)] : [];
        // Cada búsqueda tiene un despliegue temporal. Al borrarla se recuperan los grupos de cada lista.
        const expansion = term ? { defaultValue: nodes.map(node => String(node.origin)) } : {
            value: expanded[direction] ?? initial,
            onValueChange: value => setExpanded(current => ({ ...current, [direction]: value })),
        };
        return <section className="targets44" aria-label={label}>
   <div className="heading44"><h3>{label}</h3>
   {!unavailable && <span className="count44" aria-live="polite">{t.count.replace('{n}', String(count))}</span>}</div>
   {unavailable ? <FieldDescription>{m.readOnlyApp}</FieldDescription> : <>
    {hasPoints && <Field className="selectAll44" orientation="horizontal">
     <Checkbox id={id} indeterminate={partial} checked={all} disabled={disabled || tooMany || !matching.length} aria-describedby={tooMany ? id + '-limit' : undefined} onCheckedChange={v => select(toggle(v))}/>
     <FieldLabel htmlFor={id}>{term ? t.selectResults : t.selectAll}<span className="sr-only"> {label}</span></FieldLabel>
    </Field>}
    {tooMany && <FieldDescription id={id + '-limit'}>{t.pointLimit}</FieldDescription>}
    {matching.length ? <div className="pointList44">
     <Accordion key={term} multiple {...expansion}>
      {nodes.map(node => <AccordionItem key={node.origin} value={String(node.origin)}>
       <AccordionTrigger>
        <span>{node.title} · <span className="whitespace-nowrap">{t.nodeSelection.replace('{selected}', String(node.selected)).replace('{total}', String(node.total))}</span></span>
       </AccordionTrigger>
       <AccordionContent>
        {node.rows.map(p => {
            const uid = 'integration-' + p.key, checked = selected.has(p.key);
            return <Field key={uid} orientation="horizontal" className="pointRow44">
             <Checkbox id={uid} checked={checked} disabled={disabled || (!checked && count >= pointLimit)} onCheckedChange={v => select(v ? [...draft.selection, p.key] : draft.selection.filter(k => k !== p.key))}/>
             <FieldLabel htmlFor={uid} aria-label={pointLabel(p)}><PointText p={p} grouped/></FieldLabel>
            </Field>;
        })}
       </AccordionContent>
      </AccordionItem>)}
     </Accordion>
    </div> : <FieldDescription>{term && hasPoints ? t.noMatches : t.empty}</FieldDescription>}
    {writing && hasPoints && <FieldDescription>{mcp ? m.writeHelp : t.grantHelp}</FieldDescription>}
    {!writing && mcp && <>
      <FieldDescription>{m.networkHelp}</FieldDescription>
      <Field orientation="horizontal" className="allowHistory44"><Checkbox id="mcp-history" checked={draft.history} disabled={disabled || !hasReads} onCheckedChange={v => change({ ...draft, history: v })}/><FieldLabel htmlFor="mcp-history">{m.history}</FieldLabel></Field>
    </>}
   </>}
  </section>;
    }
    return <div className="picker44">
   <fieldset disabled={disabled} className="search44"><ReviewSearch id="integration-search" label={t.search} value={query} onValueChange={filter}/></fieldset>
   <div className="permissions44">{group('read')}{group('write')}</div>
 </div>;
}
export function Create44({ points, directory, draft, change, busy, mcp, preview }) {
    const apps = mcp && !draft.flow ? mcpApplications(directory, draft.mode) : [];
    const app = apps.find(a => a.oauth_client_id === draft.application);
    const user = draft.mode === 'user';
    const registered = mcp && !draft.flow;
    const locked = !!busy || (registered && (!app || (user && !draft.account)));
    const readOnly = mcp && (draft.flow === 'direct' ? !draft.preview.allow_writes : !!app && !app.allow_writes);
    return <>
  <div className={'draft44' + (mcp ? ' hasMCP44' : ' mqttDraft44')}>
    {draft.flow ? <McpFields44 directory={directory} draft={draft} change={change} busy={busy}/>
      : (!registered || !!apps.length) && <Name44 name={draft.name} busy={busy} setName={name => change({ ...draft, name })}/>}
    {!mcp && draft.name.trim() && <div className="mqttPreview44" role="status">
      <FieldDescription>{t.client}</FieldDescription>
      {preview.failed ? <div className="heading44"><span>{t.mqtt.previewError}</span><Refresh44 busy={busy} refresh={preview.refresh}/></div>
        : <strong>{preview.id || messages.common.loading}</strong>}
    </div>}
    {registered && <>
      <Field><FieldLabel id="mode-label44">{m.mode}</FieldLabel>
       <ValueSelector44 id="mcp-mode" label={m.mode} value={draft.mode} disabled={!!busy} options={[{ value: 'user', label: m.user }, { value: 'agent', label: m.agent }]} onChange={mode => change(newMcpDraft(mode, draft.name))}/>
      </Field>
      {apps.length ? <DirectoryField id="mcp-application" label={m.application} prompt={m.chooseApp} disabled={!!busy} items={apps.map(a => ({ value: a.oauth_client_id, label: a.name }))} value={draft.application} change={application => change({ ...newMcpDraft(draft.mode, draft.name), application })}/> : <FieldDescription>{m.noApps}</FieldDescription>}
      {user && !!apps.length && (directory.accounts.length ? <DirectoryField id="mcp-account" label={messages.login.username} prompt={m.chooseUser} disabled={!!busy || !app} items={directory.accounts.map(a => ({ value: a.subject, label: mcpAccountLabel(a) }))} value={draft.account} change={account => change({ ...draft, account, selection: [], history: false })}/> : <FieldDescription>{m.noUsers}</FieldDescription>)}
    </>}
  </div>
  {(!registered || !!apps.length) && <PointSelect points={points} draft={draft} change={change} disabled={locked} mcp={mcp} readOnly={readOnly}/>}
  {mcp && draft.selection.length > 0 && <div className="mcpScope44">
    <h3>{m.scope}</h3>
    {['read','write'].map(direction => {
        const selected = points.filter(p => p.direction === direction && draft.selection.includes(p.key));
        return selected.length > 0 && <p key={direction}><strong>{direction === 'read' ? t.measurements : t.commands}</strong> · {selected.map(pointLabel).join(', ')}</p>;
    })}
    <p>{m.historyLabel} · {draft.history ? m.allowed : m.denied}</p>
  </div>}
 </>;
}
