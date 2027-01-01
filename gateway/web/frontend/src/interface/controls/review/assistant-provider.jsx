import { useEffect, useId, useRef, useState } from 'react';
import { Button } from "@/components/ui/button.tsx";
import { Field, FieldLabel } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Alert, AlertDescription } from "@/components/ui/alert.tsx";
import { Select, SelectTrigger, SelectContent, SelectItem, SelectValue } from "@/interface/controls/components/ui/select.jsx";
import { readProfile, saveProvider } from "@/interface/provider";
import { message, providerName, providerOptions } from "@/review/modbus-assistant-model";
import copy from "@/review/modbus-assistant.catalog";
export function AssistantSelect({ label, value, options, change, disabled }) {
    const id = useId();
    return <Field><FieldLabel htmlFor={id}>{label}</FieldLabel>
    <Select disabled={disabled} items={options} value={value || null} onValueChange={v => v && change(v)}>
      <SelectTrigger id={id} className="w-full"><SelectValue placeholder={label}/></SelectTrigger>
      <SelectContent>{options.map(o => <SelectItem value={o.value} key={o.value}>{o.label}</SelectItem>)}</SelectContent>
    </Select></Field>;
}
export function AssistantProvider({ onSaved }) {
    const id = useId();
    const [state, setState] = useState(null);
    const [shared, setShared] = useState(null);
    const [provider, setProvider] = useState('openai'), [model, setModel] = useState(''), [url, setUrl] = useState(''), [key, setKey] = useState('');
    const [pendingAction, setPendingAction] = useState(null);
    const busy = pendingAction !== null;
    const [saved, setSaved] = useState(false), [error, setError] = useState('');
    const observation = useRef(null);
    const running = useRef(false);
    const canEdit = state?.can_configure && !!shared;
    const preserved = shared?.credential_configured && shared.provider === provider &&
        (provider !== 'openai_compatible' || shared.base_url === url);
    useEffect(() => {
        const controller = new AbortController();
        const { signal } = controller;
        observation.current = controller;
        const load = async () => {
            const {me, shared: api} = await readProfile('/api/ai/provider/me', signal);
            if (signal.aborted)
                return;
            setState(me);
            setShared(api);
            setProvider(api.provider);
            setModel(api.model);
            setUrl(api.provider === 'openai_compatible' ? api.base_url ?? '' : '');
        };
        load().catch(e => { if (!signal.aborted)
            setError(message(e)); });
        return () => controller.abort();
    }, []);
    const reset = () => { setKey(''); setError(''); setSaved(false); };
    const run = async (kind, action) => {
        const signal = observation.current?.signal;
        if (!signal || signal.aborted || running.current || busy || !state)
            return;
        running.current = true;
        setPendingAction(kind);
        setError('');
        setSaved(false);
        try {
            await action(signal);
        }
        catch (e) {
            if (!signal.aborted) {
                setError(message(e));
            }
        }
        finally {
            running.current = false;
            if (!signal.aborted)
                setPendingAction(null);
        }
    };
    const save = () => run('save', async (signal) => {
        if (!canEdit) return;
        const result = await saveProvider(provider, model.trim(), url.trim(), key, signal);
        if (signal.aborted) return;
        setShared(result);
        setKey('');
        setSaved(true);
        onSaved?.(result);
        window.dispatchEvent(new Event('modulinkr:ai-changed'));
    });
    return <form className="grid min-w-0 max-w-xl gap-4" onSubmit={event => { event.preventDefault(); void save(); }}>
    {canEdit ? <fieldset disabled={busy} className="grid min-w-0 gap-4">
        <AssistantSelect label={copy.provider} value={provider} options={providerOptions} disabled={busy} change={value => { setProvider(value); reset(); }}/>
        <Field><FieldLabel htmlFor={id + 'm'}>{copy.providerModel}</FieldLabel><Input id={id + 'm'} required maxLength={128} value={model} onChange={e => { setModel(e.target.value); setSaved(false); }}/></Field>
        {provider === 'openai_compatible' && <Field><FieldLabel htmlFor={id + 'u'}>{copy.endpoint}</FieldLabel><Input type="url" id={id + 'u'} required value={url} onChange={e => { setUrl(e.target.value); setKey(''); setSaved(false); }}/></Field>}
        <Field><FieldLabel htmlFor={id + 'k'}>{copy.credential}</FieldLabel><Input id={id + 'k'} type="password" autoComplete="new-password" value={key} onChange={e => { setKey(e.target.value); setSaved(false); }}/>
          {preserved && <p className="text-xs text-muted-foreground">{copy.keySaved}</p>}</Field>
        <p className="text-xs text-muted-foreground">{copy.sharedAccess}</p>
        <Button type="submit" busy={pendingAction === 'save'} className="justify-self-start">{copy.saveProvider}</Button>
    </fieldset> : shared?.available ? <p className="text-sm wrap-anywhere">{providerName(shared.provider)} · {shared.model}</p>
            : state && <p className="text-sm text-muted-foreground">{copy.noShared}</p>}
    {error && <Alert variant="destructive"><AlertDescription role="alert">{error}</AlertDescription></Alert>}
    {saved && <p role="status" className="text-muted-foreground">{copy.saved}</p>}
  </form>;
}
