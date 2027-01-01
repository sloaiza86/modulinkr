import { Download, RotateCcw } from "lucide-react";
import * as React from 'react';
import { ArrowRight, Save } from 'lucide-react';
import { AdminConfirmation, AdminField, AdminOperation } from "@/interface/controls/review/admin-primitives.jsx";
import { serviceStatus } from "@/review/settings-status";
import { ControlDescription } from "@/interface/controls/components/network/control-description.jsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { ItemGroup } from "@/components/ui/item.tsx";
import copy from "@/review/admin-copy.catalog";
import firmwareCopy from "@/review/firmware-copy.catalog";
import updatesCopy from "@/review/updates-copy.catalog";
import { connectionsCopy } from './services43.catalog';
import { notify } from './service-form';
import { useSession } from '@/interface/session';
import { useRadioInstallation, radioReady } from '@/interface/radio-installation';
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { gatewayErrorLabel } from '@/lib/workspace-api';
import { loadSettings, saveSettings } from '@/lib/settings-api';
import { versionWithoutBuild } from '@/lib/firmware-version';

function readRadio(_, signal) {
    return loadSettings('radio', signal);
}
const portField = 'radio-puertos';
export function Radio39({ onDirty, updatesOnly = false }) {
    const { access } = useSession();
    const install = access.allowed('firmware.install');
    const remote = useGatewayResource('/api/radio/estado', 5000, readRadio);
    const flash = useRadioInstallation(remote.refresh, 'radio');
    const data = remote.data?.data;
    const savedPort = remote.data?.values[portField] ?? '';
    const choices = remote.data?.choices[portField] ?? [];
    const [draft, setDraft] = React.useState(null);
    const [saving, setSaving] = React.useState(false);
    const port = draft ?? savedPort;
    const installed = data?.installed_version ? versionWithoutBuild(data.installed_version) : copy.unknown;
    const available = data?.available_version ? versionWithoutBuild(data.available_version) : copy.unknown;
    const notes = data?.release_notes?.join('\n');
    const [confirmation, setConfirmation] = React.useState(null);
    const focusTarget = React.useRef(null);
    const recoveryRow = React.useRef(null);
    const versions = React.useRef(null);
    const fresh = !!data && !remote.error;
    const status = serviceStatus('radio', { current: fresh, connected: data?.connected, configured: !!savedPort });
    const dirty = port !== savedPort;
    const busy = !!flash.phase || saving;
    const locked = !fresh || busy || data?.updating;
    const canFlash = install && !locked && !dirty && data?.port_present !== false && !!savedPort && data?.update_available && !!data.available_image_id && !!data.available_version;
    const canUpdate = canFlash && radioReady(data);
    if (draft !== null && savedPort === draft) setDraft(null);
    React.useLayoutEffect(() => onDirty(dirty || busy), [dirty, busy, onDirty]);
    async function save() {
        if (locked || !dirty || !choices.some(option => option.value === port)) return;
        setSaving(true);
        try {
            const result = await saveSettings('radio', { [portField]: port });
            if (!result?.ok || result.port !== port) throw new Error('radio_port_unconfirmed');
            notify(connectionsCopy.saved);
        } catch (reason) {
            notify(gatewayErrorLabel(reason, connectionsCopy.saveFailed), 'error');
        } finally {
            setSaving(false);
            remote.refresh();
        }
    }
    function ask(recovery, source) {
        if (recovery ? !canFlash : !canUpdate) return;
        focusTarget.current = source;
        const image = { version: data.available_version, sha256: data.available_image_id, port: savedPort };
        setConfirmation({
            title: recovery ? copy.radio.recover : copy.radio.update,
            confirm: recovery ? copy.radio.recover : updatesCopy.install,
            detail: recovery ? copy.radio.recoverImpact : copy.radio.impact,
            protected: true,
            danger: true,
            execute: () => flash.start(image, recovery),
        });
    }
    return (<div className="radio39">
      <div className="radio39-grid">
        {!updatesOnly ? <Card className="radio39-panel">
          <CardHeader>
            <CardTitle role="heading" aria-level={2}>{copy.radio.connectionTab}</CardTitle>
            <CardAction>
              <Badge role="status" variant={status.variant} wrap>{copy.statuses.labels[status.label]}</Badge>
            </CardAction>
          </CardHeader>
          <CardContent className="radio39-body">
            {remote.error && <p role="alert">{remote.error}</p>}
            <AdminField name={portField} values={{ [portField]: port }} options={choices}
              disabled={locked} set={(_, value) => setDraft(String(value))} description={copy.radio.portHelp}/>
            <div className="radio39-actions">
              <Button variant="outline" disabled={!dirty || busy} onClick={() => setDraft(null)}>{copy.actions.reset}</Button>
              <Button disabled={!dirty || locked || !choices.some(option => option.value === port)} onClick={save} data-fw41-action="save"><Save data-icon="inline-start" aria-hidden="true"/>{copy.actions.saveConnection}</Button>
            </div>
          </CardContent>
        </Card> : <>
        <Card className="radio39-panel">
          <CardHeader>
            <CardTitle role="heading" aria-level={2}>{copy.radio.firmware}</CardTitle>
          </CardHeader>
          <CardContent className="radio39-body">
            {remote.error && <p role="alert">{remote.error}</p>}
            <div className="radio39-versions" ref={versions} tabIndex={-1} role="group" aria-label={copy.radio.firmware}>
              <dl>
                <div>
                  <dt>{copy.firmware.installed}</dt>
                  <dd>{installed}</dd>
                </div>
                <div>
                  <dt>{copy.firmware.available}
                    {notes && <ControlDescription label={firmwareCopy.viewChanges} description={notes} size="icon-sm"/>}
                  </dt>
                  <dd>{available}</dd>
                </div>
              </dl>
              {canUpdate && <ArrowRight className="radio39-arrow" aria-hidden="true" size={20}/>}
            </div>
            <div className="radio39-actions">
              {install && <Button disabled={!canUpdate} onClick={event => ask(false, event.currentTarget)}><Download data-icon="inline-start" aria-hidden="true"/>{copy.radio.update}</Button>}
            </div>
          </CardContent>
        </Card>
        {install && <Card className="radio39-recovery">
          <CardContent>
            <ItemGroup ref={recoveryRow}>
              <AdminOperation disabled={!canFlash} title={copy.radio.recoverTitle} description={copy.radio.recoverDescription} action={<><RotateCcw data-icon="inline-start" aria-hidden="true"/>{copy.radio.recover}</>} onAction={() => ask(true, recoveryRow.current?.querySelector('button') ?? null)}/>
            </ItemGroup>
          </CardContent>
        </Card>}
        </>}
      </div>
      <AdminConfirmation confirmation={flash.resumed ? { protected: true, resumed: true } : confirmation} operationBusy={busy} firmwareProgress={flash.report} finalFocus={() => focusTarget.current?.disabled ? versions.current : focusTarget.current} close={() => {
            if (busy)
                return;
            setConfirmation(null);
            flash.reset();
        }}/>
    </div>);
}
