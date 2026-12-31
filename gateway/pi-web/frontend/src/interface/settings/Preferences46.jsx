import { LoadingPanel } from '@/components/ui/workspace-loading';
import { Palette47 } from "@/interface/settings/Palette47.jsx";
import { useLayoutEffect, useState, useMemo, useSyncExternalStore } from 'react';
import { Badge } from "@/components/ui/badge.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent } from "@/components/ui/card.tsx";
import { Field, FieldLabel } from "@/components/ui/field.tsx";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/interface/controls/components/ui/select.jsx";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table.tsx";
import { ChartContainer } from "@/components/ui/chart.tsx";
import { Area, AreaChart } from 'recharts';
import { Check, RotateCcw, Save, Sun, Moon, Monitor } from 'lucide-react';
import { toast } from "@/interface/context.js";
import { originalStyle } from '@/lib/appearance';
import { useSession } from '@/interface/session';
import { activeLocale, isLocale } from '@/lib/locale';
import { gatewayPost, gatewayFailureText } from '@/lib/workspace-api';
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { FieldError } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { timeZoneOptions } from "@/lib/time-zone-options.ts";
import { DirectoryField } from "@/interface/controls/review/mcp-settings.jsx";
import copy from '@/review/admin-copy.catalog';
import { ValueSelector44 } from "@/interface/settings/access44Value.jsx";
import labels from '@/locales/interface.catalog';
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { change46, style46, storeStyle46, mode46, subscribe46, attributes46 } from "@/interface/settings/appearanceState46.js";
const es = labels.clockSettings;
const a = copy.appearance, s = a.style, z = copy.timezone;
const optionsFor = data => Object.entries(data).map(([value, label]) => ({ value, label }));
const themes = optionsFor({ light: a.light, dark: a.dark, system: a.system }).map(({ value, label }) => {
    const Icon = { light: Sun, dark: Moon, system: Monitor }[value];
    return { value, label: <><Icon size={16} aria-hidden="true"/>{label}</> };
});
const samples = [12, 21, 17, 36, 30, 43, 51].map(value => ({ value }));
const temperature = new Intl.NumberFormat(activeLocale, { style: 'unit', unit: 'celsius' }).format(24.6);
const equals = (x, y) => Object.keys(originalStyle).every(k => x[k] === y[k]);
function Zone46({ onDirty }) {
    const settings = useGatewayResource('/api/ajustes');
    const t = copy.networkConnection;
    const ntpPath = '/api/conexiones/red/ntp';
    const clock = useGatewayResource(ntpPath, 15000, undefined, { visibleOnly: true });
    const [zone, setZone] = useState(null);
    const [draft, setDraft] = useState(null);
    const [busy, setBusy] = useState('');
    const [issue, setIssue] = useState('');
    const saved = settings.data?.timezone;
    const value = zone ?? saved;
    const manual = draft?.manual ?? !!clock.data?.server;
    const server = draft?.server ?? clock.data?.server ?? '';
    const options = useMemo(() => [{ value: 'auto', label: z.automatic }, ...timeZoneOptions(saved === 'auto' ? undefined : saved)], [saved]);
    const changed = !!saved && saved !== value;
    const timeChanged = draft && (manual !== !!clock.data?.server || (manual && server.trim() !== clock.data?.server));
    useLayoutEffect(() => { onDirty(changed || !!timeChanged); }, [onDirty, changed, timeChanged]);
    const edit = (manual, server) => { setIssue(''); setDraft({ manual, server }); };
    async function saveZone() {
        if (busy || !changed || settings.error) return;
        setBusy('zone');
        try {
            const result = await gatewayPost('/api/ajustes', { timezone: value });
            if (!result.ok || result.timezone !== value) throw new Error('timezone_not_saved');
            settings.refresh();
            toast.add({ type: 'success', title: es.zoneSaved });
        } catch (reason) {
            toast.add({ type: 'error', title: gatewayFailureText(reason, 'write') });
        } finally { setBusy(''); }
    }
    async function saveClock() {
        if (busy || !timeChanged || !clock.data?.available || clock.error) return;
        if (manual && !server.trim()) { setIssue(copy.validation.required); return; }
        setBusy('clock');
        setIssue('');
        try {
            const saved = await gatewayPost(ntpPath, { server: manual ? server.trim() : '' });
            setDraft({ manual: !!saved.server, server: saved.server });
            clock.refresh();
            toast.add({ type: 'success', title: t.timeSaved });
        } catch (reason) { setIssue(gatewayFailureText(reason, 'network')); }
        finally { setBusy(''); }
    }
    return <div className="appearance46" data-lock44={busy || undefined}>
      <Card className="prefs46"><CardContent className="timezone46">
        <div><h3>{z.title}</h3><p>{es.zoneHelp}</p></div>
        {settings.error ? <p role="alert">{settings.error}</p> : !saved ? <LoadingPanel label={copy.loadingSettings}/> :
          <DirectoryField id="tz-select" label={es.zoneField} prompt={es.search} value={value} items={options} disabled={!!busy} change={setZone}/>}
        <div className="actions43 foot46">
          <Action43 variant="ghost" icon={RotateCcw} disabled={!changed || !!busy} onClick={() => setZone(null)}>{es.discard}</Action43>
          <Action43 disabled={!changed || !!busy || !!settings.error} busy={busy === 'zone'} icon={Save} onClick={saveZone}>{z.save}</Action43>
        </div>
      </CardContent></Card>
      {clock.errorStatus !== 409 && <Card className="prefs46"><CardContent className="timezone46">
        <div><h3>{t.timeTitle}</h3><p>{t.timeHelp}</p>
          {clock.data?.available && <p role="status">{clock.data.synchronized == null ? copy.unknown : clock.data.synchronized ? t.synced : t.unsynced}</p>}
        </div>
        {clock.error ? <p role="alert">{clock.error}</p> : !clock.data ? <LoadingPanel label={copy.loadingSettings}/> :
          !clock.data.available ? <p role="status">{t.timeUnavailable}</p> :
          <div className="grid min-w-0 gap-4">
            <Field><FieldLabel>{t.timeServer}</FieldLabel>
              <ValueSelector44 id="network-time-mode" label={t.timeServer} options={[{ value: 'default', label: t.timeDefault }, { value: 'manual', label: t.manual }]}
                value={manual ? 'manual' : 'default'} disabled={!!busy} onChange={next => edit(next === 'manual', server)}/>
            </Field>
            {manual && <Field><FieldLabel htmlFor="network-time-server">{t.timeAddress}</FieldLabel>
              <Input id="network-time-server" value={server} disabled={!!busy} aria-invalid={!!issue} aria-describedby={issue ? 'network-time-error' : undefined}
                autoCapitalize="none" spellCheck={false} onChange={e => edit(true, e.target.value)}/>
            </Field>}
            {issue && <FieldError id="network-time-error">{issue}</FieldError>}
          </div>}
        {clock.data?.available && <div className="actions43 foot46">
          <Action43 variant="ghost" icon={RotateCcw} disabled={!timeChanged || !!busy} onClick={() => { setDraft(null); setIssue(''); }}>{es.discard}</Action43>
          <Action43 icon={Save} disabled={!timeChanged || !!busy || !!clock.error} busy={busy === 'clock'} onClick={saveClock}>{copy.actions.save}</Action43>
        </div>}
      </CardContent></Card>}
    </div>;
}
function Choice46({ name, label, value, options, change, disabled = false }) {
    const id = 'appearance-' + name;
    const sample = (key, text) => name === 'font' ? <span className="type47" data-demo-font={key}>{text}</span> : name === 'accent' ? <span className="accent47" data-demo-accent={key}>{text}</span> : text;
    const items = optionsFor(options);
    return <Field>
  <FieldLabel htmlFor={id}>{label}</FieldLabel>
  <Select items={items} disabled={disabled} value={value} onValueChange={v => { if (v && v !== value)
        change(v); }}>
    <SelectTrigger id={id} className="w-full"><SelectValue>{sample(value, options[value])}</SelectValue></SelectTrigger>
    <SelectContent>{items.map(o => <SelectItem key={o.value} value={o.value}>{sample(o.value, o.label)}</SelectItem>)}</SelectContent>
  </Select>
 </Field>;
}
function Sample46({ draft }) {
    return <section className="preview46" aria-labelledby="sample-title46">
  <h3 id="sample-title46">{s.preview}</h3>
  <div className="sample46" {...attributes46(draft)}>
    <div className="meter46">
      <div className="value46"><div><strong>{s.chart}</strong><p>{s.sensor}</p></div><Badge variant="success">{s.online}</Badge></div>
      <div className="graph46">
       <strong>{temperature}</strong>
       <ChartContainer config={{ value: { label: s.chart, color: 'var(--curve46)' } }} aria-label={s.chart}>
        <AreaChart data={samples} accessibilityLayer={false} margin={{ top: 4, right: 2, bottom: 0, left: 2 }}>
         <Area dataKey="value" type="monotoneX" stroke="var(--curve46)" strokeWidth={2} fill="var(--curve46)" fillOpacity={0.1} isAnimationActive={false}/>
        </AreaChart>
       </ChartContainer>
      </div>
      <div className="examples46" inert><Button>{s.action}</Button><Button variant="outline">{s.history}</Button></div>
    </div>
    <Table aria-label={s.states}>
      <TableHeader><TableRow><TableHead>{s.device}</TableHead><TableHead>{s.status}</TableHead></TableRow></TableHeader>
      <TableBody>{[[s.sensor, s.online, 'success'], [s.meter, s.offline, 'destructive']].map(([device, status, variant]) => <TableRow key={device}><TableCell>{device}</TableCell><TableCell><Badge variant={variant}>{status}</Badge></TableCell></TableRow>)}</TableBody>
    </Table>
  </div>
 </section>;
}
function Appearance46({ onDirty }) {
    const mode = useSyncExternalStore(subscribe46, mode46);
    const [saved, save] = useState(style46);
    const [draft, setDraft] = useState(saved);
    const [language, setLanguage] = useState(activeLocale);
    const [busy, setBusy] = useState(false);
    const { access } = useSession();
    const canChange = access.allowed('gateway.configure');
    const styleChanged = !equals(draft, saved);
    const languageChanged = canChange && language !== activeLocale;
    const changed = styleChanged || languageChanged;
    const setField = k => v => setDraft(old => ({ ...old, [k]: v }));
    useLayoutEffect(() => { onDirty(changed); }, [changed, onDirty]);
    async function apply() {
        if (busy || !changed) return;
        if (styleChanged) {
            if (!storeStyle46(draft)) {
                toast.add({ type: 'error', title: s.saveFailed });
                return;
            }
            save(draft);
        }
        if (!languageChanged) {
            toast.add({ type: 'success', title: s.applied });
            return;
        }
        setBusy(true);
        try {
            const result = await gatewayPost('/api/ajustes', { locale: language });
            if (!result.ok || result.locale !== language) throw new Error('locale_not_saved');
            window.location.reload();
        } catch {
            setBusy(false);
            toast.add({ type: 'error', title: a.languageFailed });
        }
    }
    return <div className="appearance46" data-lock44={busy || undefined}>
  <Card className="prefs46 studio47">
   <CardContent className="instant46">
    <Field><FieldLabel>{a.theme}</FieldLabel>
      <ValueSelector44 id="theme46" label={a.theme} options={themes} value={mode} onChange={v => { if (!change46(v, document.getElementById('theme46'))) toast.add({ type: 'error', title: s.saveFailed }); }}/>
    </Field>
    <Choice46 name="language" label={a.language} value={language} options={a.languages} disabled={busy || !canChange} change={value => { if (isLocale(value)) setLanguage(value); }}/>
    {!canChange && <p>{a.languageReadOnly}</p>}
   </CardContent>
   <CardContent className="editor46">
    <section className="styles46" inert={busy}>
     <h3>{s.title}</h3>
     <Palette47 value={draft.accent} change={setField('accent')}/>
     <Choice46 name="font" label={s.font} options={s.fonts} value={draft.font} change={setField('font')}/>
     <div className="pair46">
      <Choice46 name="size" label={s.size} options={s.sizes} value={draft.size} change={setField('size')}/>
      <Choice46 name="density" label={s.density} options={s.densities} value={draft.density} change={setField('density')}/>
     </div>
    </section>
    <Sample46 draft={draft}/>
    <div className="foot46">
     <p>{a.browser}</p>
     <div className="actions43">
      <Action43 variant="outline" icon={RotateCcw} disabled={busy || equals(draft, originalStyle)} onClick={() => setDraft(originalStyle)}>{s.restore}</Action43>
      <Action43 icon={Check} disabled={!changed} busy={busy} onClick={apply}>{s.apply}</Action43>
     </div>
    </div>
   </CardContent>
  </Card>
 </div>;
}
export function Preferences46(props) {
    return props.kind === 'timezone' ? <Zone46 {...props}/> : <Appearance46 {...props}/>;
}
