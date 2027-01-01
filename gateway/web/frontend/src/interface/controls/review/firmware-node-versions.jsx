import { Badge } from "@/components/ui/badge.tsx";
import { Empty, EmptyHeader, EmptyTitle } from "@/components/ui/empty.tsx";
import { Item, ItemContent, ItemDescription, ItemGroup, ItemTitle } from "@/components/ui/item.tsx";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table.tsx";
import { ReviewLoading } from "@/interface/controls/review/review-state.jsx";
import { versionWithoutBuild } from "@/lib/firmware-version.ts";
import messages from "@/locales/messages.catalog";
import copy from "@/review/firmware-campaign-copy.catalog";
export function FirmwareNodeVersions({ nodes, loading, failed, formatDate }) {
    const labels = copy.nodeVersions;
    const nodeName = (node) => node.name || `${copy.node} ${node.origin}`;
    const observation = (node) => {
        if (!node.fw_version)
            return null;
        const confirmed = node.version_current && !failed;
        return <span className="fw39-observation">
      <Badge wrap variant={confirmed ? 'success' : 'secondary'}>{confirmed ? labels.current : labels.lastKnown}</Badge>
      {node.version_observed_at != null && node.version_observed_at > 0 &&
                <span className="text-xs text-muted-foreground">{formatDate(node.version_observed_at)}</span>}
    </span>;
    };
    if (!nodes.length) {
        if (loading)
            return <ReviewLoading label={labels.loading}/>;
        if (failed)
            return null;
        return <Empty><EmptyHeader><EmptyTitle>{copy.emptyNodes}</EmptyTitle></EmptyHeader></Empty>;
    }
    return <div className="fw39-inventory @container/node-versions flex min-w-0 flex-col gap-3" aria-busy={loading}>
    {failed && <p className="text-sm text-muted-foreground">{labels.stale}</p>}
    <div className="hidden @lg/node-versions:block">
      <Table aria-label={labels.title}>
        <TableHeader><TableRow>
          <TableHead>{copy.node}</TableHead><TableHead>{messages.network.nodeDetail.firmware}</TableHead><TableHead>{labels.observation}</TableHead>
        </TableRow></TableHeader>
        <TableBody>{nodes.map(node => <TableRow key={node.origin}>
          <TableCell className="whitespace-normal wrap-anywhere">{nodeName(node)}</TableCell>
          <TableCell className="whitespace-normal wrap-anywhere tabular-nums">{node.fw_version ? versionWithoutBuild(node.fw_version) : copy.unknown}</TableCell>
          <TableCell className="whitespace-normal">{observation(node)}</TableCell>
        </TableRow>)}</TableBody>
      </Table>
    </div>
    <ItemGroup aria-label={labels.title} className="@lg/node-versions:hidden">
      {nodes.map(node => <Item key={node.origin} size="sm">
        <ItemContent>
          <ItemTitle className="line-clamp-none wrap-anywhere">{nodeName(node)}</ItemTitle>
          <ItemDescription className="line-clamp-none flex flex-col gap-1 wrap-anywhere">
            <span className="block">{messages.network.nodeDetail.firmware} <span className="font-medium text-foreground tabular-nums">{node.fw_version ? versionWithoutBuild(node.fw_version) : copy.unknown}</span></span>
            {observation(node)}
          </ItemDescription>
        </ItemContent>
      </Item>)}
    </ItemGroup>
  </div>;
}
