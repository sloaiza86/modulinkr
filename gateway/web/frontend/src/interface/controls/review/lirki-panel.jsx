import { useChatViewport } from '@/interface/chat-context';
import { LoadingPanel } from '@/components/ui/workspace-loading';
import interfaceText from '@/locales/interface.catalog';
import { identityCsrf, accessSession } from '@/lib/login-api';
import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ArrowLeft, BookOpen, ChartLine, History, MessageSquare, Plus, Radio, Send, SlidersHorizontal, SquarePen, Thermometer, TriangleAlert, X } from 'lucide-react';
import { LirkiMark } from "@/interface/controls/components/lirki-mark.jsx";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardFooter } from "@/components/ui/card.tsx";
import { Dialog, DialogContent, DialogTitle } from "@/interface/controls/components/ui/dialog.jsx";
import { Input } from "@/components/ui/input.tsx";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip.tsx";
import { gatewayPost, gatewayRequest } from '@/lib/workspace-api';
import { activeLocale } from "@/lib/locale.ts";
import messages from "@/locales/messages.catalog";
import { ReviewSearch } from "@/review/review-search.tsx";
import { format, providerName } from "@/review/modbus-assistant-model";
import assistant from "@/review/modbus-assistant.catalog";
import t from "@/review/lirki.catalog.ts";
import { chosenNode, clock, comparison, deadlinePassed, groupDate, reviewDeadline, time } from "@/review/lirki-model";
import { Line, Result } from "@/interface/controls/review/lirki-answers.jsx";
import { Confirmation, TaskForm } from "@/interface/controls/review/lirki-proposal.jsx";
import { Disclosure } from "@/interface/controls/review/lirki-results.jsx";
const Equipment = lazy(() => import("@/interface/controls/review/lirki-equipment.jsx"));
const endpoint = '/api/ai/chat';
function errorMessage(error) {
    const code = error instanceof Error ? error.message : '';
    if (Object.hasOwn(t.tasks.errors, code))
        return t.tasks.errors[code];
    if (Object.hasOwn(t.errors, code))
        return t.errors[code];
    if (Object.hasOwn(assistant.errors, code))
        return assistant.errors[code];
    return t.errors.chat_failed;
}
function suggestions(home, screen, title) {
    const { reading, pair, action } = home.suggestions;
    const options = [];
    if (screen !== 'overview' || !home.readings)
        options.push([BookOpen, format(t.context, { title })]);
    if (reading)
        options.push([Thermometer, format(t.read, { name: reading.name, node: reading.node }),
            format(t.readShort, { name: reading.name })]);
    if (pair.length === 2)
        options.push([ChartLine, format(t.compare, { name: pair[0].name, first: pair[0].node, second: pair[1].node }),
            format(t.compareShort, { name: pair[0].name })]);
    if (action)
        options.push([SlidersHorizontal, format(t.write, { name: action.name, node: action.node }),
            format(t.writeShort, { name: action.name })]);
    if (home.admin && screen === 'settings')
        options.unshift([TriangleAlert, t.alarmQuestion]);
    if (home.can_configure_nodes)
        options.push([BookOpen, t.addDevice]);
    if (home.readings)
        options.push([Radio, t.checkGateway]);
    if (home.can_configure_nodes)
        options.push([BookOpen, t.setupNode]);
    if (home.readings)
        options.push([BookOpen, t.readHistory], [BookOpen, t.checkLinks]);
    return [...options.slice(0, 4), ...(home.can_configure_nodes ? [[SlidersHorizontal, interfaceText.chat.nodeQuestion, interfaceText.chat.nodeLabel]] : []), ...(home.admin ? [[History, interfaceText.chat.restoreQuestion, interfaceText.chat.restoreLabel]] : [])];
}
function IconButton({ title, icon: Icon, action, disabled }) {
    return <Tooltip><TooltipTrigger render={<Button type="button" className="max-md:size-11" size="icon-sm" variant="ghost" aria-label={title} onClick={action} disabled={disabled}/>}><Icon aria-hidden/></TooltipTrigger>
    <TooltipContent>{title}</TooltipContent></Tooltip>;
}
function Recent({ items, select, grouped = false }) {
    const groups = new Map();
    for (const row of items) {
        const date = grouped ? groupDate(row.updated) : '';
        if (!groups.has(date))
            groups.set(date, []);
        groups.get(date)?.push(row);
    }
    return <div className="flex flex-col gap-6">{Array.from(groups).map(([label, rows]) => <section key={label}>
      {label && <h3 className="text-base font-medium">{label}</h3>}
      <div className="divide-y">{rows.map(row => <Line key={row.id} icon={MessageSquare} title={row.title} detail={grouped ? clock(row.updated) : time(row.updated)} click={() => select(row.id)}/>)}</div>
    </section>)}</div>;
}
function UserMessage({ text }) {
    return <div className="userMessage47"><strong className="font-medium">{t.you}</strong><p>{text}</p></div>;
}
export default function LirkiPanel({ open, close, top, mobile, dock, title, screen, page, activeField, chapter, navigate }) {
    const [home, setHome] = useState();
    const [chat, setChat] = useState();
    const [history, setHistory] = useState(false);
    const [search, setSearch] = useState('');
    const [question, setQuestion] = useState('');
    const [error, setError] = useState('');
    const [waiting, setWaiting] = useState('');
    const [sending, setSending] = useState(false);
    const [confirmation, setConfirmation] = useState();
    const [equipmentBusy, setEquipmentBusy] = useState(false);
    const [disclosure, setDisclosure] = useState();
    const [loading, setLoading] = useState(false);
    const input = useRef(null);
    const composing = useRef(false);
    const area = useChatViewport(open && mobile);
    const scroller = useRef(null);
    const busy = useRef(false);
    const mounted = useRef(open);
    const node = chosenNode();
    const pending = chat?.turns.some(turn => ['sent', 'waiting'].includes(turn.answer.kind));
    const disabled = Boolean(waiting || sending || loading || confirmation);
    const provider = home?.provider;
    const available = !!provider?.available;
    const fetchHome = useCallback(async (signal) => {
        try {
            const result = await gatewayRequest(endpoint + '?node=' + node, { signal });
            if (!signal?.aborted)
                setHome(result);
        }
        catch (reason) {
            if (!signal?.aborted)
                setError(errorMessage(reason));
        }
    }, [node]);
    useEffect(() => {
        mounted.current = open;
        if (!open)
            return;
        const controller = new AbortController();
        const timer = window.setTimeout(() => void fetchHome(controller.signal), 0);
        const update = () => { void fetchHome(controller.signal); };
        window.addEventListener('focus', update);
        window.addEventListener('modulinkr:ai-changed', update);
        return () => {
            controller.abort();
            window.clearTimeout(timer);
            mounted.current = false;
            window.removeEventListener('focus', update);
            window.removeEventListener('modulinkr:ai-changed', update);
        };
    }, [fetchHome, open, screen]);
    useEffect(() => {
        if (!open || history || busy.current)
            return;
        const frame = requestAnimationFrame(() => {
            if (matchMedia('(min-width:680px) and (pointer:fine)').matches)
                input.current?.focus({ preventScroll: true });
        });
        return () => cancelAnimationFrame(frame);
    }, [open, history]);
    useLayoutEffect(() => {
        const box = scroller.current;
        if (!box || !open)
            return;
        const step = box.querySelector('[data-lirki-step]');
        if (step && !error) {
            const position = step.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop;
            box.scrollTop = Math.max(0, position - 48);
            if (!sending && !step.hasAttribute('data-lirki-confirm')) {
                const first = mobile ? step : step.querySelector('select:enabled,input:enabled:not([type=hidden]),button:enabled');
                first?.focus({ preventScroll: true });
            }
        }
        else
            box.scrollTop = history ? 0 : box.scrollHeight;
    }, [history, chat?.id, chat?.revision, waiting, sending, open, error, mobile, confirmation]);
    useEffect(() => {
        if (!confirmation || !open || sending || !confirmation.confirmation)
            return;
        const timer = window.setTimeout(() => {
            if (busy.current)
                return;
            setError(t.tasks.state.expired);
            setConfirmation(undefined);
            if (!mobile)
                input.current?.focus({ preventScroll: true });
        }, Math.max(0, confirmation.deadline - Date.now()));
        return () => window.clearTimeout(timer);
    }, [confirmation, open, sending, mobile]);
    useEffect(() => {
        if (!open || history || !chat?.id || !pending || disabled)
            return;
        const abort = new AbortController();
        let timer;
        const poll = async () => {
            try {
                const updated = await gatewayRequest(endpoint + '/' + chat.id, { signal: abort.signal });
                if (!abort.signal.aborted)
                    setChat(updated);
            }
            catch (reason) {
                if (!abort.signal.aborted)
                    setError(errorMessage(reason));
            }
            if (!abort.signal.aborted)
                timer = window.setTimeout(poll, 1800);
        };
        timer = window.setTimeout(poll, 1200);
        return () => { abort.abort(); window.clearTimeout(timer); };
    }, [open, history, chat?.id, pending, disabled]);
    function showHistory(value) { setDisclosure(undefined); setSearch(''); setHistory(value); setError(''); }
    function newChat() {
        if (busy.current)
            return;
        showHistory(false);
        setChat(undefined);
        setQuestion('');
        requestAnimationFrame(() => input.current?.focus());
    }
    async function selectChat(id) {
        if (busy.current)
            return;
        busy.current = true;
        setLoading(true);
        setError('');
        try {
            const thread = await gatewayRequest(endpoint + '/' + id);
            setChat(thread);
            setQuestion('');
            showHistory(false);
        }
        catch (reason) {
            setError(errorMessage(reason));
        }
        finally {
            busy.current = false;
            setLoading(false);
        }
    }
    async function send(text, { choice, more = false, suggested = false } = {}) {
        const value = text.trim();
        if (!value || disabled || busy.current || (!available && choice === undefined && !more))
            return;
        busy.current = true;
        setWaiting(value);
        setError('');
        setDisclosure(undefined);
        const fromInput = !suggested && choice === undefined && !more;
        if (fromInput)
            setQuestion('');
        try {
            const result = await gatewayPost(endpoint + '/ask', {
                question: value, chat: chat?.id, revision: chat?.revision ?? 0, choice, locale: activeLocale, node,
                timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', chapter, screen: page, field: activeField(), more,
            }, {}, AbortSignal.timeout(115000));
            setChat({ id: result.id, revision: result.revision, turns: [...(chat?.turns ?? []), result.turn].slice(-80) });
            setStep(result);
            const graph = comparison(result.turn.answer);
            if (mounted.current && result.turn.answer.graph && graph)
                navigate(graph);
            void fetchHome();
        }
        catch (reason) {
            if (fromInput)
                setQuestion(draft => draft || text);
            setError(errorMessage(reason));
        }
        finally {
            busy.current = false;
            setWaiting('');
        }
    }
    function setStep(result, backupAccess) {
        if (result && (result.form || result.confirmation) && mounted.current) {
            setConfirmation({ ...result, backupAccess, deadline: reviewDeadline(result.expires_in ?? 1800) });
        }
        else {
            setConfirmation(undefined);
            if (confirmation && !mobile)
                requestAnimationFrame(() => input.current?.focus({ preventScroll: true }));
        }
    }
    async function prepare(values, backupAccess) {
        if (busy.current || !confirmation?.form)
            return;
        const { id, revision } = confirmation;
        busy.current = true;
        setSending(true);
        setError('');
        try {
            if (!identityCsrf())
                await accessSession();
            const result = await gatewayPost(endpoint + '/prepare', {
                chat: id, revision, values, backup_access: backupAccess, cancel: values === undefined,
            }, { 'X-Modulinkr-CSRF': identityCsrf() }, AbortSignal.timeout(60000));
            setChat(current => current && { ...current, revision: result.revision, turns: current.turns.map(row => row.revision === revision ? result.turn : row) });
            setStep(result, backupAccess);
        }
        catch (reason) {
            const code = reason instanceof Error ? reason.message : '';
            if (!values || ['chat_changed', 'chat_expired', 'chat_forbidden'].includes(code))
                setStep();
            setError(errorMessage(reason));
        }
        finally {
            busy.current = false;
            setSending(false);
        }
    }
    async function decide(apply, credentials = {}) {
        if (busy.current || !confirmation?.confirmation)
            return;
        if (apply && deadlinePassed(confirmation.deadline)) {
            setError(t.tasks.state.expired);
            setStep();
            return;
        }
        busy.current = true;
        setSending(true);
        setError('');
        const { id, revision } = confirmation;
        const action = confirmation.turn.answer.kind === 'review';
        let resume;
        try {
            if (!identityCsrf())
                await accessSession();
            const params = { chat: id, revision, confirmation: confirmation.confirmation, decision: apply ? 'apply' : 'cancel' };
            if (apply && confirmation.backupAccess)
                credentials = { ...credentials, access_id: confirmation.backupAccess };
            const headers = { 'X-Modulinkr-Command': '1', 'X-Modulinkr-CSRF': identityCsrf() };
            const result = action
                ? await gatewayPost(endpoint + '/execute', { ...params, credentials }, headers, AbortSignal.timeout(240000))
                : { turn: await gatewayPost(endpoint + '/decision', params, headers) };
            if ('id' in result)
                resume = result;
            setChat(current => current && { ...current, revision: result.turn.revision,
                turns: current.turns.map(row => row.revision === revision ? result.turn : row) });
            if (mounted.current && 'disclosure' in result && result.disclosure)
                setDisclosure({ revision, credentials: result.disclosure });
        }
        catch (reason) {
            const code = reason instanceof Error ? reason.message : '';
            setError(!apply || ['chat_expired', 'chat_forbidden', 'chat_changed', 'invalid_input'].includes(code) ?
                errorMessage(reason) : action ? t.tasks.state.uncertain : messages.liveControls.ambiguous);
            try {
                setChat(await gatewayRequest(endpoint + '/' + id));
            }
            catch { /* Se conserva la conversación visible. */ }
        }
        finally {
            busy.current = false;
            setSending(false);
            setStep(resume);
        }
    }
    function markConfirmed() {
        if (!confirmation)
            return;
        const { revision } = confirmation;
        setChat(current => current && { ...current, turns: current.turns.map(turn => turn.revision === revision ?
                { ...turn, answer: { ...turn.answer, kind: 'native' } } : turn) });
    }
    function cancelStep() {
        if (busy.current || !confirmation || equipmentBusy)
            return;
        if (confirmation.confirmation)
            void decide(false);
        else if (chat?.turns.some(turn => turn.revision === confirmation.revision && turn.answer.kind === 'native'))
            setStep();
        else
            void prepare();
    }
    function dismiss() {
        if (equipmentBusy)
            return;
        if (confirmation) {
            cancelStep();
            setConfirmation(undefined);
        }
        setDisclosure(undefined);
        close();
    }
    if (!open)
        return null;
    const rows = home?.history ?? [];
    const filtered = rows.filter(row => row.title.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));
    const body = <Card onKeyDown={event => {
            if (event.key === 'Escape' && confirmation && !event.defaultPrevented && event.currentTarget.contains(event.target) && !event.target.closest('[aria-expanded=true]')) {
                event.preventDefault();
                event.stopPropagation();
                cancelStep();
            }
        }} data-lirki-chat="" className="thread47 lirki-chat h-full min-h-0 w-full min-w-0 gap-0 py-0 max-md:rounded-none max-md:ring-0">
    <div className="chatHead47">
      <div className="min-w-0">
        <h2 className="flex items-center gap-2 text-base font-semibold leading-6"><LirkiMark className="size-6"/>{history ? t.history : t.name}</h2>
        <p className="mt-1 text-sm text-muted-foreground">{title}</p>
      </div>
      <div className="-mt-1 -mr-1 flex shrink-0">
        {history ? <IconButton title={t.back} icon={ArrowLeft} action={() => showHistory(false)}/>
            : <><IconButton icon={History} title={t.history} disabled={disabled} action={() => showHistory(true)}/>
            <IconButton icon={SquarePen} title={t.newChat} disabled={disabled} action={newChat}/></>}
        <IconButton icon={X} title={messages.common.close} action={dismiss} disabled={sending || equipmentBusy}/>
      </div>
    </div>
    {history && <div className="px-4 pt-4"><ReviewSearch id="lirki-history" label={t.search} value={search} onValueChange={setSearch}/></div>}
    <div data-chat-body47="" ref={scroller} className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">
      {history ? filtered.length ? <Recent items={filtered} select={selectChat} grouped/> : <p className="text-muted-foreground">{t.empty}</p>
            : !chat && !waiting && home ? <>
          <section className="prompts47">
            <h3 className="mb-1 text-base font-medium">{t.suggestions}</h3>
            <div className="divide-y">{suggestions(home, screen, title).map(([icon, text, label]) => <Line key={text} icon={icon} title={label ?? text} disabled={disabled || !available} click={() => void send(text, { suggested: true })}/>)}</div>
          </section>
          {!!rows.length && <section className="mt-6">
            <div className="flex items-center justify-between gap-2"><h3 className="text-base font-medium">{t.recent}</h3>
              <Button variant="ghost" size="sm" className="-mr-2" onClick={() => showHistory(true)}>{t.view}</Button></div>
            <Recent items={rows.slice(0, 2)} select={selectChat}/>
          </section>}
        </> : <div role="log" aria-label={t.name} className="flex flex-col gap-5">
          {chat?.turns.map(turn => <div key={turn.revision} className="flex flex-col gap-4">
            <UserMessage text={turn.question}/>
            <div className="flex flex-col gap-2">
              <strong className="botMessage47"><LirkiMark className="size-5"/>{t.name}</strong>
              {turn.prerequisite && <p role="status">{turn.prerequisite === 'mail_settings' ? t.tasks.ui.mailSaved :
                            turn.prerequisite === 'update_prepare' ? t.tasks.ui.packageReady : t.tasks.ui.serviceEnabled}</p>}
              {turn.answer.resume_failed && <p role="alert">{t.tasks.ui.resumeFailed}</p>}
              {confirmation && turn.revision === confirmation.revision ? confirmation.confirmation
                        ? <Confirmation answer={turn.answer} busy={sending} decide={decide} deadline={confirmation.deadline}/>
                        : confirmation.form?.fields && confirmation.form.fields[0]?.type !== 'ssh' ? <TaskForm answer={turn.answer} fields={confirmation.form.fields} busy={sending} finish={prepare}/>
                            : confirmation.form && <Suspense fallback={<LoadingPanel label={messages.common.loading} />}>
                    <Equipment navigate={navigate} live={confirmation.form} answer={confirmation.turn.answer} chat={chat.id} revision={turn.revision} onBusy={setEquipmentBusy} onConfirmed={markConfirmed} finish={cancelStep} sending={sending} authorizeBackup={(host, access) => void prepare({ host }, access)}/>
                  </Suspense>
                        : <Result answer={turn.answer} navigate={navigate} select={turn.revision === chat.revision && !disabled ? (index, label) => void send(label, { choice: index }) : undefined}/>}
              {disclosure?.revision === turn.revision && <Disclosure credentials={disclosure.credentials}/>}
              {turn.answer.more && turn.revision === chat.revision && <Button variant="outline" className="self-start" disabled={disabled} onClick={() => void send(t.tasks.ui.more, { more: true })}>{t.tasks.ui.more}</Button>}
            </div>
          </div>)}
          {waiting && <UserMessage text={waiting}/>}
          {(waiting || sending) && <div role="status" className="flex items-center gap-2 font-medium">
            <LirkiMark active className="size-5"/>{sending ? t.checking : t.busy}</div>}
        </div>}
      {(loading || (!home && !error)) && <LoadingPanel label={messages.common.loading} />}
      {error && <p role="alert" className="mt-3 text-destructive">{error}</p>}
    </div>
    {!confirmation && <CardFooter className="block border-t bg-muted/30 p-4">
      {history ? <Button className="-ml-2" variant="ghost" disabled={disabled} onClick={newChat}><Plus />{t.newChat}</Button>
                : home && !available ? <div className="flex flex-col items-start gap-2"><p>{assistant.errors.provider_unavailable}</p>
          <Button size="sm" variant="outline" onClick={() => navigate({ type: 'provider' })}>{assistant.configure}</Button></div>
                    : <form onSubmit={event => {
                        event.preventDefault();
                        if (!composing.current && input.current) void send(input.current.value);
                    }}>
          {provider && (!chat || question) && <p className="mb-2 text-xs text-muted-foreground">
            {format(t.recipient, { provider: providerName(provider.provider) })}
          </p>}
          <div className="flex items-center gap-2">
            <Input ref={input} value={question} onChange={event => setQuestion(event.target.value)}
              onCompositionStart={() => { composing.current = true; }}
              onCompositionEnd={() => { composing.current = false; }}
              onBlur={() => { composing.current = false; }}
              onKeyDown={event => {
                  if (event.key === 'Enter' && (event.repeat || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229))
                      event.preventDefault();
              }}
              autoComplete="off" aria-label={t.ask} placeholder={t.placeholder} maxLength={700}
              readOnly={loading || sending} className="min-w-0 bg-background"/>
            <Button type="submit" className="max-md:size-11" size="icon" aria-label={t.send}
              onMouseDown={event => {
                  if (document.activeElement === input.current) event.preventDefault();
              }}
              disabled={!available || !question.trim() || disabled}><Send /></Button>
          </div>
        </form>}
    </CardFooter>}
  </Card>;
    if (dock)
        return <aside aria-label={t.name} className="fixed right-6 bottom-6 z-20 w-[360px]" style={{ top: top + 24 }} onKeyDown={event => { if (event.key === 'Escape' && !confirmation && !event.defaultPrevented)
            dismiss(); }}>{body}</aside>;
    return <Dialog open onOpenChange={next => { if (!next && !confirmation)
        dismiss(); }}>
    <DialogContent style={mobile ? { top: area.top, height: area.height, bottom: 'auto' } : undefined}
      showCloseButton={false} aria-describedby={undefined} initialFocus={false} className={"dialog47 " + (confirmation?.form && !confirmation.form.fields ? "active52 " : "") + (mobile ? 'h-dvh max-w-none gap-0 rounded-none p-0 sm:max-w-none' : 'right-4 left-auto h-[calc(100dvh-2rem)] w-[360px] translate-x-0 gap-0 p-0')}>
      <DialogTitle className="sr-only">{t.name}</DialogTitle>{body}
    </DialogContent>
  </Dialog>;
}
