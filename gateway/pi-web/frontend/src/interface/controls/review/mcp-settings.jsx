import { CopyIcon } from 'lucide-react';
import { Button } from "@/components/ui/button.tsx";
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { Combobox, ComboboxContent, ComboboxEmpty, ComboboxInput, ComboboxItem, ComboboxList, ComboboxTrigger } from "@/interface/controls/components/ui/combobox.jsx";
import { Field, FieldDescription, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field.tsx";
import { toast } from "@/interface/context.js";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group.tsx";
import t from "@/locales/integrations.catalog.ts";
import messages from "@/locales/messages.catalog";
import { PointPicker } from "@/interface/controls/review/integration-points.jsx";
import { mcpAccountLabel, mcpApplications, newMcpDraft } from "@/review/mcp-model";
const copy = t.mcp;
const common = messages.common;
export function ServerAddress({ resource }) {
    async function copyAddress() {
        try {
            await navigator.clipboard.writeText(resource);
            toast.add({ type: 'success', title: common.copied, timeout: 6000 });
        }
        catch {
            toast.add({ type: 'error', title: copy.copyError, timeout: 6000 });
        }
    }
    return <dl className="flex min-w-0 flex-col gap-3">
    <div className="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1">
      <dt className="text-muted-foreground">{copy.url}</dt>
      <dd className="select-all font-medium wrap-anywhere">{resource}</dd>
      <dd className="col-start-2 row-span-2 row-start-1"><Button variant="outline" onClick={() => void copyAddress()}><CopyIcon data-icon="inline-start"/>{common.copy}</Button></dd>
    </div>
    <div><dt className="text-muted-foreground">{copy.authentication}</dt><dd className="mt-1 font-medium">{copy.oauth}</dd></div>
  </dl>;
}
export function DirectoryField({ id, label, prompt, items, value, change, disabled }) {
    const current = items.find(item => item.value === value) ?? null;
    return <Field>
    <FieldLabel htmlFor={id}>{label}</FieldLabel>
    <Combobox items={items} value={current} disabled={disabled} autoHighlight dismissLabel={common.close} itemToStringLabel={item => item.label} itemToStringValue={item => item.value} isItemEqualToValue={(a, b) => a.value === b.value} onValueChange={item => { if (item && item.value !== value)
        change(item.value); }}>
      <ComboboxTrigger id={id} render={<Button variant="outline" className="h-auto min-h-8 w-full min-w-0 justify-between py-1 text-left whitespace-normal"/>}>
        <span className="min-w-0 wrap-anywhere">{current?.label ?? prompt}</span>
      </ComboboxTrigger>
      <ComboboxContent className="min-w-0">
        <ComboboxInput aria-label={prompt} placeholder={prompt} showTrigger={false}/>
        <ComboboxEmpty>{t.noMatches}</ComboboxEmpty>
        <ComboboxList>{(item) => <ComboboxItem key={item.value} value={item}>
          <span className="min-w-0 wrap-anywhere">{item.label}</span>
        </ComboboxItem>}</ComboboxList>
      </ComboboxContent>
    </Combobox>
  </Field>;
}
export function McpFields({ draft, change, directory, points, busy }) {
    const apps = mcpApplications(directory, draft.mode);
    const app = apps.find(item => item.oauth_client_id === draft.application);
    const hasRead = (selection) => points.some(p => p.direction === 'read' && selection.includes(p.key));
    const readOnly = app && !app.allow_writes;
    const allowed = readOnly ? points.filter(p => p.direction === 'read') : points;
    const locked = busy || !app || (draft.mode === 'user' && !draft.account);
    return <FieldGroup className="gap-4">
    <FieldSet className="gap-2">
      <FieldLegend variant="label" className="mb-2" id="mcp-mode">{copy.mode}</FieldLegend>
      <ToggleGroup aria-labelledby="mcp-mode" value={[draft.mode]} disabled={busy} variant="outline" className="grid w-full grid-cols-2 items-stretch" onValueChange={([mode]) => {
            if (mode === 'user' || mode === 'agent')
                change(newMcpDraft(mode, draft.name));
        }}>
        <ToggleGroupItem value="user" className="h-auto min-h-8 py-1 whitespace-normal">{copy.user}</ToggleGroupItem>
        <ToggleGroupItem value="agent" className="h-auto min-h-8 py-1 whitespace-normal">{copy.agent}</ToggleGroupItem>
      </ToggleGroup>
    </FieldSet>
    {apps.length ? <>
      <DirectoryField id="mcp-application" label={copy.application} prompt={copy.chooseApp} items={apps.map(item => ({ value: item.oauth_client_id, label: item.name }))} value={draft.application} disabled={busy} change={application => change({ ...newMcpDraft(draft.mode, draft.name), application })}/>
      {draft.mode === 'user' && (directory.accounts.length ? <DirectoryField id="mcp-account" label={messages.login.username} prompt={copy.chooseUser} value={draft.account} disabled={busy || !app} items={directory.accounts.map(item => ({ value: item.subject, label: mcpAccountLabel(item) }))} change={account => change({ ...draft, account, selection: [], history: false })}/>
                : <FieldDescription>{copy.noUsers}</FieldDescription>)}
      <PointPicker points={allowed} selected={draft.selection} disabled={locked} writeHelp={copy.writeHelp} writeUnavailable={readOnly ? copy.readOnlyApp : undefined} change={selection => change({ ...draft, selection, history: draft.history && hasRead(selection) })} afterReads={<>
          <FieldDescription>{copy.networkHelp}</FieldDescription>
          <Field orientation="horizontal" className="px-3">
            <Checkbox id="mcp-history" checked={draft.history} disabled={locked || !hasRead(draft.selection)} onCheckedChange={history => change({ ...draft, history })}/>
            <FieldLabel htmlFor="mcp-history" className="min-h-11 min-w-0 flex-1">{copy.history}</FieldLabel>
          </Field>
        </>}/>
    </> : <FieldDescription>{copy.noApps}</FieldDescription>}
  </FieldGroup>;
}
