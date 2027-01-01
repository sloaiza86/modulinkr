import { LoadingPanel } from '@/components/ui/workspace-loading';
import { Spinner } from '@/components/ui/spinner'
import { Archive, ArchiveRestore, Trash2, ArrowUpRight } from "lucide-react";
import { ArrowLeft, ArrowRight } from 'lucide-react';
import { versionWithoutBuild } from "@/lib/firmware-version.ts";
import { Button } from "@/components/ui/button.tsx";
import { Alert, AlertDescription } from "@/components/ui/alert.tsx";
import { Empty, EmptyHeader, EmptyTitle } from "@/components/ui/empty.tsx";
import { Item, ItemActions, ItemContent, ItemDescription, ItemGroup, ItemTitle } from "@/components/ui/item.tsx";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table.tsx";
import { campaignReference, terminalCampaignStates } from "@/lib/firmware-campaign";
import { incidentSummary } from "@/lib/firmware-incidents";
import { CampaignStatus } from "@/interface/controls/review/firmware-campaign-status.jsx";
import copy from "@/review/firmware-campaign-copy.catalog";
export const campaignPageSize = 10;
export function FirmwareCampaignIndex({ campaigns, nodes, loading, failed, page, onPage, onOpen, archived, busy, onArchive, onDelete, formatDate, pendingArchive }) {
    const visible = campaigns.slice(0, campaignPageSize);
    const names = (item) => item.targets.map(target => nodes.find(node => node.device_uid === target.device_uid)?.name || `${copy.node} ${target.initial_origin} (${target.device_uid})`).join(', ');
    const result = (item) => {
        const count = item.state === 'draft' ? copy.notProgrammed : copy.summary.replace('{done}', String(item.targets.filter(target => target.state === 'confirmed').length)).replace('{total}', String(item.targets.length));
        return item.latest_incident ? `${count} · ${incidentSummary(item.latest_incident)}` : count;
    };
    const timing = (item) => {
        const window = item.state === 'scheduled' ? item.schedule.active_window ?? item.schedule.next_windows[0] : null;
        return { label: window ? item.schedule.active_window ? copy.currentWindow : copy.nextWindow : copy.plannedStart,
            value: formatDate(window?.start ?? item.settings.starts_at, item.settings.timezone) };
    };
    const actions = (item) => {
        const reference = campaignReference(item.campaign_id, campaigns);
        const archiveAction = archived ? copy.archive.restore : copy.archive.action;
        const finished = terminalCampaignStates.includes(item.state);
        return <div className="flex flex-wrap gap-2">
      <Button variant="outline" size="sm" disabled={busy || loading} data-campaign-open={item.campaign_id} aria-label={copy.openReference.replace('{reference}', reference)} onClick={() => onOpen(item.campaign_id)}><ArrowUpRight data-icon="inline-start" aria-hidden="true"/>{copy.open}</Button>
      {finished && <Button variant="outline" size="sm" disabled={busy || loading || failed} aria-label={copy.archive.rowAction.replace('{action}', archiveAction).replace('{reference}', reference)} onClick={() => onArchive(item)} aria-busy={pendingArchive === item.campaign_id}>{pendingArchive === item.campaign_id ? <Spinner data-icon="inline-start" aria-hidden="true"/> : archived ? <ArchiveRestore data-icon="inline-start" aria-hidden="true"/> : <Archive data-icon="inline-start" aria-hidden="true"/>}{archiveAction}</Button>}
      {archived && finished && <Button variant="outline" size="sm" data-campaign-delete={item.campaign_id} disabled={busy || loading || failed} aria-label={copy.archive.deleteReference.replace('{reference}', reference)} onClick={() => onDelete(item, reference)}><Trash2 data-icon="inline-start" aria-hidden="true"/>{copy.archive.delete}</Button>}
    </div>;
    };
    return <div className="@container/campaign-index flex min-w-0 flex-col gap-4" aria-busy={loading}>
    {failed && <Alert><AlertDescription>{campaigns.length ? copy.indexStale : copy.indexError}</AlertDescription></Alert>}
    {loading && !campaigns.length ? <LoadingPanel label={copy.load} /> : !visible.length ? !failed && <Empty><EmptyHeader><EmptyTitle>{page ? copy.emptyPage : archived ? copy.archive.empty : copy.empty}</EmptyTitle></EmptyHeader></Empty> : <>
      <div className="hidden @4xl/campaign-index:block"><Table aria-label={archived ? copy.archive.label : copy.history}>
        <TableHeader><TableRow><TableHead>{copy.update}</TableHead><TableHead>{copy.state}</TableHead><TableHead>{copy.targets}</TableHead><TableHead>{copy.timing}</TableHead><TableHead>{copy.result}</TableHead><TableHead><span className="sr-only">{copy.archive.actions}</span></TableHead></TableRow></TableHeader>
        <TableBody>{visible.map(item => {
                const when = timing(item);
                return <TableRow key={item.campaign_id}>
          <TableCell className="whitespace-normal"><div>{versionWithoutBuild(item.image.version)}</div><div className="text-xs text-muted-foreground break-all">{campaignReference(item.campaign_id, campaigns)}</div></TableCell>
          <TableCell className="whitespace-normal"><CampaignStatus state={item.state}/></TableCell>
          <TableCell className="whitespace-normal"><div>{names(item)}</div></TableCell>
          <TableCell className="whitespace-normal"><div>{when.value}</div><div className="text-xs text-muted-foreground">{when.label}</div><div className="text-xs text-muted-foreground">{copy.createdAt}: {formatDate(item.created_at, item.settings.timezone)}</div></TableCell>
          <TableCell className="whitespace-normal">{result(item)}</TableCell><TableCell>{actions(item)}</TableCell>
        </TableRow>;
            })}</TableBody>
      </Table></div>
      <ItemGroup className="@4xl/campaign-index:hidden">{visible.map(item => {
                const when = timing(item);
                return <Item key={item.campaign_id} className="flex-col items-stretch">
        <ItemContent><ItemTitle className="flex-wrap gap-y-1">{versionWithoutBuild(item.image.version)}<CampaignStatus state={item.state}/></ItemTitle>
          <ItemDescription className="line-clamp-none break-words">{copy.updateReference.replace('{reference}', campaignReference(item.campaign_id, campaigns))}</ItemDescription>
        </ItemContent>
        <ItemContent><dl className="flex min-w-0 flex-col gap-3">{[[copy.targets, names(item)], [when.label, when.value], [copy.createdAt, formatDate(item.created_at, item.settings.timezone)], [copy.result, result(item)]].map(([label, value]) => <div key={label} className="min-w-0"><dt className="text-xs text-muted-foreground">{label}</dt><dd className="break-words">{value}</dd></div>)}</dl></ItemContent>
        <ItemActions>{actions(item)}</ItemActions>
      </Item>;
            })}</ItemGroup>
    </>}
    {(page > 0 || campaigns.length > campaignPageSize) && <nav aria-label={copy.pages} className="flex flex-wrap items-center justify-between gap-3">
      <span className="text-sm text-muted-foreground" aria-live="polite">{copy.page.replace('{page}', String(page + 1))}</span>
      <div className="flex gap-2"><Button variant="outline" disabled={busy || loading || failed || page === 0} onClick={() => onPage(page - 1)} data-fw41-action="previous"><ArrowLeft data-icon="inline-start" aria-hidden="true"/>{copy.previousPage}</Button><Button variant="outline" disabled={busy || loading || failed || campaigns.length <= campaignPageSize} onClick={() => onPage(page + 1)} data-fw41-action="next">{copy.nextPage}<ArrowRight data-icon="inline-end" aria-hidden="true"/></Button></div>
    </nav>}
  </div>;
}
