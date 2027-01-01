import { memo, useLayoutEffect, useRef, useId, useState } from 'react';
import { Play, Square, Brush, EyeOff, Usb } from 'lucide-react';
import { useCurrentNetwork, useSession } from '@/interface/session';
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { gatewayPost } from '@/lib/workspace-api';
import { accessSession, identityCsrf } from '@/lib/login-api';
import { localizedDateFormat } from '@/lib/locale';
import { Field, FieldLabel } from "@/components/ui/field.tsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { CodeBlock, CodeBlockContent } from "@/interface/controls/components/ui/code-block.jsx";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/interface/controls/components/ui/select.jsx";
import { ReviewSearch } from "@/review/review-search.tsx";
import { DirectoryField } from "@/interface/controls/review/mcp-settings.jsx";
import { AtomUsbPicker } from '@/components/atom-usb-picker';
import { Action43 } from "@/interface/settings/Shared43.jsx";
import admin from '@/review/admin-copy.catalog';
import catalog from "@/review/admin-fields.catalog";
import labels from '@/locales/interface.catalog';
import { matches } from './trace45Model';
const es = labels.traceStream;
const c = admin.diagnostic, fields = catalog.fields;
function Filter45({ field, value, onChange }) {
    const id = useId(), def = fields[field];
    const options = def.options.map(o => ({ ...o, value: o.value || 'all' }));
    return <Field className="df45">
  <FieldLabel htmlFor={id} className="sr-only">{def.label}</FieldLabel>
  <Select items={options} value={value} onValueChange={v => v && onChange(v)}>
   <SelectTrigger id={id} aria-label={def.label}><SelectValue /></SelectTrigger>
   <SelectContent>{options.map(o => <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>)}</SelectContent>
  </Select>
 </Field>;
}
const LogRow = memo(function LogRow({ line }) {
    return <span className="streamLine45" data-level={line.level}>
   <time>{line.time}</time>{' '}<b>{line.severity}</b>{' '}<span className="unit45">{line.component}</span>{' '}<span className="msg45">{line.message}</span>{'\n'}
 </span>;
});
export function Stream45({ lines, blank, restore, remember, follow, followNewest, query, name }) {
    const out = useRef(null), lastQuery = useRef(query);
    const initialPosition = useRef(restore);
    const lastLineIndex = lines.at(-1)?.index;
    useLayoutEffect(() => { if (out.current)
        out.current.scrollTop = initialPosition.current?.() ?? 0; }, []);
    useLayoutEffect(() => {
        if (out.current && lastQuery.current !== query)
            out.current.scrollTop = follow ? out.current.scrollHeight : 0;
        lastQuery.current = query;
    }, [query, follow]);
    useLayoutEffect(() => { if (out.current && follow)
        out.current.scrollTop = out.current.scrollHeight; }, [follow, lastLineIndex]);
    useLayoutEffect(() => {
        if (followNewest && out.current) out.current.scrollTop = 0;
    }, [followNewest, lines]);
    return <CodeBlock size="sm" className="stream45">
   <CodeBlockContent wrap ref={out} aria-label={name} onScroll={e => remember?.(e.currentTarget.scrollTop)}>
    {lines.length ? lines.map(line => <LogRow line={line} key={line.index}/>) : <span className="quiet45">{blank}</span>}
   </CodeBlockContent>
 </CodeBlock>;
}
export function Follow45({ checked, onChange }) {
    const id = useId();
    return <Field orientation="horizontal" className="follow45">
    <Checkbox id={id} checked={checked} onCheckedChange={onChange}/>
    <FieldLabel htmlFor={id}>{c.autoScroll}</FieldLabel>
   </Field>;
}
function Console45({ entry, patch, hide, scroll }) {
    const id = useId();
    const { name, source, lines, level, component, query, follow, run } = entry;
    const found = lines.filter(line => matches(line, query, level, component));
    const state = entry.connecting ? c.connecting : run ? c.active : c.idle;
    const title = es.count.replace('{shown}', String(found.length)).replace('{total}', String(lines.length));
    const empty = lines.length ? es.noMatches : run ? es.waiting : entry.fresh ? es.stopped : c.empty;
    const toggle = () => patch({ run: !run });
    return <section className="console45" aria-labelledby={id}>
  <header className="feedHead45">
   <h3 id={id}>{name}</h3>
   <div className="feedTools45">
    <span role="status" className="live45" data-enabled={run && !entry.connecting}><i />{state}</span>
    {source !== 'usb' || run ? <Action43 icon={run ? Square : Play} variant={run ? 'outline' : 'default'} className="play45" onClick={toggle}>{run ? c.stop : c.start}</Action43>
            : <Action43 icon={EyeOff} variant="outline" className="play45" onClick={hide}>{c.hideConsole}</Action43>}
   </div>
  </header>
  <div className="feedFilters45">
   <Filter45 field="dbg-nivel" value={level} onChange={v => patch({ level: v })}/>
   <Filter45 field="dbg-componente" value={component} onChange={v => patch({ component: v })}/>
   <ReviewSearch id={id + '-search'} label={fields['dbg-filtro'].label} value={query} onValueChange={v => patch({ query: v })}/>
  </div>
  {entry.error && <p role="alert" className="text-destructive">{entry.error}</p>}
  <Stream45 lines={found} blank={empty} name={c.console} follow={follow} restore={() => scroll.read(entry.id)} remember={v => scroll.remember(entry.id, v)} query={[level, component, query].join('/')}/>
  <div className="feedBase45">
   <Follow45 checked={follow} onChange={v => patch({ follow: v })}/>
   <span className="number45">{title}</span>
   <div className="feedActions45">
    {source === 'modbus' && !run && <Action43 icon={EyeOff} variant="outline" onClick={hide}>{c.hideConsole}</Action43>}
    <Action43 icon={Brush} variant="outline" onClick={() => { scroll.remember(entry.id, 0); patch({ lines: [], fresh: false }); }}>{c.clear}</Action43>
   </div>
  </div>
 </section>;
}
const serviceNames = {
  gateway: admin.traceGateway, web: admin.traceWeb, bacnet: admin.traceBacnet, wifi: admin.traceWifi,
  api: admin.traceApi, consumer: admin.traceConsumer, monitor: admin.traceMonitor, alarms: admin.traceAlarms,
}
const tracePath = '/api/logs/diagnostico/services'
const timeFormat = localizedDateFormat({ timeStyle: 'medium' })
function ServiceDiagnostics() {
  const resource = useGatewayResource(tracePath, 10000, undefined, { visibleOnly: true })
  const [service, setService] = useState('gateway')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const services = resource.data?.services ?? []
  const selected = services.find(item => item.service === service)
  const toggle = async () => {
    if (!selected || busy) return
    setBusy(true)
    setFailed(false)
    try {
      await accessSession()
      const enabled = !selected.enabled
      const result = await gatewayPost(tracePath, { service, enabled }, { 'X-Modulinkr-CSRF': identityCsrf() })
      if (!result.services.some(row => row.service === service && row.enabled === enabled)) setFailed(true)
    } catch { setFailed(true) }
    finally { resource.refresh(); setBusy(false) }
  }
  return <>
    <div className="addFeed45 service45">
      <Field>
        <FieldLabel htmlFor="diagnostic-service" className="sr-only">{admin.diagnosticService}</FieldLabel>
        <Select items={services.map(row => ({ value: row.service, label: serviceNames[row.service] }))}
          value={service} onValueChange={value => { if (value) { setService(value); setFailed(false); } }} disabled={busy || !services.length}>
          <SelectTrigger id="diagnostic-service" aria-label={admin.diagnosticService}><SelectValue>{serviceNames[service]}</SelectValue></SelectTrigger>
          <SelectContent>{services.map(row => <SelectItem key={row.service} value={row.service}>{serviceNames[row.service]}</SelectItem>)}</SelectContent>
        </Select>
      </Field>
      <Action43 icon={selected?.enabled ? Square : Play} variant="outline" busy={busy}
        onClick={toggle} disabled={!selected || busy || resource.loading || !!resource.error}>
        {selected?.enabled ? admin.stopTrace : admin.enableTrace}
      </Action43>
    </div>
    <div role="status" className="traceStatus45">
      {services.filter(row => row.enabled && row.expires_at).map(row =>
        <p key={row.service}>{row.service !== service && serviceNames[row.service] + ' · '}{admin.traceUntil.replace('{time}', timeFormat.format(row.expires_at * 1000))}</p>)}
      {resource.data?.server_available === false && <p>{admin.serverUnavailableTrace}</p>}
      {(failed || resource.error) && <p className="text-destructive">{admin.traceFailed}</p>}
    </div>
  </>;
}

