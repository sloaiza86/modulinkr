import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { Check, Paperclip, FileText, ArrowLeft as BackIcon41 } from 'lucide-react';
import { useLayoutEffect } from 'react';
import { LirkiMark } from "@/interface/controls/components/lirki-mark.jsx";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/interface/controls/components/ui/dialog.jsx";
import { Button } from "@/components/ui/button.tsx";
import { Field, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Alert, AlertDescription } from "@/components/ui/alert.tsx";
import { Spinner } from "@/components/ui/spinner";
import { GatewayRequestError, gatewayPost, gatewayRequest } from '@/lib/workspace-api';
import { activeLocale } from '@/lib/locale';
import interfaceText from '@/locales/interface.catalog';
import { fileData } from '@/review/modbus-assistant-model';
import { AssistantProvider } from "@/interface/controls/review/assistant-provider.jsx";
import { NodeConfigurationSteps } from "@/interface/controls/review/node-configuration-steps.jsx";
import { CatalogTable } from "@/interface/controls/review/modbus-catalog-table.jsx";
import { activityText, endpoint, issueText, matches, operationCount, pageSize } from "@/review/modbus-catalog";
import { format, message, providerName } from "@/review/modbus-assistant-model";
import base from "@/review/modbus-assistant.catalog";
import copy from "@/review/modbus-catalog.catalog";
const starts = new Map();
const running = (state) => !!state && (state.status === 'queued' || state.status === 'running');
function CatalogActivity({ session }) {
    const [now, setNow] = useState(() => Date.now());
    useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(timer); }, []);
    const elapsed = Math.max(0, Math.floor(now / 1000 - (session?.started ?? now / 1000)));
    const duration = Math.floor(elapsed / 60) + ':' + String(elapsed % 60).padStart(2, '0');
    const activity = session?.activity;
    const completed = (session?.milestones ?? []).map(({ code, domain }) => {
        if (session.is_review && (code === 'sending_name' || code === 'sending_pdf')) return copy.milestones.review;
        if (code === 'opening') return domain ? format(copy.milestones.opening, { domain }) : null;
        return copy.milestones[code];
    }).filter(Boolean);
    return <section className="lk40-activity" aria-label={copy.activity}>
    <header>
      <h3>{copy.activity}</h3>
      <time aria-label={copy.elapsed} dateTime={'PT' + elapsed + 'S'}>{duration}</time>
    </header>
    <ol>
      {completed.map((step, index) => <li key={index}><Check aria-hidden="true"/><span>{step}</span></li>)}
      <li aria-current="step">
        <LirkiMark active variant="modbus" className="lk40-working"/>
        <div role="status" aria-atomic="true">
          <p>{activityText(session)}</p>
          {activity?.code === 'receiving' && <p>{format(copy.received, activity.details)}</p>}
        </div>
      </li>
    </ol>
  </section>;
}
export function ModbusAssistant({ context, deviceName, nodeName, storageKey, originButton, onClose, onApply }) {
    const id = useId(), key = storageKey + '.v3', pick = key + '.selected';
    const mounted = useRef(true);
    const [provider, setProvider] = useState(null), [settings, setSettings] = useState(false);
    const [model, setModel] = useState(''), [file, setFile] = useState(null);
    const [starting, setStarting] = useState(false), [loaded, setLoaded] = useState(false), [session, setSession] = useState(null);
    const [catalog, setCatalog] = useState(null), [chosen, setChosen] = useState([]);
    const [list, setList] = useState('read'), [query, setQuery] = useState(''), [page, setPage] = useState(0), [review, setReview] = useState(false);
    const [checked, setChecked] = useState(null);
    const [requestingReview, setRequestingReview] = useState(false);
    const [error, setError] = useState(''), [retry, setRetry] = useState(0);
    const sid = session?.id, status = session?.status, revision = session?.revision, isReview = !!session?.is_review;
    const inFlight = running(session);
    const failed = status === 'failed' || status === 'cancelled';
    const awaitingResult = isReview && status === 'ready' && catalog?.revision !== revision;
    const analyzing = starting || inFlight || awaitingResult || (failed && !isReview);
    const current = analyzing ? 1 : catalog ? (review ? 3 : 2) : sid ? 1 : 0;
    useEffect(() => {
        mounted.current = true;
        const ctl = new AbortController();
        async function restore() {
            const remembered = sessionStorage.getItem(key);
            try {
                const task = starts.get(key);
                let saved = null;
                if (task || remembered) {
                    try {
                        saved = task ? await task : await gatewayRequest(endpoint(remembered), { signal: ctl.signal });
                    }
                    catch (cause) {
                        if (!(cause instanceof GatewayRequestError && [404, 410].includes(cause.status)))
                            throw cause;
                        sessionStorage.removeItem(key);
                        sessionStorage.removeItem(pick);
                    }
                }
                if (ctl.signal.aborted)
                    return;
                if (saved && saved.device_key === context.device_key && saved.draft_id === context.draft_id) {
                    setSession(saved);
                    try {
                        const ids = JSON.parse(sessionStorage.getItem(pick) || '[]');
                        if (Array.isArray(ids))
                            setChosen(ids.filter((v) => typeof v === 'string'));
                    }
                    catch {
                        sessionStorage.removeItem(pick);
                    }
                }
                const state = await gatewayRequest('/api/ai/status', { signal: ctl.signal });
                if (!ctl.signal.aborted)
                    setProvider(state);
            }
            catch (cause) {
                if (!ctl.signal.aborted)
                    setError(message(cause));
            }
            finally {
                if (!ctl.signal.aborted)
                    setLoaded(true);
            }
        }
        void restore();
        return () => { mounted.current = false; ctl.abort(); };
    }, [key, pick, context.device_key, context.draft_id, retry]);
    useEffect(() => {
        if (!sid || !inFlight)
            return;
        const ctl = new AbortController();
        let timer = 0;
        async function poll() {
            try {
                const latest = await gatewayRequest(endpoint(sid), { signal: AbortSignal.any([ctl.signal, AbortSignal.timeout(20000)]) });
                if (ctl.signal.aborted)
                    return;
                setError('');
                setSession(latest);
                if (running(latest))
                    timer = window.setTimeout(poll, 750);
            }
            catch (cause) {
                if (!ctl.signal.aborted) {
                    setError(message(cause));
                    timer = window.setTimeout(poll, 3000);
                }
            }
        }
        timer = window.setTimeout(poll, 300);
        return () => { ctl.abort(); clearTimeout(timer); };
    }, [sid, inFlight]);
    useEffect(() => {
        if (!sid || (status !== 'ready' && !(isReview && failed)))
            return;
        const ctl = new AbortController();
        gatewayRequest(endpoint(sid) + '/result', { signal: ctl.signal }).then(result => {
            if (!ctl.signal.aborted) {
                setCatalog(result);
                setError('');
                const initial = result.entries.some(r => r.kind === 'read') ? 'read' : result.entries.length ? 'write' : result.pending.length ? 'pending' : 'read';
                setList(previous => isReview && (previous !== 'pending' || result.pending.length > 0) ? previous : initial);
            }
        }).catch(cause => { if (!ctl.signal.aborted)
            setError(message(cause)); });
        return () => ctl.abort();
    }, [sid, status, revision, isReview, failed, retry]);
    const rows = useMemo(() => !catalog ? [] : list === 'pending' ? catalog.pending.filter(x => matches(x, query)) :
        catalog.entries.filter(x => x.kind === list && matches(x, query)), [catalog, list, query]);
    const currentPage = Math.min(page, Math.max(0, Math.ceil(rows.length / pageSize) - 1));
    const visible = useMemo(() => rows.slice(currentPage * pageSize, (currentPage + 1) * pageSize), [rows, currentPage]);
    const inspected = useMemo(() => visible.flatMap(r => 'key' in r ? [r.key] : []), [visible]);
    const token = JSON.stringify([sid, catalog?.revision, chosen, inspected, context.revision]);
    const selection = checked?.token === token ? checked.response : null;
    useEffect(() => {
        if (!sid || !catalog || inFlight || revision !== catalog.revision)
            return;
        const ctl = new AbortController();
        gatewayPost(endpoint(sid) + '/preview', { draft: context, selected: chosen, inspect: inspected, catalog_revision: catalog.revision }, {}, ctl.signal)
            .then(response => { if (!ctl.signal.aborted) {
            setChecked({ token, response });
            setError('');
        } })
            .catch(cause => { if (!ctl.signal.aborted)
            setError(message(cause)); });
        return () => ctl.abort();
    }, [sid, catalog, context, chosen, inspected, token, retry, inFlight, revision]);
    async function start(e) {
        e.preventDefault();
        if ((!file && !model.trim()) || !provider?.available || starting || starts.has(key))
            return;
        if (file && file.size > 10 * 1024 * 1024) {
            setError(base.errors.document_too_large);
            return;
        }
        setStarting(true);
        setError('');
        const begin = async () => {
            const state = await gatewayPost('/api/ai/catalogs', { draft_id: context.draft_id, device_key: context.device_key,
                locale: activeLocale, model: model.trim(), ...(file ? { filename: file.name, pdf: await fileData(file) } : {}) });
            sessionStorage.removeItem(pick);
            sessionStorage.setItem(key, state.id);
            return state;
        };
        const task = begin();
        starts.set(key, task);
        try {
            const state = await task;
            if (mounted.current)
                setSession(state);
        }
        catch (cause) {
            if (mounted.current)
                setError(message(cause));
        }
        finally {
            starts.delete(key);
            if (mounted.current)
                setStarting(false);
        }
    }
    async function requestReview(instruction) {
        if (!sid || !catalog || inFlight || requestingReview || starts.has(key) || revision !== catalog.revision)
            throw new Error('session_changed');
        setRequestingReview(true);
        setError('');
        const task = gatewayPost(endpoint(sid) + '/review', { instruction, revision, locale: activeLocale });
        starts.set(key, task);
        try {
            const state = await task;
            if (mounted.current) {
                setChecked(null);
                setSession(state);
            }
        }
        catch (cause) {
            if (mounted.current && cause instanceof GatewayRequestError && cause.message === 'session_changed')
                setRetry(v => v + 1);
            throw cause;
        }
        finally {
            starts.delete(key);
            if (mounted.current)
                setRequestingReview(false);
        }
    }
    function release() {
        sessionStorage.removeItem(key);
        sessionStorage.removeItem(pick);
        if (session && !running(session))
            void gatewayPost(endpoint(session.id) + '/discard', { revision: session.revision }).catch(() => { });
    }
    function restart() {
        release();
        setReview(false);
        setCatalog(null);
        setSession(null);
        setChosen([]);
        setChecked(null);
        setQuery('');
        setPage(0);
        setError('');
    }
    function toggle(id) {
        const next = chosen.includes(id) ? chosen.filter(k => k !== id) : [...chosen, id];
        sessionStorage.setItem(pick, JSON.stringify(next));
        setChosen(next);
    }
    const preview = selection?.preview;
    const valid = !requestingReview && !inFlight && catalog?.revision === revision && !!preview && preview.additions.length > 0 && !preview.issues.length && !preview.conflicts.length && !preview.skipped_existing.length;
    function apply() {
        if (!selection || !valid)
            return;
        if (!onApply(selection.preview, selection.descriptions)) {
            setReview(false);
            setError(issueText('device_changed'));
            return;
        }
        release();
        onClose();
    }
    const alert = error || (failed ? issueText(session?.error || 'analysis_failed') : '');
    const selectedReads = chosen.filter(k => k.startsWith('read-')).length, selectedWrites = chosen.length - selectedReads;
    const readsInDraft = context.devices.reduce((sum, d) => sum + d.reads.length, 0);
    const writesInDraft = context.devices.reduce((sum, d) => sum + d.writes.length, 0);
    const target = context.devices.find(d => d.key === context.device_key);
    const remaining = { reads: Math.max(0, 8 - readsInDraft - selectedReads),
        writes: Math.max(0, Math.min(4 - (target?.writes.length ?? 0), 16 - writesInDraft) - selectedWrites) };
    const pane = useRef(null);
    useLayoutEffect(() => {
        if (pane.current)
            pane.current.scrollTop = 0;
    }, [current]);
    const destination = nodeName ? format(base.destination, { node: nodeName, device: deviceName }) : deviceName;
    const headers = list === 'pending' ? [copy.operation, copy.missing, copy.evidence]
        : [copy.include, copy.operation, copy.register, copy.format, ...(list === 'write' ? [copy.control] : []), copy.evidence];
    const labels = Object.fromEntries(headers.map((h, i) => ['--lk40-label' + (i + 1), JSON.stringify(h)]));
    return <Dialog open onOpenChange={v => { if (!v)
        onClose(); }}>
    <DialogContent finalFocus={() => originButton?.isConnected ? originButton : false} className="lk40" data-stage={current} renderNestedOverlay overlayClassName="lk40-overlay">
      <aside className="lk40-guide">
        <DialogHeader>
          <DialogTitle><LirkiMark variant="modbus"/><span>{base.title}</span></DialogTitle>
          <DialogDescription>
            <span className="lk40-small">{destination}</span>
            <span className="lk40-wide">{nodeName && <span>{nodeName}</span>}<span>{deviceName}</span></span>
          </DialogDescription>
        </DialogHeader>
        <NodeConfigurationSteps labels={copy.steps} label={copy.process} current={current}/>
      </aside>
      <div className="lk40-pane" ref={pane}>
        <div className="lk40-work" key={current}>
        {alert && <Alert variant="destructive" className="mb-3"><AlertDescription role="alert">{alert}</AlertDescription></Alert>}
        {current === 0 && (!loaded ? <Spinner aria-label={copy.load}/> : provider?.available ? <form id={id} className="lk40-form" onSubmit={start}>
          <h3>{copy.input}</h3>
          <Field><FieldLabel htmlFor={id + '-model'}>{copy.model}</FieldLabel><Input id={id + '-model'} maxLength={160} value={model} onChange={e => setModel(e.target.value)}/></Field>
          <Field><FieldLabel htmlFor={id + '-attach'}>{copy.pdf}</FieldLabel><Button variant="outline" type="button" className="lk40-file" id={id + '-attach'} onClick={() => document.getElementById(id + "-pdf")?.click()}>{file ? <FileText aria-hidden/> : <Paperclip aria-hidden/>}<span>{file?.name || interfaceText.nodeTransfer.attach}</span></Button><Input hidden id={id + "-pdf"} type="file" accept=".pdf,application/pdf" onChange={e => setFile(e.target.files?.[0] ?? null)}/></Field>
          <p className="lk40-disclosure">{format(file ? base.disclosure : base.modelDisclosure, { provider: providerName(provider.provider) })}</p>
        </form> : provider && <Alert><AlertDescription>{base.unconfigured}</AlertDescription></Alert>)}
        {current === 0 && settings && <AssistantProvider onSaved={s => { setProvider(s); setSettings(false); }}/>}
        {current === 1 && !failed && <>
          <CatalogActivity session={session}/>
          {(model.trim() || file?.name) && <p className="lk40-origin">{[model.trim(), file?.name].filter(Boolean).join(' · ')}</p>}
        </>}
        {current === 2 && catalog && <section className="lk40-select" data-list={list} style={labels}>
          <div className="lk40-summary">
            <h3>{catalog.device.model}</h3>
            {catalog.device.variant && <p>{catalog.device.variant}</p>}
          </div>
          <CatalogTable catalog={catalog} disclosure={provider && format(base.reviewDisclosure, { provider: providerName(provider.provider) })} list={list} query={query} page={currentPage} count={rows.length} chosen={chosen} selection={selection} sendingReview={requestingReview} reviewFailed={isReview && failed} onRequestReview={requestReview} visible={visible.map(row => 'key' in row && row.description === row.name ? { ...row, description: '' } : row)} remaining={remaining} onToggle={toggle} onList={v => { setList(v); setPage(0); }} onQuery={v => { setQuery(v); setPage(0); }} onPage={setPage}/>
        </section>}
        {current === 3 && preview && <div className="lk40-review"><h3>{copy.review}</h3>
          {context.devices.map(d => {
                const added = d.key === context.device_key ? preview.additions : [];
                return <section key={d.key} className="lk40-device">
              <h4>{d.name}<span>{format(copy.slave, { value: d.slave_id })}</span></h4>
              <p>{copy.existing} · {operationCount('read', d.reads.length)} · {operationCount('write', d.writes.length)}</p>
              {!!added.length && <div className="lk40-additions"><h5>{copy.new}</h5>
                <ul>{added.map(a => <li key={a.candidate_id}><Check aria-hidden/>
                  <strong>{String(a.operation.name)}</strong><span>{copy[a.kind]} · {format(copy.pdu, { value: String(a.operation.address) })}</span>
                </li>)}</ul>
              </div>}
            </section>;
            })}
          {preview.warnings.map(w => <p className="text-xs text-muted-foreground" key={w}>{issueText(w)}</p>)}
        </div>}
        {preview && !!preview.issues.length && <p role="alert">{preview.issues.map(issueText).join(' ')}</p>}
      </div>
      </div>
      <DialogFooter className="lk40-foot">
        {current === 0 && provider?.available && <Button form={id} type="submit" disabled={!file && !model.trim()}>{copy.analyze}</Button>}
        {current === 0 && provider && !provider.available && !settings && <Button onClick={() => setSettings(true)}>{base.configure}</Button>}
        {((failed && !isReview) || (current === 2 && catalog && !inFlight && !catalog.entries.some(r => !r.issue))) && <Button variant="outline" onClick={restart}>{copy.tryAgain}</Button>}
        {error && !failed && <Button variant="outline" onClick={() => { setError(''); setRetry(v => v + 1); }}>{copy.retry}</Button>}
        {current === 2 && <><span className="lk40-chosen" aria-live="polite">{format(copy.selected, { reads: operationCount('read', selectedReads), writes: operationCount('write', selectedWrites) })}</span>
          <Button disabled={!valid} onClick={() => setReview(true)}>{copy.review}</Button></>}
        {current === 3 && <><Button variant="outline" onClick={() => setReview(false)}><BackIcon41 data-icon="inline-start" aria-hidden="true"/>{copy.back}</Button>
          <Button disabled={!valid} onClick={apply}>{copy.apply}</Button></>}
      </DialogFooter>
    </DialogContent>
  </Dialog>;
}
