import { Activity, BookOpen, ChartLine, Check, ChevronRight, CircleAlert, CircleCheck, Clock, Cpu, Database, HardDrive, MemoryStick, Radio, Send, SlidersHorizontal, Thermometer, TriangleAlert, Unplug } from 'lucide-react';
import { Button } from "@/components/ui/button.tsx";
import { Item, ItemContent, ItemDescription, ItemMedia, ItemTitle } from "@/components/ui/item.tsx";
import { TaskResults } from "@/interface/controls/review/lirki-results.jsx";
import { signal } from "@/review/lirki-labels";
import messages from "@/locales/messages.catalog";
import { displayUnit } from "@/lib/catalog-presentation.ts";
import { localizedDateFormat, usesSingular } from "@/lib/locale.ts";
import { format } from "@/review/modbus-assistant-model";
import { measurement, time, comparison } from "@/review/lirki-model";
import t from "@/review/lirki.catalog.ts";
const n = messages.network;
const live = messages.liveControls;
const states = n.nodeDetail.activityStates;
export function Line({ icon: Icon, title, detail, click, disabled }) {
    return <Item size="sm" render={click ? <button type="button" disabled={disabled} onClick={click}/> : undefined} className="w-full gap-3 rounded-none border-0 border-border px-0 py-3 text-left">
    <ItemMedia><Icon aria-hidden/></ItemMedia>
    <ItemContent>
      <ItemTitle>{title}</ItemTitle>
      {detail && <ItemDescription>{detail}</ItemDescription>}
    </ItemContent>
    {click && <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden/>}
  </Item>;
}
const joined = (...parts) => parts.filter(Boolean).join(' · ');
const dataIcon = (row) => row.type === 'write' ? SlidersHorizontal : displayUnit(row.unit) === '°C' ? Thermometer : Activity;
const valueOf = (control, value = control.observed) => measurement(value, control.unit, control);
const reading = (control) => control.observed == null ? live.noObservedState :
    joined(n.lastReading, valueOf(control), time(control.captured));
