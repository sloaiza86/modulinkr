import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group.tsx";
import { Field, FieldLabel } from "@/components/ui/field.tsx";
import { Check } from 'lucide-react';
import es from '@/locales/interface.catalog';
import colors from "@/interface/settings/palettes47.json";
export function Palette47({ value, change }) {
    const selected = value === 'default' ? 'neutral' : value;
    return <Field className="palette47">
   <FieldLabel id="paletteTitle47">{es.palette}</FieldLabel>
   <ToggleGroup aria-labelledby="paletteTitle47" orientation="vertical" id="appearance-palette" value={[selected]} onValueChange={v => { if (v[0])
        change(v[0] === 'neutral' ? 'default' : v[0]); }}>
    {Object.entries(colors).map(([k, tones]) => <ToggleGroupItem value={k} key={k} aria-label={es[k]}>
     <span aria-hidden className="ramp47">{tones.map(c => <i style={{ backgroundColor: c }} key={c}/>)}</span>
     <span>{es[k]}</span>
     <Check aria-hidden style={{ visibility: k === selected ? 'visible' : 'hidden' }}/>
    </ToggleGroupItem>)}
   </ToggleGroup>
 </Field>;
}
