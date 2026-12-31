import { LoadingPanel } from '@/components/ui/workspace-loading';
import * as React from 'react';
import { ArrowRightToLine, ChevronRight, CircleCheck, EthernetPort, LockKeyhole, Plus, RefreshCw, Save, SlidersHorizontal, Timer, Wifi, WifiHigh, WifiLow } from 'lucide-react';
import { Badge } from "@/components/ui/badge.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardHeader, CardContent, CardTitle } from "@/components/ui/card.tsx";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/interface/controls/components/ui/dialog.jsx";
import { AlertDialog, AlertDialogContent, AlertDialogDescription, AlertDialogHeader, AlertDialogTitle } from "@/interface/controls/components/ui/alert-dialog.jsx";
import { Field, FieldLabel, FieldError, FieldDescription } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { ItemGroup } from "@/components/ui/item.tsx";
import { Select, SelectTrigger, SelectValue, SelectContent, SelectGroup, SelectItem } from "@/interface/controls/components/ui/select.jsx";
import { Spinner } from "@/components/ui/spinner";
import { toast } from "@/interface/context.js";
import fieldsCatalog from '@/review/admin-fields.catalog';
import copy from '@/review/admin-copy.catalog';
import text from '@/locales/interface.catalog';
import { gatewayRequest, gatewayFailureText, jobFailureMessage } from '@/lib/workspace-api';
import { pendingJob, useConnection } from '@/interface/connection';
import { Action43 } from '@/interface/settings/Shared43.jsx';

