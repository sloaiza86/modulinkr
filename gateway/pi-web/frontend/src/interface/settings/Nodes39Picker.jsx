import { useContext, useRef } from 'react';
import { AdminChoicesContext } from "@/review/admin-choices-context.ts";
import { Combobox, ComboboxInput, ComboboxContent, ComboboxList, ComboboxItem, ComboboxEmpty } from "@/interface/controls/components/ui/combobox.jsx";
import { Field, FieldLabel } from "@/components/ui/field.tsx";
import { Item, ItemContent, ItemDescription, ItemTitle } from "@/components/ui/item.tsx";
import copy from "@/review/admin-copy.catalog";
import messages from '@/locales/interface.catalog';
const labels = messages.nodeTransfer;
export function NodeTarget39({ value, disabled, set }) {
    const anchor41 = useRef(null);
    const options = useContext(AdminChoicesContext)['f-lora-nodo'];
    return <Field>
  <FieldLabel htmlFor="admin-f-lora-nodo">{copy.node.editTarget}</FieldLabel>
  <Combobox items={options} disabled={disabled} value={disabled ? null : options.find(option => option.value === value) ?? null} itemToStringLabel={option => option.label} itemToStringValue={option => option.value} onValueChange={(option, details) => { if (option)
        set('f-lora-nodo', option.value);
    else if (details.reason === 'escape-key')
        details.allowPropagation(); }}>
   <div ref={anchor41}><ComboboxInput id="admin-f-lora-nodo" disabled={disabled} triggerLabel={copy.node.editTarget} placeholder={labels.placeholder}/></div>
   <ComboboxContent anchor={anchor41} className="node-search41"><ComboboxEmpty>{labels.empty}</ComboboxEmpty>
    <ComboboxList>{option => <ComboboxItem key={option.value} value={option}>{option.label}</ComboboxItem>}</ComboboxList>
   </ComboboxContent>
  </Combobox>
 </Field>;
}
export function NodeIdentity39({ values }) {
    const id = values['f-id'];
    const role = values['f-type'] === 'super_node' ? labels.supernode : labels.node;
    return <Item size="sm" className="node-identity39"><ItemContent>
  <ItemTitle>{values['f-name'] || copy.node.identity}</ItemTitle>
  <ItemDescription>{id ? labels.identityWithId.replace('{role}', role).replace('{id}', () => String(id)) : role}</ItemDescription>
 </ItemContent></Item>;
}