function limits(control) {
    const { minimum: low, maximum: high, step } = control;
    const range = low != null && high != null ? format(live.range, { min: valueOf(control, low), max: valueOf(control, high) })
        : low != null ? format(live.minimum, { value: valueOf(control, low) }) : high != null ? format(live.maximum, { value: valueOf(control, high) }) : '';
    return [control.description, range, step == null ? '' : format(live.step, { value: valueOf(control, step) }),
        control.options.map(o => o.label).join(', '), control.mode === 'switch' && joined(t.on, t.off)].filter(Boolean).join(' ');
}
function ControlResult({ answer }) {
    const c = answer.control;
    const { kind, requested, sent, accepted } = answer;
    if (!c)
        return null;
    const request = requested === undefined ? '' : joined(t.requested, valueOf(c, requested));
    const introduction = kind === 'write_info' ? limits(c) : kind === 'invalid_value' ? [live.invalidNumber, limits(c)].join(' ')
        : kind === 'cancelled' ? t.cancelled : kind === 'preview' ? t.tasks.state.inactive : kind === 'sent' ? t.waiting
            : kind === 'rejected' ? live.results.rejected : kind === 'unconfirmed' ? live.results.uncertain : accepted ? t.accepted : '';
    return <>
    {introduction && <p>{introduction}</p>}
    <div className="divide-y">
      {!sent && <Line icon={SlidersHorizontal} title={joined(c.name, c.node)} detail={request || reading(c)}/>}
      {sent && <Line icon={Send} title={request} detail={time(sent, true)}/>}
      {accepted && <Line icon={Check} title={states.accepted} detail={time(accepted, true)}/>}
      {kind === 'waiting' && <Line icon={Clock} title={states.awaitingReading} detail={reading(c)}/>}
      {kind === 'verified' && <Line icon={CircleCheck} title={states.verified} detail={joined(t.newReading, valueOf(c, answer.observed), time(answer.measured, true))}/>}
      {kind === 'executed' && <Line icon={CircleCheck} title={states.executed}/>}
      {kind === 'different' && <Line icon={CircleAlert} title={states.different} detail={reading(c)}/>}
      {kind === 'unverified' && <Line icon={CircleAlert} title={states.unverified} detail={reading(c)}/>}
    </div>
  </>;
}
function Statistics({ rows, period }) {
    const [a, b] = rows;
    const difference = rows.length === 2 && displayUnit(a.unit) === displayUnit(b.unit) &&
        a.maximum != null && b.maximum != null ? a.maximum - b.maximum : null;
    return <>
    {period && <p className="text-muted-foreground">{time(period[0])} · {time(period[1] - 1)}</p>}
    <div className="divide-y">
      {rows.map((row, i) => <Line key={i} icon={dataIcon(row)} title={joined(row.node, row.name)} detail={row.valid_count ? <>
          {t.high} <strong className="text-foreground">{measurement(row.maximum, row.unit)}</strong> · {time(row.maximum_at)}<br />
          {t.low} {measurement(row.minimum, row.unit)} · {time(row.minimum_at)}<br />
          {t.mean} {measurement(row.average == null ? null : Number(row.average.toFixed(3)), row.unit)}
        </> : n.readingHistoryEmpty}/>)}
    </div>
    {difference !== null && <p>{difference === 0 ? t.equalHigh : format(t.difference, {
                first: difference > 0 ? a.node : b.node, second: difference > 0 ? b.node : a.node,
                value: measurement(Math.abs(difference), a.unit)
            })}</p>}
  </>;
}
const reportTime = localizedDateFormat({ dateStyle: 'short', timeStyle: 'medium' });
const stamp = (seconds) => reportTime.format(seconds * 1000);
function HealthSummary({ answer }) {
    const { total = 0, online_count: online, offline_count: offline = 0, missing_reports: missing = 0 } = answer;
    if (total === 1 && answer.rows?.length)
        return null;
    if (!total || online == null)
        return <p>{n.nodeDetail.noHealth}</p>;
    const unknown = total - online - offline;
    const connection = unknown ? joined(online && joined(n.online, online), offline && joined(n.statusOffline, offline), t.health.noConnectionData, unknown) : online === total ? format(t.health.allOnline, { total }) :
        joined(n.onlineNodes, format(n.onlineCount, { online, total }));
    return <>
    <p>{connection}</p>
    {missing > 0 && <p>{joined(t.health.missingReports, missing)}</p>}
    {answer.no_fault_count === total && !answer.rows?.length && <p>{t.health.noFaults}</p>}
  </>;
}
function restarts(count, start, one, many) {
    if (!count)
        return '';
    const event = format(usesSingular(count) ? one : many, { count });
    return start ? format(t.health.since, { event, date: stamp(start) }) : format(t.health.total, { event });
}
function HealthDetail({ row, allOnline }) {
    const { online, report } = row;
    const d = n.nodeDetail;
    const connection = online == null ? t.health.noConnectionData : online ? n.online : n.statusOffline;
    if (!report)
        return <>{joined(!allOnline && connection, d.noHealth)}</>;
    const { fault, attempted_at: attempt, radio_link_recovered_at: recovery } = report;
    const radio = restarts(report.radio_boots_observed, report.radio_boots_since, t.health.radioOne, t.health.radioMany);
    const node = restarts(report.reboots, report.counters_since, t.health.nodeOne, t.health.nodeMany);
    const lastFault = fault === 2 ? t.health.rxFault : fault === 1 ? t.health.txFault :
        fault === 0 ? t.health.clear : fault != null ? joined(d.fault, fault) : '';
    const confirmed = recovery && (!attempt || recovery >= attempt);
    const facts = [radio, node, lastFault, confirmed && format(t.health.recovered, { date: stamp(recovery) })].filter(Boolean).join(' ');
    // Si el informe solo contiene contadores a cero, se muestran los ceros recibidos.
    const onlyZeros = !facts && !attempt && !report.probes && !report.reinits && !report.resets;
    const counter = (label, value) => value != null && (value || onlyZeros) && joined(label, String(value));
    const counters = !radio && !node && joined(counter(d.radioBootsObserved, report.radio_boots_observed), counter(d.reboots, report.reboots), counter(d.probes, report.probes), counter(d.reinits, report.reinits), counter(d.resets, report.resets));
    return <>
    {!allOnline && <span className="block text-foreground">{connection}</span>}
    {facts}
    {counters && <span className="block">{counters}</span>}
    {recovery && !confirmed && <span className="block">{joined(d.lastRadioLinkRecovery, stamp(recovery))}</span>}
    {attempt && !confirmed && <span className="block">{joined(d.lastRadioResetAttempt, stamp(attempt))}. {t.health.unconfirmed}</span>}
    {report.reported_at && <span className="block">{joined(d.reportReceived, stamp(report.reported_at))}</span>}
  </>;
}
export function Result({ answer, navigate, select }) {
    const { kind, rows = [], alarms = [], title, chapter, values } = answer;
    const first = rows[0];
    const graph = comparison(answer);
    const origin = answer.control?.origin ?? (rows.length === 1 ? first?.origin : undefined);
    const nodeLink = origin && !['choice', 'statistics', 'preview', 'sent', 'waiting', 'verified'].includes(kind);
    return <div className="flex flex-col gap-2 text-sm leading-5">
    <TaskResults answer={answer}/>
    {kind === 'other' && <p>{t.scope}</p>}
    {kind === 'failed' && <p role="alert">{answer.notice === 'chat_data_unavailable' ? t.errors.chat_data_unavailable : t.errors.chat_failed}</p>}
    {kind === 'missing' && <p>{t.notFound}</p>}
    {kind === 'forbidden' && <p>{answer.control ? t.readOnly : t.forbidden}</p>}
    {kind === 'blocked' && <p>{t.blocked}</p>}
    {kind === 'manual' && answer.notice === 'networkOnly' && <p className="font-medium">{t.tasks.notice.networkOnly}</p>}
    {kind === 'manual' && chapter && title && <>
      {answer.texts?.map((text, i) => <p key={i} className="whitespace-pre-line">{text}</p>)}
      <Line icon={BookOpen} title={title} detail={format(t.chapter, { chapter })} click={() => navigate({ type: 'manual', chapter })}/>
      {[9, 10].includes(chapter) && <Button variant="outline" size="sm" className="self-start" onClick={() => navigate({ type: 'history' })}><ChartLine />{t.chart}</Button>}
    </>}
    {kind === 'choice' && <>
      <p>{t.choose}</p>
      <div className={select ? 'grid grid-cols-1 gap-2' : 'divide-y'}>
        {rows.map((row, i) => <Line key={i} icon={dataIcon(row)} title={row.node} detail={joined(row.device, row.name, format(n.nodeLabel, { id: row.origin }))} click={select && (() => select(i + 1, joined(row.node, row.device, row.name)))}/>)}
        {rows.length === 2 && answer.compare && first.type === 'read' && <Line icon={ChartLine} title={t.both} click={select && (() => select(0, t.both))}/>}
      </div>
    </>}
    {kind === 'latest' && first && <p>{first.value == null ? n.unknown : <>{n.lastReading} <strong>{measurement(first.value, first.unit)}</strong>. {first.stale && t.stale}</>}</p>}
    {kind === 'statistics' && <Statistics rows={rows} period={answer.period}/>}
    {graph && <Button variant="outline" size="sm" className="self-start" onClick={() => navigate(graph)}><ChartLine />{t.chart}</Button>}
    {kind === 'alarms' && !alarms.length && <p>{t.noAlarms}</p>}
    {kind === 'health' && <HealthSummary answer={answer}/>}
    <div className="divide-y empty:hidden">
      {alarms.map((alarm, i) => <Line key={i} icon={TriangleAlert} title={alarm.name} detail={format(t.since, { date: time(alarm.opened) })}/>)}
      {kind === 'latest' && rows.map(row => <Line key={row.origin} icon={row.online ? dataIcon(row) : Unplug} title={row.node} detail={joined(row.name, time(row.captured), !row.online && n.statusOffline, row.status != null && t.tasks.labels.status + ' ' + row.status)}/>)}
      {kind === 'health' && rows.map(row => <Line key={row.origin} icon={row.online === false ? Unplug : Radio} title={joined(row.node, format(n.nodeLabel, { id: row.origin }))} detail={<HealthDetail row={row} allOnline={answer.total !== 1 && answer.online_count === answer.total}/>} click={rows.length > 1 ? () => navigate({ type: 'node', origin: row.origin }) : undefined}/>)}
      {['nodes', 'signal'].includes(kind) && rows.map(row => <Line key={row.origin} icon={row.online ? Radio : Unplug} title={row.node} detail={<>{joined(row.online == null ? n.unknown : row.online ? n.online : n.statusOffline, time(row.seen))}
          {kind === 'signal' && <><br />{signal(row)}
            {(row.rssi != null || row.snr != null) && <><br />{row.signal_at ? joined(t.tasks.labels.signal_at, time(row.signal_at, true)) : t.tasks.ui.ageUnknown}</>}</>}
          </>} click={rows.length > 1 ? () => navigate({ type: 'node', origin: row.origin }) : undefined}/>)}
      {kind === 'resources' && values && [['cpu', Cpu], ['memory', MemoryStick], ['storage', HardDrive]].map(([field, Icon]) => <Line key={field} icon={Icon} title={n[field]} detail={values[field] == null ? n.noHistory : measurement(Number(values[field]?.toFixed(1)), '%')}/>)}
    </div>
    {answer.control && <ControlResult answer={answer}/>}
    {nodeLink && <Button variant="outline" size="sm" className="self-start" onClick={() => navigate({ type: 'node', origin })}><Database />{t.node}</Button>}
  </div>;
}
