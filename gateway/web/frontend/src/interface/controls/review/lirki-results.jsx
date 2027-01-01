import { useOperationAccess } from '@/hooks/use-operation-access'
import { CircleAlert, CircleCheck, Clock, Download, LockKeyhole } from 'lucide-react';
import { Button } from "@/components/ui/button.tsx";
import { useHistoryDownload } from "@/hooks/use-history-download";
import reviewCopy from "@/review/review-copy.catalog";
import { buttonVariants } from "@/components/ui/button-variants.ts";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert.tsx";
import { backupDownload } from "@/lib/backup-api";
import messages from "@/locales/messages.catalog";
import { labels as backupLabels } from "@/review/backup-settings-copy";
import { format } from "@/review/modbus-assistant-model";
import { Facts } from "@/interface/controls/review/lirki-facts.jsx";
import { actionTitle, codeLabel, labelOf, signal } from "@/review/lirki-labels";
import { measurement, time } from "@/review/lirki-model";
import t from "@/review/lirki.catalog.ts";
import users from "@/review/users-copy.catalog.ts";
const n = messages.network;
const copy = t.tasks;
const joined = (...parts) => parts.filter(Boolean).join(' · ');
const periodText = (period) => joined(time(period[0]), time(period[1] - 1));
const sourceLabel = (source) => source === 'lora' ? 'LoRa' : source === 'nbiot' ? 'NB-IoT' : source;
function Summary({ row }) {
    return row && row.valid_count ? <Facts items={['maximum', 'minimum', 'average'].map(key => ({ key, value: row[key], unit: row.unit }))}/> : <p>{n.readingHistoryEmpty}</p>;
}
function Details({ answer }) {
    const { kind, action, facts, groups = [], due } = answer;
    const created = action && ['alarm_high', 'alarm_low', 'alarm_create'].includes(action) && kind === 'completed';
    const state = kind === 'unconfirmed' ? 'uncertain' : created ? 'alarmCreated' : kind;
    const result = answer.invitation === 'failed' ? users.wizard.emailFailed : answer.invitation === 'sent' ? users.wizard.emailSent :
        action === 'user_create' && state === 'completed' ? users.created : Object.hasOwn(copy.state, state) && copy.state[state];
    const Icon = answer.invitation === 'failed' || ['uncertain', 'not_applied'].includes(state)
        ? CircleAlert : ['queued', 'native'].includes(state) ? Clock : CircleCheck;
    const inactive = ['form', 'review', 'editor', 'restore'].includes(kind);
    return <>
    {action && <h3 className="font-semibold">{actionTitle(action)}</h3>}
    {inactive ? <p className="text-muted-foreground">{copy.state.inactive}</p> : result &&
            <div role="status" className="flex items-start gap-2">
        {state !== 'cancelled' && <Icon className="mt-0.5 size-4 shrink-0" aria-hidden/>}<p>{result}</p>
      </div>}
    {!inactive && kind !== 'cancelled' && <Facts items={facts}/>}
    {due && <Facts items={[{ key: 'due', at: due }]}/>}
    {kind === 'details' && !facts?.length && !groups.length && <p>{copy.state.noItems}</p>}
    {groups.length > 0 && <div className="divide-y">{groups.map((group, index) => <div className="py-3" key={index}><Facts items={group}/></div>)}</div>}
  </>;
}
export function Disclosure({ credentials }) {
    return <Alert className="mt-2">
    <LockKeyhole aria-hidden/>
    <AlertTitle className="block leading-5 whitespace-normal">{credentials.backup_fingerprint ? backupLabels.fingerprintSaveHelp : copy.ui.once}</AlertTitle>
    <AlertDescription className="mt-1 flex min-w-0 flex-col gap-2">
      {Object.entries(credentials).map(([key, value]) => <div key={key} className="min-w-0">
        <p>{key === 'backup_fingerprint' ? backupLabels.fingerprint : labelOf(key)}</p><code className="text-xs wrap-anywhere text-foreground select-all">{value}</code>
      </div>)}
    </AlertDescription>
  </Alert>;
}
function CatalogItem({ row }) {
    const title = format(n.nodeLabel, { id: row.origin });
    const details = ['minimum', 'maximum', 'step'].filter(key => row[key] != null);
    return <div className="flex flex-col gap-1 py-2.5">
    <p className="font-medium">{row.type === 'node' ? joined(title, row.node) : joined(labelOf(row.type), row.name, row.unit)}</p>
    {row.type !== 'node' && <p className="text-muted-foreground">{joined(row.node, row.device, row.entry_id)}</p>}
    <Facts items={details.map(key => ({ key, value: row[key], unit: row.unit }))}/>
    {!!row.options?.length && <p>{row.options.map(option => option.label).join(', ')}</p>}
  </div>;
}
function CsvDownload({ period, channels }) {
    const { exportData } = useOperationAccess();
    const { download, exportFailed, exporting, busy } = useHistoryDownload(new URLSearchParams({
        channels: channels.join(','), desde: new Date(period[0] * 1000).toISOString(),
        hasta: new Date(period[1] * 1000).toISOString(), unificar: 'true',
    }));
    if (!exportData) return null;
    return <>
      {exportFailed && <p role="alert">{reviewCopy.visualization.writeHistory.exportError}</p>}
      <Button type="button" variant="outline" className="self-start" busy={busy} disabled={exporting} onClick={download}>
        <Download />{exportFailed ? reviewCopy.common.retry : copy.ui.csv}
      </Button>
    </>;
}
function Measurements({ answer }) {
    const { kind, rows = [], samples, period, analysis, channels } = answer;
    const unit = rows[0]?.unit;
    return <>
    {rows.map((row, i) => <p className="font-medium" key={i}>{joined(row.node, row.device, row.name)}</p>)}
    {period && <p className="text-muted-foreground">{periodText(period)}</p>}
    {samples && (samples.length ? <div className="divide-y">{samples.map((sample, i) => <div className="flex flex-col gap-0.5 py-2" key={i}>
        <p className="font-medium tabular-nums">{kind === 'signal_history' ? signal(sample) :
                    joined(sample.value != null && measurement(sample.value, unit), codeLabel(sample.quality ?? 'unknown'))}</p>
        <p className="text-muted-foreground">{joined(time(sample.captured, true), sourceLabel(sample.source), sample.status != null && labelOf('status') + ' ' + sample.status)}</p>
      </div>)}</div> : <p>{n.readingHistoryEmpty}</p>)}
    {analysis && <>
      <Facts items={['valid_count', 'average', 'deviation', 'slope_per_hour', 'outliers', 'last_outlier']
                .filter(key => key !== 'last_outlier' || analysis.last_outlier != null)
                .map(key => ({ key, value: analysis[key], unit: ['valid_count', 'outliers'].includes(key) ? '' : unit }))}/>
      {analysis.last_outlier_at != null && <p>{time(analysis.last_outlier_at, true)}</p>}
      <p className="text-muted-foreground">{copy.ui.analysis}</p>
    </>}
    {kind === 'export' && period && !!channels?.length && <CsvDownload period={period} channels={channels}/>}
  </>;
}
export function TaskResults({ answer }) {
    const { kind, rows = [], reports, backups } = answer;
    return <>
    {answer.action && <Details answer={answer}/>}
    {kind === 'catalog' && <div className="divide-y">{rows.map((row, i) => <CatalogItem key={i} row={row}/>)}</div>}
    {kind === 'topology' && <div className="divide-y">{rows.map(row => <div key={row.origin} className="flex flex-col gap-1 py-3">
        <p className="font-medium">{joined(row.node, row.online == null ? n.unknown : row.online ? n.online : n.statusOffline)}</p>
        <p className="text-muted-foreground">{time(row.seen)}</p>
        <Facts items={[{ key: 'parent', value: row.parent === 255 ? codeLabel('gateway') : row.parent }, { key: 'hop_count', value: row.hops }].filter(f => f.value != null)}/>
        {row.routes?.length ? row.routes.map((route, i) => <div key={i}>
          <p>{joined(labelOf(route.current ? 'current' : 'previous'), sourceLabel(route.source))}</p>
          <p className="tabular-nums">{route.path.map(id => id === 255 ? codeLabel('gateway') : format(n.nodeLabel, { id })).join(' · ')}</p>
          <p className="text-muted-foreground">{time(route.at, true)}</p>
        </div>) : <p>{n.noHistory}</p>}
      </div>)}</div>}
    {['samples', 'signal_history', 'trend', 'export'].includes(kind) && <Measurements answer={answer}/>}
    {backups && (backups.length ? <div className="divide-y">{backups.map(row => <div key={row.backup_id} className="flex flex-col items-start gap-2 py-3">
        <p className="font-medium">{joined(codeLabel(row.component), time(Date.parse(row.created_at) / 1000, true))}</p>
        <Facts items={[{ key: 'encrypted', value: row.encrypted }]}/>
        <a className={buttonVariants({ variant: 'outline' })} href={backupDownload(row.backup_id)} download><Download />{copy.ui.download}</a>
      </div>)}</div> : <p>{copy.state.noItems}</p>)}
    {reports && (reports.length ? <div className="divide-y">{reports.map((report, i) => <div className="flex flex-col gap-2 py-3" key={i}>
        <p className="font-medium">{joined(report.label.node, report.label.device, report.label.name)}</p>
        <p>{joined(codeLabel(report.frequency), String(report.hour).padStart(2, '0') + ':00', report.zone)}</p>
        <Facts items={[{ key: 'due', at: report.due }]}/>
        {report.runs.map(run => <div key={run.period[0]} className="space-y-2 border-t pt-2">
          <p className="text-muted-foreground">{periodText(run.period)}</p><Summary row={run.row}/>
        </div>)}
      </div>)}</div> : <p>{copy.state.noItems}</p>)}
  </>;
}
