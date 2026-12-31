import { Label } from "@/components/ui/label.tsx";
import { cn } from "@/lib/utils.ts";
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell, } from "@/components/ui/table.tsx";
import { Item, ItemGroup, ItemContent, ItemTitle, ItemDescription, ItemActions, ItemSeparator, } from "@/components/ui/item.tsx";
export function ReviewSelectionHeader({ children, summary, className }) {
    return (<div className={cn("review-selection-header flex min-w-0 flex-wrap items-center justify-between gap-x-3 gap-y-0 py-1 md:py-2 *:data-[slot=field]:w-fit", className)}>
      {children}
      {summary && <p className="max-w-full text-sm wrap-anywhere text-muted-foreground max-sm:mb-1 max-sm:ps-6 max-sm:text-xs" aria-live="polite">{summary}</p>}
    </div>);
}
export function ReviewSelectionLabel({ children, name }) {
    return (<Label className="review-selection w-fit max-w-full leading-snug">
      {children}
      <span className="min-w-0 wrap-anywhere">{name}</span>
    </Label>);
}
export function ReviewTable({ rows, columns, rowKey, label, fixedLayout = false, compactRow, }) {
    const primary = columns.find((column) => column.primary) ?? columns[0];
    const selection = columns.find((column) => column.selection);
    const details = columns.filter((column) => column !== primary && !column.selection && !column.action && column.compact !== false);
    const actions = columns.filter((column) => column.action);
    return (<div className="review-table">
      <div className="review-table-desktop">
        <Table aria-label={label} className={fixedLayout ? "table-fixed" : undefined}>
          <TableHeader>
            <TableRow>
              {columns.map((column) => (<TableHead key={column.key} className={column.className}>{column.label}</TableHead>))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row, index) => (<TableRow key={rowKey(row)}>
                {columns.map((column) => (<TableCell key={column.key} className={`whitespace-normal break-words ${column.className ?? ""}`}>
                    {column.render(row, index, "table")}
                  </TableCell>))}
              </TableRow>))}
          </TableBody>
        </Table>
      </div>
      <ItemGroup className="review-table-compact" aria-label={label}>
        {rows.map((row, index) => (<div key={rowKey(row)}>
            {index > 0 && <ItemSeparator />}
            <Item role="listitem" className="flex-col flex-nowrap items-stretch px-0">
              <ItemContent className="min-w-0 flex-none">
                {compactRow ? compactRow(row) : selection ? (<ReviewSelectionLabel name={primary.render(row, index, "list")}>
                    {selection.render(row, index, "list")}
                  </ReviewSelectionLabel>) : (<div className="flex min-w-0 items-center gap-3">
                    <ItemTitle className="min-w-0 line-clamp-none">
                      {primary.render(row, index, "list")}
                    </ItemTitle>
                  </div>)}
                {!compactRow && details.length > 0 && <dl className="review-table-facts">
                  {details.map((column) => (<div key={column.key} className="min-w-0">
                      <dt>
                        <ItemDescription>{column.label}</ItemDescription>
                      </dt>
                      <dd className="break-words text-sm">
                        {column.render(row, index, "list")}
                      </dd>
                    </div>))}
                </dl>}
              </ItemContent>
              {actions.length > 0 && (<ItemActions className="flex-wrap">
                  {actions.map((column) => (<div key={column.key}>{column.render(row, index, "list")}</div>))}
                </ItemActions>)}
            </Item>
          </div>))}
      </ItemGroup>
    </div>);
}