export function TraceSource45({ model, source }) {
    const { entries, origin, select, patch, scroll, streams, picker } = model;
    const { access } = useSession();
    const network = useCurrentNetwork();
    const list = entries.filter(e => e.source === source);
    const choices = [{ value: 'all', label: c.allNodes }, ...network.nodes.map(node => ({ value: String(node.origin), label: node.name }))];
    const active = choices.find(o => o.value === origin) ?? choices[0];
    const hide = e => { streams.hide(e.item); document.getElementById(source === 'usb' ? 'add-usb45' : 'origin45')?.focus(); };
    return <>
  {source === 'gateway' && access.allowed('diagnostics.run') && <ServiceDiagnostics/>}
  <AtomUsbPicker ref={picker} identifyOnOpen/>
  {source === 'usb' && <div className="addFeed45">
    <Action43 icon={Usb} id="add-usb45" disabled={streams.selectingUsb} onClick={e => streams.addUsb(e.currentTarget)}>{c.addUsb}</Action43>
    {streams.usbNotice && <p role="alert">{streams.usbNotice}</p>}
  </div>}
  {source === 'modbus' && <div className="addFeed45">
   <DirectoryField id="origin45" label={fields['node-choice'].label} items={choices} value={active.value} prompt={c.allNodes} change={select}/>
   <Action43 icon={Play} disabled={list.some(e => e.origin === active.value)} onClick={() => streams.addModbus(active.value, active.label)}>{c.start}</Action43>
  </div>}
  {list.length ? list.map(e => <Console45 key={e.id} entry={e} scroll={scroll} patch={values => patch(e, values)} hide={() => hide(e)}/>) : <p className="footNote45">{source === 'usb' ? es.usbPrompt : es.modbusPrompt}</p>}
  {list.length > 0 && <p className="footNote45">{c.help}</p>}
 </>;
}
