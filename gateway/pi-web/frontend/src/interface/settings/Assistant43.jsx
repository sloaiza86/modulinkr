import { LoadingPanel } from '@/components/ui/workspace-loading'
import text from '@/locales/interface.catalog';
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { Blocks, ChevronRight, Cpu, Save, UsersRound } from 'lucide-react';
import { Badge } from "@/components/ui/badge.tsx";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field.tsx";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group.tsx";
import { Select, SelectTrigger, SelectValue, SelectItem, SelectContent } from "@/interface/controls/components/ui/select.jsx";
import { Input } from "@/components/ui/input.tsx";
import { toast } from "@/interface/context.js";
import { LirkiMark } from "@/interface/controls/components/lirki-mark.jsx";
import { providerOptions, providerName, message } from '@/review/modbus-assistant-model';
import copy from '@/review/modbus-assistant.catalog';
import { SettingsNotice } from './Work52.jsx';
import { customUrl, saveProvider, useProviderProfile } from '@/interface/provider';
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { marks } from "@/interface/settings/assistant43.marks.js";
const es = text.providerAccess;
const custom = 'openai_compatible';
function Mark({ provider }) {
    return <span className="ai43-mark" data-provider={provider} aria-hidden="true">
    {marks[provider] ? <img draggable={false} src={marks[provider]} alt=""/> : <Blocks />}
  </span>;
}
function Connection({ shared, checking }) {
    const { available: active, provider, model } = shared;
    return <CardHeader className="ai43-status" data-ready={active || undefined} data-checking={checking || undefined}>
    <div className="ai43-source" role="status" aria-atomic="true">
      {active ? <Mark provider={provider}/> : <span className="ai43-mark"><Blocks aria-hidden="true"/></span>}
      <div>
        <div className="ai43-title">
          <CardTitle>{active ? provider === custom ? es.compatible : providerName(provider) : es.noActive}</CardTitle>
          <Badge variant={active ? 'success' : 'secondary'}>{active ? copy.apiActive : es.noAccess}</Badge>
        </div>
        {active && <p title={model}><Cpu aria-hidden="true"/><span>{model}</span></p>}
      </div>
    </div>
    <div className="ai43-destinations">
      <span><LirkiMark variant="chat" active={checking}/>{es.chat}</span>
      <span><LirkiMark variant="modbus" active={checking}/>{es.modbus}</span>
    </div>
  </CardHeader>;
}
function ProviderPicker({ id, provider, onSelect, disabled }) {
    return <div className="ai43-providers">
    <div className="ai43-rail">
      <h3 id={id + '-provider'}>{copy.provider}</h3>
      <ToggleGroup className="ai43-choices" orientation="vertical" aria-labelledby={id + '-provider'} value={[provider]} disabled={disabled} onValueChange={([next]) => { if (next && next !== provider)
        onSelect(next); }}>
        {providerOptions.map(option => <ToggleGroupItem key={option.value} value={option.value} aria-label={option.label}>
          <Mark provider={option.value}/>
          <span>{option.value === custom ? es.compatible : option.label}
            {option.value === custom && <small>{es.compatibleHelp}</small>}
          </span>
          {provider === option.value && <ChevronRight aria-hidden="true"/>}
        </ToggleGroupItem>)}
      </ToggleGroup>
    </div>
    <Field className="ai43-compact">
      <FieldLabel htmlFor={id + '-compact'}>{copy.provider}</FieldLabel>
      <Select items={providerOptions} value={provider} onValueChange={value => { if (value && value !== provider)
        onSelect(value); }} disabled={disabled}>
        <SelectTrigger id={id + '-compact'} className="ai43-select">
          <Mark provider={provider}/><SelectValue>{provider === custom ? es.compatible : providerName(provider)}</SelectValue>
        </SelectTrigger>
        <SelectContent data-network39="" className="ai43-list">
          {providerOptions.map(option => <SelectItem key={option.value} value={option.value}><Mark provider={option.value}/>{option.label}</SelectItem>)}
        </SelectContent>
      </Select>
    </Field>
  </div>;
}
function acceptableUrl(value) {
    try {
        const url = new URL(value);
        return /^[A-Za-z0-9:/._~%+[\]-]+$/.test(value) && url.protocol === 'https:' && !!url.hostname && !url.username && !url.password && !url.search && !url.hash && !/(^localhost$|\.(local|internal|lan)$)/i.test(url.hostname);
    }
    catch {
        return false;
    }
}
export function Assistant43(props) {
    const resource = useProviderProfile();
    if (!resource.data || resource.errorStatus === 403)
        return resource.loading ? <LoadingPanel /> : <SettingsNotice kind={props.kind} state={resource}/>;
    return <ProviderForm {...props} initial={resource.data}/>;
}

