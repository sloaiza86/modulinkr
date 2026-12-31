import { useEffect, useRef } from 'react';
import { ChevronDownIcon, DownloadIcon, TriangleAlertIcon } from 'lucide-react';
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible.tsx";
import { Spinner } from "@/components/ui/spinner";
const messages = {
    setup_install_status_unknown: 'connection',
    setup_install_running: 'running',
    setup_install_incomplete: 'incomplete',
};
function knownKey(values, key) {
    return key && Object.hasOwn(values, key) ? key : undefined;
}
export function SetupInstallationFailure({ job, copy, install, offline, busy, gateway = false, onAction }) {
    const alert = useRef(null);
    useEffect(() => { alert.current?.focus(); }, []);
    const text = copy.installationFailure;
    const failed = knownKey(text.stages, job.failedStage);
    const completed = knownKey(text.stages, job.lastCompleted);
    const message = knownKey(messages, job.error);
    const knownError = knownKey(copy.errors, job.error);
    const action = offline || gateway ? 'refresh' : job.recovery ?? (job.error === 'setup_docker_required' ? 'prerequisite' : undefined);
    const actionLabels = { prerequisite: text.check, refresh: text.checkStatus, check_status: text.checkStatus,
        resume: text.resume, check_services: text.checkServices, check_gateway: text.check };
    const uncertain = offline || job.phase === 'uncertain';
    const canResume = !uncertain && job.recovery === 'resume';
    const description = offline ? text.browserConnection : message ? text[messages[message]]
        : failed === 'keycloak' && job.error === 'setup_install_step_failed' ? text.identity
            : knownError && knownError !== 'setup_request_failed' ? copy.errors[knownError]
                : failed ? text.step : text.unknown;
    const stageTitle = failed ? text.stages[failed] : undefined;
    function download() {
        const report = {
            phase: uncertain ? 'uncertain' : 'failed',
            error: gateway ? 'setup_gateway_startup_failed' : offline ? 'setup_browser_connection_lost'
                : message ?? knownError ?? (failed ? 'setup_install_step_failed' : 'setup_request_failed'),
            failedStage: failed,
            lastCompleted: completed,
        };
        const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2) + '\n'], { type: 'application/json' }));
        const link = document.createElement('a');
        link.href = url;
        link.download = 'modulinkr-installation-diagnostics.json';
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
    return <Collapsible className="flex min-w-0 flex-col gap-3">
    <Alert ref={alert} tabIndex={-1} variant={uncertain || canResume ? 'default' : 'destructive'}>
      <TriangleAlertIcon aria-hidden/>
      <AlertTitle>{gateway ? text.gatewayTitle : uncertain ? text.connectionTitle : canResume ? text.resumeTitle
            : install ? text.title : text.linkTitle}</AlertTitle>
      <AlertDescription>
        {stageTitle && (gateway || description === text.step) ? stageTitle : description}
        {stageTitle && !gateway && !uncertain && description !== text.step && description !== text.identity &&
            <span className="block">{stageTitle}</span>}
      </AlertDescription>
    </Alert>
    <div className="flex flex-wrap items-center justify-end gap-2">
      <CollapsibleTrigger render={<Button type="button" variant={action ? 'outline' : 'default'}/>}>
        {text.details}<ChevronDownIcon data-icon="inline-end" aria-hidden/>
      </CollapsibleTrigger>
      {action && <Button type="button" disabled={busy} onClick={() => onAction(action)}>
        {busy && <Spinner data-icon="inline-start"/>}{actionLabels[action]}
      </Button>}
    </div>
    <CollapsibleContent className="flex flex-col gap-2 rounded-lg border p-3">
      {(failed || completed) && <dl className="grid gap-2 text-sm">
        {failed && <div><dt className="text-muted-foreground">{text.failedStage}</dt><dd>{text.stages[failed]}</dd></div>}
        {completed && <div><dt className="text-muted-foreground">{text.lastCompleted}</dt><dd>{text.stages[completed]}</dd></div>}
      </dl>}
      <Button type="button" variant="link" className="self-start px-0" onClick={download}>
        <DownloadIcon data-icon="inline-start" aria-hidden/>{text.download}
      </Button>
    </CollapsibleContent>
  </Collapsible>;
}
