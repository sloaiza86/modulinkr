import { transferCopy as transferCopy42 } from "@/interface/settings/transfer42.catalog.js";
import { Send as SendAction42 } from "lucide-react";
import { Popover, PopoverTrigger, PopoverContent } from "@/interface/controls/components/ui/popover.jsx";
import { UsbIcon, RadioIcon } from "lucide-react";
import { NodeTarget39, NodeIdentity39 } from "@/interface/settings/Nodes39Picker.jsx";
import { operationUuid } from "@/lib/operation-uuid.ts";
import { usesSingular } from "@/lib/locale.ts";
import { ModbusAssistant } from "@/interface/controls/review/modbus-assistant.jsx";
import { applyPreview, draftContext, draftSnapshot } from "@/review/modbus-assistant-model";
import assistantCopy from "@/review/modbus-assistant.catalog";
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeftIcon, ArrowRightIcon, InfoIcon, FileUpIcon, DownloadIcon, CopyIcon } from "lucide-react";

import { liveCopy } from "@/review/live-copy";
import { AdminField, AdminFields, AdminSection, AdminFacts, } from "@/interface/controls/review/admin-primitives.jsx";
import { ModbusReview } from "@/interface/controls/review/settings-modbus.jsx";
import { NodeLocationFields } from "@/interface/controls/review/node-location-fields.jsx";
import { buildNodeExample, importNodeExample, } from "@/review/settings-model";
import { NodeConfigurationSteps } from "@/interface/controls/review/node-configuration-steps.jsx";
import { SettingsCategoryList } from "@/interface/controls/review/settings-category-list.jsx";
import { toast } from "@/interface/context.js";
import { Button } from "@/components/ui/button.tsx";
import fieldsCatalog from "@/review/admin-fields.catalog";
import { FieldDescription, FieldGroup } from "@/components/ui/field.tsx";
import { Input } from "@/components/ui/input.tsx";
import { CodeBlock, CodeBlockContent, CodeBlockHeader, CodeBlockTitle } from "@/interface/controls/components/ui/code-block.jsx";
import { Tabs, TabsTrigger, TabsContent } from "@/interface/controls/components/ui/tabs.jsx";
import { Alert, AlertDescription } from "@/components/ui/alert.tsx";
import { Separator } from "@/components/ui/separator.tsx";
import { mqttIdentityRows } from "@/lib/mqtt-identity.ts";
import { nodeBackupCopy } from '@/lib/node-backup';
import { NodeActivation } from '@/review/node-activation';
import { NodeRadioFields } from '@/review/node-radio-fields';
import operationLabels from '@/locales/node-operations.catalog';
import { JobResult } from '@/interface/settings/NodeOperations.jsx';
import { activationTarget, nodeOperationStatus } from '@/lib/node-activation';
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import messages from '@/locales/interface.catalog';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from "@/interface/controls/components/ui/dialog.jsx";
const shared = [
    "f-region",
    "f-freq",
    "f-sf",
    "f-netid",
    "f-bw",
    "f-ttl",
    "f-sec",
    "f-seckey",
];
function NodeDeviceAssistant({ contextKey, values, draft, draftId, device, onClose, onUpdate }) {
    const assistantDraft = useMemo(() => ({
        ...draft,
        devices: draft.devices.some(entry => entry.key === device.key)
            ? draft.devices.map(entry => entry.key === device.key ? device : entry)
            : [...draft.devices, device],
    }), [draft, device]);
    const snapshot = useMemo(() => draftSnapshot(values, assistantDraft).identity, [values, assistantDraft]);
    const contextRevision = useMemo(() => ({ snapshot, id: operationUuid() }), [snapshot]);
    const context = useMemo(() => draftContext(draftId, device.key, contextRevision.id, values, assistantDraft), [draftId, device.key, contextRevision, values, assistantDraft]);
    return <ModbusAssistant context={context} deviceName={String(device.values["device-name"])} nodeName={String(values["f-name"] || values["f-id"] || "")} originButton={null} storageKey={'modulinkr.ai.session.' + contextKey + '.' + device.key} onClose={onClose} onApply={(preview, descriptions) => {
            const result = applyPreview(assistantDraft, values, contextRevision.snapshot, draftId, device.key, contextRevision.id, preview, descriptions);
            const updated = result?.devices.find(entry => entry.key === device.key);
            if (!updated)
                return false;
            const count = preview.additions.length;
            onUpdate(updated, usesSingular(count) ? assistantCopy.oneAdded : assistantCopy.draftSaved.replace('{count}', String(count)));
            return true;
        }}/>;
}
export function NodeEditorReview({ review52, transfer, choices, registry, resetTarget, nodeRadio, fixedTask, contextKey, task, onTaskChange, step, onStepChange: setStep, onTargetChange, values, canRead = true, usbSelected = false, nodeBackup, confirmBackup, recovery, retryRecovery, mqttIdentity, network, onNetwork, identify, resolveRead, identityWarning, set, save, validate, notice, onDirty, draft, setDraft, }) {
    const copy = liveCopy;
    const [configuredChoice, setConfiguredChoice] = useState(false);
    const [readTarget, setReadTarget] = useState(null);
    const readRequest = useRef(0);
    const { devices, base } = draft;
    const source = values["f-fuente"];
    const target = `${task}:${source}:${source === "lora" ? values["f-lora-nodo"] : "usb"}`;
    const editorReady = (source === 'lora'
        ? readTarget === target || Object.keys((base.node ?? {})).length > 0
        : usbSelected && (readTarget === target || task === 'edit' && Object.keys((base.node ?? {})).length > 0));
    const readConfiguration = async (pendingId, originalRead) => {
        const request = ++readRequest.current;
        if (pendingId == null)
            setReadTarget(null);
        if (!identify) {
            notice(copy.node.imported);
            return;
        }
        const completed = await identify(true, task === "new", pendingId, originalRead);
        if (completed && request === readRequest.current) {
            setReadTarget(pendingId == null ? target : task + ":" + source + ":" + pendingId);
            if (task === "new") {
                if (completed.configured)
                    setConfiguredChoice(true);
                else {
                    resolveRead?.(false);
                    setStep(0);
                }
            }
        }
    };
    useEffect(() => { if (task === "new" && source !== "local")
        set("f-fuente", "local"); }, [task, source, set]);
    const setBase = (base) => setDraft((previous) => ({ ...previous, base }));
    const setDevices = (update) => {
        setDraft((previous) => ({
            ...previous,
            devices: typeof update === "function" ? update(previous.devices) : update,
        }));
        onDirty();
    };
    const backupNodeId = Number(source === 'lora' ? values["f-lora-nodo"] : values["f-id"]);
    const backup = nodeBackup?.value?.nodeId === backupNodeId ? nodeBackup.value : null;
    const backupState = backup?.state;
    const resumeReplacement = Boolean(backup?.replacementOperationId) &&
        (backupState === 'waitingForNetwork' || backupState === 'waitingForUsb');
    const connectedBackup = usbSelected && source !== 'lora' && !identityWarning;
    const backupCanRestore = backupState === 'different' || backupState === 'replacementReady';
    const backupAction = resumeReplacement ? 'resume' : 'restore';
    const networkRead = source === 'lora';
    const showBackup = !networkRead && backupState && !['match', 'device_mismatch', 'partial'].includes(backupState);
    const confirmReplacement = connectedBackup && backupState === 'replacementReady' && !!backup?.revision?.credentials_complete;
    const restoreBackup = async () => {
        const restored = await nodeBackup?.[backupAction]();
        if (!restored)
            return;
        const result = importNodeExample(restored);
        Object.entries(result.values).forEach(([key, value]) => {
            if (key !== 'f-fuente' && key !== 'f-lora-nodo')
                set(key, value);
        });
        setDraft({ devices: result.devices, base: result.base });
        onDirty();
    };
    const file = useRef(null);
    const config = useMemo(() => buildNodeExample(values, devices, base), [values, devices, base]);
    const json = JSON.stringify(config, null, 2);
    const fs = (names, readonly = []) => (<AdminFields names={names} values={values} set={set} disabled={readonly}/>);
    const move = (next) => {
        if (task === "new" && next > step && !validate())
            return;
        if (task === "new" && next > step &&
            step === 0 &&
            (!String(values["f-name"]).trim() ||
                Number(values["f-id"]) < 1 ||
                Number(values["f-id"]) > 254)) {
            notice(copy.node.validation);
            return;
        }
        setStep(next);
        notice("");
    };
    const download = () => {
        const link = document.createElement("a");
        link.href = URL.createObjectURL(new Blob([json], { type: "application/json" }));
        link.download = `nodo-${values["f-id"]}.json`;
        link.click();
        toast.add({ type: "success", title: copy.node.downloadStarted, timeout: 6000 });
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    };
    const importFile = async (event) => {
        const chosen = event.target.files?.[0];
        event.target.value = "";
        if (!chosen)
            return;
        if (chosen.size > 1048576) {
            notice(copy.node.jsonLimit);
            return;
        }
        try {
            const result = importNodeExample(JSON.parse(await chosen.text()));
            Object.entries(result.values).forEach(([key, value]) => { if (key !== "f-fuente" && key !== "f-lora-nodo")
                set(key, value); });
            setDevices(result.devices);
            setBase(result.base);
            notice("");
            toast.add({ type: "success", title: copy.node.jsonImported, timeout: 6000 });
        }
        catch {
            notice(copy.node.invalidJson);
        }
    };
    const [selecting41, setSelecting41] = useState(false);
    const [pendingTarget42, setPendingTarget42] = useState(null);
    const selectedNode42 = pendingTarget42 ?? String(values["f-lora-nodo"] ?? "");
    const retired = selectedNode42.startsWith('inactive:');
    const activation = registry && !registry.error && registry.data
        ? activationTarget(choices, registry.data, selectedNode42) : null;
    const draftId = useMemo(() => {
        const storage = 'modulinkr.ai.draft.' + contextKey;
        const id = sessionStorage.getItem(storage) || operationUuid();
        sessionStorage.setItem(storage, id);
        return id;
    }, [contextKey]);
    return (<Tabs value={task} onValueChange={value => { if (value)
        onTaskChange(String(value)); }} className="review-node-editor min-w-0 gap-6">
      <Dialog open={configuredChoice} onOpenChange={setConfiguredChoice}><DialogContent><DialogHeader className="existingNode52"><DialogTitle>{copy.node.existingTitle}</DialogTitle><DialogDescription>{copy.node.existingDetail}</DialogDescription></DialogHeader><DialogFooter><Button variant="outline" onClick={() => { resolveRead?.(false); setConfiguredChoice(false); setStep(0); }}>{copy.node.configureNew}</Button><Button onClick={() => { resolveRead?.(true); setReadTarget("edit:local:usb"); setConfiguredChoice(false); setStep(0); }}>{copy.node.editExisting}</Button></DialogFooter></DialogContent></Dialog>
      <div className="node-heading41">
        <SettingsCategoryList aria-label={copy.node.taskLabel}>
        {copy.node.tasks.map((label, i) => <TabsTrigger key={label} disabled={!!(fixedTask || transfer) && task !== (i ? "edit" : "new")} value={i ? "edit" : "new"}>{label}</TabsTrigger>)}
      </SettingsCategoryList>
        
      </div>
      <TabsContent value={task} className="flex min-w-0 flex-col gap-6">
      <FieldGroup className="node-alerts41">
        {identityWarning && <Alert><InfoIcon /><AlertDescription>
          {identityWarning.detail}
          {identityWarning.action && <Button variant="outline" size="sm" className="mt-2 self-start" onClick={identityWarning.onResolve}>{identityWarning.action}</Button>}
        </AlertDescription></Alert>}
        {confirmReplacement && nodeRadio && <NodeRadioFields check={nodeRadio} disabled={nodeBackup?.busy}/>}
        {showBackup && <Alert>
          <InfoIcon />
          <AlertDescription>
            {backupState === 'usbPending' ? operationLabels.usbPending : backupState === 'waitingForNetwork' ? copy.configurationWrite.confirming : nodeBackupCopy[backupState]}
            {connectedBackup && backupCanRestore && !backup?.revision?.credentials_complete &&
                <p>{nodeBackupCopy.incomplete}</p>}
            {connectedBackup && (resumeReplacement || (backupCanRestore || backupState === 'missing') &&
                (backup?.canSave || backup?.revision?.credentials_complete)) &&
                <div className="text-foreground mt-2 flex flex-wrap gap-2">
                {backup?.canSave && <Button variant="outline" size="sm" disabled={nodeBackup?.busy} onClick={() => confirmBackup('save', nodeBackup.save)}>{nodeBackupCopy.save}</Button>}
                {(resumeReplacement || backup?.revision?.credentials_complete) && <Button variant="outline" size="sm" disabled={nodeBackup?.busy} onClick={() => confirmBackup(backupAction, restoreBackup)}>{nodeBackupCopy[backupAction]}</Button>}
              </div>}
          </AlertDescription>
        </Alert>}
        {recovery && <NodeRecoveryAlert recovery={recovery} retryRecovery={retryRecovery}/>}
        {network && (!network.valid || network.differences.length > 0) && <Alert><InfoIcon /><AlertDescription>{network.valid ? <>{liveCopy.networkMismatch}: {network.differences.join(", ")}.<Button variant="outline" size="sm" className="mt-2 self-start" onClick={network.adopt}>{liveCopy.networkAdopt}</Button></> : liveCopy.networkUnknown}</AlertDescription></Alert>}
      </FieldGroup>
      <Separator />
      <div key={contextKey} className="node-layout39"><div className="node-index39"><NodeIdentity39 values={values}/>
      <NodeConfigurationSteps current={step} onSelect={task === "edit" && editorReady ? move : undefined}/></div><div className="node-form39" data-stage={step}><header className="node-head44"><h3>{copy.node.identity}</h3><div className="node-origin41">
          {task === "edit" && <AdminField name="f-fuente" values={values} set={onTargetChange} disabled={!!transfer}/>}
          {task === "edit" && source === "lora" ?
            <Popover open={selecting41} onOpenChange={open => { if (open)
                setPendingTarget42(null); setSelecting41(open); }} onOpenChangeComplete={open => { if (!open)
                setPendingTarget42(null); }}>
            <PopoverTrigger disabled={!!transfer} render={<Button type="button" className="node-open41"/>}>
              <RadioIcon data-icon="inline-start"/>{copy.node.editTarget}
            </PopoverTrigger>
            <PopoverContent className="node-picker41" data-network39="" align="end" aria-label={copy.node.editTarget}>
              <NodeTarget39 value={selectedNode42} disabled={false} set={(_, value) => setPendingTarget42(value)}/>
              <NodeSelectionActions key={selectedNode42} origin={retired ? 0 : Number(selectedNode42)}
                activation={activation} canRead={canRead} retired={retired}
                onActivation={() => { setSelecting41(false); resetTarget(); }}
                onRead={id => { setSelecting41(false); void readConfiguration(selectedNode42, id); }}/>
              {registry?.error && <p role="alert" className="text-muted-foreground text-sm">{nodeBackupCopy.activation.unavailable}</p>}
            </PopoverContent>
           </Popover> :
            <Button type="button" className="node-open41" disabled={!canRead} onClick={() => void readConfiguration()}><UsbIcon data-icon="inline-start"/>{task === "edit" ? copy.node.openConfiguration : copy.node.identifyRead}</Button>}
        </div></header>
      {transfer}
      <fieldset disabled={!editorReady} className="contents">
      {step === 0 && (<>
          <AdminSection title="">
            {fs(["f-id", "f-type", "f-name", "f-desc"], source === "lora" || (fixedTask && task === "edit") ? ["f-id"] : [])}
        <FieldGroup className="grid grid-cols-1 items-end gap-5 sm:grid-cols-2">
              <div className="flex min-h-9 items-center"><AdminField name="f-class-enabled" values={values} set={set} disabled={!editorReady}/></div>
              <div className="min-w-0"><AdminField name="f-class" values={values} set={set} disabled={!values["f-class-enabled"]}/></div>
            </FieldGroup>
        </AdminSection>
        </>)}
      {step === 1 && (<>
          <AdminSection title={copy.node.shared}>
            <Alert>
              <InfoIcon />
              <AlertDescription>{copy.node.sharedHelp} <Button nativeButton={false} variant="link" className="h-auto self-start p-0" render={<a href="/?screen=settings&section=mesh" onClick={event => { event.preventDefault(); onNetwork(); }}/>}>{copy.node.sharedNetwork}</Button>.
                {networkRead && <> {nodeBackupCopy.changeKey.replace('{action}', copy.mesh.schedule)}</>}
              </AlertDescription>
            </Alert>
            <AdminFields names={shared.slice(0, 6)} values={values} set={set} disabled={shared}/>
            <FieldGroup className="grid grid-cols-1 items-end gap-5 sm:grid-cols-2">
              <FieldGroup className="min-h-8 justify-center">
                <AdminField name="f-sec" values={values} set={set} disabled/>
              </FieldGroup>
              <AdminField name="f-seckey" values={values} set={set} disabled
                placeholder={networkRead && values["f-sec"] ? fieldsCatalog.fields["r-seckey"].placeholder : undefined}/>
            </FieldGroup>
            {values["f-type"] === "super_node" && <AdminSection title={copy.node.mqttShared}>
              {fs(['f-mbroker', 'f-mport'], ['f-mbroker', 'f-mport'])}
              <AdminFacts rows={mqttIdentityRows(mqttIdentity ?? { state: 'missing' }, false)}/>
            </AdminSection>}
          </AdminSection>
          <Separator className="node-rule40"/><AdminSection title={copy.node.lora}>
            {fs(["f-txpow", "f-interval", "f-ack"])}
        {fs(["f-acktimeout", "f-retries"])}
        </AdminSection>
          <Separator className="node-rule40"/><AdminSection title={copy.node.mesh}>
            {fs([
                "f-relay",
                "f-beacon",
                "f-minrssi",
                "f-hyst",
                "f-missed",
                "f-snwait",
                "f-gatewaywait",
            ])}
        </AdminSection>
          {values["f-type"] === "super_node" && (<><Separator className="node-rule40"/><AdminSection title={copy.node.cellular}>
              {fs(["f-apn"])}
              {networkRead ? <>
                <FieldGroup className="grid grid-cols-1 items-start gap-5 sm:grid-cols-2">
                  <AdminField name="f-apnuser" values={values} set={set} describedBy="apn-credentials-help"/>
                  <AdminField name="f-apnpass" values={values} set={set} description={false} describedBy="apn-credentials-help"/>
                  <FieldDescription id="apn-credentials-help" className="col-span-full">{nodeBackupCopy.apnCredentials}</FieldDescription>
                </FieldGroup>
                {fs(["f-mdebug", "f-nbrelay", "f-relayqueue"])}
              </> : fs(["f-apnuser", "f-apnpass", "f-mdebug", "f-nbrelay", "f-relayqueue"])}
            </AdminSection></>)}
        </>)}
      {step === 2 && (<>
          <AdminSection title={copy.node.bus}>
            {fs(["f-baud", "f-parity", "f-stopbits", "f-mbdebug"])}
          </AdminSection>
          <Separator className="node-rule40"/><ModbusReview devices={devices} setDevices={setDevices} renderAssistant={(device, { onClose, onUpdate }) => <NodeDeviceAssistant contextKey={contextKey} values={values} draft={draft} draftId={draftId} device={device} onClose={onClose} onUpdate={onUpdate}/>}/>
          <Separator className="node-rule40"/><NodeLocationFields values={values} set={set} devices={devices}/>
        </>)}
      {step === 3 && (<AdminSection title="">
          {review52}<AdminFacts rows={[
                [
                    copy.node.target,
                    `${String(values["f-name"])} · ${String(values["f-id"])}`,
                ],
                [
                    copy.node.source,
                    task !== "new" && values["f-fuente"] === "lora" ? operationLabels.network : copy.node.sourceUsb,
                ],
                [copy.node.devices, String(devices.length)],
            ]}/>
          <CodeBlock size="sm">
            <CodeBlockHeader><CodeBlockTitle id="node-json-label">{copy.node.preview}</CodeBlockTitle></CodeBlockHeader>
            <CodeBlockContent id="node-json" aria-labelledby="node-json-label" wrap className="max-h-96">{json}</CodeBlockContent>
          </CodeBlock>
          <div className="node-json-actions41 flex flex-wrap gap-2">
            <Button variant="outline" onClick={() => file.current?.click()}>
              <FileUpIcon data-icon="inline-start"/>
              {copy.node.importFile}
            </Button>
            <Button variant="outline" onClick={download}>
              <DownloadIcon data-icon="inline-start"/>
              {copy.node.export}
            </Button>
            <Button variant="outline" onClick={async () => {
                try {
                    await navigator.clipboard.writeText(json);
                    notice("");
                    toast.add({ type: "success", title: copy.node.copied, timeout: 6000 });
                }
                catch {
                    notice(copy.node.invalidJson);
                }
            }}>
              <CopyIcon data-icon="inline-start"/>
              {copy.node.copy}
            </Button>
            <Input ref={file} type="file" accept=".json,application/json" aria-label={copy.node.importFile} hidden onChange={importFile}/>
          </div>

        </AdminSection>)}
      {step === 3 && source !== 'lora' && nodeRadio && !confirmReplacement &&
        <NodeRadioFields check={nodeRadio} disabled={nodeBackup?.busy}/>}
      <div className="node-footer39">
        <Button variant="outline" disabled={step === 0} onClick={() => move(step - 1)}>
          <ArrowLeftIcon data-icon="inline-start"/>
          {copy.actions.back}
        </Button>
        {step < 3 && (<Button onClick={() => move(step + 1)}>
            {copy.actions.next}
            <ArrowRightIcon data-icon="inline-end"/>
          </Button>)}
        {step === 3 && save && <Button disabled={network && (!network.valid || network.differences.length > 0)} onClick={save}><SendAction42 data-icon="inline-start" aria-hidden="true"/>{transferCopy42.send}</Button>}
      </div>
      </fieldset></div></div>
      </TabsContent>
    </Tabs>);
}

