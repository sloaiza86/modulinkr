import { useState } from 'react';
import { Checkbox } from "@/components/ui/checkbox.tsx";
import { Field, FieldDescription, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field.tsx";
import t from "@/locales/integrations.catalog.ts";
import { pointGroup, pointLabel, pointLimit } from "@/review/integration-model";
import { ReviewSearch } from "@/review/review-search.tsx";
import { ReviewSelectionHeader } from "@/interface/controls/review/review-table.jsx";
export function PointPicker({ points, selected, change, afterReads, writeHelp, writeUnavailable, disabled = false }) {
    const [query, setQuery] = useState('');
    const term = query.trim();
    const selection = new Set(selected);
    function group(direction) {
        const writing = direction === 'write';
        const { matching, count, all, partial, tooMany, toggle, hasPoints } = pointGroup(points, direction, selected, term);
        const title = writing ? t.commands : t.measurements;
        const id = 'integration-' + direction;
        return <FieldSet className="min-w-0 gap-2">
      <FieldLegend variant="label" className="mb-2">{title}</FieldLegend>
      {writing && !writeUnavailable && hasPoints && <FieldDescription>{writeHelp ?? t.grantHelp}</FieldDescription>}
      {writing && writeUnavailable ? <FieldDescription>{writeUnavailable}</FieldDescription> : <>
        {hasPoints && <ReviewSelectionHeader summary={t.count.replace('{n}', String(count))} className="px-3">
          <Field orientation="horizontal">
            <Checkbox id={id} checked={all} indeterminate={partial} disabled={disabled || tooMany || !matching.length} aria-describedby={tooMany ? id + '-limit' : undefined} onCheckedChange={checked => change(toggle(checked))}/>
            <FieldLabel htmlFor={id} className="min-h-11 min-w-0 wrap-anywhere">
              {term ? t.selectResults : t.selectAll}<span className="sr-only"> {title}</span>
            </FieldLabel>
          </Field>
        </ReviewSelectionHeader>}
        {tooMany && <FieldDescription id={id + '-limit'}>{t.pointLimit}</FieldDescription>}
        {matching.length ? <FieldGroup className="max-h-56 gap-0 overflow-y-auto px-3">
          {matching.map(p => <Field orientation="horizontal" key={p.key}>
            <Checkbox id={'integration-' + p.key} checked={selection.has(p.key)} disabled={disabled || (count >= pointLimit && !selection.has(p.key))} onCheckedChange={checked => change(checked ? [...selected, p.key] : selected.filter(k => k !== p.key))}/>
            <FieldLabel className="min-h-11 min-w-0 flex-1 py-1 font-normal wrap-anywhere" htmlFor={'integration-' + p.key}>{pointLabel(p)}</FieldLabel>
          </Field>)}
        </FieldGroup> : <FieldDescription>{term && hasPoints ? t.noMatches : t.empty}</FieldDescription>}
      </>}
    </FieldSet>;
    }
    return <>
    <fieldset className="min-w-0" disabled={disabled}>
      <ReviewSearch id="integration-search" label={t.search} value={query} onValueChange={setQuery}/>
    </fieldset>
    {group('read')}
    {afterReads}
    {group('write')}
  </>;
}
