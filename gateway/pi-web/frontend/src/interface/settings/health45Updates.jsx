import { useLayoutEffect, useRef } from 'react';
import { ArrowRight, Cpu, Download, FileText, HardDriveDownload, RadioTower, RefreshCw, Router, Server } from 'lucide-react';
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
const actions = { download: Download, install: HardDriveDownload, chooseNodes: ArrowRight, details: FileText };
const impacts = { gateway: u.gatewayImpact, server: u.serverImpact, radio: copy.radio.impact, nodes: u.nodesImpact };

function UpdateDialog({ catalog, fallback }) {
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
        row.action === 'details' ? u.details : (download ? u.downloadImpact : impacts[row.key])}</DialogDescription>
   </DialogHeader>
   <div className="health45-notes"><strong>{u.notes}</strong>
       {row.notes.length ? row.notes.map((note, i) => <p key={i}>{note}</p>) : <p>{u.emptyNotes}</p>}
   </div>
   <DialogFooter className="flex-wrap" style={row.confirmationSize && { minHeight: row.confirmationSize.footerHeight }}>
    {running ? <Progress value={progress} aria-label={label}>
      <div className="flex items-center justify-between w-full gap-2"><ProgressLabel aria-live="polite">{label}</ProgressLabel>
      {progress !== null && <ProgressValue />}</div></Progress> :
                <>{done && <span className="health45-result" role="status">{label}{row.description && <> {row.description}</>}</span>}
      <Action43 onClick={close} variant={done ? 'default' : 'outline'}>{u.close}</Action43>
      {!done && canBook && <ScheduleAction item={{ component: row.key, version: row.available, sha256: row.sha256 }}
        disabled={!row.runnable} refresh={refresh} onSaved={close}/>}
      {!done && (download || install) && !row.blocked && <Action43 icon={Action} variant={install ? 'destructive' : 'default'}
        disabled={!row.runnable} onClick={e => catalog.run(e.currentTarget)}>{install ? u.install : u.download}</Action43>}
     </>}
   </DialogFooter>
  </DialogContent>}
 </Dialog>;
}
export function Updates45({ go }) {
    const { fallback, ...catalog } = useUpdateCatalog(go);
    const { rows, checking, error, locked, schedule, canSchedule } = catalog;
    return <div className="health45-body">
  <header className="health45-search">
    <div><h3>{labels.operationView.software}</h3><p role="status">{checking ? u.checking : error || catalog.lastCheck}</p></div>
    <Action43 ref={fallback} icon={RefreshCw} busy={checking} disabled={locked || !catalog.canCheck} onClick={catalog.check}>{u.check}</Action43>
  </header>
  <div className="health45-auto newToggle">
    <div><label htmlFor="auto45">{u.automatic}</label><p id="auto45-frequency">{u.frequency}</p></div>
    <Switch id="auto45" aria-describedby="auto45-frequency" aria-busy={catalog.savingPreferences} data-wait={catalog.savingPreferences || undefined} disabled={locked || !catalog.canConfigure} checked={catalog.automatic} onCheckedChange={catalog.changeAutomatic}/>
  </div>
  {schedule && <ScheduleStatus schedule={schedule} manage={canSchedule} disabled={locked || !!error} refresh={catalog.refresh}/>}
  <div className="health45-versions">
   {rows.map(row => {
            const Icon = targets[row.key], key = row.key, action = row.action === 'installRadio' ? 'install' : row.action;
            return <section className="health45-version" key={key} data-current={!row.newer || undefined}>
     <div className="health45-name"><div className="health45-icon"><Icon aria-hidden="true"/></div><h4 tabIndex={-1}>{row.title}</h4></div>
     <div className="health45-values">
      <div><span>{row.installed.includes(',') ? u.installedMultiple : u.installed}</span><strong>{row.installed}</strong></div>
      <div><span>{u.available}</span><strong>{row.version}</strong></div>
     </div>
     <Badge variant={row.blocked ? 'warning' : !row.newer && row.available ? 'success' : 'secondary'} wrap>
       {row.blocked ? u.blocked + ' · ' + row.blocked : !row.available ? u.notConfirmed : !row.newer ? u.current : row.ready ? u.ready : u.availableStatus}
     </Badge>
     {row.newer && <Action43 variant="outline" icon={actions[action]} aria-label={u[action] + ' · ' + row.title} disabled={row.disabled} onClick={e => row.open(e.currentTarget)}>{u[action]}</Action43>}
    </section>;
        })}
  </div>
  <UpdateDialog catalog={catalog} fallback={fallback}/>
 </div>;
}
