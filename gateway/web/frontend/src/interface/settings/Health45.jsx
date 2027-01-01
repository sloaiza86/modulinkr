import { useLayoutEffect, useRef, useState } from 'react';
import { Activity, Monitor, Power, RadioTower, RotateCcw, RefreshCw } from 'lucide-react';
import { LoadingPanel } from '@/components/ui/workspace-loading';
import { Card } from "@/components/ui/card.tsx";
import { Tabs, TabsContent, TabsTrigger } from "@/interface/controls/components/ui/tabs.jsx";
import { SettingsCategoryList } from "@/interface/controls/review/settings-category-list.jsx";
import { AlertDialog, AlertDialogContent, AlertDialogHeader, AlertDialogTitle, AlertDialogDescription, AlertDialogFooter } from "@/interface/controls/components/ui/alert-dialog.jsx";
import { AdminChoicesContext } from "@/review/admin-choices-context.ts";
import modbusConsoleText from '@/locales/modbus-console.catalog';
import copy from "@/review/admin-copy.catalog";
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { useSession } from '@/interface/session';
import { gatewayPost, gatewayErrorLabel } from '@/lib/workspace-api';
import operations from '@/locales/workspace-operations.catalog';
import labels from '@/locales/interface.catalog';
import { Action43 } from "@/interface/settings/Shared43.jsx";
import { NodeTarget39 } from "@/interface/settings/Nodes39Picker.jsx";
import { System45 } from "@/interface/settings/health45System.jsx";
import { Updates45 } from "@/interface/settings/health45Updates.jsx";
const result = labels.maintenanceResult;
const base = '/api/mantenimiento';
const waiting = state => ['queued', 'sent', 'accepted', 'pending'].includes(state);
const m = copy.maintenance;
const targets = [
    [Monitor, m.web, m.webImpact, m.restartWeb, 'web', 'gateway.restart'],
    [RadioTower, m.comms, m.commsImpact, m.restartComms, 'communications', 'gateway.restart'],
    [Power, m.gatewayTab, m.gatewayImpact, m.restartGateway, 'gateway', 'gateway.restart'],
    [Power, m.node, m.nodeImpact, m.restartNode, 'restart', 'nodes.restart'],
    [Activity, m.health, m.counterImpact, m.counters, 'reset-counters', 'data.manage']
];
function Maintenance45() {
    const { access } = useSession();
    const [requested, setHost] = useState('gateway'), [selected, setId] = useState(null);
    const host = access.gatewayMaintenance && access.nodeMaintenance ? requested : access.gatewayMaintenance ? 'gateway' : 'nodes';
    const local = host === 'gateway';
    const [receipt, setReceipt] = useState(null);
    const gateway = useGatewayResource(local ? base + '/estado' : null, 3000, undefined, { visibleOnly: true });
    const nodes = useGatewayResource(local ? null : base + '/nodos', 3000, undefined, { visibleOnly: true });
    const [confirmation, setConfirmation] = useState(null), [step, setStep] = useState(0);
    const target = useRef(null), heading = useRef(null);
    useLayoutEffect(() => { if (step)
        heading.current?.focus(); }, [step]);
    const options = (nodes.data?.nodes ?? []).map(n => ({
        value: String(n.origin), label: n.name ? n.name + ' · ' + n.origin : String(n.origin), unavailable: n.unavailable,
    }));
    const id = selected ?? options[0]?.value;
    const node = options.find(o => o.value === id);
    const state = local ? gateway : nodes;
    const current = local ? gateway.data?.operation : nodes.data?.operations.find(o => String(o.origin) === id);
    const pending = local ? waiting(current?.state) : nodes.data?.operations.some(o => waiting(o.state));
    const unavailable = node?.unavailable;
    const reason = state.error || (!local && state.data && !options.length ? modbusConsoleText.noNodes : pending ? result.pending : !local && unavailable ?
        /LoRa/.test(unavailable) ? result.lora : result.unavailable : '');
    const destination = local ? m.gatewayTab : node?.label;
    const disabled = !state.data || !!reason || !destination;
    const outcome = current && current.id === receipt?.id ? current.state : receipt?.state;
    const feedback = receipt?.error || (['completed', 'confirmed'].includes(outcome) ? result.confirmed :
        ['rejected', 'failed'].includes(outcome) ? result.rejected : waiting(outcome) ?
        operations.configuration.maintenanceRequested : result.unconfirmed);
    function ask(button, title, impact, command, permission) {
        if (disabled) return;
        target.current = button;
        setConfirmation({ title, impact, destination, command, permission,
            path: local ? '/reiniciar/' + command : '/nodos/' + id + '/' + command,
            confirm: command === 'reset-counters' ? m.resetCounters : m.restart });
    }
    async function run() {
        if (step || disabled || !access.allowed(confirmation.permission) || destination !== confirmation.destination) return;
        setStep(1);
        try {
            const reply = await gatewayPost(base + confirmation.path, {}, { 'X-Modulinkr-Maintenance': '1' });
            const operation = local ? reply?.operation : reply;
            if (!operation?.id || (local && operation.target !== confirmation.command)) throw new Error('maintenance_unconfirmed');
            setReceipt(operation);
        } catch (error) {
            setReceipt({ error: gatewayErrorLabel(error, result.unconfirmed) });
        } finally {
            setStep(2);
            state.refresh();
        }
    }
    function close() { setConfirmation(null); setStep(0); setReceipt(null); }
    return <>
 <Tabs value={host} onValueChange={setHost}>
  <div className="tabs44-head"><SettingsCategoryList aria-label={m.sections}>
    {access.gatewayMaintenance && <TabsTrigger value="gateway">{m.gatewayTab}</TabsTrigger>}
    {access.nodeMaintenance && <TabsTrigger value="nodes">{m.nodeTab}</TabsTrigger>}
  </SettingsCategoryList></div>
  <TabsContent value={host} className="health45-body">
   {!state.data && state.loading ? <LoadingPanel label={copy.loadingSettings}/> :
    <div className="health45-maint">
    <aside>{local ? <><h3>{m.operations}</h3><p>{m.preserve}</p></> : <>
     <h3>{labels.operationView.selection}</h3>
     <AdminChoicesContext.Provider value={{ 'f-lora-nodo': options }}>
      <NodeTarget39 value={id} disabled={!options.length} set={(_, value) => setId(value)}/>
     </AdminChoicesContext.Provider></>}{reason && <p role={state.error ? 'alert' : 'status'}>{reason}</p>}
     {state.error && <Action43 icon={RefreshCw} variant="outline" busy={state.loading} onClick={state.refresh}>{copy.actions.tryAgain}</Action43>}
    </aside>
    <div>{(local ? targets.slice(0, 3) : targets.slice(3)).filter(([, , , , , permission]) => access.allowed(permission)).map(([Icon, title, impact, action, command, permission]) => <section className="health45-task" key={command}>
      <div className="health45-icon"><Icon aria-hidden="true"/></div>
      <div><h4>{title}</h4><p>{impact}</p></div>
      <Action43 icon={command === 'reset-counters' ? RotateCcw : RefreshCw} aria-label={action} disabled={disabled} variant="outline" onClick={e => ask(e.currentTarget, action, impact, command, permission)}>{command === 'reset-counters' ? m.resetCounters : m.restart}</Action43>
     </section>)}</div>
   </div>}
  </TabsContent>
 </Tabs>
 <AlertDialog open={!!confirmation} onOpenChange={(open, detail) => { if (!open) {
        if (step === 1)
            detail.cancel();
        else
            close();
    } }}>
  {confirmation && <AlertDialogContent className="health45-confirm" finalFocus={() => target.current}>
   <AlertDialogHeader>
    <AlertDialogTitle tabIndex={-1} ref={heading}>{confirmation.title}</AlertDialogTitle>
    <AlertDialogDescription><strong>{m.target} · {confirmation.destination}</strong></AlertDialogDescription>
   </AlertDialogHeader>
   <div className="health45-impact" aria-live="polite">
    <p style={{ visibility: step === 2 ? 'hidden' : 'visible' }}>{confirmation.impact}</p>
    {step === 2 && <p role="status">{feedback}</p>}
   </div>
   <AlertDialogFooter>
    {step === 2 ? <Action43 onClick={close}>{copy.actions.close}</Action43> : <>
      <Action43 disabled={step === 1} variant="outline" onClick={close}>{copy.actions.cancel}</Action43>
      <Action43 variant="destructive" busy={step === 1} disabled={disabled || destination !== confirmation.destination || !access.allowed(confirmation.permission)} onClick={run}>{confirmation.confirm}</Action43>
    </>}
   </AlertDialogFooter>
  </AlertDialogContent>}
 </AlertDialog>
 </>;
}
export function Health45({ kind, qty, go, onDirty, systemHost, onSystemHost }) {
    if (kind === 'updates') return <Updates45 go={go} onDirty={onDirty}/>;
    return <Card className="health45">
   {kind === 'system' ? <System45 qty={qty} systemHost={systemHost} onSystemHost={onSystemHost}/> : <Maintenance45/>}
 </Card>;
}