function NodeSelectionActions({ origin, retired, canRead, activation, onRead, onActivation }) {
    const selected = Number.isInteger(origin) && origin > 0 && origin < 255;
    const status = useGatewayResource(selected ? '/api/config/lora/ultima?origin=' + origin : null, 2500);
    const operation = nodeOperationStatus(origin, status.error ? null : status.data);
    const blocked = selected && operation.blocked;
    const label = status.loading ? 'checking' : operation.key;
    return <>
      {selected && status.data?.envio?.outcome && <JobResult job={status.data.envio} read={false}/>}
      {selected && status.data?.lectura?.outcome && <JobResult job={status.data.lectura} read={true} onOpen={onRead} enabled={canRead}/>}
      {selected && !status.data?.envio?.outcome && !status.data?.lectura?.outcome && <p role="status" className="text-sm text-muted-foreground">{messages.nodeOperation[label]}</p>}
      <div className="flex flex-wrap items-center justify-end gap-2">
        {activation && <NodeActivation target={activation} disabled={blocked} onChange={onActivation}/>}
        {!retired && <Button type="button" disabled={!canRead || !selected || blocked} onClick={() => onRead()}>
          <RadioIcon aria-hidden="true" data-icon="inline-start"/>{liveCopy.node.openConfiguration}
        </Button>}
      </div>
    </>;
}

function NodeRecoveryAlert({ recovery, retryRecovery }) {
    return <Alert role={recovery.state === 'retry' ? 'alert' : 'status'}>
      <InfoIcon />
      <AlertDescription className="flex flex-col items-start">
        <span>{nodeBackupCopy.recovery[recovery.state]}</span>
        {recovery.state === 'retry' && <Button variant="outline" size="sm" className="mt-2 self-start"
          disabled={!retryRecovery} onClick={() => void retryRecovery?.()}>{nodeBackupCopy.activation.resume}</Button>}
      </AlertDescription>
    </Alert>;
}
