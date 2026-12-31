import { useContext } from "react";
import { createPortal } from "react-dom";
import { TabsList } from "@/interface/controls/components/ui/tabs.jsx";
import { SettingsCategoryTarget, SettingsStatusTarget } from "@/review/settings-category-context.ts";
import { Badge } from "@/components/ui/badge.tsx";
import { cn } from "@/lib/utils.ts";
export function SettingsTabsList({ className, ...props }) {
    return <div className="w-fit max-w-full overflow-x-auto p-1">
    <TabsList {...props} variant="line" className={cn("min-h-8 w-max [&_[data-slot=tabs-trigger]]:flex-none", className)}/>
  </div>;
}
export function SettingsCategoryList(props) {
    const target = useContext(SettingsCategoryTarget);
    const list = <SettingsTabsList {...props}/>;
    return target ? createPortal(list, target) : list;
}
export function SettingsStatus(props) {
    const target = useContext(SettingsStatusTarget);
    const badge = <Badge wrap role="status" {...props}/>;
    return target ? createPortal(badge, target) : badge;
}
