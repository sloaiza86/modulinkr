import { readAddress } from '@/lib/viewer-address';
import { ViewerAddress } from './ViewerAddress.jsx';
import { useEffect, useState } from 'react';
import { Tabs, TabsContent, TabsTrigger } from "@/interface/controls/components/ui/tabs.jsx";
import { SettingsCategoryList } from "@/interface/controls/review/settings-category-list.jsx";
import { Status1 } from "@/interface/controls/components/dashboardblocks/status/status-01.jsx";
import { MetricList, MetricRow } from "@/interface/controls/components/dashboardblocks/metric-list.jsx";
import { Badge } from "@/components/ui/badge.tsx";
import { useCurrentNetwork, useSession } from '@/interface/session';
import { equipmentFromUrl, updateRoute } from '@/interface/destinations';
import { GatewayName } from '@/review/gateway-name';
import { magnitude } from '@/lib/system-status';
import { elapsedAgo } from '@/lib/elapsed-time';
import { serviceGroups } from "@/lib/server-status.ts";
import { noData, availabilityReading, databaseFacts, duration, megabytes, onlineReading, periodFacts, resourceReading } from "@/lib/system-readings";
import messages from "@/locales/messages.catalog";
import t from "@/locales/server-status.catalog.ts";
import copy from "@/review/admin-copy.catalog";
import identityCopy from '@/locales/mqtt-identity.catalog';
const c = copy.system, n = messages.network;
const reading = ({ id, display, label, details, level }) => ({ key: id, value: display, label, detail: details, level, stateLabel: n.metricLevels[level] });
function Facts({ title, metrics, help = null }) {
    return <section><h3>{title}</h3>{help && <p>{help}</p>}
   <MetricList>{metrics.map(metric => <MetricRow key={metric.key} metric={metric}/>)}</MetricList>
 </section>;
}
function useViewerAddress(local) {
  const [address, setAddress] = useState(null)
  useEffect(() => {
    if (!local) return
    const controller = new AbortController()
    readAddress(controller.signal).then(result => {
      if (!controller.signal.aborted) setAddress(result)
    }).catch(() => {
      // Los Gateway anteriores solo muestran la dirección desde la que se abrió el visor.
      if (!controller.signal.aborted) setAddress(null)
    })
    return () => controller.abort()
  }, [local])
  return [address, setAddress]
}

function Details({ host }) {
    const network = useCurrentNetwork();
    const { access } = useSession();
    const local = host === 'gateway', source = network.status[host];
    const { gateway, observation } = network;
    const identity = gateway.gatewayIdentity;
    const [address, setAddress] = useViewerAddress(local);
    const now = observation?.time;
    const at = magnitude((local ? observation?.local : observation?.cloud)?.measured_at);
    const age = now && at !== null && now >= at ? elapsedAgo(now - at, now * 1000) : null;
    const { buffer } = network.status.gateway;
    const oldest = magnitude(buffer.oldest_pending);
    const oldestAge = now && oldest && now >= oldest ? now - oldest : null;
    const { metrics, services } = source;
    const a = reading(availabilityReading(host, metrics));
    const period = [{ ...a, label: n.gatewayHistory.total }, ...periodFacts(source)];
    if (!local)
        period.push({ key: 'uptime', label: t.uptime, value: duration(source.available) }, { key: 'downtime', label: t.downtime, value: duration(source.unavailable) });
    const samples = ['pending', 'oldest', 'retained', 'capacity', 'published', 'dropped', 'size'].map(key => ({
        key, label: c[key], help: c.help[key],
        value: key === 'size' ? megabytes(magnitude(buffer.size)) : key === 'oldest' ? duration(oldestAge) : String(magnitude(buffer[key === 'retained' ? 'total' : key]) ?? noData)
    }));
    return <TabsContent value={host} className="health45-body">
  <header className="health45-title"><h3>{c.resources}</h3>
   {!local && <Badge variant={source.connected === null ? 'secondary' : source.connected ? 'success' : 'destructive'}>{source.connected === null ? noData : source.connected ? t.connected : t.disconnected}</Badge>}
   <span>{c.measured.replace('{age}', age ?? noData)}</span></header>
  <div className="health45-res">{['cpu', 'memory', 'storage'].map(key => {
            const r = reading(resourceReading(key, metrics));
            return <section key={key}><div><span>{r.label}</span><Badge variant={r.level === 'normal' ? 'success' : r.level === 'critical' ? 'destructive' : r.level === 'warning' ? 'warning' : 'secondary'}>{r.stateLabel}</Badge></div>
     <strong>{r.value}</strong><p>{r.detail}</p></section>;
        })}</div>
  <div className="health45-split">
   <div>
    {local && <Facts title={n.overview} metrics={[reading(resourceReading('dutyCycle', metrics)), reading(onlineReading(network.nodes, network.known))]}/>}
    <Facts title={a.label} help={local ? t.nodePeriod : t.serverPeriod} metrics={period}/>
    {local ? <Facts title={identityCopy.fields.identity} metrics={[
       { key: 'name', label: n.gatewayDisplayName, value: <span className="gateway-name-editor flex flex-wrap items-center justify-end gap-2"><GatewayName name={gateway.name} configure={network.known && access.allowed('gateway.configure')} refresh={network.refresh}/></span> },
       { key: 'address', label: n.gatewayAccessAddress, value: address?.current_origin ?? identity?.address ?? location.origin },
       ...(address?.configured_origin ? [{ key: 'configured', label: n.viewerAddress.configured, value:
         <span className="flex min-w-0 flex-col items-end gap-1 wrap-anywhere">{address.configured_origin}
           {access.admin && address.can_change && <ViewerAddress address={address} onChange={setAddress}/>}
         </span> }] : []),
       { key: 'id', label: n.gatewayPhysicalId, value: identity?.physicalId ?? noData },
    ]}/> :
            <Facts title={c.databaseMetrics} metrics={databaseFacts(source)}/>}
    {!local && <Status1 title={t.integrations} services={services.filter(([k]) => serviceGroups.integrations?.includes(k))} labels={t}/>}
   </div>
   <div>
    {local ? <><Status1 title={c.services} services={services} labels={t}/><Facts title={c.samples} metrics={samples}/></> :
            Object.entries(serviceGroups).filter(([key]) => key !== 'integrations').map(([key, ids]) => <Status1 key={key} title={t[key]} labels={t} services={services.filter(([k]) => ids.includes(k))}/>)}
   </div>
  </div>
 </TabsContent>;
}
export function System45({ systemHost, onSystemHost }) {
    const [localHost, setLocalHost] = useState(() => equipmentFromUrl() ?? 'gateway');
    const host = systemHost ?? localHost;
    const setHost = onSystemHost ?? (value => {
        setLocalHost(value);
        updateRoute(6, 'system', value);
    });
    return <Tabs value={host} onValueChange={setHost}>
   <div className="tabs44-head"><SettingsCategoryList aria-label={c.sections}>
     <TabsTrigger value="gateway">{c.gateway}</TabsTrigger><TabsTrigger value="server">{c.cloud}</TabsTrigger>
   </SettingsCategoryList></div>
   <Details host={host}/>
 </Tabs>;
}
