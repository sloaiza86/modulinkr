import { CheckIcon, ChevronRightIcon } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Item, ItemContent, ItemGroup, ItemMedia, ItemTitle } from "@/components/ui/item";
import copy from "./admin-copy.catalog.ts";

export function NodeConfigurationSteps({ current, onSelect, labels = copy.node.steps, label = copy.node.process, completedLabel = copy.node.stageStates.done }: { completedLabel?: string; labels?: string[]; label?: string; current: number; onSelect?: (step: number) => void }) {
  return <ItemGroup role={onSelect ? "group" : "list"} className="review-process-steps" aria-label={label}>
    {labels.map((title, index) => <Item key={title} size="sm"
      render={onSelect ? <button type="button" onClick={() => onSelect(index)} /> : undefined}
      role={onSelect ? undefined : "listitem"} aria-current={index === current ? "step" : undefined}
      variant={index === current ? "muted" : "default"} className="review-process-step">
      <ItemMedia><Badge variant={index === current ? "default" : "outline"}>{index + 1}</Badge></ItemMedia>
      <ItemContent><ItemTitle>{title}{!onSelect && index < current && <CheckIcon className="text-status-success" aria-label={completedLabel} />}</ItemTitle></ItemContent>
      {index < labels.length - 1 && <ChevronRightIcon className="review-process-connector" aria-hidden />}
    </Item>)}
  </ItemGroup>;
}
