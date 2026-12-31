import { CircleQuestionMarkIcon, TriangleAlertIcon, CheckIcon } from "lucide-react";
import { StatusLabel } from "@/components/dashboardblocks/status-label.tsx";
import { ControlDescription } from "@/interface/controls/components/network/control-description.jsx";
import { cn } from "cn";
function MetricList({ className, ...props }) {
    return <ul className={cn("grid min-w-0 grid-cols-1 gap-x-6", className)} {...props}/>;
}
function MetricRow({ metric }) {
    const Icon = metric.level === "unknown" ? CircleQuestionMarkIcon : metric.level === "normal" ? CheckIcon : TriangleAlertIcon;
    const tone = metric.level === "normal" ? "good" : metric.level === "warning" ? "warning" : metric.level === "critical" ? "bad" : "neutral";
    return <li className="grid min-w-0 grid-cols-[minmax(0,1fr)_fit-content(48%)] items-center gap-x-4 gap-y-1 border-b border-border py-3">
    <div className="flex min-w-0 flex-col gap-1"><div className="flex min-w-0 items-center gap-1"><span className="min-w-0 text-sm wrap-anywhere">{metric.label}</span>{metric.help && <ControlDescription label={metric.label} description={metric.help} size="icon-sm"/>}</div>{metric.detail && <span className="text-xs text-muted-foreground">{metric.detail}</span>}</div>
    <div className="flex min-w-0 flex-col items-end gap-1 text-right wrap-anywhere">
      {metric.value === metric.stateLabel ? <StatusLabel tone={tone} className="flex items-center gap-1 whitespace-normal font-normal"><Icon aria-hidden className="size-4"/>{metric.value}</StatusLabel> : <span className="text-sm tabular-nums">{metric.value}</span>}
      {metric.stateLabel && metric.value !== metric.stateLabel && <StatusLabel tone={tone} className="flex items-center gap-1 text-xs whitespace-normal font-normal"><Icon aria-hidden className="size-3.5"/>{metric.stateLabel}</StatusLabel>}
    </div>
  </li>;
}
export { MetricList, MetricRow };
