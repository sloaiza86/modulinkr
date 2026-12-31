// Adaptación del componente Vibra UI al idioma y estados de ModuLinkr.
import { formatMeasurement } from "@/lib/measurement";
import copy from "@/components/vibra/progress-copy.catalog.ts";
import * as React from "react";
import { ChevronDownIcon, CheckIcon, CircleIcon, XIcon } from "lucide-react";
import { cn } from "@/lib/utils.ts";
import { Button } from "@/components/ui/button.tsx";
import { Collapsible, CollapsibleContent, CollapsibleTrigger, } from "@/components/ui/collapsible.tsx";
import { Spinner } from "@/components/ui/spinner";
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
const STATUS_LABELS = {
    pending: copy.pending,
    running: copy.running,
    done: copy.done,
    error: copy.error,
};
const STATUS_INDICATORS = {
    pending: "bg-primary",
    running: "bg-primary",
    done: "bg-status-success",
    error: "bg-destructive",
};
function TaskProgressIcon({ status }) {
    if (status === "running")
        return <Spinner className="size-4 text-muted-foreground"/>;
    if (status === "done")
        return <CheckIcon className="size-4 text-status-success"/>;
    if (status === "error")
        return <XIcon className="size-4 text-destructive"/>;
    return <CircleIcon className="size-4 text-muted-foreground/50"/>;
}
function TaskProgress({ className, tasks, title, onCancel, collapsible = false, ...props }) {
    const rows = tasks.map((task) => {
        const percent = Math.round(clamp(task.progress, 0, 100));
        const status = task.status;
        return { task, percent, status };
    });
    const completed = rows.filter((row) => row.status === "done").length;
    const overall = rows.length === 0
        ? 0
        : Math.round(rows.reduce((sum, row) => sum + row.percent, 0) / rows.length);
    const header = (<>
      <span className="min-w-0 flex-1 break-words text-start">
        {title ? (<span data-slot="task-progress-title" className="text-sm font-medium">
            {title}
          </span>) : null}
      </span>
      <span data-slot="task-progress-count" className="shrink-0 text-xs text-muted-foreground">
        {copy.completed.replace("{done}", String(completed)).replace("{total}", String(rows.length))}
      </span>
      <span data-slot="task-progress-overall" className="shrink-0 text-sm font-medium tabular-nums">
        {formatMeasurement(String(overall), '%')}
      </span>
    </>);
    const list = (<div data-slot="task-progress-tasks" className="flex flex-col gap-3">
      {rows.map(({ task, percent, status }, index) => {
            const name = typeof task.label === "string" ? task.label : `${copy.node} ${index + 1}`;
            const cancellable = Boolean(onCancel) && (status === "pending" || status === "running");
            return (<div key={task.id} data-slot="task-progress-task" data-status={status} className="flex flex-col gap-1.5">
            <div className="flex items-center gap-2">
              <span data-slot="task-progress-icon" aria-hidden="true" className="flex shrink-0">
                <TaskProgressIcon status={status}/>
              </span>
              <span className="sr-only">{`${STATUS_LABELS[status]}. `}</span>
              <span data-slot="task-progress-label" className={cn("min-w-0 flex-1 break-words text-sm", status === "error" && "text-destructive")}>
                {task.label}
              </span>
              {cancellable ? (<Button type="button" data-slot="task-progress-cancel" variant="ghost" size="icon-xs" aria-label={`${copy.cancel} ${name}`} onClick={() => onCancel?.(task.id)} className="shrink-0 text-muted-foreground hover:text-foreground">
                  <XIcon aria-hidden="true"/>
                </Button>) : null}
              <span data-slot="task-progress-percent" className="w-9 shrink-0 text-end text-xs font-medium tabular-nums text-muted-foreground">
                {formatMeasurement(String(percent), '%')}
              </span>
            </div>

            <div data-slot="task-progress-track" role="progressbar" aria-label={name} aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100} aria-valuetext={formatMeasurement(String(percent), '%')} className="h-1 w-full overflow-hidden rounded-full bg-muted">
              <div data-slot="task-progress-indicator" className={cn("h-full rounded-full transition-[width] duration-300 ease-out motion-reduce:transition-none", STATUS_INDICATORS[status])} style={{ width: `${percent}%` }}/>
            </div>

            {task.detail ? (<span data-slot="task-progress-detail" className="text-xs text-muted-foreground">
                {task.detail}
              </span>) : null}
          </div>);
        })}
    </div>);
    return (<div data-slot="task-progress" data-collapsible={collapsible || undefined} className={cn("flex w-full flex-col gap-3", className)} {...props}>
      {collapsible ? (<Collapsible defaultOpen className="flex w-full flex-col gap-3">
          <CollapsibleTrigger data-slot="task-progress-header" className="group/task-progress-header flex w-full items-baseline gap-3 rounded-md focus-ring">
            {header}
            <ChevronDownIcon aria-hidden="true" className="size-4 shrink-0 self-center text-muted-foreground transition-transform duration-(--duration-fast) ease-(--ease-standard) group-aria-expanded/task-progress-header:rotate-180"/>
          </CollapsibleTrigger>
          <CollapsibleContent>{list}</CollapsibleContent>
        </Collapsible>) : (<>
          <div data-slot="task-progress-header" className="flex flex-wrap items-baseline gap-3">
            {header}
          </div>
          {list}
        </>)}
    </div>);
}
export { TaskProgress };
