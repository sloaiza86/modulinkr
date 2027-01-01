import { Badge } from "@/components/ui/badge.tsx";
import { Item, ItemContent, ItemGroup, ItemTitle } from "@/components/ui/item.tsx";
import { serviceName, serviceVariant } from "@/lib/system-readings";
function Status1({ title, services, labels }) {
    if (!services.length)
        return null;
    return <section className="flex min-w-0 flex-col gap-3">
    <h3 className="text-sm font-medium">{title}</h3>
    <ItemGroup className="grid items-center has-data-[size=sm]:gap-x-6 @xl/review-section:grid-cols-2">
      {services.map(([key, state]) => <Item key={key} size="sm" role="listitem" className="min-w-0 flex-nowrap gap-3 p-0">
        <ItemContent className="min-w-0"><ItemTitle className="line-clamp-none font-normal wrap-anywhere">{serviceName(key)}</ItemTitle></ItemContent>
        <Badge wrap variant={serviceVariant[state]} className="max-w-[46%]">{labels[state]}</Badge>
      </Item>)}
    </ItemGroup>
  </section>;
}
export { Status1 };
