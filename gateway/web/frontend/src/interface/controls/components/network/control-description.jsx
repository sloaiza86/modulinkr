import { InfoIcon } from 'lucide-react';
import { Button } from "@/components/ui/button.tsx";
import { InformationTip } from "@/interface/controls/components/information-tip.jsx";
import messages from "@/locales/messages.catalog";
export function ControlDescription({ label, description, size = 'icon-xs' }) {
    if (!description?.trim())
        return null;
    return <span data-control-description className="inline-flex h-lh shrink-0 items-center align-top">
    <InformationTip label={messages.network.controlDescription.replace('{control}', label)} description={description} trigger={<Button type="button" variant="status" size={size} className="cursor-default text-muted-foreground pointer-coarse:cursor-pointer"/>}><InfoIcon aria-hidden="true"/></InformationTip>
  </span>;
}
