import { LoadingPanel } from '@/components/ui/workspace-loading';
import { useRef, useState } from 'react';
import { RefreshCw, ChevronLeft, ChevronRight, Trash2 } from 'lucide-react';
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { gatewayErrorLabel, gatewayPost } from '@/lib/workspace-api';
import copy from "@/review/admin-copy.catalog";
import catalog from "@/review/admin-fields.catalog";
import { quarantineConfirmation } from "@/review/quarantine-copy";
import { AdminConfirmation } from "@/interface/controls/review/admin-primitives.jsx";
import { notify } from "@/interface/settings/service-form.js";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { Card } from "@/components/ui/card.tsx";
import { ControlDescription } from "@/interface/controls/components/network/control-description.jsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { Field, FieldLabel } from "@/components/ui/field.tsx";
import { Select, SelectTrigger, SelectItem, SelectContent, SelectValue } from "@/interface/controls/components/ui/select.jsx";
import { Table, TableHeader, TableHead, TableRow, TableBody, TableCell } from "@/components/ui/table.tsx";
import { Dialog, DialogHeader, DialogContent, DialogTitle, DialogDescription, DialogFooter } from "@/interface/controls/components/ui/dialog.jsx";
import { activeLocale } from "@/lib/locale.ts";
import labels from "@/interface/settings/events45.catalog.js";
const q = copy.quarantine, a = copy.actions, n = catalog.fields['quar-node'], m = catalog.fields['quar-reason'];
const reasons = m.options;
const reason = x => reasons.find(r => r.value === x)?.label ?? copy.unknown;
const format = new Intl.DateTimeFormat(activeLocale, { dateStyle: 'medium', timeStyle: 'medium' });
function capture(row) {
    const value = new Date(row.ts);
    return Number.isFinite(value.getTime()) ? format.format(value) : copy.unknown;
}
const path = '/api/datos/cuarentena';
const intent = { 'X-Modulinkr-Quarantine': '1' };
const step = 50;
function Filter({ id, items, label, value, change, disabled }) {
    return <Field><FieldLabel htmlFor={id}>{label}</FieldLabel>
  <Select items={items} value={value} onValueChange={change} disabled={disabled}>
   <SelectTrigger id={id}><SelectValue /></SelectTrigger>
   <SelectContent>{items.map(r => <SelectItem key={r.value} value={r.value}>{r.label}</SelectItem>)}</SelectContent>
  </Select>
 </Field>;
}
export function Quarantine45() {
    const [node, setNode] = useState('all'), [cause, setCause] = useState('');
    const [picked, pick] = useState([]), [page, setPage] = useState(0), [detail, show] = useState(null);
    const [confirm, ask] = useState(null), [operation, lock] = useState('');
    const [filters, setFilters] = useState(null);
    const focus = useRef(null), heading = useRef(null), area = useRef(null);
    const origin = node === 'all' ? 0 : Number(node);
    const query = new URLSearchParams({ origin, motivo: cause, limit: step, offset: page * step });
    const data = useGatewayResource(path + '?' + query);
    const busy = operation || (data.loading ? 'refresh' : '');
    const state = data.data;
    const canDelete = state?.can_delete === true && !data.error;
    const current = (state?.items ?? []).map(row => ({
        ...row, name: row.name || copy.firmware.node + ' ' + row.origin
    }));
    const count = state?.filtered_count ?? 0;
    const directory = state ?? filters;
    const choices = [n.options[0], ...(directory?.nodes ?? []).map(({ origin, name }) => ({
        value: String(origin), label: name || copy.firmware.node + ' ' + origin
    }))];
    if (state && page && !data.loading && !data.error && count <= step * page) {
        setPage(Math.max(0, Math.ceil(count / step) - 1));
        pick([]);
        show(null);
    }
    const selected = new Set(picked);
    const all = current.length > 0 && current.every(r => selected.has(r.id));
    const reset = (next = 0) => {
        if (state) setFilters({ nodes: state.nodes, total: state.total });
        setPage(next);
        pick([]);
        show(null);
        const range = area.current?.querySelector('[data-slot=table-container]');
        if (range)
            range.scrollTop = 0;
    };
    function refresh() {
        if (busy) return;
        reset(page);
        data.refresh();
    }
    async function remove(scope, trigger) {
        if (busy || !canDelete || confirm) return;
        const body = scope === 'selected' ? { scope, ids: picked }
            : scope === 'filtered' ? { scope, origin, motivo: cause } : { scope };
        focus.current = trigger;
        setDeleteScope(scope);
        lock(scope);
        try {
            const plan = await gatewayPost(path + '/borrado/preparar', body, intent);
            if (!trigger.isConnected) return;
            ask({ ...quarantineConfirmation(q, scope, plan.count), confirm: a.remove, danger: true,
                execute: () => commit(plan.token) });
        } catch (error) {
            notify(gatewayErrorLabel(error, q.deleteFailed), 'error');
        } finally {
            lock('');
        }
    }
    async function commit(token) {
        lock('remove');
        focus.current = heading.current;
        try {
            await gatewayPost(path + '/borrado/confirmar', { token }, intent);
            reset();
            if (!page) data.refresh();
            notify(q.deleted);
        } catch (error) {
            notify(gatewayErrorLabel(error, q.deleteFailed), 'error');
            reset(page);
            data.refresh();
        } finally {
            lock('');
        }
    }
    const deletion = (scope, caption, disabled) => <Action43 icon={Trash2} variant="outline" data-scope={scope} onClick={e => remove(scope, e.currentTarget)} disabled={disabled || !!busy} busy={busy === scope || busy === 'remove' && deleteScope === scope}>{caption}</Action43>;
    const [deleteScope, setDeleteScope] = useState('');
    return <Card className="ev45 ev45-samples" data-lock44={busy ? 'busy' : undefined}>
  <header className="ev45-head">
   <h2 tabIndex={-1} ref={heading}>{q.count}<ControlDescription label={q.count} description={q.intro} size="icon-sm"/></h2>
   <Action43 icon={RefreshCw} variant="outline" busy={busy === 'refresh'} disabled={!!busy} onClick={refresh}>{a.refresh}</Action43>
  </header>
  {(directory?.total > 0 || node !== 'all' || !!cause) && <div className="ev45-filter">
    <Filter id="quar-node" items={choices} label={n.label} value={node} disabled={!!busy} change={v => { setNode(v); reset(); }}/>
    <Filter id="quar-reason" items={reasons} label={m.label} value={cause} disabled={!!busy} change={v => { setCause(v); reset(); }}/>
  </div>}
  <div ref={area} className="ev45-area" aria-busy={!!busy}>
   {busy && <span className="sr-only" role="status">{busy === 'refresh' ? q.loading : busy === 'remove' ? labels.removing : labels.working}</span>}
   {data.error && !data.loading && current.length > 0 && <p role="alert">{q.queryFailed}</p>}
   {current.length ? <>
     {canDelete && <div className="ev45-pick">
       <Field className="ev45-check" orientation="horizontal"><Checkbox id="quarantine-all" disabled={!!busy} checked={all} indeterminate={!all && picked.length > 0} onCheckedChange={v => pick(v ? current.map(r => r.id) : [])}/><FieldLabel htmlFor="quarantine-all">{q.selectPage}</FieldLabel></Field>
       <span role="status">{q.selected.replace('{count}', String(picked.length))}</span>
     </div>}
     <Table className="ev45-table ev45-queue" aria-label={q.count}>
       <TableHeader><TableRow>{[copy.firmware.node, q.capture, q.reason, copy.notification.details].map(x => <TableHead key={x}>{x}</TableHead>)}</TableRow></TableHeader>
       <TableBody>{current.map(r => <TableRow key={r.id}>
         <TableCell>{canDelete ? <Field className="ev45-check" orientation="horizontal">
           <Checkbox id={r.id} checked={selected.has(r.id)} disabled={!!busy} aria-label={[q.selection, r.name, capture(r)].join(' · ')} onCheckedChange={v => pick(old => v ? [...old, r.id] : old.filter(id => id !== r.id))}/>
           <FieldLabel htmlFor={r.id}>{r.name}</FieldLabel>
         </Field> : <strong>{r.name}</strong>}</TableCell>
         <TableCell data-label={q.capture}>{capture(r)}</TableCell>
         <TableCell data-label={q.reason}>{reason(r.reason)}</TableCell>
         <TableCell><Action43 variant="outline" disabled={!!busy} onClick={e => { focus.current = e.currentTarget; show(r); }} aria-label={[copy.notification.details, r.name, capture(r)].join(' · ')}>{copy.notification.details}</Action43></TableCell>
       </TableRow>)}</TableBody>
     </Table>
     <div className="ev45-controls">
       <div className="ev45-pages">
         <Action43 variant="outline" icon={ChevronLeft} disabled={!page || !!busy} onClick={() => reset(page - 1)}>{a.previous}</Action43>
         <span>{page + 1} / {Math.ceil(count / step)}</span>
         <Action43 variant="outline" disabled={(page + 1) * step >= count || !!busy} onClick={() => reset(page + 1)}>{a.next}<ChevronRight data-icon="inline-end"/></Action43>
       </div>
       {canDelete && <div className="ev45-delete">
        {deletion('selected', q.deleteSelected, !picked.length)}{deletion('filtered', q.deleteFiltered, node === 'all' && !cause)}{deletion('all', q.deleteAll, false)}
       </div>}
     </div>
   </> : data.loading ? <LoadingPanel label={q.loading}/> : <p className="ev45-empty" role="status">{data.error ? q.queryFailed : state?.total ? q.empty : q.emptyTotal}</p>}
  </div>
  <Dialog open={!!detail} onOpenChange={v => { if (!v)
        show(null); }}>
   <DialogContent className="ev45-preview" finalFocus={() => focus.current} showCloseButton={false}>
    <DialogHeader><DialogTitle>{q.sample}</DialogTitle><DialogDescription>{detail && detail.name + ' · ' + capture(detail)}</DialogDescription></DialogHeader>
    {detail && <dl className="ev45-data"><div><dt>{q.identity}</dt><dd>{detail.origin}</dd></div><div><dt>{q.value}</dt><dd>{JSON.stringify(detail.values)}</dd></div><div><dt>{q.reason}</dt><dd>{reason(detail.reason)}</dd></div></dl>}
    <DialogFooter showCloseButton/>
   </DialogContent>
  </Dialog>
  <AdminConfirmation confirmation={confirm} close={() => ask(null)} finalFocus={() => focus.current}/>
 </Card>;
}
