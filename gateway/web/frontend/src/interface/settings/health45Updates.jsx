import { Card } from '@/components/ui/card';
import { useSession } from '@/interface/session';
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { versionWithoutBuild } from '@/lib/firmware-version';
import { localizedDateFormat } from '@/lib/locale';
import { workspaceNavigationEvent } from '@/lib/workspace-navigation';
import { attemptReason, attemptTarget } from '@/lib/firmware-attempts';
import { updateDestination, campaignProgress } from '@/lib/update-view';
import mesh from '@/review/firmware-campaign-copy.catalog';
import { Firmware39 } from './Firmware39';
import { radioFailure } from '@/interface/radio-installation';
import { Radio39 } from './Radio39';
import './updates.css';
import { useLayoutEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, ChevronRight, History, Cpu, Download, FileText, HardDriveDownload, RadioTower, RefreshCw, Router, Server } from 'lucide-react';
import { Badge } from "@/components/ui/badge.tsx";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from "@/interface/controls/components/ui/dialog.jsx";
import { Progress, ProgressValue, ProgressLabel } from "@/interface/controls/components/ui/progress.jsx";
import { Switch } from "@/components/ui/switch.tsx";
import copy from "@/review/admin-copy.catalog";
import u from "@/review/updates-copy.catalog";
import labels from "@/locales/interface.catalog";
import { useUpdateCatalog } from "@/interface/update-catalog";
import { ScheduleAction, ScheduleStatus } from "./UpdateSchedule";
import { schedulePending } from "@/lib/update-schedule";
import { Action43 } from "@/interface/settings/Shared43.jsx";
const targets = { gateway: Router, server: Server, nodes: Cpu, radio: RadioTower };
const actions = { download: Download, install: HardDriveDownload, details: FileText };
const impacts = { gateway: u.gatewayImpact, server: u.serverImpact, radio: copy.radio.impact, nodes: u.nodesImpact };

function UpdateDialog({ catalog, fallback, radioBusy }) {
    const { row, close, trigger, active: running, canSchedule, schedule, refresh } = catalog;
    const heading = useRef(null);
    const download = row?.action === 'download';
    const install = row?.action === 'install' || row?.action === 'installRadio';
    const canBook = canSchedule && row?.action === 'install' && row.sha256 && !schedulePending(schedule);
    const done = row?.done, label = row?.status, progress = row?.progress;
    const Action = actions[install ? 'install' : row?.action];
    useLayoutEffect(() => {
        if (running || done) heading.current?.focus();
    }, [running, done]);
    return <Dialog open={!!row} onOpenChange={(open, detail) => { if (!open) {
        if (running)
            detail.cancel();
        else
            close();
    } }}>
  {row && <DialogContent className="health45-dialog max-h-[calc(100dvh-2rem)] overflow-auto" showCloseButton={!running} style={row.confirmationSize && { minHeight: row.confirmationSize.height }} finalFocus={() => trigger.current?.isConnected && !trigger.current.disabled ? trigger.current : fallback.current}>
   <DialogHeader>
    <DialogTitle ref={heading} tabIndex={-1}>{row.title} · {row.available}</DialogTitle>
    <DialogDescription>{row.blocked ? u.blocked + ' · ' + row.blocked : row.readOnly ? u.permission :
        row.action === 'details' ? (row.key === 'server' && row.external ? u.serverAction : u.details) : (download ? u.downloadImpact : impacts[row.key])}</DialogDescription>
   </DialogHeader>
   <div className="health45-notes"><strong>{u.notes}</strong>
       {row.notes.length ? row.notes.map((note, i) => <p key={i}>{note}</p>) : <p>{u.emptyNotes}</p>}
   </div>
   <DialogFooter className="flex-wrap" style={row.confirmationSize && { minHeight: row.confirmationSize.footerHeight }}>
    {running ? <Progress value={progress} aria-label={label}>
      <div className="flex items-center justify-between w-full gap-2"><ProgressLabel aria-live="polite">{label}</ProgressLabel>
      {progress !== null && <ProgressValue />}</div></Progress> :
                <>{done && <span className="health45-result" role="status">{label}{row.description && <span> {row.description}</span>}</span>}
      <Action43 onClick={close} variant={done ? 'default' : 'outline'}>{u.close}</Action43>
      {!done && canBook && <ScheduleAction item={{ component: row.key, version: row.available, sha256: row.sha256 }}
        disabled={!row.runnable} refresh={refresh} onSaved={close}/>}
      {!done && (download || install) && <Action43 icon={Action} variant={install ? 'destructive' : 'default'}
        disabled={!!row.blocked || !row.runnable || (radioBusy && row.key === 'radio')} onClick={e => catalog.run(e.currentTarget)}>{install ? u.install : u.download}</Action43>}
     </>}
   </DialogFooter>
  </DialogContent>}
 </Dialog>;
}
const format = localizedDateFormat({ dateStyle: 'medium', timeStyle: 'short' });

