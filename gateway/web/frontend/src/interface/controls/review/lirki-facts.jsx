import { createElement } from 'react';
import { displayUnit } from "@/lib/catalog-presentation.ts";
import admin from "@/review/admin-copy.catalog";
import catalog from "@/review/modbus-catalog.catalog";
import { measurement, time } from "@/review/lirki-model";
import { actionIcon, labelOf, codeLabel } from "@/review/lirki-labels";
import t from "@/review/lirki.catalog.ts";
const copy = t.tasks;
export function ActionIcon({ action }) {
    return createElement(actionIcon(action), { className: 'size-4 shrink-0', 'aria-hidden': true });
}
function factValue(item) {
    const { value, at, code, key, unit } = item;
    if (at != null)
        return time(at, true);
    if (code)
        return codeLabel(code, key);
    if (typeof value === 'boolean')
        return value ? copy.labels.yes : copy.labels.no;
    if (typeof value === 'number')
        return ['port', 'udp_port', 'instance'].includes(key) ? String(value) : measurement(value, unit);
    return value === '' ? catalog.notSpecified : value ?? admin.unknown;
}
export function Facts({ items = [] }) {
    if (!items.length)
        return null;
    const kind = items.find(row => row.key === 'kind')?.code;
    const sign = kind === 'measurement_high' ? '> ' : kind === 'measurement_low' ? '< ' : '';
    return <dl className="flex min-w-0 flex-col gap-2 text-sm leading-5">
    {items.map((item, index) => {
            const emphasize = item.key === 'threshold';
            const value = factValue(item);
            const unit = item.unit && displayUnit(item.unit);
            const label = labelOf(item.key);
            const name = unit && label.endsWith('(' + unit + ')') ? label.slice(0, -unit.length - 2).trim() : label;
            return <div key={index} className="flex min-w-0 flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
        <dt className="min-w-0 text-muted-foreground">{name}</dt>
        <dd className={emphasize ? 'text-base font-semibold tabular-nums' : 'min-w-0 font-medium wrap-anywhere tabular-nums'}>
          {emphasize && sign}{value}
        </dd>
      </div>;
        })}
  </dl>;
}
