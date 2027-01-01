import { useSession } from '@/interface/session';
import { LoadingPanel } from '@/components/ui/workspace-loading'
import { Fragment, useMemo, useState } from 'react';
import { Save, TriangleAlert } from 'lucide-react';
import { Alert, AlertDescription } from "@/components/ui/alert.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Card, CardTitle } from "@/components/ui/card.tsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { Field, FieldLabel, FieldError, FieldDescription } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table.tsx";
import { Tabs, TabsContent, TabsTrigger } from "@/interface/controls/components/ui/tabs.jsx";
import { NumberInput } from "@/interface/controls/components/vibra/number-input.jsx";
import { SettingsCategoryList } from "@/interface/controls/review/settings-category-list.jsx";
import { bacnetDraft, bacnetRequest } from "@/review/bacnet-model.ts";
import c from "@/review/bacnet-copy.catalog.ts";
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { useTask, notify } from "@/interface/settings/service-form.js";
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { gatewayPost } from '@/lib/workspace-api';
import { accessSession, identityCsrf } from '@/lib/login-api';
import { SettingsNotice } from './Work52.jsx';
import labels from "@/interface/settings/bacnet44.catalog.js";
const f = c.fields;
function changed(a, b) { return JSON.stringify(a) !== JSON.stringify(b); }
function Choice({ id, label, accessible, reason, checked, disabled, select }) {
    return <Field orientation="horizontal" className="bac44-choice">
    <Checkbox id={id} checked={checked} aria-label={accessible} aria-describedby={reason} disabled={disabled} onCheckedChange={select}/>
    <FieldLabel htmlFor={id}>{label}</FieldLabel>
  </Field>;
}
function Interfaces({ data, task, network, runtime }) {
    const t = c.interfaces;
    const draft = task.draft;
    const adapters = network.error ? [] : network.data?.interfaces ?? [];
    const current = runtime === 'active' ? data.runtime.addresses : [];
    const names = new Set([...adapters.map(a => a.name), ...(draft.interfaces ?? []), ...current.map(a => a.interface)]);
    const lan = Array.from(names, name => {
        const adapter = adapters.find(item => item.name === name);
        const address = current.filter(a => a.interface === name).map(a => a.address).join(', ');
        const label = adapter ? t.name.replace('{type}', t[adapter.kind]).replace('{name}', name) : name;
        const eligible = !!address || adapter?.connected && adapter.addresses.some(a => !a.address.includes(':'));
        const status = address ? c.states.active : adapter && !adapter.connected ? t.disconnected :
            !adapter && network.data && !network.error ? t.missing :
            !adapter || runtime === 'unknown' || runtime === 'starting' ? t.unknown : t.noService;
        return { name, label, address, eligible, status };
    });
    const notice = network.error ? t.unavailable : network.loading ? t.loading : lan.length ? '' : t.empty;
    const selected = draft.interfaces ?? lan.filter(row => row.eligible).map(row => row.name).sort();
    const error = task.errors['bacnet-interfaces'];
    return <section className="bac44-lan" aria-labelledby="bacnet-interfaces-title">
    <CardTitle role="heading" aria-level={2} id="bacnet-interfaces-title">{c.access.label}</CardTitle>
    <div id="bacnet-interfaces" tabIndex={-1} aria-describedby={error ? 'bacnet-interfaces-error' : undefined}>
      {notice && <FieldDescription>{notice}</FieldDescription>}
      {lan.length > 0 && <Table aria-label={c.access.label}>
        <TableHeader><TableRow>
          <TableHead>{c.access.interface}</TableHead>
          <TableHead>{c.access.address}</TableHead>
          <TableHead>{f.udp_port}</TableHead>
          <TableHead>{c.access.status}</TableHead>
        </TableRow></TableHeader>
        <TableBody>{lan.map(({name, label, address, status}) => {
            return <TableRow key={name}>
            <TableCell><Choice id={'bacnet-use-' + name} label={label} accessible={t.useNamed.replace('{name}', label)} checked={selected.includes(name)} disabled={!task.configure || !!task.busy} select={value => task.change('interfaces', value ? [...selected, name].sort() : selected.filter(key => key !== name))}/></TableCell>
            <TableCell><span className="bac44-label">{c.access.address}</span>{address || c.access.emptyValue}</TableCell>
            <TableCell><span className="bac44-label">{f.udp_port}</span>{address ? data.settings.udp_port : c.access.emptyValue}</TableCell>
            <TableCell><Badge variant={address ? 'success' : 'secondary'}>{status}</Badge></TableCell>
          </TableRow>;
        })}</TableBody>
      </Table>}
    </div>
    {error && <FieldError id="bacnet-interfaces-error">{error}</FieldError>}
  </section>;
}
function Parameters({ task }) {
    const { draft, change, busy, errors, base } = task;
    function input(key, help) {
        const id = 'bacnet-' + key;
        const issue = errors[id];
        const common = { id, value: draft[key], disabled: !!busy || !(key === 'write_peers' ? task.admin : task.configure), 'aria-invalid': issue ? true : undefined,
            'aria-describedby': issue ? id + '-error' : help ? id + '-help' : undefined };
        return <Field data-invalid={!!issue || undefined} className="svcField43">
      <FieldLabel htmlFor={id}>{f[key]}</FieldLabel>
      {(key === 'udp_port' || key === 'instance') ?
                <NumberInput {...common} min={key === 'instance' ? 0 : 1024} max={key === 'instance' ? 4194302 : 65535} onValueChange={value => change(key, value)}/> :
                <Input {...common} autoComplete="off" spellCheck={false} maxLength={key === 'name' ? 64 : undefined} onChange={event => change(key, event.target.value)}/>}
      {issue ? <FieldError id={id + '-error'}>{issue}</FieldError> : help && <FieldDescription id={id + '-help'}>{help}</FieldDescription>}
    </Field>;
    }
    return <section className="bac44-settings" aria-labelledby="bacnet-device-title">
    <CardTitle role="heading" aria-level={2} id="bacnet-device-title">{labels.device}</CardTitle>
    <Choice label={f.enabled} id="bacnet-enabled" checked={draft.enabled} disabled={!task.toggle || !!busy} select={value => change('enabled', value)}/>
    {input('name')}
    <div className="bac44-ports">{input('instance', c.instanceHelp)}{input('udp_port')}</div>
    <div className="bac44-write">
      <Choice id="bacnet-restrict-writes" label={f.restrict_write_peers} checked={draft.restrict_write_peers} disabled={!task.admin || !!busy} select={value => change('restrict_write_peers', value, value ? {} : { write_peers: base.write_peers })}/>
      {draft.restrict_write_peers ? input('write_peers', c.peersHelp) :
            <Alert><TriangleAlert aria-hidden="true"/><AlertDescription>{c.unrestrictedWrites}</AlertDescription></Alert>}
    </div>
  </section>;
}
function PointRows({ data, task, direction }) {
    const t = c.points;
    const reading = direction === 'read';
    const title = t[direction];
    const groups = useMemo(() => {
        const map = new Map();
        for (const point of data.points) {
            if (point.direction !== direction)
                continue;
            const key = JSON.stringify([point.device_uid, point.device_name]);
            const group = map.get(key) ?? [];
            group.push(point);
            map.set(key, group);
        }
        return Array.from(map.values());
    }, [direction, data]);
    const selected = new Set(task.draft.selected);
    const update = (key, value) => {
        if (value)
            selected.add(key);
        else
            selected.delete(key);
        task.change('selected', Array.from(selected).sort());
    };
    return <section className="bac44-list" aria-labelledby={'bacnet-' + direction}>
    <CardTitle role="heading" aria-level={2} id={'bacnet-' + direction}>{title}</CardTitle>
    {!groups.length ? <FieldDescription>{reading ? t.emptyRead : t.emptyWrite}</FieldDescription> : <Table aria-label={title}>
      <TableHeader><TableRow>
        <TableHead>{reading ? t.publish : t.allow}</TableHead>
        <TableHead>{t.unit}</TableHead>
        <TableHead>{t.object}</TableHead>
      </TableRow></TableHeader>
      {groups.map(group => {
                const first = group[0];
                const node = first.node_name || t.node.replace('{origin}', String(first.origin));
                const name = node + ' · ' + (first.device_name || t.device);
                return <TableBody key={JSON.stringify([first.device_uid, first.device_name])}>
          <TableRow className="bac44-group"><TableHead scope="rowgroup" colSpan={3}>{name}</TableHead></TableRow>
          {group.map(point => {
                        const available = point.state === 'available';
                        const checked = available && selected.has(point.key);
                        const submitted = available && point.selected;
                        const id = point.object_instance == null ? null : point.object_type + ':' + point.object_instance;
                        const status = checked === submitted ? (submitted ? null : t.unassigned) : checked ? t.assignOnSave : t.removeOnSave;
                        const reason = available ? undefined : 'bacnet-reason-' + point.key;
                        return <Fragment key={point.key}>
              <TableRow className="bac44-point" data-status={point.state}>
                <TableCell>
                  <Choice label={point.name} id={'bacnet-point-' + point.key} accessible={(reading ? t.publishNamed : t.allowNamed).replace('{name}', point.name).replace('{source}', name)} checked={checked} reason={reason} select={value => update(point.key, value)} disabled={!!task.busy || !available || !(reading ? task.configure : task.admin)}/>
                </TableCell>
                <TableCell>{point.unit ?? t.unitless}</TableCell>
                <TableCell>
                  <div className="bac44-object">
                    <span className="bac44-label">{t.object}</span>
                    {status && <Badge wrap variant={checked === submitted ? 'secondary' : 'outline'}>{status}</Badge>}
                    {id && <span>{submitted ? id : t.reserved.replace('{id}', id)}</span>}
                  </div>
                </TableCell>
              </TableRow>
              {!available && <TableRow className="bac44-hint">
                <TableCell colSpan={3}><span id={reason} className="bac44-reason">{t[point.state]}</span></TableCell>
              </TableRow>}
            </Fragment>;
                    })}
        </TableBody>;
            })}
    </Table>}
  </section>;
}
export function Bacnet44({ kind, onDirty, network }) {
    const resource = useGatewayResource('/api/bacnet', 5000);
    if (!resource.data || resource.errorStatus === 403)
        return resource.loading ? <LoadingPanel /> : <SettingsNotice kind={kind} state={resource}/>;
    return <BacnetForm resource={resource} network={network} onDirty={onDirty}/>;
}