function visit(tab, extra = {}) {
    const params = new URLSearchParams({ screen: 'settings', section: 'updates', tab, ...extra });
    history.pushState(null, '', '?' + params);
    window.dispatchEvent(new Event(workspaceNavigationEvent));
}

function Task({ title, subtitle, label, percent, description, children }) {
    return <Card className="health45"><div className="health45-body updateTask">
        <header className="updateLine"><div><h3>{title}</h3><p>{subtitle}</p></div><Badge variant="secondary" wrap>{label}</Badge></header>
        <div className="updateLine">
            <Progress value={percent} aria-label={title}>
                <div className="updateLine w-full"><ProgressLabel>{description}</ProgressLabel>
                    {percent !== null && <ProgressValue/>}</div>
            </Progress>
            {children}
        </div>
    </div></Card>;
}

function CampaignTask({ campaign }) {
    const { total, done, percent, waiting, running } = campaignProgress(campaign);
    const count = u.confirmedCount.replace('{done}', done).replace('{total}', total);
    return <Task title={u.nodeUpdate} subtitle={mesh.title + ' · ' + versionWithoutBuild(campaign.image.version)}
        label={running ? u.running : mesh.states[campaign.state]} percent={percent}
        description={waiting ? count + ' · ' + mesh.states.waiting_connection + ' (' + waiting + ')' : count}>
        <Action43 onClick={() => visit('mesh', { campaign: campaign.campaign_id })}>{u.progress}<ArrowRight aria-hidden="true" data-icon="inline-end"/></Action43>
    </Task>;
}

function UpdateHistory({ catalog, campaigns, nodes, error, jobs }) {
    const [expanded, setExpanded] = useState(false);
    const usb = useGatewayResource(nodes ? '/api/firmware/attempts?channel=usb&include_results=true' : null);
    const entries = [
        ...catalog.operations.filter(item => !item.active).map(item => ({
            key: item.component, title: u.targets[item.component], at: item.updated_at,
            version: item.version, label: item.label, success: item.phase === 'completed',
        })),
        ...jobs.filter(job => job.state !== 'running').map(job => ({
            key: job.id, title: u.targets.radio, version: job.version, at: job.finished_at ?? job.started_at,
            label: job.state === 'done' ? copy.radio.phases.completed : radioFailure(job.code), success: job.state === 'done',
        })),
        ...campaigns.filter(item => !campaignProgress(item).active).map(item => ({
            key: item.campaign_id, title: u.nodeUpdate + ' · ' + mesh.title, at: item.updated_at,
            version: item.image.version, label: mesh.states[item.state], success: item.state === 'completed',
            open: () => visit('mesh', { campaign: item.campaign_id }),
        })),
        ...(usb.data?.attempts ?? []).map(item => ({
            key: item.attempt_id, title: attemptTarget(item) + ' · ' + copy.firmware.usbTab, at: item.at,
            version: item.version, success: item.state === 'confirmed',
            label: item.state === 'confirmed' ? mesh.states.confirmed : attemptReason(item.reason)?.title ?? u.unconfirmed,
            open: item.state === 'failed' ? () => visit('usb', { firmwareChannel: 'usb', attempt: item.attempt_id }) : null,
        })),
    ].sort((a, b) => (b.at ?? 0) - (a.at ?? 0));
    const previous = catalog.schedule && !schedulePending(catalog.schedule);
    return <Card className="health45"><div className="health45-body">
        <header className="updateLine updateHistory"><h3>{u.history}</h3>
            {(entries.length > 2 || nodes) && <Action43 variant="outline" aria-expanded={expanded} icon={History}
                onClick={() => setExpanded(!expanded)}>{expanded ? u.close : u.showAll}</Action43>}
        </header>
        {previous && <ScheduleStatus schedule={catalog.schedule}/>}
        {(error || usb.error) ? <p role="status">{u.loadFailed}</p> :
            !entries.length && !previous && <p>{usb.loading ? u.loading : mesh.empty}</p>}
        {entries.slice(0, expanded ? entries.length : 2).map(item =>
            <div className="updateLine updateRecord" key={item.key}>
                <div><strong>{item.title}</strong><p>{[item.version && versionWithoutBuild(item.version), item.at && format.format(item.at * 1000)].filter(Boolean).join(' · ')}</p></div>
                <Badge variant={item.success ? 'success' : 'secondary'} wrap>{item.label}</Badge>
                {item.open && <Action43 variant="outline" icon={FileText} onClick={item.open} aria-label={u.details + ' · ' + item.title}>{u.details}</Action43>}
            </div>)}
        {expanded && nodes && <Action43 className="updateArchive" variant="outline" icon={History} onClick={() => visit('history')}>{mesh.history} · {mesh.title}</Action43>}
    </div></Card>;
}

