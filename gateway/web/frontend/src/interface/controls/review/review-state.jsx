import { TriangleAlertIcon } from "lucide-react";
import { Alert, AlertTitle, AlertDescription, AlertAction } from "@/components/ui/alert.tsx";
import { Button } from "@/components/ui/button.tsx";
import copy from "@/review/review-copy.catalog.ts";
import { Field, FieldLabel } from "@/components/ui/field.tsx";
import { Select, SelectTrigger, SelectValue, SelectContent, SelectGroup, SelectItem, } from "@/interface/controls/components/ui/select.jsx";
export { LoadingPanel as ReviewLoading } from "@/components/ui/workspace-loading";
export function ReviewScenario({ value, onChange, states, id, compact = false, labels, }) {
    const items = states.map((state) => ({
        value: state,
        label: labels?.[state] ?? copy.common[state],
    }));
    return (<Field orientation={compact ? "horizontal" : "vertical"} className={compact ? "w-auto flex-wrap items-center gap-2" : "w-full sm:w-64"}>
      <FieldLabel htmlFor={id} className={compact ? "text-xs text-muted-foreground" : undefined}>{copy.common.scenario}</FieldLabel>
      <Select value={value} onValueChange={(next) => {
            if (next)
                onChange(next);
        }} items={items}>
        <SelectTrigger id={id} size="sm" className={compact ? "w-auto text-xs" : "w-full"}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent data-review-scenario-popup> 
          <SelectGroup>
            {items.map((item) => (<SelectItem key={item.value} value={item.value}>
                {item.label}
              </SelectItem>))}
          </SelectGroup>
        </SelectContent>
      </Select>
    </Field>);
}
export function ReviewNotice({ title, description, onRetry, icon = <TriangleAlertIcon /> }) {
    return <Alert>
    {icon}
    <AlertTitle>{title}</AlertTitle>
    <AlertDescription>{description}</AlertDescription>
    {onRetry && <AlertAction>
      <Button type="button" variant="outline" size="sm" onClick={onRetry}>{copy.common.retry}</Button>
    </AlertAction>}
  </Alert>;
}