function ProviderForm({ initial, onDirty, dark }) {
    const id = useId();
    const editable = initial.me.can_configure;
    const [shared, saveShared] = useState(initial.shared);
    const [provider, setProvider] = useState(shared.provider);
    const [models, setModels] = useState({ [shared.provider]: shared.model });
    const model = models[provider] || '';
    const [endpoint, setEndpoint] = useState(customUrl(shared));
    const [key, setKey] = useState('');
    const [busy, working] = useState('');
    const [done, setDone] = useState(false);
    const [issue, setIssue] = useState('');
    const [alert, setAlert] = useState('');
    const settle = useRef(undefined);
    const operation = useRef(undefined);
    const modelRef = useRef(null);
    const endpointRef = useRef(null);
    const keyRef = useRef(null);
    const url = provider === custom ? endpoint.trim().replace(/\/+$/, '') : '';
    const same = shared.provider === provider && customUrl(shared) === url;
    const preserved = same && shared.credential_configured;
    const dirty = editable && (!same || model !== shared.model || !!key);
    useLayoutEffect(() => onDirty?.(!!dirty), [dirty, onDirty]);
    useEffect(() => () => { clearTimeout(settle.current); operation.current?.abort(); }, []);
    function clear() {
        clearTimeout(settle.current);
        setDone(false);
        setIssue('');
        setAlert('');
    }
    function changeProvider(next) {
        if (busy || !editable)
            return;
        clear();
        setKey('');
        setProvider(next);
    }
    function fail(text, field) {
        setIssue(field || '');
        if (field)
            ({ model: modelRef, url: endpointRef, key: keyRef })[field]?.current?.focus();
        setAlert(text);
        toast.add({ type: 'error', title: text, timeout: 4800 });
    }
    async function run(action, finish) {
        if (operation.current || busy) return;
        clear();
        const controller = new AbortController();
        operation.current = controller;
        working(action);
        try {
            await finish(controller.signal);
        } catch (error) {
            if (controller.signal.aborted) return;
            fail(message(error));
        } finally {
            if (controller === operation.current) {
                operation.current = undefined;
                if (!controller.signal.aborted) working('');
            }
        }
    }
    function validate() {
        if (!/^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/.test(model.trim()))
            return fail(es.invalidModel, 'model');
        if (provider === custom && !acceptableUrl(url))
            return fail(es.invalidUrl, 'url');
        if (!preserved && !key)
            return fail(copy.errors.provider_key_required, 'key');
        if (key && !/^[!-~]{8,8192}$/.test(key))
            return fail(es.badKey, 'key');
        return true;
    }
    function save(event) {
        event.preventDefault();
        if (busy || !editable || !validate())
            return;
        run('save', async signal => {
            const result = await saveProvider(provider, model.trim(), url, key, signal);
            if (signal.aborted) return;
            saveShared(result);
            setProvider(result.provider);
            setModels(current => ({ ...current, [result.provider]: result.model }));
            setEndpoint(customUrl(result));
            setKey('');
            window.dispatchEvent(new Event('modulinkr:ai-changed'));
            setDone(true);
            settle.current = window.setTimeout(() => setDone(false), 1750);
            toast.add({ type: 'success', title: copy.saved, timeout: 3300 });
        });
    }
    return <div className="ai43" data-locked={!!busy || undefined} data-dark={dark || undefined}>
    <Card className="ai43-card">
      <Connection shared={shared} checking={busy === 'save'}/>
      <CardContent className="ai43-content">
        {editable ? <form autoComplete="off" noValidate onSubmit={save}>
          <div className="ai43-setup">
            <ProviderPicker id={id} provider={provider} disabled={!!busy} onSelect={changeProvider}/>
            <fieldset disabled={!!busy} className="ai43-fields">
              <Field>
                <FieldLabel htmlFor={id + '-model'}>{copy.providerModel}</FieldLabel>
                <Input ref={modelRef} id={id + '-model'} autoComplete="off" spellCheck={false} required maxLength={128} value={model} placeholder={es.modelHelp} aria-invalid={issue === 'model' || undefined} onChange={event => { clear(); const next = event.currentTarget.value; setModels(current => ({ ...current, [provider]: next })); }}/>
              </Field>
              {provider === custom && <Field>
                <FieldLabel htmlFor={id + '-endpoint'}>{copy.endpoint}</FieldLabel>
                <Input ref={endpointRef} id={id + '-endpoint'} type="url" required spellCheck={false} autoComplete="off" maxLength={2048} value={endpoint} aria-invalid={issue === 'url' || undefined} onChange={event => { clear(); setKey(''); setEndpoint(event.currentTarget.value); }}/>
              </Field>}
              <Field>
                <FieldLabel htmlFor={id + '-key'}>{copy.credential}</FieldLabel>
                <Input ref={keyRef} id={id + '-key'} autoComplete="new-password" type="password" maxLength={8192} placeholder={preserved ? '••••••••••••' : ''} aria-invalid={issue === 'key' || undefined} aria-describedby={id + '-key-note'} value={key} onChange={event => {
                clear();
                setKey(event.currentTarget.value);
              }}/>
                <FieldDescription id={id + '-key-note'}>{preserved ? copy.keySaved : es.keyHint}</FieldDescription>
              </Field>
            </fieldset>
          </div>
          <div className="ai43-bottom">
            <div className="ai43-note"><UsersRound aria-hidden="true"/><p>{copy.sharedAccess}</p></div>
            <div className="actions43">
              <Action43 type="submit" icon={Save} busy={busy === 'save'} done={done} disabled={!!busy}>{copy.saveProvider}</Action43>
            </div>
          </div>
          <span className="sr-only" role="status">{busy === 'save' ? es.checking : alert}</span>
        </form> : <div className="ai43-bottom">
          <div className="ai43-note"><UsersRound aria-hidden="true"/><p>{shared.available ? copy.sharedAccess : copy.noShared}</p></div>
          <Badge variant="secondary">{es.restricted}</Badge>
        </div>}
      </CardContent>
    </Card>
  </div>;
}