function Versions({ catalog, nodes, radio, active, radioBusy }) {
    const { rows, checking, error, locked, fallback } = catalog;
    return <Card className="health45"><div className="health45-body">
        <header className="health45-search">
            <div><h3 tabIndex={-1}>{labels.operationView.software}</h3>{catalog.canCheck && <p role="status">{checking ? u.checking : catalog.lastCheck}</p>}{error && <p role="alert">{error}</p>}</div>
            {catalog.canCheck && <Action43 ref={fallback} aria-label={u.check} icon={RefreshCw} variant="outline" busy={checking} disabled={locked} onClick={catalog.check}><span>{u.check}</span></Action43>}
        </header>
        {catalog.canCheck && <div className="health45-auto newToggle">
            <label htmlFor="auto45">{u.automatic}</label>
            <Switch id="auto45" aria-busy={catalog.savingPreferences} data-wait={catalog.savingPreferences || undefined} disabled={locked || !catalog.canConfigure} checked={catalog.automatic} onCheckedChange={catalog.changeAutomatic}/>
        </div>}
        <div className="updateGrid updateHead" aria-hidden="true"><span>{u.equipment}</span><span>{u.installed}</span><span>{u.available}</span><span>{mesh.state}</span></div>
        {['server', 'gateway', 'radio', 'nodes'].map(key => {
            const row = rows.find(item => item.key === key);
            const Icon = targets[key], nodeRow = key === 'nodes' && nodes, radioRow = key === 'radio' && radio;
            if (!catalog.canCheck && !nodeRow && !radioRow) return null;
            const action = row.action === 'installRadio' ? 'install' : row.action;
            const installingRadio = key === 'radio' && radioBusy;
            const showAction = !installingRadio && (action !== 'details' || (!nodeRow && !radioRow));
            const inProgress = installingRadio || catalog.operations.some(item => item.active && item.component === key);
            const underway = inProgress ? u.running : key === 'nodes' && active;
            const label = underway || (row.blocked ? u.blocked + ' · ' + row.blocked : !row.available ? u.notConfirmed : !row.newer ? u.current : row.ready ? u.ready : u.availableStatus);
            return <section className="updateGrid" key={key}>
                <div className="health45-name"><div className="health45-icon"><Icon aria-hidden="true"/></div><div><h4>{row.title}</h4><small>{row.installed}{row.available && row.version !== row.installed && <> · {u.available} {row.version}</>}</small></div></div>
                <div className="updateVersion"><span className="sr-only">{row.installed.includes(',') ? u.installedMultiple : u.installed} </span>{row.installed}</div>
                <div className="updateVersion"><span className="sr-only">{u.available} </span>{row.version}</div>
                <Badge variant={row.blocked ? 'warning' : !underway && !row.newer && row.available ? 'success' : 'secondary'} wrap>{label}</Badge>
                <div className="updateActions">
                    {showAction &&
                        <Action43 variant="outline" className={action === 'details' ? 'updateLink' : ''} icon={actions[action]} aria-label={u[action] + ' · ' + row.title} disabled={row.disabled} onClick={e => row.open(e.currentTarget)}>
                            <span>{u[action]}</span>{action === 'details' && <ChevronRight aria-hidden="true"/>}
                        </Action43>}
                    {nodeRow && <Action43 variant="outline" className="updateLink" aria-label={u.viewNodes} icon={Cpu} onClick={() => visit(catalog.canCheck ? 'mesh' : 'usb')}>
                        <span>{u.viewNodes}</span><ChevronRight aria-hidden="true"/>
                    </Action43>}
                    {radioRow && <Action43 variant="outline" className="updateLink" icon={FileText} aria-label={u.details + ' · ' + row.title} onClick={() => visit('radio')}>
                        <span>{u.details}</span><ChevronRight aria-hidden="true"/>
                    </Action43>}
                </div>
            </section>;
        })}
        <UpdateDialog catalog={catalog} fallback={fallback} radioBusy={radioBusy}/>
    </div></Card>;
}

