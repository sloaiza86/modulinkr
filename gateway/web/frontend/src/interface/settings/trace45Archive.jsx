import { useOperationAccess } from '@/hooks/use-operation-access'
import { LoadingPanel } from '@/components/ui/workspace-loading'
import { useMemo, useState } from 'react';
import { TriangleAlert, Check, Info, Hourglass, ChevronDown, Download } from 'lucide-react';
import { CodeBlock, CodeBlockContent } from "@/interface/controls/components/ui/code-block.jsx";
import { Button } from "@/components/ui/button.tsx";
import { ItemGroup, Item } from "@/components/ui/item.tsx";
import { Collapsible, CollapsibleTrigger, CollapsibleContent } from "@/components/ui/collapsible.tsx";
import { operationalEventDetails, useOperationalEvents } from '@/interface/operational-events';
import { ReviewSearch } from "@/review/review-search.tsx";
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { activeLocale } from '@/lib/locale';
import { journalDiagnosticLevel } from '@/lib/diagnostic-level';
import { hideFirmwareBuildInLog } from '@/lib/firmware-version';
import { downloadText } from '@/lib/download-text';
import messages from '@/locales/messages.catalog';
import admin from '@/review/admin-copy.catalog';
import { Stream45 } from "@/interface/settings/trace45Panel.jsx";
const c = messages.operationalLog, t = admin.logsViews;
const fmt = new Intl.DateTimeFormat(activeLocale, { dateStyle: 'medium', timeStyle: 'medium' });
function Export45({ network = false, items }) {
    const { exportData } = useOperationAccess();
    if (!exportData) return null;
    function download() {
        if (network) downloadText('modulinkr-network-events.json', JSON.stringify(items, null, 2), 'application/json;charset=utf-8');
        else {
            const text = items.map(line => {
                const level = journalDiagnosticLevel(line.priority, line.message);
                const timestamp = new Date(line.occurred * 1000).toISOString();
                return timestamp + ' ' + (level ? '[' + level.toUpperCase() + '] ' : '') + line.source + ' [' + line.boot + '] ' + line.message;
            }).join('\n') + '\n';
            downloadText('modulinkr-gateway.log', text, 'text/plain;charset=utf-8');
        }
    }
    return <Action43 icon={Download} variant="outline" disabled={!items.length} onClick={download}>{t.download}</Action43>;
}
function Event45({ event }) {
    const { code, occurred_at } = event;
    const { failed: bad, requested: pending, confirmed, title, equipment, reading, description } = operationalEventDetails(event);
    const Icon = bad ? TriangleAlert : pending ? Hourglass : confirmed ? Check : Info;
    return <Item role="listitem" className="event45" data-event-code={code}>
  <span className="eventGlyph45" data-tone={bad ? 'warning' : confirmed ? 'success' : 'normal'}><Icon size={16} aria-hidden="true"/></span>
  <div className="eventMeta45">
   <strong>{title}</strong>
   <span>{equipment} · {description}{reading && ' · ' + reading}</span>
  </div>
  <time dateTime={new Date(occurred_at * 1000).toISOString()}>{fmt.format(occurred_at * 1000)}</time>
  <Collapsible className="eventDetail45">
   <CollapsibleTrigger render={<Button size="sm" variant="ghost"/>}>{c.technical}<ChevronDown size={15}/></CollapsibleTrigger>
   <CollapsibleContent>
    <CodeBlock size="sm"><CodeBlockContent wrap>{JSON.stringify(event, null, 2)}</CodeBlockContent></CodeBlock>
   </CollapsibleContent>
  </Collapsible>
 </Item>;
}
export function Archive45({ view }) {
    const [query, filter] = useState('');
    const { resource, events: rows, next, busy, older, issue } = useOperationalEvents('/api/logs?limit=50', view === 'network');
    const journal = useGatewayResource(view === 'diagnostic' ? '/api/logs/diagnostico?search=' + encodeURIComponent(query) : null, 5000, undefined, { visibleOnly: true });
    const found = useMemo(() => (journal.data?.lines ?? []).map((line, index) => {
        const level = journalDiagnosticLevel(line.priority, line.message);
        return {
            index, level, time: fmt.format(line.occurred * 1000), severity: level?.toUpperCase() ?? '',
            component: line.source + ' [' + line.boot + ']', message: hideFirmwareBuildInLog(line.message),
        };
    }), [journal.data]);
    return view === 'network' ? <section className="archive45" aria-label={c.label}>
   <header className="archiveHead45"><h3>{c.label}</h3><Export45 network items={rows}/></header>
   {resource.error && <p role="alert">{c.error}</p>}
   {resource.data?.cloud_available === false && <p role="status">{c.localOnly}</p>}
   {rows.length ? <ItemGroup className="eventList45">{rows.map(e => <Event45 event={e} key={e.event_id}/>)}</ItemGroup>
        : !resource.error && (resource.loading ? <LoadingPanel label={c.loading} /> :
          <p role="status">{resource.data?.cloud_available === false ? c.emptyLocal : c.empty}</p>)}
   {issue && <p role="alert">{c.olderError}</p>}
   {next && <Action43 icon={ChevronDown} variant="outline" busy={busy} onClick={older}>{c.older}</Action43>}
  </section> : <section className="archive45 journal45">
    <div className="archiveHead45">
     <ReviewSearch id="gateway-diagnostic-search" label={t.search} value={query} onValueChange={filter}/>
     <Export45 items={journal.data?.lines ?? []}/>
    </div>
    {journal.error && <p role="alert">{journal.error}</p>}
    {journal.loading && !journal.data ? <LoadingPanel label={t.loading} /> :
      <Stream45 lines={found} blank={journal.error ? '' : t.empty} name={t.console} query={query}/>}
  </section>;
}
