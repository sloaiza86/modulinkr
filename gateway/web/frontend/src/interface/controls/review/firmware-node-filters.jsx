import { versionWithoutBuild } from "@/lib/firmware-version.ts";
import { ListFilterIcon } from 'lucide-react';
import { Button } from "@/components/ui/button.tsx";
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field.tsx";
import { Popover, PopoverContent, PopoverHeader, PopoverTitle, PopoverTrigger } from "@/interface/controls/components/ui/popover.jsx";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/interface/controls/components/ui/select.jsx";
import { emptyCampaignNodeFilters } from "@/lib/firmware-campaign";
import copy from "@/review/firmware-campaign-copy.catalog";
function FilterField({ id, label, value, items, onChange }) {
    return <Field><FieldLabel htmlFor={id}>{label}</FieldLabel>
    <Select items={items} value={value} onValueChange={next => { if (next !== null)
        onChange(String(next)); }}>
      <SelectTrigger id={id} className="w-full"><SelectValue /></SelectTrigger>
      <SelectContent><SelectGroup>{items.map(item => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}</SelectGroup></SelectContent>
    </Select>
  </Field>;
}
export function FirmwareNodeFilters({ nodes, value, onChange, disabled }) {
    const active = Object.values(value).filter(item => item !== 'all').length;
    const versions = [...new Set([...nodes.map(node => versionWithoutBuild(node.fw_version || 'unknown')), ...(value.version !== 'all' ? [versionWithoutBuild(value.version)] : [])])].sort();
    const versionItems = [{ value: 'all', label: copy.allVersions }, ...versions.map(item => ({
            value: item,
            label: item === 'unknown' ? copy.unknown : item,
        }))];
    const routes = [{ value: 'all', label: copy.allRoutes }, { value: 'lora_direct', label: copy.direct }, { value: 'lora_relay', label: copy.relay }, { value: 'nbiot', label: copy.cellular }, { value: 'unknown', label: copy.unknown }];
    const availability = [{ value: 'all', label: copy.allAvailability }, { value: 'installed', label: copy.alreadyInstalled }, { value: 'newer_installed', label: copy.newerInstalled }, { value: 'identity_blocked', label: copy.identityBlocked }, { value: 'offline', label: copy.offline }, { value: 'online', label: copy.online }, { value: 'transport_pending', label: copy.unsupported }];
    return <Popover><PopoverTrigger disabled={disabled} render={<Button type="button" variant="outline"/>}>
    <ListFilterIcon data-icon="inline-start"/>{active ? copy.filterCount.replace('{count}', String(active)) : copy.filter}
  </PopoverTrigger><PopoverContent align="end" className="max-h-[min(32rem,80svh)] max-w-[calc(100vw-2rem)] gap-4 overflow-y-auto">
    <PopoverHeader><PopoverTitle>{copy.filterNodes}</PopoverTitle></PopoverHeader>
    <FieldGroup className="gap-4">
      <FilterField id="firmware-filter-version" label={copy.version} value={value.version} items={versionItems} onChange={version => onChange({ ...value, version })}/>
      <FilterField id="firmware-filter-route" label={copy.route} value={value.route} items={routes} onChange={route => onChange({ ...value, route: route })}/>
      <FilterField id="firmware-filter-availability" label={copy.availability} value={value.availability} items={availability} onChange={availability => onChange({ ...value, availability: availability })}/>
    </FieldGroup>
    <Button type="button" variant="ghost" className="self-start" disabled={!active} onClick={() => onChange({ ...emptyCampaignNodeFilters })}>{copy.clearFilters}</Button>
  </PopoverContent></Popover>;
}
