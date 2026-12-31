import { ArrowLeft as BackIcon41, ArrowRight as NextIcon41 } from "lucide-react";
import { Badge } from "@/components/ui/badge.tsx";
import { LirkiMark } from "@/interface/controls/components/lirki-mark.jsx";
import { useId, useRef, useState } from 'react';
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { Alert, AlertDescription } from "@/components/ui/alert.tsx";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/interface/controls/components/ui/dialog.jsx";
import { Textarea } from "@/components/ui/textarea.tsx";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Tabs, TabsList, TabsTrigger } from "@/interface/controls/components/ui/tabs.jsx";
import { format, message } from "@/review/modbus-assistant-model";
import { functions, issueText, operationCount, pageSize } from "@/review/modbus-catalog";
import copy from "@/review/modbus-catalog.catalog";
function References({ items, sources }) {
    return <ul className="space-y-1 break-words text-xs">{items.map((proof, i) => {
            const url = sources[proof.source];
            return <li key={i}>{url && /^https?:\/\//i.test(url)
                    ? <a href={url} target="_blank" rel="noreferrer" className="font-medium underline underline-offset-2">{proof.location}</a>
                    : <span>{url?.startsWith('attachment:') && <span className="font-medium">{copy.manual} · </span>}{proof.location}</span>}</li>;
        })}</ul>;
}
function WriteControl({ ui, reason }) {
    if (!ui)
        return <span>{reason || copy.notSpecified}</span>;
    const values = ['min', 'max', 'step', 'value'].filter(k => ui[k] !== undefined).map(k => format(copy.limits[k], { value: ui[k] }));
    return <div className="space-y-1">
    <strong className="font-medium">{copy.styles[ui.kind]}</strong>
    {values.length > 0 && <p>{values.join(' · ')}</p>}
    {ui.options?.map(o => <p key={o.value}>{o.value} · {o.label}</p>)}
    {ui.labels && <p>{ui.labels.join(' · ')}</p>}
    {ui.advanced && <p>{copy.advanced}</p>}{ui.confirm && <p>{copy.confirm}</p>}
    {!!ui.read_ids?.length && <p>{copy.feedback} · {ui.read_ids.join(', ')}</p>}
    {ui.description && <p>{ui.description}</p>}
  </div>;
}
function ReviewRequest({ sending, onSubmit, disclosure }) {
    const formId = useId(), titleId = useId(), title = useRef(null);
    const [instruction, setInstruction] = useState(''), [focused, setFocused] = useState(false), [error, setError] = useState('');
    async function submit(event) {
        event.preventDefault();
        const text = instruction.trim();
        if (!text || sending)
            return;
        setError('');
        try {
            await onSubmit(text);
        }
        catch (cause) {
            setError(message(cause));
        }
    }
    return <Dialog onOpenChange={open => { if (!open) {
        setFocused(false);
        setError('');
    } }}>
    <DialogTrigger render={<Button type="button" variant="outline" size="sm"/>}>
      <LirkiMark variant="button"/>{copy.requestReview}
    </DialogTrigger>
    <DialogContent initialFocus={title} renderNestedOverlay overlayClassName="supports-backdrop-filter:backdrop-blur-none" className="w-[calc(100%-3.5rem)] max-h-[calc(100dvh-3rem)] overflow-y-auto shadow-xl sm:max-w-sm">
      <DialogHeader className="pr-8"><DialogTitle ref={title} id={titleId} tabIndex={-1} className="leading-snug outline-none">{copy.reviewQuestion}</DialogTitle></DialogHeader>
      <form id={formId} onSubmit={submit} className="grid gap-2">
        <Textarea aria-labelledby={titleId} rows={3} value={instruction} placeholder={focused ? '' : copy.reviewExample} onFocus={() => setFocused(true)} onBlur={() => setFocused(false)} onChange={e => setInstruction(e.target.value)}/>
        {disclosure && <p className="text-sm">{disclosure}</p>}
        {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
      </form>
      <DialogFooter><Button form={formId} type="submit" busy={sending} disabled={!instruction.trim()}>{copy.sendReview}</Button></DialogFooter>
    </DialogContent>
  </Dialog>;
}
export function CatalogTable({ catalog, list, onList, query, onQuery, page, count, onPage, visible, chosen, selection, remaining, onToggle, disclosure, sendingReview, reviewFailed, onRequestReview }) {
    const totals = { read: catalog.entries.filter(r => r.kind === 'read').length, write: catalog.entries.filter(r => r.kind === 'write').length, pending: catalog.pending.length };
    const cell = 'align-top whitespace-normal break-words';
    return <div className="grid min-w-0 gap-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <Tabs value={list} onValueChange={v => v && onList(v)}>
        <TabsList aria-label={copy.lists}>{['read', 'write', 'pending'].filter(k => k !== 'pending' || totals.pending > 0).map(k => <TabsTrigger key={k} value={k}>{({ read: copy.reads, write: copy.writes, pending: copy.pending })[k]} ({totals[k]})</TabsTrigger>)}</TabsList>
      </Tabs>
      <div className="flex w-full min-w-0 items-center gap-2 sm:w-auto">
        <ReviewRequest sending={sendingReview} onSubmit={onRequestReview} disclosure={disclosure}/>
        <Input type="search" aria-label={copy.search} placeholder={copy.search} value={query} onChange={e => onQuery(e.target.value)} className="h-8 min-w-0 flex-1 sm:w-64 sm:flex-none"/>
      </div>
    </div>
    {!reviewFailed && catalog.review_pending !== undefined && <p role="status" className="text-sm">{catalog.review_pending ? copy.reviewPending : copy.reviewComplete}</p>}
    <p role="status" className="text-sm">{format(copy.remaining, { reads: operationCount('read', remaining.reads), writes: operationCount('write', remaining.writes) })}
      {list === 'read' && remaining.reads === 0 && <strong className="ml-1">{copy.zeroReads}</strong>}
      {list === 'write' && remaining.writes === 0 && <strong className="ml-1">{copy.zeroWrites}</strong>}</p>
    {visible.length === 0 ? <p className="py-5 text-muted-foreground">{query ? copy.noMatch : copy.empty}</p>
            : <Table aria-label={list === 'pending' ? copy.pending : copy.ready} className={list === 'pending' ? 'min-w-[32rem]' : 'min-w-[48rem]'}>
        <TableHeader><TableRow>{(list === 'pending' ? [copy.operation, copy.missing, copy.evidence]
                    : [copy.include, copy.operation, copy.register, copy.format, ...(list === 'write' ? [copy.control] : []), copy.evidence]).map(h => <TableHead key={h}>{h}</TableHead>)}</TableRow></TableHeader>
        <TableBody>{visible.map((item, i) => {
                    if (!('key' in item))
                        return <TableRow key={i}><TableCell className={cell}>{item.name || copy.operation}</TableCell>
            <TableCell className={cell}>{item.reason || issueText(item.issue || 'entry_invalid')} {item.missing_fields.join(', ')}</TableCell>
            <TableCell className={cell}><References items={item.evidence} sources={catalog.sources}/></TableCell></TableRow>;
                    const checked = chosen.includes(item.key), issue = item.issue || selection?.unavailable[item.key];
                    return <TableRow key={item.key} data-state={checked ? 'selected' : undefined}>
            <TableCell className="w-14 align-top"><Checkbox aria-label={item.name} checked={checked} disabled={!checked && (!selection || !!issue)} onCheckedChange={() => onToggle(item.key)}/></TableCell>
            <TableCell className={cell + ' min-w-44'}>
              <span className="inline-flex max-w-full flex-wrap items-center gap-x-2 gap-y-1">
                <strong className="font-medium">{item.name}</strong>
                {item.review_state && <Badge wrap variant={item.review_state === 'confirmed' ? 'success' : 'secondary'}>
                  {copy.reviewStates[item.review_state]}
                </Badge>}
              </span>
              <p className="break-all text-xs text-muted-foreground">{item.id}</p><p className="mt-1 text-xs">{item.description}</p>
              {issue && !['node_capacity', 'device_capacity'].includes(issue) && <p className="mt-1 font-medium text-muted-foreground">{issueText(issue)}</p>}</TableCell>
            <TableCell className={cell + ' min-w-28 tabular-nums'}><p>{format(copy.pdu, { value: item.address })}</p>
              <p className="text-xs">{format(copy.functionCode, { value: functions[item.function] })} · {format(copy.count, { value: item.count })}</p></TableCell>
            <TableCell className={cell + ' min-w-32'}>{item.type ?? copy.bit} {item.byte_order} {item.unit}
              {item.unit_note && <p className="text-xs">{item.unit_note}</p>}
              {item.scale !== undefined && <p className="text-xs">{format(copy.conversion, { scale: item.scale, offset: item.offset ?? 0 })}</p>}</TableCell>
            {list === 'write' && <TableCell className={cell + ' min-w-36 text-xs'}><WriteControl ui={item.ui} reason={item.ui_reason}/></TableCell>}
            <TableCell className={cell + ' min-w-36'}>{item.reference && <p className="mb-1 text-xs">{format(copy.printed, { value: item.reference })}</p>}
              <References items={item.evidence} sources={catalog.sources}/></TableCell>
          </TableRow>;
                })}</TableBody>
      </Table>}
    {count > pageSize && <div className="node-pages41 flex items-center justify-between gap-2">
      <span className="text-xs text-muted-foreground">{format(copy.range, { first: page * pageSize + 1, last: Math.min((page + 1) * pageSize, count), total: count })}</span>
      <div className="flex gap-2"><Button size="sm" variant="outline" disabled={!page} onClick={() => onPage(page - 1)}><BackIcon41 data-icon="inline-start" aria-hidden="true"/>{copy.previous}</Button>
        <Button size="sm" variant="outline" disabled={(page + 1) * pageSize >= count} onClick={() => onPage(page + 1)}>{copy.next}<NextIcon41 data-icon="inline-end" aria-hidden="true"/></Button></div></div>}
  </div>;
}
