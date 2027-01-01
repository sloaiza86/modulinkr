import { Action43 } from './Shared43';
import u from '@/review/updates-copy.catalog';
import { campaignProgress } from '@/lib/update-view';
import { LoadingPanel } from '@/components/ui/workspace-loading';
import { Download, FileSearch, Pause, Play, Trash2, RefreshCw, ChartNoAxesColumn } from "lucide-react";
import { Progress, ProgressLabel } from "@/interface/controls/components/ui/progress.jsx";
import interfaceText from '@/locales/interface.catalog';
import operations from '@/locales/operations.catalog';
import { Card, CardContent } from "@/components/ui/card.tsx";
import { ArrowUpFromLine, PackageOpen } from 'lucide-react';
import { operationUuid } from "@/lib/operation-uuid.ts";
import { Badge } from "@/components/ui/badge.tsx";
import { localizedDateFormat, usesSingular } from "@/lib/locale.ts";
import { versionWithoutBuild } from "@/lib/firmware-version.ts";
import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeftIcon, ArrowRight, CalendarClock, Save } from 'lucide-react';
import { Spinner } from "@/components/ui/spinner";
import { Button } from "@/components/ui/button.tsx";
import { toast } from "@/interface/context.js";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { Field, FieldLabel, FieldDescription, FieldGroup } from "@/components/ui/field.tsx";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table.tsx";
import { Item, ItemContent, ItemTitle, ItemDescription, ItemGroup, ItemSeparator } from "@/components/ui/item.tsx";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from "@/interface/controls/components/ui/dialog.jsx";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/interface/controls/components/ui/alert-dialog.jsx";
import { Tabs, TabsContent, TabsTrigger } from "@/interface/controls/components/ui/tabs.jsx";
import { DateField, TimeField } from './ScheduleFields';
import { TaskProgress } from "@/interface/controls/components/vibra/task-progress.jsx";
import { StageProgress } from "@/components/vibra/stage-progress.tsx";
import { ControlDescription } from "@/interface/controls/components/network/control-description.jsx";
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { AdminFacts, AdminSection } from "@/interface/controls/review/admin-primitives.jsx";
import { ReviewSearch } from "@/review/review-search.tsx";
import { ReviewSelectionHeader, ReviewSelectionLabel } from "@/interface/controls/review/review-table.jsx";
import { FirmwareOperationDetail } from "@/interface/controls/review/firmware-operation-detail.jsx";
import { string } from "@/lib/settings-api";
import { newCampaignDraft, campaignTimezone, campaignStages, receivedPercent, canSelectCampaignNode, campaignNodeRoute, campaignNodeAvailability, filterCampaignNodes, toggleVisibleCampaignNodes, emptyCampaignNodeFilters, campaignReference } from "@/lib/firmware-campaign";
import { FirmwareCampaignIndex, campaignPageSize } from "@/interface/controls/review/firmware-campaign-index.jsx";
import { FirmwareNodeFilters } from "@/interface/controls/review/firmware-node-filters.jsx";
import { FirmwareNodeVersions } from "@/interface/controls/review/firmware-node-versions.jsx";
import { CampaignStatus } from "@/interface/controls/review/firmware-campaign-status.jsx";
import messages from "@/locales/messages.catalog";
import firmwareCopy from "@/review/firmware-copy.catalog.ts";
import { SettingsTabsList } from "@/interface/controls/review/settings-category-list.jsx";
import { incidentCopy, incidentPhases, incidentReason, incidentRetry, incidentSummary } from "@/lib/firmware-incidents";
import { attemptReason } from "@/lib/firmware-attempts.ts";
import { FirmwareAttemptHistory } from "@/interface/settings/Firmware39Attempts.jsx";
import copy from "@/review/firmware-campaign-copy.catalog";
const base = '/api/firmware/campaigns';
function versionCount(count) {
    return `${count} ${usesSingular(count) ? interfaceText.geo.single : interfaceText.geo.many}`;
}
async function send(path, body = {}) {
    const response = await fetch(path, {
        method: 'POST', credentials: 'same-origin', redirect: 'error', signal: AbortSignal.timeout(60000),
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
    });
    if (response.status === 401) {
        window.location.assign('/login');
        throw new Error(copy.errors.fallback);
    }
    const result = await response.json();
    if (!response.ok)
        throw new Error(copy.errors[result.code] ?? attemptReason(result.code)?.title ?? copy.errors.fallback, { cause: result.code });
    return result;
}
const dateText = (value, zone) => value ? localizedDateFormat({ dateStyle: 'medium', timeStyle: 'short', timeZone: zone }).format(new Date(typeof value === 'number' ? value * 1000 : value)) : copy.unknown;
const version = (value) => value ? versionWithoutBuild(value) : copy.unknown;
function targetExplanation(target, campaignState) {
    if (target.latest_incident && target.latest_incident.resolved_at == null)
        return incidentSummary(target.latest_incident);
    if (target.state !== 'failed')
        return null;
    if (target.failure_requires_review)
        return copy.reviewRequired;
    return campaignState === 'scheduled' ? copy.transferRetry : copy.transferFailed;
}
function Choice({ id, label, checked, onChange, description, disabled = false }) {
    return <Field orientation="horizontal"><Checkbox id={id} checked={checked} disabled={disabled} onCheckedChange={value => onChange(value === true)}/><div className="min-w-0"><FieldLabel htmlFor={id}>{label}</FieldLabel>{description && <FieldDescription>{description}</FieldDescription>}</div></Field>;
}
function WindowList({ schedule, zone }) {
    return <ItemGroup>{schedule.next_windows.map(item => <Item key={item.start} size="sm"><ItemContent><ItemTitle className="line-clamp-none">{copy.windowNumber.replace('{number}', String(item.number))}</ItemTitle><ItemDescription className="line-clamp-none">{dateText(item.start, zone)} · {dateText(item.end, zone)} ({zone})</ItemDescription></ItemContent></Item>)}</ItemGroup>;
}
export function FirmwareCampaign({ parentBusy, values, set, onSaved, legacyNodes, onAction, onInstall }) {
    const options = useGatewayResource(base + '/options', 10000);
    const timezone = options.error || options.loading ? null : campaignTimezone(options.data?.timezone);
    const [indexPage, setIndexPage] = useState(0);
    const [archived, setArchived] = useState(false);
    const history = useGatewayResource(`${base}?limit=${campaignPageSize + 1}&offset=${indexPage * campaignPageSize}&archived=${archived}`, 5000);
    const [initial, setInitial] = useState(newCampaignDraft);
    const draft = useMemo(() => { try {
        return values['firmware-draft'] ? JSON.parse(String(values['firmware-draft'])) : initial;
    }
    catch {
        return initial;
    } }, [values, initial]);
    const [query, setQuery] = useState(''), [review, setReview] = useState(null);
    const [editing, setEditing] = useState(false);
    const [scheduling, setScheduling] = useState(false);
    const [startSelection, setStartSelection] = useState(values['firmware-prepare']);
    const [filters, setFilters] = useState({ ...emptyCampaignNodeFilters });
    const [activeAction, setActiveAction] = useState(null);
    const [busy, setBusy] = useState(false), [, setError] = useState(''), [cancelling, setCancelling] = useState(false);
    const [deleting, setDeleting] = useState(null);
    const [progressCampaignId, setProgressCampaignId] = useState(null);
    const [prepared, setPrepared] = useState(null);
    const [saved, setSaved] = useState(null);
    const selectedAttempt = string(values['firmware-attempt-id']);
    const campaignId = string(values['firmware-open-id']);
    const selected = !selectedAttempt && /^[0-9a-f]{32}$/.test(campaignId) ? campaignId : null;
    const setSelected = (id) => set('firmware-open-id', id ?? '');
    const backButton = useRef(null);
    const progressButton = useRef(null);
    const cancelDeleteButton = useRef(null);
    const deletingTrigger = useRef(null);
    const lock = useRef(false), form = useRef(null), heading = useRef(null);
    const indexReturn = useRef({ id: null, top: 0 });
    const indexRoot = useRef(null);
    useEffect(() => {
        if (selected || editing) {
            const area = heading.current?.closest('[data-workspace-scroll]') ?? document.scrollingElement;
            area?.scrollTo(0, 0);
        }
    }, [selected, editing, scheduling, review]);
    const focusHeading = () => requestAnimationFrame(() => heading.current?.focus({ preventScroll: true }));
    const indexScroller = () => indexRoot.current?.closest('[data-workspace-scroll]') ?? document.scrollingElement;
    const rememberIndex = (id) => { indexReturn.current = { id, top: indexScroller()?.scrollTop ?? 0 }; };
    const openPreparation = () => void run(async () => {
        if (!timezone)
            return;
        if (image?.available === false) {
            try {
                await send(base + '/availability', { request_id: draft.request_id });
            }
            finally {
                options.refresh();
            }
        }
        set('firmware-attempt-id', '');
        setSelected(null);
        if (!values['firmware-draft'])
            setInitial(newCampaignDraft(timezone));
        rememberIndex(null);
        setScheduling(false);
        setEditing(true);
        focusHeading();
    });
    const openCampaign = (id) => { set('firmware-attempt-id', ''); rememberIndex(id); setEditing(false); setProgressCampaignId(null); setSelected(id); focusHeading(); };
    const returnToIndex = () => {
        setSelected(null);
        setSaved(null);
        setEditing(false);
        setProgressCampaignId(null);
        requestAnimationFrame(() => {
            const buttons = indexRoot.current?.querySelectorAll('[data-campaign-open]');
            const previous = [...(buttons ?? [])].find(button => button.dataset.campaignOpen === indexReturn.current.id && button.getClientRects().length > 0);
            const target = previous ?? indexRoot.current?.querySelector('#firmware-new-update');
            target?.focus({ preventScroll: true });
            indexScroller()?.scrollTo(0, indexReturn.current.top);
        });
    };
    const edit = (patch) => { set('firmware-draft', JSON.stringify({ ...draft, ...patch, request_id: prepared ? operationUuid().replaceAll('-', '') : draft.request_id })); setError(''); setReview(null); setPrepared(null); setSaved(null); };
    const refresh = () => { options.refresh(); history.refresh(); detail.refresh(); };
    const nodes = (options.data?.nodes ?? []).map(node => ({
        ...node, transportAvailable: options.data?.transports?.[campaignNodeRoute(node)] ?? campaignNodeRoute(node) === 'lora_direct'
    }));
    const image = options.data?.image;
    if (startSelection && timezone && image) {
        setStartSelection(false);
        if (image.available && !selected && !selectedAttempt) {
            setInitial(newCampaignDraft(timezone));
            setEditing(true);
        }
    }
    const reservationUnavailable = draft.exclusive && !options.data?.radio_maintenance;
    const canOverride = draft.exclusive && !reservationUnavailable && options.data?.fast_mode_available === true && !options.error;
    const unavailableImage = (image?.blocker && attemptReason(image.blocker)?.title) || copy.noImage;
    const campaigns = history.data?.campaigns ?? [];
    const detail = useGatewayResource(selected ? `${base}/${selected}` : null, 5000);
    const deleted = detail.errorStatus === 410;
    const campaign = deleted ? null : detail.data ?? campaigns.find(item => item.campaign_id === selected) ?? (saved?.campaign_id === selected ? saved : null);
    const pending = options.loading || history.loading || detail.loading;
    const loadFailed = Boolean(options.error || options.data && !options.loading && !timezone || history.error || detail.error && !deleted);
    useEffect(() => {
        if (loadFailed && !pending)
            toast.add({ type: 'error', title: copy.queryError, timeout: 6000 });
    }, [loadFailed, pending]);
    const current = !parentBusy && !pending && !options.error && !history.error && !detail.error;
    const filtered = filterCampaignNodes(nodes, query, filters, image?.version);
    const selectable = new Set(nodes.filter(node => canSelectCampaignNode(node, image?.version)).map(node => node.device_uid));
    const validSelection = draft.device_uids.length > 0 && draft.device_uids.every(uid => selectable.has(uid));
    const eligible = filtered.filter(node => selectable.has(node.device_uid));
    const all = eligible.length > 0 && eligible.every(node => draft.device_uids.includes(node.device_uid));
    const nodeName = (node) => node.name || `${copy.node} ${node.origin}`;
    const route = (node) => ({ nbiot: copy.cellular, lora_direct: copy.direct, lora_relay: `${copy.relay} ${node.parent_id}`, unknown: copy.unknown })[campaignNodeRoute(node)];
    const availability = (node, view) => {
        const state = campaignNodeAvailability(node, image?.version);
        const tones = { installed: 'success', newer_installed: 'warning', identity_blocked: 'warning', offline: 'warning', online: 'success', transport_pending: 'warning' };
        const names = { installed: copy.alreadyInstalled, newer_installed: copy.newerInstalled, identity_blocked: copy.identityBlocked, offline: copy.offline, online: copy.online, transport_pending: copy.unsupported };
        return <Badge wrap id={`firmware-availability-${node.origin}-${view}`} variant={options.error ? 'secondary' : tones[state]}>
      {options.error ? firmwareCopy.unknown : names[state]}
    </Badge>;
    };
    const versionInfo = (node, view) => {
        const confirmed = !options.error && node.version_current;
        const known = node.fw_version && !confirmed;
        const label = known ? copy.nodeVersions.lastKnown : confirmed ? copy.version : messages.network.nodeDetail.firmware;
        const date = node.version_observed_at;
        return <>
      <span className="fw39-selected-version tabular-nums">
        <span>{view === 'item' && label + ': '}{version(node.fw_version)}</span>
        {view === 'table' && known && <span className="text-xs text-muted-foreground">{label}</span>}
      </span>
      {node.fw_version && date != null && date > 0 && <span className="block text-xs text-muted-foreground">
        {(confirmed ? copy.reportedAt : copy.historicalReport).replace('{date}', dateText(date))}
      </span>}
    </>;
    };
    const selectionLabel = usesSingular(draft.device_uids.length) ? copy.selectedOne : copy.selected.replace('{count}', String(draft.device_uids.length));
    const independentTransfers = legacyNodes.filter(node => node.job_id && !node.campaign_id);
    const run = async (operation) => {
        if (lock.current)
            return;
        lock.current = true;
        setBusy(true);
        setError('');
        try {
            await operation();
        }
        catch (reason) {
            if (reason instanceof Error && reason.cause === 'campaign_timezone_changed')
                options.refresh();
            const message = reason instanceof Error ? reason.message : copy.errors.fallback;
            setError(message);
            toast.add({ type: 'error', title: message, timeout: 6000 });
        }
        finally {
            lock.current = false;
            setBusy(false);
            setActiveAction(null);
        }
    };
    const preview = () => void run(async () => {
        if (!timezone)
            throw new Error(copy.timezoneUnavailable);
        if (!image?.available || !validSelection)
            throw new Error(copy.validation);
        const scheduled = timezone === draft.timezone ? draft : { ...draft, timezone, request_id: operationUuid().replaceAll('-', '') };
        if (scheduled !== draft) {
            set('firmware-draft', JSON.stringify(scheduled));
            setPrepared(null);
        }
        setActiveAction("review");
        const result = await send(base + '/preview', {
            request_id: scheduled.request_id, device_uids: draft.device_uids, image_id: image.image_id, image_size: image.image_size, version: image.version,
            timezone: scheduled.timezone, timezone_setting: options.data?.timezone, start_date: draft.start_date, start_time: draft.start_time, end_time: draft.end_time,
            ...(draft.limited_date ? { deadline_date: draft.deadline_date } : {}), max_windows: null,
            radio_mode: draft.exclusive ? 'firmware_only' : 'coexist', measurement_policy: draft.exclusive ? 'pause_sampling' : null,
            auto_install: draft.auto_install, allow_duty_override: canOverride && draft.allow_duty_override,
        });
        setReview(result);
        setTimeout(() => heading.current?.focus({ preventScroll: true }), 0);
    });
    const reviewTimezone = string(review?.request.timezone);
    const showStartedCampaign = (result) => {
        if (result.state !== 'scheduled' || !result.schedule.active_window)
            return false;
        setProgressCampaignId(result.campaign_id);
        return true;
    };
    const persist = (activate) => void run(async () => {
        if (!review)
            return;
        if (!prepared && reviewTimezone !== timezone)
            throw new Error(copy.errors.campaign_timezone_changed);
        setActiveAction(activate ? "program" : "save");
        const preparation = prepared ?? await send(base, review.request);
        setPrepared(preparation);
        const result = activate ? await send(`${base}/${preparation.campaign_id}/start`) : preparation;
        setSaved(result);
        setPrepared(null);
        setSelected(result.campaign_id);
        setEditing(false);
        setReview(null);
        setArchived(false);
        setIndexPage(0);
        indexReturn.current = { id: result.campaign_id, top: 0 };
        onSaved();
        setInitial(newCampaignDraft());
        refresh();
        if (!activate || !showStartedCampaign(result))
            focusHeading();
        toast.add({ type: 'success', title: activate ? copy.programmed : copy.saved, timeout: 6000 });
    });
    const action = (name) => void run(async () => {
        if (!campaign)
            return;
        setActiveAction(name === "start" ? "program" : name);
        const result = await send(`${base}/${campaign.campaign_id}/${name}`);
        setSaved(result);
        setCancelling(false);
        history.refresh();
        detail.refresh();
        toast.add({ type: 'success', title: copy.actionDone, timeout: 6000 });
        if (name !== 'start' || !showStartedCampaign(result))
            requestAnimationFrame(() => backButton.current?.focus());
    });
    const focusHistoryTab = () => indexRoot.current?.querySelector('[data-campaign-history-tab][aria-selected="true"]');
    const updateHistoryAfterRemoval = () => {
        if (campaigns.length === 1 && indexPage > 0)
            setIndexPage(indexPage - 1);
        else
            history.refresh();
        requestAnimationFrame(() => focusHistoryTab()?.focus({ preventScroll: true }));
    };
    const archive = (item) => void run(async () => {
        setActiveAction(item.campaign_id);
        await send(`${base}/${item.campaign_id}/${archived ? 'restore' : 'archive'}`);
        updateHistoryAfterRemoval();
        toast.add({ type: 'success', title: archived ? copy.archive.restored : copy.archive.archived, timeout: 6000 });
    });
    const confirmDeletion = () => void run(async () => {
        if (!deleting)
            return;
        setActiveAction("delete");
        await send(`${base}/${deleting.item.campaign_id}/delete`);
        deletingTrigger.current = null;
        setDeleting(null);
        updateHistoryAfterRemoval();
        toast.add({ type: 'success', title: copy.archive.deleted, timeout: 6000 });
    });
    const startDeletion = (item, reference) => {
        deletingTrigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
        setDeleting({ item, reference });
    };
    const select = (node, checked) => edit({ device_uids: checked ? [...new Set([...draft.device_uids, node.device_uid])] : draft.device_uids.filter(uid => uid !== node.device_uid) });
    const selectBox = (node, suffix) => <Checkbox aria-label={`${copy.node}: ${nodeName(node)}`} id={`firmware-select-${node.origin}-${suffix}`} aria-describedby={`firmware-availability-${node.origin}-${suffix}`} checked={draft.device_uids.includes(node.device_uid ?? '')} disabled={busy || (!selectable.has(node.device_uid) && !draft.device_uids.includes(node.device_uid))} onCheckedChange={checked => select(node, checked === true)}/>;
    const message = <>{loadFailed && <Button variant="outline" onClick={refresh} disabled={pending}><RefreshCw data-icon="inline-start" aria-hidden="true"/>{copy.retry}</Button>}</>;
    if (selected && !campaign)
        return <div key={`loading-${selected}`} className="flex min-w-0 flex-col gap-6">{message}<h3 ref={heading} tabIndex={-1} className="sr-only">{copy.detailTitle}</h3><AdminSection title={copy.detailTitle} headerActions={<Button variant="ghost" disabled={busy} onClick={returnToIndex}><ArrowLeftIcon data-icon="inline-start" aria-hidden="true"/>{copy.backToUpdates}</Button>}>{!deleted && !detail.error && detail.loading ? <LoadingPanel label={copy.load}/> : <p role="status">{deleted ? copy.archive.deletedLink : detail.error ? copy.queryError : copy.unknown}</p>}</AdminSection></div>;
    if (campaign) {
        const { done, total, percent } = campaignProgress(campaign);
        const terminal = ['completed', 'expired', 'cancelled'].includes(campaign.state);
        const reference = campaignReference(campaign.campaign_id, campaigns);
        const recipients = campaign.targets.map(target => ({
            target,
            label: nodes.find(node => node.device_uid === target.device_uid)?.name || `${copy.node} ${target.initial_origin}`,
            detail: targetExplanation(target, campaign.state),
        })).sort((a, b) => Number(a.target.state === 'confirmed') - Number(b.target.state === 'confirmed'));
        return <div key={`detail-${campaign.campaign_id}`} className="fw39-detail flex min-w-0 flex-col gap-6">{message}<h3 ref={heading} tabIndex={-1} className="sr-only">{copy.detailTitle}</h3><AdminSection title={copy.updateReference.replace('{reference}', reference)} headerActions={<Button ref={backButton} variant="ghost" disabled={busy} onClick={returnToIndex}><ArrowLeftIcon data-icon="inline-start" aria-hidden="true"/>{copy.backToUpdates}</Button>}>
      <AdminFacts rows={[[copy.update, version(campaign.image.version)], [copy.state, <CampaignStatus key="state" state={campaign.state}/>], [copy.targets, campaign.targets.map(target => nodes.find(node => node.device_uid === target.device_uid)?.name || `${copy.node} ${target.initial_origin} (${target.device_uid})`).join(', ')], [copy.result, campaign.state === 'draft' ? copy.notProgrammed : copy.summary.replace('{done}', String(done)).replace('{total}', String(campaign.targets.length))], [copy.timezone, campaign.settings.timezone], [copy.endsAt, campaign.schedule.ends_at ? dateText(campaign.schedule.ends_at, campaign.settings.timezone) : copy.noLimit]]}/>
      {campaign.state !== 'draft' && <Progress value={percent} aria-label={u.nodeUpdate}>
        <ProgressLabel>{u.confirmedCount.replace('{done}', done).replace('{total}', total)}</ProgressLabel>
      </Progress>}
      {!terminal && <>{campaign.state !== 'draft' && <p className="text-sm text-muted-foreground">{campaign.state === 'paused' ? copy.limitHelp : campaign.schedule.active_window ? copy.currentWindow : copy.waitingWindow}</p>}<WindowList schedule={campaign.schedule} zone={campaign.settings.timezone}/></>}
      {campaign.execution_blockers.map(blocker => <p key={blocker} className="text-sm text-muted-foreground">{blocker === 'radio_maintenance_unavailable' ? copy.exclusivePending : copy.schedulerUnavailable}</p>)}
      <div className="flex flex-wrap gap-2">
        {campaign.state !== 'draft' && <Button ref={progressButton} variant="outline" onClick={() => { setProgressCampaignId(campaign.campaign_id); }}><ChartNoAxesColumn data-icon="inline-start" aria-hidden="true"/>{copy.viewProgress}</Button>}
        {campaign.state === 'draft' && <Button disabled={busy || !current || !campaign.execution_available} onClick={() => action('start')} data-fw41-action="program" aria-busy={activeAction === "program"}>{activeAction === "program" ? <Spinner data-icon="inline-start" aria-hidden="true"/> : <CalendarClock data-icon="inline-start" aria-hidden="true"/>}{copy.program}</Button>}{campaign.state === 'scheduled' && <Button variant="outline" disabled={busy || !current || !!detail.error || detail.loading} onClick={() => action('pause')} aria-busy={activeAction === "pause"}>{activeAction === "pause" ? <Spinner data-icon="inline-start" aria-hidden="true"/> : <Pause data-icon="inline-start" aria-hidden="true"/>}{copy.pause}</Button>}{campaign.state === 'paused' && <Button disabled={busy || !current || !campaign.execution_available} onClick={() => action('resume')} aria-busy={activeAction === "resume"}>{activeAction === "resume" ? <Spinner data-icon="inline-start" aria-hidden="true"/> : <Play data-icon="inline-start" aria-hidden="true"/>}{copy.resume}</Button>}{!terminal && <Button variant="outline" disabled={busy || !current || !!detail.error || detail.loading} onClick={() => setCancelling(true)}>{copy.cancel}</Button>}
      </div>
    </AdminSection><AdminSection title={copy.targets}>
      <ItemGroup className="fw39-targets">{recipients.map(({ target, label, detail: recipientDetail }, index) => {
                const node = legacyNodes.find(item => Number(item.node_id) === target.initial_origin && Number(item.job_id) === target.job_id);
                return <Item key={target.device_uid} className="flex-col items-stretch">
          <ItemContent>
            <ItemTitle className="flex-wrap gap-y-1 wrap-anywhere">
              {index === 0 && done < total && <span className="w-full">{u.pendingNodes}</span>}
              {index === total - done && <span className="w-full">{u.updatedNodes.replace('{count}', done)}</span>}
              {label}
              {target.state === 'installing' && terminal ? <Badge variant="warning" wrap>{u.unconfirmed}</Badge> :
                  (!recipientDetail || target.state === 'waiting_connection') && <CampaignStatus state={target.state}/>}
            </ItemTitle>
            {recipientDetail && <ItemDescription className="line-clamp-none">{recipientDetail}</ItemDescription>}
          </ItemContent>
          {target.state === 'installing' && <div className="updateLine">
            {versionInfo(nodes.find(item => item.device_uid === target.device_uid) ?? {}, 'item')}
            <Action43 icon={RefreshCw} variant="outline" disabled={busy || detail.loading || options.loading} onClick={refresh}>{u.checkVersion}</Action43>
          </div>}
          {!terminal && node && (node.can_install === true || node.can_check === true) && <div className="flex flex-wrap gap-2">
            {node.can_check === true && <Button variant="outline" disabled={busy || !current || !!detail.error || detail.loading} onClick={() => onAction('check', node)} aria-busy={node.checking === true}>{node.checking === true ? <Spinner data-icon="inline-start" aria-hidden="true"/> : <FileSearch data-icon="inline-start" aria-hidden="true"/>}{copy.verification}</Button>}
            {node.can_install === true && <Button disabled={busy || !current || campaign.state !== 'scheduled'} onClick={() => onInstall(node)}><Download data-icon="inline-start" aria-hidden="true"/>{copy.install}</Button>}
          </div>}
        </Item>;
            })}</ItemGroup>
    </AdminSection>{!!campaign.incidents?.length && <AdminSection title={incidentCopy.history}>
      <ItemGroup>{campaign.incidents.map(incident => <Item key={incident.incident_id} className="flex-col items-stretch" data-firmware-incident={incident.incident_id}>
        <ItemContent><ItemTitle className="line-clamp-none">{incidentReason(incident).title}</ItemTitle><ItemDescription className="line-clamp-none">{incidentReason(incident).detail}</ItemDescription></ItemContent>
        <dl className="grid min-w-0 gap-3 sm:grid-cols-2">{[
                        [incidentCopy.node, incident.device_uid ? `${incident.node_name || `${copy.node} ${incident.origin}`} (${incident.device_uid})` : incidentCopy.gateway],
                        [incidentCopy.phase, incidentPhases[incident.phase] ?? copy.unknown],
                        [incidentCopy.firstSeen, dateText(incident.first_seen, campaign.settings.timezone)],
                        ...(incident.resolved_at == null ? [] : [[incident.resolution === 'recovered' ? incidentCopy.resolvedAt : incidentCopy.closedAt, dateText(incident.resolved_at, campaign.settings.timezone)]]),
                        [incidentCopy.retry, incidentRetry(incident, terminal, campaign.state === 'completed')],
                    ].map(([label, value]) => <div key={label} className="min-w-0"><dt className="text-xs text-muted-foreground">{label}</dt><dd className="break-words text-sm">{value}</dd></div>)}</dl>
      </Item>)}</ItemGroup>
    </AdminSection>}
    <Dialog open={progressCampaignId === campaign.campaign_id && campaign.state !== 'draft'} onOpenChange={open => { if (!open)
            setProgressCampaignId(null); }}>
      <DialogContent finalFocus={progressButton} showCloseButton={false} className="fw39-progress flex max-h-[calc(100dvh-2rem)] flex-col sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{copy.progressTitle.replace('{reference}', reference)}</DialogTitle>
          <DialogDescription>{copy.receivedHelp}</DialogDescription>
        </DialogHeader>
        <div className="flex min-h-0 flex-col gap-4 overflow-y-auto">
          {detail.error && <p role="status" className="text-muted-foreground">{copy.queryError}</p>}
          <TaskProgress title={copy.received} tasks={recipients.map(({ target, label, detail: recipientDetail }) => ({
                id: target.device_uid,
                label,
                progress: receivedPercent(target, campaign.image.fragment_count),
                status: target.state === 'confirmed' ? 'done' : target.state === 'failed' ? 'error'
                    : target.state === 'receiving' && campaign.schedule.active_window && campaign.state === 'scheduled' ? 'running' : 'pending',
                detail: recipientDetail ?? copy.states[target.state] ?? copy.unknown,
            }))}/>
          <ItemGroup className="fw39-targets">{recipients.map(({ target, label }) => {
                const stages = campaignStages(target);
                return <Item key={target.device_uid} className="flex-col items-stretch">
              <ItemContent><ItemTitle className="line-clamp-none">{label}</ItemTitle></ItemContent>
              <StageProgress stages={[copy.reception, copy.verification, copy.installation, copy.boot].map((label, index) => ({ id: String(index), label, state: stages[index] }))}/>
            </Item>;
            })}</ItemGroup>
        </div>
        <DialogFooter showCloseButton/>
      </DialogContent>
    </Dialog>
    <AlertDialog open={cancelling} onOpenChange={value => { if (!busy)
            setCancelling(value); }}><AlertDialogContent><AlertDialogHeader><AlertDialogTitle>{copy.cancelTitle}</AlertDialogTitle><AlertDialogDescription>{copy.cancelHelp}</AlertDialogDescription></AlertDialogHeader><AlertDialogFooter><Button variant="outline" disabled={busy} onClick={() => setCancelling(false)}>{copy.keep}</Button><Button variant="destructive" disabled={busy} onClick={() => action('cancel')}>{copy.cancel}</Button></AlertDialogFooter></AlertDialogContent></AlertDialog></div>;
    }
    if (!editing || selectedAttempt)
        return <div key="index" ref={indexRoot} className="fw39-index flex min-w-0 flex-col gap-6">{message}
    <Card className="fw39-overview"><CardContent>
      <div className="fw39-package">
        <PackageOpen aria-hidden={true} size={22}/>
        {image?.available ? <div>
          <div className="fw39-meta">{copy.available}</div>
          <div className="fw39-version">{version(image.version)}
            <ControlDescription label={copy.changes} size="icon-sm" description={image.release_notes?.join('\n')}/>
          </div>
        </div> : <p>{unavailableImage}</p>}
      </div>
      <div className="fw39-distribution">
        {Array.from(new Set(nodes.map(n => n.fw_version))).sort((a, b) => String(b).localeCompare(String(a), undefined, { numeric: true })).map(key => {
                const count = nodes.filter(n => n.fw_version === key).length;
                return <Progress value={100 * count / nodes.length} key={key ?? 'unknown'}>
            <ProgressLabel>{version(key)}<span>{versionCount(count)}</span></ProgressLabel>
          </Progress>;
            })}
      </div>
      <Button id="firmware-new-update" disabled={busy || !timezone} onClick={openPreparation}><ArrowUpFromLine data-icon="inline-start"/>{values['firmware-draft'] ? copy.continueUpdate : copy.newUpdate}</Button>
    </CardContent></Card>
    <div className="fw39-grid">
    <AdminSection title={copy.nodeVersions.title}>
      <FirmwareNodeVersions nodes={nodes} loading={options.loading} failed={!!options.error} formatDate={dateText}/>
    </AdminSection>

    <AdminSection title={copy.history}>
      <Tabs value={archived ? 'archived' : 'current'} onValueChange={value => { setIndexPage(0); setArchived(value === 'archived'); }}>
        <SettingsTabsList aria-label={copy.history}>
          <TabsTrigger data-campaign-history-tab value="current" disabled={busy}>{copy.archive.unarchived}</TabsTrigger>
          <TabsTrigger data-campaign-history-tab value="archived" disabled={busy}>{copy.archive.label}</TabsTrigger>
        </SettingsTabsList>
        <TabsContent value={archived ? 'archived' : 'current'} className="min-w-0">
          <FirmwareCampaignIndex campaigns={campaigns} nodes={nodes} loading={history.loading} failed={!!history.error} page={indexPage} onPage={setIndexPage} onOpen={openCampaign} formatDate={dateText} archived={archived} busy={busy} onArchive={archive} onDelete={startDeletion} pendingArchive={activeAction}/>
        </TabsContent>
      </Tabs>
    </AdminSection>
    </div>
    <FirmwareAttemptHistory channel="campaign" selected={selectedAttempt}/>
    <AlertDialog open={deleting !== null} onOpenChange={open => { if (!open && !busy)
            setDeleting(null); }}>
      <AlertDialogContent initialFocus={cancelDeleteButton} finalFocus={() => deletingTrigger.current?.isConnected ? deletingTrigger.current : focusHistoryTab() ?? false}>
        <AlertDialogHeader>
          <AlertDialogTitle>{copy.archive.deleteTitle.replace('{reference}', deleting?.reference ?? '')}</AlertDialogTitle>
          <AlertDialogDescription>{copy.archive.deleteDescription}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel ref={cancelDeleteButton} disabled={busy}>{copy.keep}</AlertDialogCancel>
          <AlertDialogAction variant="destructive" disabled={busy} onClick={confirmDeletion} aria-busy={activeAction === "delete"}>{activeAction === "delete" ? <Spinner data-icon="inline-start" aria-hidden="true"/> : <Trash2 data-icon="inline-start" aria-hidden="true"/>}{copy.archive.delete}</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
    {independentTransfers.length > 0 && <AdminSection title={copy.legacy}>{independentTransfers.map(node => <div key={string(node.id)} className="flex min-w-0 flex-col items-start gap-2"><p className="text-sm font-medium">{string(node.name)}</p><FirmwareOperationDetail node={node} current={current} onAction={action => onAction(action, node)}/>{node.can_install === true && <Button disabled={!current} onClick={() => onInstall(node)}><Download data-icon="inline-start" aria-hidden="true"/>{copy.install}</Button>}</div>)}</AdminSection>}
  </div>;
    return <div key={review ? 'review' : scheduling ? 'schedule' : 'preparation'} className="fw39-form flex min-w-0 flex-col gap-6">{message}
    <div className="flex flex-wrap items-center justify-between gap-3"><h3 ref={heading} tabIndex={-1} className="text-base font-medium">{review ? copy.reviewTitle : scheduling ? copy.schedule : copy.newUpdate}</h3>
      <Button variant="ghost" disabled={busy} onClick={() => {
          if (review) setReview(null);
          else if (scheduling) setScheduling(false);
          else returnToIndex();
          focusHeading();
      }}><ArrowLeftIcon data-icon="inline-start" aria-hidden="true"/>{review ? copy.schedule : scheduling ? copy.selection : copy.backToUpdates}</Button></div>
    {review ? <AdminSection title={copy.selection}>
      <AdminFacts rows={[[copy.available, version(String(review.request.version))], [selectionLabel, draft.device_uids.map(uid => { const node = nodes.find(item => item.device_uid === uid); return node ? nodeName(node) : uid; }).join(', ')], [copy.timezone, reviewTimezone], [copy.endsAt, review.schedule.ends_at ? dateText(review.schedule.ends_at, reviewTimezone) : copy.noLimit], [copy.radio, draft.exclusive ? copy.exclusive : copy.coexist], [copy.installation, draft.auto_install ? copy.autoInstall : copy.manualInstall], ...(draft.exclusive ? [[copy.measurements, copy.pauseSampling]] : []), ...(review.request.allow_duty_override ? [[copy.dutyOverride, copy.enabled]] : [])]}/>
      <p className="text-sm text-muted-foreground">{copy.transportHelp}</p>
      {draft.exclusive && <p className="text-sm text-muted-foreground">{operations.samplingGap}</p>}
      <WindowList schedule={review.schedule} zone={reviewTimezone}/><p className="text-sm text-muted-foreground">{copy.previewHelp}</p>
      {reservationUnavailable && <p className="text-sm">{copy.exclusivePending}</p>}{!options.data?.scheduler_available && <p className="text-sm">{copy.schedulerUnavailable}</p>}
      <div className="fw41-review"><Button variant="outline" disabled={!current || busy} onClick={() => persist(false)} data-fw41-action="save" aria-busy={activeAction === "save"}>{activeAction === "save" ? <Spinner data-icon="inline-start" aria-hidden="true"/> : <Save data-icon="inline-start" aria-hidden="true"/>}{copy.saveDraft}</Button><div className="fw41-pair"><Button variant="outline" disabled={busy} onClick={() => { setReview(null); requestAnimationFrame(() => heading.current?.focus({ preventScroll: true })); }} data-fw41-action="back"><ArrowLeftIcon data-icon="inline-start" aria-hidden="true"/>{copy.back}</Button><Button disabled={!current || busy || !options.data?.scheduler_available || reservationUnavailable || review.schedule.expired} onClick={() => persist(true)} data-fw41-action="program" aria-busy={activeAction === "program"}>{activeAction === "program" ? <Spinner data-icon="inline-start" aria-hidden="true"/> : <CalendarClock data-icon="inline-start" aria-hidden="true"/>}{copy.program}</Button></div></div>
    </AdminSection> : <form ref={form} onSubmit={event => { event.preventDefault();
        if (scheduling) preview();
        else if (current && !busy && timezone && image?.available && validSelection) {
            setScheduling(true);
            focusHeading();
        }
     }} className="flex min-w-0 flex-col gap-6"><fieldset disabled={busy} className="flex min-w-0 flex-col gap-6">
      {!scheduling ? <AdminSection title={u.selectNodes} description={u.delivery} headerActions={<span className="inline-flex flex-wrap items-center gap-2">{image?.available && <><span className="text-sm font-normal">{copy.available}: {version(image.version)}</span><ControlDescription label={copy.changes} description={(image.release_notes ?? []).join('\n') || copy.unknown}/></>}</span>}>
        {options.loading && !options.data ? <LoadingPanel label={copy.load} /> : !image?.available ? <p className="text-sm text-muted-foreground">{unavailableImage}</p> : null}
        <div className="fw39-search flex flex-wrap items-end gap-3"><div className="min-w-40 flex-1"><ReviewSearch id="firmware-search" label={copy.search} value={query} onValueChange={setQuery}/></div><FirmwareNodeFilters nodes={nodes} value={filters} onChange={setFilters} disabled={busy}/></div>
        <div className="fw39-select flex min-w-0 flex-col gap-2">
          <ReviewSelectionHeader summary={selectionLabel} className="lg:px-2">
            <Choice id="firmware-select-visible" label={copy.selectAll} checked={all} disabled={busy || !eligible.length} onChange={checked => edit({ device_uids: toggleVisibleCampaignNodes(draft.device_uids, filtered, checked, image?.version) })}/>
          </ReviewSelectionHeader>
          <div className="hidden lg:block">
            <Table aria-label={copy.selection}>
              <TableHeader><TableRow>
                <TableHead>{copy.node}</TableHead>
                <TableHead className="whitespace-normal">{messages.network.nodeDetail.firmware}</TableHead>
                <TableHead className="whitespace-normal">{copy.route}</TableHead>
                <TableHead className="whitespace-normal">{copy.availability}</TableHead>
              </TableRow></TableHeader>
              <TableBody>{filtered.map(node => <TableRow key={node.origin}>
                <TableCell className="whitespace-normal">
                  <div className="flex items-center gap-2">
                    {selectBox(node, 'table')}
                    <label htmlFor={`firmware-select-${node.origin}-table`} className="flex min-h-11 min-w-0 flex-col justify-center wrap-anywhere">
                      <span>{nodeName(node)}</span>
                      {node.device_uid && <span className="text-xs text-muted-foreground">{node.device_uid}</span>}
                    </label>
                  </div>
                </TableCell>
                <TableCell className="whitespace-normal wrap-anywhere">{versionInfo(node, 'table')}</TableCell>
                <TableCell className="whitespace-normal wrap-anywhere">{route(node)}</TableCell>
                <TableCell className="whitespace-normal">{availability(node, 'table')}</TableCell>
              </TableRow>)}</TableBody>
            </Table>
          </div>
          <ItemGroup className="gap-0 lg:hidden">
            {filtered.map((node, index) => <div key={node.origin}>
              {index > 0 && <ItemSeparator className="my-0"/>}
              <Item role="listitem" className="min-w-0 border-0 px-0 py-3">
                <ItemContent className="min-w-0">
                  <div className="flex min-w-0 flex-wrap items-center justify-between gap-x-2 gap-y-1">
                    <ReviewSelectionLabel name={nodeName(node)}>{selectBox(node, 'item')}</ReviewSelectionLabel>
                    {availability(node, 'item')}
                  </div>
                  <ItemDescription className="line-clamp-none wrap-anywhere">
                    {node.device_uid && <span className="block">{node.device_uid}</span>}
                    {versionInfo(node, 'item')}
                    <span className="block">{route(node)}</span>
                  </ItemDescription>
                </ItemContent>
              </Item>
            </div>)}
          </ItemGroup>
        </div>
        {!filtered.length && <p className="text-sm text-muted-foreground">{nodes.length ? copy.noResults : copy.emptyNodes}</p>}<p className="text-sm text-muted-foreground">{copy.transportHelp}</p>
      </AdminSection> : <>
      <p>{selectionLabel} · {draft.device_uids.map(uid => nodes.find(item => item.device_uid === uid)?.name || uid).join(', ')}</p>
      <div className="fw39-options"><AdminSection title={copy.schedule}>
        <p className="text-sm text-muted-foreground">{timezone ? copy.appliedTimezone.replace('{timezone}', timezone) : options.loading ? copy.load : copy.timezoneUnavailable}</p>
        <FieldGroup className="grid gap-4 sm:grid-cols-3"><DateField id="firmware-start-date" label={copy.startDate} value={draft.start_date} onChange={value => edit({ start_date: value })}/><TimeField id="firmware-start-time" label={copy.startTime} value={draft.start_time} onChange={value => edit({ start_time: value })}/><TimeField id="firmware-end-time" label={copy.endTime} value={draft.end_time} onChange={value => edit({ end_time: value })}/></FieldGroup>
        {draft.end_time < draft.start_time && <p className="text-sm text-muted-foreground">{copy.overnight}</p>}
        <Choice id="firmware-limit-date" label={copy.deadline} checked={draft.limited_date} onChange={value => edit({ limited_date: value })}/>
        {draft.limited_date && <><DateField id="firmware-deadline" label={copy.deadlineDate} value={draft.deadline_date} onChange={value => edit({ deadline_date: value })}/><p className="text-sm text-muted-foreground">{copy.deadlineHelp}</p></>}
        <p className="text-sm text-muted-foreground">{draft.limited_date ? copy.limitHelp : copy.unlimited}</p>
      </AdminSection>
      <AdminSection title={copy.radio}>
        <Choice id="firmware-exclusive" label={copy.exclusive} checked={draft.exclusive} onChange={value => edit({ exclusive: value, allow_duty_override: false })} description={copy.exclusiveHelp}/>
        {draft.exclusive && <p role="status" className="ms-6 text-sm text-muted-foreground">{reservationUnavailable ? copy.exclusivePending : operations.samplingGap}</p>}
        <Choice id="firmware-auto-install" label={copy.autoInstall} checked={draft.auto_install} onChange={value => edit({ auto_install: value })}/>
        <Choice id="firmware-duty" label={copy.dutyOverride} disabled={!canOverride} checked={canOverride && draft.allow_duty_override} onChange={value => edit({ allow_duty_override: value })} description={copy.dutyHelp}/>
      </AdminSection></div></>}<div className="fw41-prepare"><Button type="submit" disabled={!current || busy || !timezone || !image?.available || !validSelection} data-fw41-action="review" aria-busy={activeAction === "review"}>{scheduling ? copy.review : u.setSchedule}{activeAction === "review" ? <Spinner data-icon="inline-end" aria-hidden="true"/> : <ArrowRight data-icon="inline-end" aria-hidden="true"/>}</Button></div>
    </fieldset></form>}
  </div>;
}
