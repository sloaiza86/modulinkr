import { Bacnet44 } from "@/interface/settings/Bacnet44.jsx";
import { Service44 } from "@/interface/settings/integration44service.jsx";
export function Integration44(p) {
    return p.kind === 'bacnet' ? <Bacnet44 {...p}/> : <Service44 {...p}/>;
}
