import { localizedDateFormat } from "@/lib/locale.ts";
import { versionWithoutBuild } from "@/lib/firmware-version.ts";
import { useEffect, useRef } from 'react';
import { Item, ItemContent, ItemDescription, ItemGroup, ItemTitle } from "@/components/ui/item.tsx";
import { useGatewayResource } from "@/hooks/use-gateway-resource";
import { attemptCopy, attemptPhase, attemptReason, attemptTarget, firmwareAttemptBlocked } from "@/lib/firmware-attempts.ts";
import { AdminSection } from "@/interface/controls/review/admin-primitives.jsx";
import firmwareCopy from "@/review/firmware-copy.catalog.ts";
export function FirmwareAttemptHistory({ channel, selected }) {
    const path = '/api/firmware/attempts?' + new URLSearchParams({ channel, ...(selected ? { attempt: selected } : {}) });
    const resource = useGatewayResource(path, 5000);
    const attempts = resource.data?.attempts ?? [];
    const selectedCard = useRef(null);
    const selectedAvailable = !!selected && attempts.some(attempt => attempt.attempt_id === selected);
    useEffect(() => {
        if (selectedAvailable)
            selectedCard.current?.focus();
    }, [selected, selectedAvailable]);
    if (!attempts.length && !resource.error && (!selected || resource.loading))
        return null;
    return <AdminSection title={attemptCopy.history}>
    {resource.error && <p role="status" className="text-sm text-muted-foreground">{attemptCopy.queryError}</p>}
    {selected && !selectedAvailable && !resource.loading && !resource.error &&
            <p role="status" className="text-sm text-muted-foreground">{attemptCopy.missing}</p>}
    {!!attempts.length && <ItemGroup>{attempts.map(attempt => {
                const reason = attemptReason(attempt.reason) ?? attemptCopy.reasons.unknown_failure;
                const active = attempt.attempt_id === selected;
                const facts = [
                    [attemptCopy.target, attemptTarget(attempt)],
                    [attemptCopy.phase, attemptPhase(attempt.phase)],
                    ...(firmwareAttemptBlocked(attempt.reason, attempt.phase) ? [[firmwareCopy.attemptOutcome, firmwareCopy.attemptBlocked]] : []),
                    [attemptCopy.date, localizedDateFormat({ dateStyle: 'medium', timeStyle: 'short' }).format(attempt.at * 1000)],
                    ...(attempt.version ? [[attemptCopy.version, versionWithoutBuild(attempt.version)]] : []),
                ];
                return <Item key={attempt.attempt_id} className="flex-col items-stretch" ref={active ? selectedCard : undefined} tabIndex={active ? -1 : undefined} data-firmware-attempt={attempt.attempt_id}>
        <ItemContent>
          <ItemTitle className="line-clamp-none">{reason.title}</ItemTitle>
          <ItemDescription className="line-clamp-none">{reason.detail}</ItemDescription>
        </ItemContent>
        <dl className="grid min-w-0 gap-3 sm:grid-cols-2">
          {facts.map(([label, value]) => <div key={label} className="min-w-0">
            <dt className="text-xs text-muted-foreground">{label}</dt>
            <dd className="break-words text-sm">{value}</dd>
          </div>)}
        </dl>
      </Item>;
            })}</ItemGroup>}
  </AdminSection>;
}