function Overview({ nodes, radio }) {
    const catalog = useUpdateCatalog();
    const { schedule, operations, canCheck } = catalog;
    const history = useGatewayResource(nodes && canCheck ? '/api/firmware/campaigns?limit=10&active_first=true' : null, 5000);
    const recent = useGatewayResource(radio && canCheck ? '/api/radio/firmware/status?recent=true' : null, 5000);
    const jobs = recent.data?.jobs ?? [];
    const runningRadio = jobs.find(job => job.state === 'running');
    const campaigns = history.data?.campaigns ?? [];
    const active = campaigns.filter(item => campaignProgress(item).active);
    const running = active.find(item => campaignProgress(item).running);
    return <>
        {operations.filter(item => item.active).map(item => <Task key={item.component} title={u.targets[item.component]}
            label={u.running} percent={item.percent} description={item.label} subtitle={item.version && versionWithoutBuild(item.version)}/>)}
        {runningRadio && <Task title={u.targets.radio} label={u.running} percent={null}
            subtitle={runningRadio.version && versionWithoutBuild(runningRadio.version)}
            description={copy.radio.phases[runningRadio.phase] ?? u.running}/>}
        {active.map(item => <CampaignTask campaign={item} key={item.campaign_id}/>)}
        {schedule && schedulePending(schedule) && <Card className="health45"><div className="health45-body">
            <ScheduleStatus schedule={schedule} manage={catalog.canSchedule} disabled={catalog.locked || !!catalog.error} refresh={catalog.refresh}/>
        </div></Card>}
        <Versions catalog={catalog} nodes={nodes} radio={radio} radioBusy={!!runningRadio}
            active={running ? u.running : mesh.states[active[0]?.state]}/>
        {canCheck && <UpdateHistory catalog={catalog} campaigns={campaigns} nodes={nodes} jobs={jobs} error={history.error || recent.error}/>}
    </>;
}

export function Updates45({ go, onDirty }) {
    const { access } = useSession();
    const nodes = access.allowed('firmware.install');
    const radio = nodes && access.allowed('gateway.configure');
    const [search, setSearch] = useState(location.search);
    const destination = updateDestination(search, { nodes, radio, read: access.allowed('readings.view') });
    const root = useRef(null);
    useLayoutEffect(() => {
        function sync() { setSearch(location.search); }
        window.addEventListener('popstate', sync);
        window.addEventListener(workspaceNavigationEvent, sync);
        return () => {
            window.removeEventListener('popstate', sync);
            window.removeEventListener(workspaceNavigationEvent, sync);
        };
    }, []);
    useLayoutEffect(() => {
        root.current.closest('[data-workspace-scroll]')?.scrollTo(0, 0);
        if (root.current.contains(document.activeElement) || document.activeElement === document.body)
            root.current.querySelector('.updateBack, h3')?.focus({ preventScroll: true });
        return () => onDirty(false);
    }, [search, onDirty]);
    return <div className="updateView" ref={root}>
        {destination ? <>
            <Action43 className="updateBack" variant="ghost" icon={ArrowLeft} onClick={() => go('updates')}>{u.allUpdates}</Action43>
            {destination.tab === 'radio' ? <Radio39 updatesOnly onDirty={onDirty}/> :
                <Firmware39 key={search} destination={destination} onDirty={onDirty}/>}
        </> : <Overview nodes={nodes} radio={radio}/>}
    </div>;
}
