import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group.tsx";
export function ValueSelector44({ id, label, value, options, onChange, disabled = false }) {
    return <ToggleGroup id={id} className="valueSelector44" aria-label={label} variant="default" spacing={2} value={[value]} disabled={disabled} onValueChange={next => { if (next[0] && next[0] !== value)
        onChange(next[0]); }}>
    {options.map(item => <ToggleGroupItem key={item.value} value={item.value}>{item.label}</ToggleGroupItem>)}
  </ToggleGroup>;
}
