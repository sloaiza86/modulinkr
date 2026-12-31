import { FileSearch, Play } from "lucide-react";
import { activeLocale } from "@/lib/locale.ts";
import { versionWithoutBuild } from "@/lib/firmware-version.ts";
import { ChevronRightIcon } from 'lucide-react';
import { Collapsible, CollapsibleTrigger, CollapsibleContent } from "@/components/ui/collapsible.tsx";
import { Dialog, DialogTrigger, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/interface/controls/components/ui/dialog.jsx";
import { Button } from "@/components/ui/button.tsx";
import { Item, ItemGroup, ItemContent, ItemDescription, ItemTitle } from "@/components/ui/item.tsx";
import { AdminFacts } from "@/interface/controls/review/admin-primitives.jsx";
import { record, records, string } from "@/lib/settings-api";
import copy from "@/review/firmware-copy.catalog.ts";

function statusText(code, detail, operation = {}) {
    if (code === 'signature_invalid') return copy.causes['19'];
    if (code === 'auto_disabled') return copy.autoDisabled;
    if (code === 'cancelled') return copy.cancelled;
    if (code === 'installed') return copy.causes['0'];
    if (code === 'incomplete') return copy.missing.replace('{count}', string(operation.missing, copy.unknown));
    if (!Object.hasOwn(copy.operationStatus, code)) return string(detail, copy.unknown);
    return copy.operationStatus[code];
}

function eventTitle(event) {
    if (event.kind === 'map' && event.missing != null)
        return event.missing === 0 ? copy.operationStatus.receipt_confirmed : statusText('incomplete', null, event);
    if (event.cause != null && Object.hasOwn(copy.causes, event.cause)) return copy.causes[event.cause];
    return statusText(event.status_code, event.detail || event.state);
}

export function FirmwareOperationDetail({ node, current, onAction }) {
    const operation = record(node.operation);
    const summary = statusText(node.summary_code, node.summary, operation)
        .replace('{progress}', string(node.progress, copy.unknown));
    if (!node.operation) return <>{summary}</>;
    const installation = statusText(operation.installation_code, operation.installation);
    const blocked = node.blocked_reason && statusText(node.blocked_reason_code, node.blocked_reason);
    const result = operation.last_result ?? operation.detail;
    const date = (value) => typeof value === 'number' && value > 0 ? new Date(value * 1000).toLocaleString(activeLocale) : '';
    const receipt = operation.received ? copy.complete : operation.missing != null ? copy.missing.replace('{count}', string(operation.missing)) : copy.unknown;
    const cancel = ['queued', 'offering', 'sending', 'repairing', 'polling'].includes(string(operation.state));
    return <div className="flex min-w-0 flex-col gap-2">
    <span>{summary}</span>
    <AdminFacts rows={[[copy.received, receipt], [copy.verification, operation.verified ? copy.verified : copy.unverified], [copy.installation, installation]]}/>
    <Dialog>
      <DialogTrigger render={<Button variant="outline" size="sm" className="self-start"/>} aria-label={`${copy.detail}: ${string(node.name)}`}>{copy.detail}</DialogTrigger>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-3xl"><DialogHeader><DialogTitle>{copy.detail}</DialogTitle><DialogDescription>{string(node.name)} · {summary}</DialogDescription></DialogHeader>
        <div className="flex min-w-0 flex-col gap-4">
          {blocked && blocked !== summary && <p className="text-sm text-muted-foreground">{blocked}</p>}
          <AdminFacts rows={[
            [copy.version, versionWithoutBuild(string(operation.version))],
            [copy.received, [receipt, date(operation.received_at)].filter(Boolean).join(' · ')],
            [copy.verification, [operation.verified ? copy.verified : copy.unverified, date(operation.verified_at)].filter(Boolean).join(' · ')],
            [copy.installation, installation],
            [copy.result, statusText(operation.last_result_code, result ?? copy.noResult, operation)],
        ]}/>
          <div className="flex flex-wrap gap-2">
            {node.can_check === true && <Button variant="outline" size="sm" disabled={!current} onClick={() => onAction('check')}><FileSearch data-icon="inline-start" aria-hidden="true"/>{copy.check}</Button>}
            {node.can_send === true && <Button variant="outline" size="sm" disabled={!current} onClick={() => onAction('send')}><Play data-icon="inline-start" aria-hidden="true"/>{copy.resume}</Button>}
            {node.can_disable_auto === true && <Button variant="outline" size="sm" disabled={!current} onClick={() => onAction('disable_auto')}>{copy.disableAuto}</Button>}
            {cancel && <Button variant="outline" size="sm" disabled={!current} onClick={() => onAction('cancel')}>{copy.cancel}</Button>}
          </div>
          <Collapsible><CollapsibleTrigger render={<Button variant="ghost" size="sm" className="group self-start"/>}><ChevronRightIcon data-icon="inline-start" className="group-aria-expanded:rotate-90"/>{copy.technicalHistory}</CollapsibleTrigger><CollapsibleContent>
          <ItemGroup aria-label={copy.history}>{records(node.history).length ? records(node.history).toSorted((a, b) => Number(a.ts) - Number(b.ts)).map((event, index) => <Item key={string(event.id, String(index))} role="listitem" size="sm"><ItemContent><ItemTitle>{eventTitle(event)}</ItemTitle><ItemDescription>{[date(event.ts), copy.phases[string(event.phase)], string(event.version).split('+')[0]].filter(Boolean).join(' · ')}</ItemDescription></ItemContent></Item>) : <Item role="listitem"><ItemContent><ItemDescription>{copy.noHistory}</ItemDescription></ItemContent></Item>}</ItemGroup>
          </CollapsibleContent></Collapsible>
        </div>
      </DialogContent>
    </Dialog>
  </div>;
}
