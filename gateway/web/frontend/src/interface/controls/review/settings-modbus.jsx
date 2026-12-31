import { Save as SaveIcon41 } from "lucide-react";
import { NumberInput as ReviewNumber40 } from "@/interface/controls/components/vibra/number-input.jsx";
import { usesSingular } from "@/lib/locale.ts";
import { validUnitLabel } from "@/lib/catalog-presentation.ts";
import { useRef, useState } from "react";
import { CircuitBoardIcon, ArrowDownToLineIcon, ArrowUpFromLineIcon, PlusIcon, PencilIcon, Trash2Icon } from "lucide-react";
import { LirkiMark } from "@/interface/controls/components/lirki-mark.jsx";
import copy from "@/review/admin-copy.catalog";
import catalog from "@/review/admin-fields.catalog";
import { AdminField, AdminFields, AdminSection, } from "@/interface/controls/review/admin-primitives.jsx";
import { createDevice, createOperation } from "@/review/settings-model";
import { ReviewValidationContext } from "@/review/review-validation-context.ts";
import { toast } from "@/interface/context.js";
import { Button } from "@/components/ui/button.tsx";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/interface/controls/components/ui/dialog.jsx";
import { Item, ItemMedia, ItemActions, ItemContent, ItemDescription, ItemGroup, ItemTitle } from "@/components/ui/item.tsx";
import { Tabs, TabsContent, TabsTrigger } from "@/interface/controls/components/ui/tabs.jsx";
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field.tsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { ControlDescription } from "@/interface/controls/components/network/control-description.jsx";
import { Input } from "@/components/ui/input.tsx";
import { Textarea } from "@/components/ui/textarea.tsx";
import { Select, SelectTrigger, SelectValue, SelectContent, SelectGroup, SelectItem, } from "@/interface/controls/components/ui/select.jsx";
import { ReviewTable } from "@/interface/controls/review/review-table.jsx";
import { SettingsTabsList } from "@/interface/controls/review/settings-category-list.jsx";
import { Empty, EmptyMedia, EmptyHeader, EmptyTitle } from "@/components/ui/empty.tsx";
const deviceLabels40 = {
    identity: "Identificación",
    transfer: "Comunicación Modbus",
    register: "Registro Modbus",
    noReads: "No hay lecturas configuradas",
    noWrites: "No hay escrituras configuradas",
    functionCode: "Función",
};
const functionCodes40 = {
    read_coils: "01", read_discrete_inputs: "02", read_holding_registers: "03", read_input_registers: "04",
    write_single_coil: "05", write_single_register: "06", write_multiple_coils: "0F", write_multiple_registers: "10"
};
const readKeys = [
    "read_discrete_inputs",
    "read_coils",
    "read_input_registers",
    "read_holding_registers",
];
const writeKeys = ["coils", "holding_registers"];
export function ModbusReview({ devices, setDevices, renderAssistant, inline = false, onEditing, }) {
    const [device, setDevice] = useState(null);
    const [row, setRowState] = useState(null);
    const [tab, setTab] = useState("general");
    const [linkEnabled, setLinkEnabled] = useState(false);
    const [assistantOpen, setAssistantOpen] = useState(false);
    const [assistantResult, setAssistantResult] = useState("");
    const [returningFromAssistant, setReturningFromAssistant] = useState(false);
    const dialogTrigger = useRef(null);
    const dialogTitle = useRef(null);
    const dialogBody = useRef(null);
    const assistantTrigger = useRef(null);
    const returnPoint = useRef({ id: "", scroll: 0 });
    const openDevice = (next, event) => {
        dialogTrigger.current = event.currentTarget;
        setReturningFromAssistant(false);
        onEditing?.(true);
        setDevice(structuredClone(next));
        setTab("general");
        setAssistantResult("");
    };
    const closeDevice = () => {
        setDevice(null);
        setRowState(null);
        onEditing?.(false);
    };
    const saveDevice = () => {
        if (!device)
            return;
        setDevices(devices.some(item => item.key === device.key)
            ? devices.map(item => item.key === device.key ? device : item)
            : [...devices, device]);
        closeDevice();
    };
    const openOperation = (operation, event) => {
        returnPoint.current = { id: event.currentTarget.id, scroll: dialogBody.current?.scrollTop ?? 0 };
        setLinkEnabled(operation.readIds.length > 0);
        setRowState(structuredClone(operation));
        requestAnimationFrame(() => {
            dialogTitle.current?.focus({ preventScroll: true });
            if (dialogBody.current)
                dialogBody.current.scrollTop = 0;
        });
    };
    const returnTarget = () => {
        const target = document.getElementById(returnPoint.current.id);
        if (target?.getClientRects().length)
            return target;
        const alternate = returnPoint.current.id.replace(/-(table|list)$/, (_, view) => view === "table" ? "-list" : "-table");
        return document.getElementById(alternate);
    };
    const closeOperation = () => {
        setRowState(null);
        requestAnimationFrame(() => {
            returnTarget()?.focus({ preventScroll: true });
            if (dialogBody.current)
                dialogBody.current.scrollTop = returnPoint.current.scroll;
        });
    };
    const setRowValue = (key, value) => setRowState((old) => old
        ? {
            ...old,
            values: {
                ...old.values,
                [key]: value,
                ...(key === "operation-type"
                    ? {
                        "operation-count": ["uint32", "int32", "float32"].includes(String(value))
                            ? "2"
                            : "1",
                    }
                    : {}),
            },
        }
        : null);
    const bits = !!row &&
        ["read_discrete_inputs", "read_coils", "coils"].includes(row.family);
    const otherDevices = devices.filter(candidate => candidate.key !== device?.key);
    const readIdInUse = row?.kind === "read" && (device ? [...otherDevices, device] : otherDevices).some(candidate => candidate.operations.some(operation => operation.kind === "read" && operation.key !== row.key &&
        String(operation.values["operation-id"]) === String(row.values["operation-id"])));
    const operationTitle = row ? device?.operations.some(operation => operation.key === row.key) ? (row.kind === "read" ? copy.node.editRead : copy.node.editWrite) : (row.kind === "read" ? copy.node.addRead : copy.node.addWrite) : "";
    function setRowStateOption(index, value) {
        setRowState((old) => old
            ? {
                ...old,
                options: old.options.map((o, i) => (i === index ? value : o)),
            }
            : null);
    }
    function setRowStateOptions(options) {
        setRowState((old) => (old ? { ...old, options } : null));
    }
    function setRowStateReads(readIds) {
        setRowState((old) => (old ? { ...old, readIds } : null));
    }
    const operationEditor = device && row ? (<FieldGroup className="device40-operation">
      <AdminSection title={copy.node.operation}>
        <ReviewValidationContext.Provider value={readIdInUse ? { "operation-id": copy.node.readIdInUse } : {}}>
          <AdminFields names={["operation-name", "operation-id"]} values={row.values} set={setRowValue}/>
        </ReviewValidationContext.Provider>
        {row.kind === "read" && row.documentedDescription && <Field>
          <FieldLabel htmlFor="documented-read-description">{catalog.fields["operation-description"].label}</FieldLabel>
          <Textarea id="documented-read-description" readOnly value={row.documentedDescription}/>
        </Field>}
      </AdminSection>
      <AdminSection title={deviceLabels40.register}>
       <div className="device40-register" data-bits={bits}>
        <Field>
          <FieldLabel htmlFor="operation-family">{copy.node.family}</FieldLabel>
          <Select value={row.family} onValueChange={(v) => {
            if (v)
                setRowState({
                    ...row,
                    family: String(v),
                    values: {
                        ...row.values,
                        "operation-function": v === "coils"
                            ? "write_single_coil"
                            : "write_single_register",
                    },
                });
        }} items={(row.kind === "read" ? readKeys : writeKeys).map((value, i) => ({
            value,
            label: (row.kind === "read"
                ? copy.node.readFamilies
                : copy.node.writeFamilies)[i],
        }))}>
            <SelectTrigger id="operation-family" className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {(row.kind === "read" ? readKeys : writeKeys).map((key, i) => (<SelectItem key={key} value={key}>
                    {(row.kind === "read"
                ? copy.node.readFamilies
                : copy.node.writeFamilies)[i]}
                  </SelectItem>))}
              </SelectGroup>
            </SelectContent>
          </Select>
        </Field>

        <AdminField name="operation-address" values={row.values} set={setRowValue}/>
        <AdminField name="operation-count" values={row.values} set={setRowValue}/>
        {!bits && <AdminField name="operation-type" values={row.values} set={setRowValue}/>}
        <AdminField name="operation-unit" values={row.values} set={setRowValue}/>
        {row.kind === "write" && (<AdminField name="operation-function" values={row.values} set={setRowValue} options={catalog.fields["operation-function"].options.filter(option => bits
                ? option.value === "write_single_coil" || option.value === "write_multiple_coils"
                : option.value === "write_single_register" || option.value === "write_multiple_registers")}/>)}

       </div>
      </AdminSection>
        {!bits && (<AdminSection title={copy.node.conversion}>
            <AdminFields names={[
                ...(["uint32", "int32", "float32"].includes(String(row.values["operation-type"]))
                    ? ["operation-order"]
                    : []),
                "operation-scale",
                "operation-offset",
            ]} values={row.values} set={setRowValue}/>
          </AdminSection>)}
        {row.kind === "write" && (<AdminSection title="">
            <FieldGroup>
              <Field orientation="horizontal">
                <Checkbox id="operation-custom" checked={Boolean(row.values["operation-custom"])} onCheckedChange={(v) => setRowValue("operation-custom", v)}/>
                <div className="flex items-center gap-1"><FieldLabel htmlFor="operation-custom">
                  {copy.node.presentation}
                </FieldLabel>
                <ControlDescription label={copy.node.presentation} description={copy.node.presentationHelp} size="icon-sm"/></div>
              </Field>
              <fieldset disabled={!row.values["operation-custom"]} className="device40-presentation">
                  <AdminField name="operation-description" values={row.values} set={setRowValue}/>
                  <AdminField name="operation-kind" values={row.values} set={setRowValue} options={catalog.fields["operation-kind"].options.filter((option) => bits
                ? ["auto", "switch"].includes(option.value)
                : option.value !== "switch")}/>
                  <AdminFields names={[
                "operation-location",
                "operation-confirm",
                ...(!bits
                    ? ["operation-min", "operation-max", "operation-step"]
                    : []),
                ...(row.values["operation-kind"] === "action"
                    ? ["operation-value"]
                    : []),
            ]} values={row.values} set={setRowValue}/>
                  {row.values["operation-kind"] === "select" && (<FieldGroup>
                      {row.options.map((o, i) => (<FieldGroup key={i} className="device40-option">
                          <Field>
                            <FieldLabel htmlFor={`option-label-${i}`}>
                              {copy.node.options}
                            </FieldLabel>
                            <Input id={`option-label-${i}`} value={o.label} onChange={(e) => setRowStateOption(i, {
                        ...o,
                        label: e.target.value,
                    })}/>
                          </Field>
                          <Field>
                            <FieldLabel htmlFor={`option-value-${i}`}>
                              {copy.quarantine.value}
                            </FieldLabel>
                            <ReviewNumber40 id={"option-value-" + i} value={String(o.value)} onValueChange={next => setRowStateOption(i, { ...o, value: Number(next) })}/>
                          </Field>
                          <Button variant="ghost" className="self-end" onClick={() => setRowStateOptions(row.options.filter((_, at) => at !== i))}>
                            <Trash2Icon data-icon="inline-start"/>{copy.actions.remove}
                          </Button>
                        </FieldGroup>))}
                      <Button variant="outline" className="self-start" disabled={row.options.length >= 8} onClick={() => setRowStateOptions([
                    ...row.options,
                    { label: "", value: 0 },
                ])}>
                        <PlusIcon data-icon="inline-start"/>
                        {copy.node.addOption}
                      </Button>
                    </FieldGroup>)}
                  {bits && (<AdminField name="coil-labels" values={row.values} set={setRowValue}/>)}
              </fieldset>
                  <FieldGroup>
                    <Field orientation="horizontal">
                      <Checkbox id="operation-link-result" disabled={!row.values["operation-custom"]} checked={linkEnabled} onCheckedChange={(checked) => {
                setLinkEnabled(checked === true);
                if (checked && !row.readIds.length)
                    setRowStateReads(Array.from({ length: bits ? Number(row.values["operation-count"] || 1) : 1 }, () => ""));
            }}/>
                      <div className="flex items-center gap-1"><FieldLabel htmlFor="operation-link-result">
                        {copy.node.linkRead}
                      </FieldLabel>
                      <ControlDescription label={copy.node.linkRead} description={copy.node.linkReadHelp} size="icon-sm"/></div>
                    </Field>
                    {(row.readIds.length ? row.readIds : Array.from({ length: bits ? Number(row.values["operation-count"] || 1) : 1 }, () => "")).map((value, index) => (<Field key={index}>
                        <FieldLabel htmlFor={`operation-result-${index}`}>
                          {copy.node.result}
                          {bits ? ` ${index + 1}` : ""}
                        </FieldLabel>
                        <Select disabled={!linkEnabled || !row.values["operation-custom"]} value={value} onValueChange={(selected) => setRowStateReads(row.readIds.map((current, at) => at === index ? String(selected ?? "") : current))} items={device.operations
                    .filter((operation) => operation.kind === "read")
                    .map((operation) => ({
                    value: String(operation.values["operation-id"]),
                    label: String(operation.values["operation-name"]),
                }))}>
                          <SelectTrigger id={`operation-result-${index}`} className="w-full">
                            <SelectValue placeholder={copy.node.result}/>
                          </SelectTrigger>
                          <SelectContent>
                            <SelectGroup>
                              {device.operations
                    .filter((operation) => operation.kind === "read")
                    .map((operation) => (<SelectItem key={operation.key} value={String(operation.values["operation-id"])}>
                                    {String(operation.values["operation-name"])}
                                  </SelectItem>))}
                            </SelectGroup>
                          </SelectContent>
                        </Select>
                      </Field>))}
                  </FieldGroup>
            </FieldGroup>
          </AdminSection>)}
    </FieldGroup>) : null;
    const saveOperation = () => {
        if (!row || !device)
            return;
        const saved = { ...row, readIds: linkEnabled ? row.readIds : [] };
        setDevice({
            ...device,
            operations: device.operations.some(operation => operation.key === row.key)
                ? device.operations.map(operation => operation.key === row.key ? saved : operation)
                : [...device.operations, saved],
        });
        toast.add({ type: "success", title: row.kind === "write" ? copy.node.writeSaved : copy.node.readSaved, timeout: 6000 });
        closeOperation();
    };
    const deviceGeneral = (device) => {
        const fields = (names) => <AdminFields idPrefix={"admin-" + device.key + "-"} names={names} values={device.values} set={(key, value) => setDevice({ ...device, values: { ...device.values, [key]: value } })}/>;
        return <FieldGroup className="device40-general">
      <AdminSection title={deviceLabels40.identity}>
        {fields(["device-name", "device-address", "device-description"])}
      </AdminSection>
      <AdminSection title={deviceLabels40.transfer}>
        {fields(["device-read-mode", "device-pause"])}
      </AdminSection>
    </FieldGroup>;
    };
    const operationList = (device, kind) => {
        const operations = device.operations.filter(operation => operation.kind === kind);
        const title = kind === "read" ? copy.node.reads : copy.node.writes;
        return (<FieldGroup className="device40-list">
            <div className="device40-toolbar">
              <h3>{kind === "read" ? (usesSingular(operations.length) ? copy.node.deviceReadCountOne : copy.node.deviceReadCountMany).replace("{count}", String(operations.length)) :
                (usesSingular(operations.length) ? copy.node.deviceWriteCountOne : copy.node.deviceWriteCountMany).replace("{count}", String(operations.length))}</h3>
              <Button id={`device-${device.key}-add-${kind}`} variant="outline" size="sm" onClick={event => openOperation(createOperation(kind), event)}>
                <PlusIcon data-icon="inline-start"/>
                {kind === "read" ? copy.node.addRead : copy.node.addWrite}
              </Button>
            </div>
            {operations.length ? (<ReviewTable fixedLayout label={title} rows={operations} rowKey={(o) => o.key} columns={[
                    {
                        key: "name",
                        label: copy.node.operation,
                        primary: true,
                        render: (o) => String(o.values["operation-name"]),
                    },
                    {
                        key: "family",
                        className: "w-[35%]",
                        label: copy.node.family,
                        render: (o) => kind === "read"
                            ? copy.node.readFamilies[readKeys.indexOf(o.family)]
                            : copy.node.writeFamilies[writeKeys.indexOf(o.family)],
                    },
                    {
                        key: "edit",
                        className: "w-24 text-right",
                        label: copy.actions.edit,
                        action: true,
                        render: (o, _index, view) => (<Button variant="outline" size="sm" id={`operation-${o.key}-edit-${view}`} onClick={event => openOperation(o, event)}>
                        <PencilIcon data-icon="inline-start"/>{copy.actions.edit}
                      </Button>),
                    },
                    {
                        key: "remove",
                        className: "w-28 text-right",
                        label: copy.actions.remove,
                        action: true,
                        render: (o) => (<Button variant="outline" size="sm" onClick={() => setDevice({
                                ...device,
                                operations: device.operations.filter((op) => op.key !== o.key),
                            })}>
                        <Trash2Icon data-icon="inline-start"/>{copy.actions.remove}
                      </Button>),
                    },
                ]}/>) : (<Empty className="device40-empty"><EmptyHeader>
                <EmptyMedia variant="icon">{kind === "read" ? <ArrowDownToLineIcon /> : <ArrowUpFromLineIcon />}</EmptyMedia>
                <EmptyTitle>{kind === "read" ? deviceLabels40.noReads : deviceLabels40.noWrites}</EmptyTitle>
              </EmptyHeader></Empty>)}
          </FieldGroup>);
    };
    const deviceName = String(device?.values["device-name"] ?? "").trim() || copy.node.newDevice;
    const deviceTitle = devices.some(item => item.key === device?.key) ? copy.node.editDevice : copy.node.addDevice;
    const counts40 = {
        read: device?.operations.filter(o => o.kind === "read").length ?? 0,
        write: device?.operations.filter(o => o.kind === "write").length ?? 0,
    };
    const register40 = row ? String(row.values["operation-address"] ?? "") : "";
    const fn40 = row ? functionCodes40[row.kind === "read" ? row.family : String(row.values["operation-function"])] : "";
    const identity40 = device && <div className="device40-context">
    <Item className="device40-device">
      <ItemMedia variant="icon"><CircuitBoardIcon aria-hidden/></ItemMedia>
      <ItemContent>
        <ItemTitle>{deviceName}</ItemTitle>
        <ItemDescription>{copy.node.deviceAddress.replace("{address}", String(device.values["device-address"]))}</ItemDescription>
      </ItemContent>
    </Item>
    <dl className="device40-stats">
      <div><dt><ArrowDownToLineIcon aria-hidden/>{copy.node.reads}</dt><dd>{counts40.read}</dd></div>
      <div><dt><ArrowUpFromLineIcon aria-hidden/>{copy.node.writes}</dt><dd>{counts40.write}</dd></div>
    </dl>
    {row && <dl className="device40-summary">
      <div><dt>{deviceLabels40.functionCode}</dt><dd>{fn40 ? "0x" + fn40 : ""}</dd></div>
      <div><dt>{catalog.fields["operation-address"].label}</dt><dd>{register40}</dd></div>
    </dl>}
  </div>;
    const help40 = device && !row && <div className="device40-help">
    <Button ref={assistantTrigger} aria-label={copy.node.ai} variant="outline" className="device40-ai" disabled={!renderAssistant} onClick={() => setAssistantOpen(true)}>
          <LirkiMark variant="button"/><span>{copy.node.ai}</span>
        </Button>
        
  </div>;
    const editor = device && <>
    {identity40}
    {help40}
    {row ? <div ref={dialogBody} className="device40-scroll device40-scroll-form">{operationEditor}</div> :
            <Tabs value={tab} onValueChange={value => {
                    if (value)
                        setTab(String(value));
                    if (dialogBody.current)
                        dialogBody.current.scrollTop = 0;
                }} className="device40-tabs">
        <SettingsTabsList aria-label={deviceTitle}>
          <TabsTrigger value="general">{copy.node.deviceGeneral}</TabsTrigger>
          <TabsTrigger value="read">{copy.node.reads}</TabsTrigger>
          <TabsTrigger value="write">{copy.node.writes}</TabsTrigger>
        </SettingsTabsList>
        <div ref={dialogBody} className="device40-scroll">
          <div className="device40-feedback">{assistantResult && <p id={'device-' + device.key + '-assistant-result'} role="status" className="text-sm font-medium">{assistantResult}</p>}
      </div>
          <TabsContent value="general">{deviceGeneral(device)}</TabsContent>
          <TabsContent value="read">{operationList(device, "read")}</TabsContent>
          <TabsContent value="write">{operationList(device, "write")}</TabsContent>
        </div>
      </Tabs>}
  </>;
    const actions = <>
    <Button variant="outline" onClick={row ? closeOperation : closeDevice}>{copy.actions.cancel}</Button>
    {row ? (<Button disabled={readIdInUse || !validUnitLabel(String(row.values["operation-unit"] ?? ""))} onClick={saveOperation}>
        <SaveIcon41 data-icon="inline-start" aria-hidden="true"/>{copy.actions.save}
      </Button>) : <Button onClick={saveDevice}><SaveIcon41 data-icon="inline-start" aria-hidden="true"/>{copy.node.saveDevice}</Button>}
  </>;
    if (inline && device)
        return <div data-modbus-device-view="" data-modbus-operation-view={row ? "" : undefined} className="flex min-w-0 flex-col gap-3">
    <h4 ref={dialogTitle} tabIndex={-1} className="font-semibold outline-none">{row ? operationTitle : deviceTitle}</h4>
    <p className="text-muted-foreground">{deviceName}</p>
    {editor}
    <div className="flex flex-wrap justify-end gap-2">{actions}</div>
  </div>;
    return (<AdminSection title={copy.node.devices} headerActions={<Button disabled={devices.length >= 4} onClick={event => openDevice(createDevice(devices.length + 1), event)}>
          <PlusIcon data-icon="inline-start"/>
          {copy.node.addDevice}
        </Button>}>
      {devices.length ? (<ItemGroup>
          {devices.map(item => {
                const name = String(item.values["device-name"]).trim() || copy.node.newDevice;
                const address = String(item.values["device-address"]).trim();
                const reads = item.operations.filter(operation => operation.kind === "read").length;
                const writes = item.operations.length - reads;
                const details = [
                    address && copy.node.deviceAddress.replace("{address}", address),
                    (usesSingular(reads) ? copy.node.deviceReadCountOne : copy.node.deviceReadCountMany).replace("{count}", String(reads)),
                    (usesSingular(writes) ? copy.node.deviceWriteCountOne : copy.node.deviceWriteCountMany).replace("{count}", String(writes)),
                ].filter(Boolean).join(" · ");
                return (<Item key={item.key} role="listitem" size="sm" variant="outline">
                <ItemContent className="min-w-0 basis-full sm:basis-auto">
                  <ItemTitle className="line-clamp-none break-words">{name}</ItemTitle>
                  <ItemDescription className="line-clamp-none">{details}</ItemDescription>
                </ItemContent>
                <ItemActions className="ml-auto flex-wrap justify-end">
                  <Button variant="outline" size="sm" aria-label={`${copy.actions.edit}: ${name}`} onClick={event => openDevice(item, event)}>
                    <PencilIcon data-icon="inline-start"/>{copy.actions.edit}
                  </Button>
                  <Button variant="outline" size="sm" aria-label={`${copy.actions.remove}: ${name}`} onClick={() => setDevices(devices.filter(candidate => candidate.key !== item.key))}>
                    <Trash2Icon data-icon="inline-start"/>{copy.actions.remove}
                  </Button>
                </ItemActions>
              </Item>);
            })}
        </ItemGroup>) : <Empty><EmptyHeader><EmptyTitle>{copy.node.noDevices}</EmptyTitle></EmptyHeader></Empty>}
      {assistantOpen && device ? renderAssistant?.(device, {
            onClose: () => {
                setReturningFromAssistant(true);
                setAssistantOpen(false);
            },
            onUpdate: (updated, message) => {
                setDevice(updated);
                setAssistantResult(message);
            },
        }) : (<Dialog open={Boolean(device)} onOpenChange={open => {
                if (!open) {
                    if (row)
                        closeOperation();
                    else
                        closeDevice();
                }
            }}>
          <DialogContent initialFocus={() => returningFromAssistant ? assistantTrigger.current ?? dialogTitle.current : dialogTitle.current} finalFocus={() => dialogTrigger.current} className="device40" data-modbus-device-view data-modbus-operation-view={row ? "" : undefined}>
            <DialogHeader className="device40-heading">
              <DialogTitle ref={dialogTitle} tabIndex={-1} className="outline-none">{row ? operationTitle : deviceTitle}</DialogTitle>
              <DialogDescription className="sr-only">{deviceName}</DialogDescription>
            </DialogHeader>
            {editor}
            <DialogFooter className="device40-footer">{actions}
            </DialogFooter>
          </DialogContent>
        </Dialog>)}
    </AdminSection>);
}
