import { CheckIcon, ChevronRightIcon } from "lucide-react";
import { Badge } from "@/components/ui/badge.tsx";
import { Item, ItemContent, ItemGroup, ItemMedia, ItemTitle } from "@/components/ui/item.tsx";
import copy from "@/review/admin-copy.catalog";
export function NodeConfigurationSteps({ current, onSelect, labels = copy.node.steps, label = copy.node.process, completedLabel = copy.node.stageStates.done }) {
    return <ItemGroup role={onSelect ? "group" : "list"} className="review-process-steps" aria-label={label}>
    {labels.map((title, index) => <Item key={title} size="sm" render={onSelect ? <button type="button" onClick={() => onSelect(index)}/> : undefined} role={onSelect ? undefined : "listitem"} aria-current={index === current ? "step" : undefined} variant={index === current ? "muted" : "default"} className="review-process-step">
      <ItemMedia><Badge variant={index === current ? "default" : "outline"}>{index + 1}</Badge></ItemMedia>
      <ItemContent><ItemTitle>{title}{!onSelect && index < current && <CheckIcon className="text-status-success" aria-label={completedLabel}/>}</ItemTitle></ItemContent>
      {index < labels.length - 1 && <ChevronRightIcon className="review-process-connector" aria-hidden/>}
    </Item>)}
  </ItemGroup>;
}