const t = copy.networkConnection, w = copy.wifi, labels = text.networkPort;
function PortCard({ device, networks, open }) {
    const { name: port, connected: online } = device;
    const wifi = device.kind === 'wifi';
    const Icon = wifi ? Wifi : EthernetPort;
    const name = wifi ? device.ssid || device.profile?.ssid || port : port;
    const nearby = wifi && networks.find(item => item.ssid === name);
    const assigned = online ? device.addresses[0] : null;
    const profile = device.profile;
    const p = {
        method: profile?.method,
        address: assigned?.address || profile?.address,
        prefix: assigned?.prefix ?? profile?.prefix,
        gateway: device.gateway || profile?.gateway,
        dns: device.dns?.length ? device.dns : profile?.dns ?? [],
    };
    const lines = [
        [t.assignment, !profile ? labels.none : p.method === 'manual' ? t.manual : t.dhcp],
        [labels.router, p.gateway || labels.none],
        [t.dns, p.dns.filter(Boolean).join(' · ') || (profile?.dns_auto ? t.automatic : labels.none)]
    ];
    return <Card className="network43-port">
    <CardHeader>
      <div className="network43-heading">
        {wifi ? <CardTitle role="heading" aria-level={2}>{w.network}</CardTitle> :
            <div className="network43-identity">
            <span className="network43-emblem" data-live={online}><Icon aria-hidden="true"/></span>
            <div><CardTitle role="heading" aria-level={2}>{name}</CardTitle><span>{labels.networkPort}</span></div>
          </div>}
        <Badge variant={online ? 'success' : 'secondary'} role="status">{online ? t.connected : t.disconnected}</Badge>
      </div>
    </CardHeader>
    <CardContent>
      {wifi && <div className="network43-identity">
        <span className="network43-emblem" data-live={online}><Icon aria-hidden="true"/></span>
        <div>
          <strong>{name}</strong>
          <span>{[port, nearby && (nearby.security || w.open)].filter(Boolean).join(' · ')}</span>
        </div>
      </div>}
      <dl className="network43-spec">
        <div><dt>{t.ipv4}</dt><dd>{p.address ? p.address + '/' + p.prefix : labels.none}</dd></div>
        {lines.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>
      {!online && !wifi && <p className="network43-offline">{labels.noCable}</p>}
      {!device.managed && <p className="network43-offline">{t.unmanaged}</p>}
      <div className="actions43">
        <Action43 icon={SlidersHorizontal} disabled={!device.managed || (wifi && !device.ssid && !profile?.ssid)} variant="outline" onClick={event => open({ port, trigger: event.currentTarget })}>{t.parameters}</Action43>
      </div>
    </CardContent>
  </Card>;
}
function ScanCard({ device, nearby, scan, refresh, error, open }) {
    const port = device.name;
    const group = React.useRef(null);
    React.useLayoutEffect(() => {
        const list = group.current;
        if (!list)
            return;
        const visible = Array.from(list.children).slice(0, 5);
        const resize = () => {
            const limit = visible.reduce((sum, row) => sum + row.getBoundingClientRect().height, 0);
            if (limit > 0)
                list.style.setProperty('--scan-height44', limit + 'px');
        };
        resize();
        const observer = new ResizeObserver(resize);
        visible.forEach(row => observer.observe(row));
        return () => observer.disconnect();
    }, [nearby, device.ssid]);
    return <Card className="network43-scan">
    <CardHeader>
      <div className="network43-heading">
        <CardTitle role="heading" aria-level={2}>{w.available}</CardTitle>
        <Action43 icon={RefreshCw} variant="outline" busy={!!scan} onClick={refresh}>{w.scan}</Action43>
      </div>
    </CardHeader>
    <CardContent>
      {error && <FieldError role="alert">{error}</FieldError>}
      <ItemGroup ref={group} aria-label={w.available} aria-busy={!!scan}>
        {nearby.map(({ ssid, security, strength }) => {
            const Signal = strength > 70 ? Wifi : strength > 40 ? WifiHigh : WifiLow;
            return <Button key={ssid} disabled={!device.managed} variant="ghost" className="network43-choice" aria-label={w.selection.replace('{network}', ssid)} aria-current={ssid === device.ssid || undefined} onClick={event => open({ port, network: ssid, trigger: event.currentTarget })}>
            <Signal className="network43-signal" aria-hidden="true"/>
            <span className="network43-ssid">
              <strong>{ssid}</strong>
              <span>{!!security && <LockKeyhole aria-hidden="true"/>}{security || w.open}<span aria-hidden="true">·</span>{w.signal} {strength} %</span>
            </span>
            {ssid === device.ssid && <Badge variant="success">{w.connected}</Badge>}
            <ChevronRight className="network43-next" aria-hidden="true"/>
          </Button>;
        })}
      </ItemGroup>
      <div className="actions43"><Action43 icon={Plus} disabled={!device.managed} variant="outline" onClick={event => open({ port, network: '', trigger: event.currentTarget })}>{w.manual}</Action43></div>
    </CardContent>
  </Card>;
}
function Choice({ id, label, value, options, choose }) {
    return <Field>
    <FieldLabel htmlFor={id}>{label}</FieldLabel>
    <Select value={value} items={options} onValueChange={choice => { if (choice)
        choose(String(choice)); }}>
      <SelectTrigger id={id}><SelectValue /></SelectTrigger>
      <SelectContent><SelectGroup>{options.map(item => <SelectItem key={item.value} value={item.value} disabled={item.disabled}>{item.label}</SelectItem>)}</SelectGroup></SelectContent>
    </Select>
  </Field>;
}

function AddressField({ id, label, value, disabled, update, error, help, numeric }) {
    return <Field data-invalid={!!error}>
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      <Input id={id} disabled={disabled} autoCapitalize="none" inputMode={numeric ? "numeric" : "text"}
        spellCheck={false} autoComplete="off" value={value ?? ''} onChange={event => update(event.target.value)}
        aria-invalid={!!error} aria-describedby={error || help ? id + '-message' : undefined}/>
      {error ? <FieldError role="alert" id={id + '-message'}>{error}</FieldError>
        : help ? <FieldDescription id={id + '-message'}>{help}</FieldDescription> : null}
    </Field>;
}

function Parameters({ kind, connection }) {
    const { profile: draft, edit, errors, actual, actualDns, selected, changeAddressMode, changeDnsMode } = connection;
    const prefix = 'network-' + kind + '-';
    const auto = draft.method === 'auto';
    const manual6 = draft.ipv6_method === 'manual';
    const options = label => [{ value: 'auto', label }, { value: 'manual', label: t.manual }];
    function field(name, label, value, disabled, update) {
        return <AddressField key={name} id={prefix + name} label={label} value={value} disabled={disabled}
            update={update ?? (next => edit({ [name]: next }))} error={errors[name]}/>;
    }
    function resolvers(version) {
        const ipv6 = version === 6;
        const name = ipv6 ? 'dns6' : 'dns';
        const automatic = ipv6 ? draft.dns6_auto !== false : draft.dns_auto;
        const servers = ipv6 ? draft.dns6 ?? [] : automatic ? actualDns : draft.dns;
        return <section>
          <h3>{t.dns}</h3>
          <Choice id={prefix + name + '-mode'} label={t.dnsAssignment} value={automatic ? 'auto' : 'manual'}
             options={options(t.automatic)} choose={ipv6 ? mode => edit({ dns6_auto: mode === 'auto' }) : changeDnsMode}/>
          {(!ipv6 || !automatic) && Array.from({ length: Math.max(2, servers.length) }, (_, index) =>
            field(name + '-' + index, index === 0 ? t.primary : index === 1 ? t.secondary : t.dnsNumber.replace('{number}', String(index + 1)),
                servers[index] || '', automatic, value => {
                    const values = [...servers];
                    values[index] = value;
                    edit({ [name]: Array.from(values, item => item ?? '') });
                }))}
          {errors[name] && <FieldError role="alert">{errors[name]}</FieldError>}
        </section>;
    }
    return <>
      <div className="network43-columns">
        <section>
          <h3>{t.ipv4}</h3>
          <Choice id={prefix + 'method'} label={t.assignment} value={draft.method} options={options(t.dhcp)} choose={changeAddressMode}/>
          {field('address', t.address, auto ? actual?.address : draft.address, auto)}
          {field('prefix', t.prefix, auto ? actual?.prefix : draft.prefix, auto)}
          {field('gateway', t.gateway, auto ? actual && selected.gateway : draft.gateway, auto)}
        </section>
        {resolvers(4)}
      </div>
      <div className="network43-columns">
        <section>
          <h3>{t.ipv6}</h3>
          <Choice id={prefix + 'method6'} label={t.assignment} value={draft.ipv6_method ?? 'auto'}
            options={[...options(t.automatic), { value: 'disabled', label: t.disabled }]}
            choose={ipv6_method => edit({ ipv6_method })}/>
          {manual6 && <>
            {field('address6', t.ipv6, draft.address6)}
            {field('prefix6', t.prefix6, draft.prefix6)}
            {field('gateway6', t.gateway, draft.gateway6)}
          </>}
        </section>
        {draft.ipv6_method !== 'disabled' && resolvers(6)}
      </div>
    </>;
}

function Editor({ initial, snapshot, networks, onDirty, close, refresh, kind, unavailable }) {
    const wifi = kind === 'wifi', connect = initial.network !== undefined;
    const [ask, setAsk] = React.useState(false);
    const [open, setOpen] = React.useState(true);
    function finish() { setOpen(false); onDirty(false); }
    const connection = useConnection({ snapshot, kind, connect, port: initial.port, initialSSID: initial.network ?? initial.ssid ?? '',
        onDirty: () => onDirty(true), onSaved: () => { refresh(); finish(); } });
    const { selected, ssid, password, job, seconds, pending, unreachable, busy, profile, profileError, errors,
        message, vlan, invalidTag, edit, editCredentials } = connection;
    const saving = busy && pending;
    const offline = job?.offline;
    const isReady = job?.state === 'applying' && job.can_confirm && !unreachable;
    const port = connection.interfaceChoice ?? initial.port;
    const showInterface = !wifi || connection.interfaces.length > 1 || (connection.interfaces.length === 1 && (!selected || connection.interfaceChoice !== null));
    const interfaceOptions = connection.interfaces.map(({ name }) => ({ value: name, label: name }));
    if (!selected) interfaceOptions.unshift({ value: port, label: port, disabled: true });
    const adapterNotice = !selected
        ? (connection.interfaces.length ? jobFailureMessage('network_interface_missing', true) : t.noInterface)
        : !selected.managed ? t.unmanaged : '';
    const label = connect ? t.connect : t.apply;
    const actionIcon = connect ? Wifi : ArrowRightToLine;
    const status = unreachable ? t.reconnecting : offline ? (wifi ? t.offlineWifi : t.offline) : isReady ? t.ready : t.connecting;
    const jobTitle = React.useRef(null);
    const submit = React.useRef(null);
    const confirmationExit = React.useRef(null);
    const blocked = busy || unavailable || !selected?.managed || invalidTag || !profile || !!profileError || pendingJob(snapshot.pending);
    React.useEffect(() => {
        if (pending) jobTitle.current?.focus();
    }, [pending]);
    React.useEffect(() => {
        if (job?.state === 'rolled_back' || job?.state === 'unconfirmed') refresh();
    }, [job?.state, refresh]);
    function prepare() {
        setAsk(false);
        if (!blocked) void connection.apply();
    }
    const target = networks.find(item => item.ssid === ssid);
    const openNetwork = profile?.auth !== 'peap' && target && !target.security;
    const help = openNetwork ? labels.openNetwork : t.passwordHelp;
    function credential(key, value, update, error) {
        const isPassword = key === 'wifi-pass';
        const id = 'admin-' + key;
        const field = fieldsCatalog.fields[key];
        return <Field data-invalid={!!error}>
      <FieldLabel htmlFor={id}>{field.label}{field.required ? ' *' : ''}</FieldLabel>
      <Input id={id} type={isPassword ? 'password' : 'text'} autoComplete={isPassword ? 'new-password' : 'off'} required={field.required} disabled={isPassword && openNetwork} autoCapitalize="none" spellCheck={false} value={value} placeholder={isPassword ? undefined : text.connectionExamples.wifiName} onChange={event => { update(event.target.value); }} aria-invalid={!!error} aria-describedby={isPassword ? id + '-help' : undefined} aria-errormessage={error ? id + '-error' : undefined}/>
      {isPassword && <FieldDescription id={id + '-help'}>{help}</FieldDescription>}
      {error && <FieldError id={id + '-error'}>{error}</FieldError>}
    </Field>;
    }
    return <Dialog open={open} onOpenChange={(value, details) => {
            if (!value) {
                if (pending || busy)
                    details.cancel();
                else
                    finish();
            }
        }} onOpenChangeComplete={visible => { if (!visible)
        close(); }}>
    <DialogContent className={'network43-editor' + (connect || pending ? ' network43-compact' : '')} showCloseButton={!pending && !busy} finalFocus={() => initial.trigger}>
      <DialogHeader>
        <DialogTitle tabIndex={-1} ref={jobTitle}>{pending ? t.pending : connect ? w.connect : t.parameters}</DialogTitle>
        <DialogDescription>{wifi ? (connect && !pending ? w.impact : ssid + ' · ' + port) : selected ? port + ' · ' + (selected.connected ? t.connected : t.disconnected) : port}</DialogDescription>
      </DialogHeader>
      {pending ? <>
        <div className="network43-job">
          <div className="network43-status" role="status">{!seconds || !isReady ? <Spinner /> : offline ? (wifi ? <Wifi /> : <EthernetPort />) : <CircleCheck />}<span>{unreachable ? t.reconnecting : !seconds ? t.verifyingRollback : status}</span></div>
          <div className="network43-counter" role="timer"><Timer aria-hidden="true"/>{t.countdown.replace('{seconds}', String(seconds))}</div>
        </div>
        <div className="actions43 network43-footer">
          {message && <FieldError role="alert">{message}</FieldError>}
          <Action43 icon={Save} busy={saving} disabled={!isReady || !seconds} onClick={connection.confirm}>{offline ? t.saveProfile : t.keep}</Action43>
        </div>
      </> : <>
        <div className="network43-fields">
          <fieldset className="contents" disabled={busy}>
          {showInterface && <Choice id={'network-' + kind + '-interface'} label={t.interface} value={port}
            options={interfaceOptions} choose={connection.changeInterface}/>}
          {!wifi && <AddressField id="network-vlan" label={t.vlan} value={vlan} numeric update={connection.changeVlan}
            help={t.vlanHelp} error={invalidTag ? t.vlanHelp : errors.vlan}/>}
          {connect && credential('wifi-ssid', ssid, v => editCredentials('wifi-ssid', v), errors.ssid)}
          {adapterNotice ? <p role="status">{adapterNotice}</p>
            : profileError ? <FieldError role="alert">{profileError}</FieldError>
            : profile && !invalidTag ? connect ? <>
                <Choice id="network-wifi-auth" label={t.auth} value={profile.auth ?? 'personal'}
                  options={[{ value: 'personal', label: t.personal }, { value: 'peap', label: t.enterprise }]} choose={connection.changeAuth}/>
                {profile.auth === 'peap' && <>
                  <AddressField id="network-wifi-identity" label={t.identity} value={profile.identity} update={identity => edit({ identity })} error={errors.identity}/>
                  <AddressField id="network-wifi-domain" label={t.domain} value={profile.domain} update={domain => edit({ domain })} error={errors.domain}/>
                </>}
                {credential('wifi-pass', password, v => editCredentials('wifi-pass', v), errors.password)}
              </> : <Parameters kind={kind} connection={connection}/>
            : !invalidTag && <LoadingPanel label={t.loading} />}
          {message && <FieldError role="alert">{message}</FieldError>}
          </fieldset>
        </div>
        <div className="actions43 network43-footer">
          <Button variant="outline" disabled={busy} onClick={finish}>{w.cancel}</Button>
          <Action43 icon={actionIcon} disabled={blocked} busy={busy} ref={submit} onClick={() => { confirmationExit.current = submit.current; setAsk(true); }}>{label}</Action43>
        </div>
      </>}
      <AlertDialog open={ask} onOpenChange={setAsk}>
        <AlertDialogContent className="network43-confirm" forceBackdrop finalFocus={() => pending ? jobTitle.current : confirmationExit.current ?? document.querySelector('.network43-editor [aria-invalid=true]') ?? submit.current}>
          <AlertDialogHeader>
            <AlertDialogTitle>{label}</AlertDialogTitle>
            <AlertDialogDescription>{wifi ? t.impact : t.ethernetImpact}</AlertDialogDescription>
          </AlertDialogHeader>
          <div className="actions43">
            <Button variant="outline" onClick={() => setAsk(false)}>{w.cancel}</Button>
            <Action43 icon={actionIcon} disabled={blocked} onClick={prepare}>{copy.actions.confirm}</Action43>
          </div>
        </AlertDialogContent>
      </AlertDialog>
    </DialogContent>
  </Dialog>;
}

function useWifiScan(enabled) {
    const [networks, setNetworks] = React.useState([]);
    const [scan, setScan] = React.useState(enabled ? 'auto' : '');
    const [error, fail] = React.useState('');
    React.useEffect(() => {
        if (!scan || !enabled) return;
        const controller = new AbortController();
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]);
        gatewayRequest('/api/wifi/escanear', { signal, priority: scan === 'auto' ? 'low' : 'auto' }).then(result => {
            if (controller.signal.aborted) return;
            const found = new Map();
            for (const row of result.redes) {
                if (!row.ssid || typeof row.ssid !== 'string') continue;
                const strength = Math.min(100, Math.max(0, Number(row.signal) || 0));
                if (found.has(row.ssid) && found.get(row.ssid).strength >= strength) continue;
                found.set(row.ssid, { ssid: row.ssid, security: row.security === '--' ? '' : row.security, strength });
            }
            setNetworks([...found.values()]);
            fail('');
            if (scan === 'user') toast.add({ type: 'success', title: w.scanComplete });
        }).catch(reason => {
            if (!controller.signal.aborted) fail(gatewayFailureText(reason, 'network'));
        }).finally(() => {
            if (!controller.signal.aborted) setScan('');
        });
        return () => controller.abort();
    }, [scan, enabled]);
    return { nearby: networks, scan, refresh: () => setScan('user'), error };
}

export function Network43({ kind, onDirty, network }) {
    const snapshot = network.data;
    const devices = snapshot.interfaces.filter(item => item.kind === kind);
    const wifi = kind === 'wifi';
    const station = devices.find(item => item.connected) ?? devices[0];
    const search = useWifiScan(wifi);
    const [selection, open] = React.useState(null);
    const operation = pendingJob(snapshot.pending) ? snapshot.pending : null;
    const active = devices.find(item => item.name === operation?.interface);
    const selected = selection || (active ? { port: active.name, ssid: active.ssid } : null);
    function edit(entry) {
        const device = devices.find(item => item.name === entry.port);
        open({ ...entry, ssid: device?.ssid || device?.profile?.ssid });
    }
    return <div className="network43" data-kind={kind}>
      {devices.map(device => <PortCard key={device.name} device={device} networks={search.nearby} open={edit}/>)}
      {wifi && station && <ScanCard device={station} open={edit} {...search}/>}
      {selected && <Editor initial={selected} kind={kind} unavailable={!!network.error} snapshot={snapshot} networks={search.nearby}
          close={() => open(null)} onDirty={onDirty} refresh={network.refresh}/>}
    </div>;
}