function BacnetForm({ resource, onDirty, network }) {
    const [saved, setSaved] = useState(resource.data);
    const data = saved.revision > resource.data.revision ? saved : resource.data;
    const [tab, setTab] = useState('service');
    const { access } = useSession();
    const writes = data.points.some(point => point.direction === 'write' && point.selected);
    const task = {
        ...useTask(bacnetDraft(data), onDirty, changed),
        admin: access.admin,
        configure: access.allowed('integrations.bacnet.configure') && (access.admin || !data.settings.enabled || !writes),
        toggle: access.allowed('integrations.bacnet.toggle') && (access.admin || data.settings.enabled || !writes),
    };
    const { busy, dirty } = task;
    const runtime = resource.error || data.runtime.reason === 'bacnet_runtime_stale' ? 'unknown' : data.runtime.state;
    const reason = tab === 'service' ? resource.error ? 'bacnet_runtime_stale' : data.runtime.reason : null;
    // Se mantiene la revisión de partida mientras haya cambios sin guardar.
    const accept = next => {
        setSaved(next);
        task.setSaved(bacnetDraft(next));
    };
    if (!dirty && !busy && data !== saved) accept(data);
    function save(event) {
        event.preventDefault();
        if (busy || !dirty)
            return;
        const result = bacnetRequest(task.draft, saved.revision, saved.points);
        if ('error' in result) {
            const key = result.error === 'peersRequired' ? 'write_peers' : result.error;
            setTab('service');
            task.run('save', { ['bacnet-' + key]: c.errors[result.error] }, () => false);
            return;
        }
        task.run('save', {}, async () => {
            try {
                await accessSession();
                const next = await gatewayPost('/api/bacnet', result.body, {'X-Modulinkr-CSRF': identityCsrf()});
                if (!next || !Number.isSafeInteger(next.revision) || !next.settings || !Array.isArray(next.points) || !next.runtime)
                    throw new Error('bacnet_save_unconfirmed');
                accept(next);
                resource.refresh();
                notify(c.saved);
            } catch (error) {
                const code = error.code || error.message;
                if (code === 'bacnet_revision_conflict' || code === 'bacnet_point_unavailable') resource.refresh();
                notify(code === 'bacnet_write_peers_required' ? c.errors.peersRequired : c.errors[code] ?? c.saveFailed, 'error');
                return false;
            }
        });
    }
    return <Card className="bac44" data-lock44={busy ? "busy" : undefined}>
    <Tabs value={tab} onValueChange={setTab}>
      <div className="tabs44-head bac44-top">
        <SettingsCategoryList aria-label={c.title}>
          <TabsTrigger value="service">{c.tabs.service}</TabsTrigger>
          <TabsTrigger value="points">{c.tabs.points}</TabsTrigger>
        </SettingsCategoryList>
        <span className="bac44-status"><Badge role="status" variant={runtime === 'active' ? 'success' : runtime === 'unavailable' ? 'destructive' : 'secondary'}>{c.states[runtime]}</Badge></span>
      </div>
      <form noValidate onSubmit={save} aria-busy={!!busy}>
        <TabsContent value="service">
          <div className="bac44-grid"><Parameters task={task}/><Interfaces data={data} task={task} network={network} runtime={runtime}/></div>
        </TabsContent>
        <TabsContent value="points">
          <div className="bac44-grid bac44-groups"><PointRows data={data} task={task} direction="read"/><PointRows data={data} task={task} direction="write"/></div>
        </TabsContent>
        <div className="actions43 bac44-actions">
          <Action43 variant="outline" onClick={() => { task.reset(); accept(data); }} disabled={!dirty || !!busy}>{c.cancel}</Action43>
          <Action43 icon={Save} type="submit" busy={!!busy} done={task.done === 'save'} disabled={!dirty} aria-label={busy ? c.saving : undefined}>{c.save}</Action43>
        </div>
        {reason && <Alert><TriangleAlert aria-hidden="true"/><AlertDescription>{runtime === 'active' && reason === 'bacnet_bind_failed' ? c.partialLan : c.runtimeReasons[reason] ?? c.runtimeUnavailable}</AlertDescription></Alert>}
      </form>
    </Tabs>
  </Card>;
}
