import { Item, ItemContent, ItemDescription, ItemGroup } from "@/components/ui/item.tsx";
export function AdminFacts({ rows, annotations = {}, valueAnnotations = {} }) {
    return (<ItemGroup className="review-facts">
      {rows.map(([label, value]) => (<Item key={label} size="sm" role="listitem">
          <ItemContent>
            <ItemDescription className="flex items-center gap-1">{label}{annotations[label]}</ItemDescription>
            <span className="flex flex-wrap items-center gap-2 break-words text-sm tabular-nums">{value}{valueAnnotations[label]}</span>
          </ItemContent>
        </Item>))}
    </ItemGroup>);
}
