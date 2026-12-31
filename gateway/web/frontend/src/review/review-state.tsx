import type { ReactNode } from "react";
import { TriangleAlertIcon } from "lucide-react";
import { Alert, AlertTitle, AlertDescription, AlertAction } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import copy from "./review-copy.catalog.ts";
import { Field, FieldLabel } from "@/components/ui/field";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectGroup,
  SelectItem,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";

export type ReviewState =
  | "normal"
  | "loading"
  | "error"
  | "empty"
  | "stale"
  | "partial"
  | "offline"
  | "readonly";

export function ReviewScenario<T extends string = ReviewState>({
  value,
  onChange,
  states,
  id,
  compact = false,
  labels,
}: {
  value: T;
  onChange: (state: T) => void;
  states: T[];
  id: string;
  compact?: boolean;
  labels?: Record<string, string>;
}) {
  const items = states.map((state) => ({
    value: state,
    label: labels?.[state] ?? copy.common[state as ReviewState],
  }));
  return (
    <Field orientation={compact ? "horizontal" : "vertical"} className={compact ? "w-auto flex-wrap items-center gap-2" : "w-full sm:w-64"}>
      <FieldLabel htmlFor={id} className={compact ? "text-xs text-muted-foreground" : undefined}>{copy.common.scenario}</FieldLabel>
      <Select
        value={value}
        onValueChange={(next) => {
          if (next) onChange(next as T);
        }}
        items={items}
      >
        <SelectTrigger id={id} size="sm" className={compact ? "w-auto text-xs" : "w-full"}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent data-review-scenario-popup> 
          <SelectGroup>
            {items.map((item) => (
              <SelectItem key={item.value} value={item.value}>
                {item.label}
              </SelectItem>
            ))}
          </SelectGroup>
        </SelectContent>
      </Select>
    </Field>
  );
}

export function ReviewLoading({ chart = false, label }: { chart?: boolean; label: string }) {
  return (
    <div
      role="status"
      className="section-loading flex min-w-0 flex-col gap-4"
    >
      <span className="text-sm text-muted-foreground">{label}</span>
      <Skeleton className={chart ? "h-64 w-full" : "h-11 w-full"} />
      {!chart && (
        <>
          <Skeleton className="h-11 w-full" />
          <Skeleton className="h-11 w-full" />
        </>
      )}
    </div>
  );
}

export function ReviewNotice({ title, description, onRetry, icon = <TriangleAlertIcon /> }: {
  title: string;
  description: string;
  onRetry?: () => void;
  icon?: ReactNode;
}) {
  return <Alert>
    {icon}
    <AlertTitle>{title}</AlertTitle>
    <AlertDescription>{description}</AlertDescription>
    {onRetry && <AlertAction>
      <Button type="button" variant="outline" size="sm" onClick={onRetry}>{copy.common.retry}</Button>
    </AlertAction>}
  </Alert>;
}
