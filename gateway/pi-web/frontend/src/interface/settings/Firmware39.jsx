import { LoadingPanel } from '@/components/ui/workspace-loading'
import { useLayoutEffect, useState } from 'react';
import operations from '@/locales/workspace-operations.catalog';
import { AtomUsbPicker } from '@/components/atom-usb-picker';
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { useLiveSettings } from '@/hooks/use-live-settings';
import { firmwareAttemptDestination } from '@/lib/firmware-attempts';
import { workspaceTab } from '@/lib/help-destinations';
import { record, string } from '@/lib/settings-api';
import { AdminConfirmation } from '@/interface/controls/review/admin-primitives.jsx';
import admin from '@/review/admin-copy.catalog';
import copy from '@/review/firmware-copy.catalog';
import { FirmwareUpdate } from './Firmware39Update.jsx';

const endpoint = '/api/config/lora/firmware/';
const paths = { check: 'comprobar', disable_auto: 'automatico/desactivar', cancel: 'difusion/cancelar' };
const results = { check: copy.checkRequested, disable_auto: copy.autoDisabled, cancel: copy.cancelled };

function initialSettings() {
    const params = new URLSearchParams(location.search);
    const attempt = firmwareAttemptDestination(`firmware:${params.get('firmwareChannel')}:${params.get('attempt')}`);
    const campaign = params.get('campaign');
    if (params.get('section') === 'firmware') {
        if (attempt) return {
            'firmware-target': attempt.channel === 'usb' ? 'usb' : 'mesh',
            'firmware-attempt-id': attempt.id
        };
        if (campaign && /^[0-9a-f]{32}$/.test(campaign))
            return { 'firmware-target': 'mesh', 'firmware-open-id': campaign };
    }
    return { 'firmware-target': workspaceTab('firmware') === 'usb' ? 'usb' : 'mesh' };
}

export function Firmware39({ onDirty }) {
    const [values, setValues] = useState(initialSettings);
    const [pending, setPending] = useState(null);
    const [checking, setChecking] = useState(null);
    const [description, describe] = useState('');
    const { atomPicker, ...remote } = useLiveSettings('firmware', true, describe, () => {});
    const broadcast = useGatewayResource(endpoint + 'difusion', 5000);
    const current = !broadcast.error && !broadcast.loading && !remote.busy && !remote.loading && !remote.error;
    const source = broadcast.data?.nodos ?? remote.data?.data.nodes ?? [];
    const nodes = source.map(row => {
        const id = string(row.node_id);
        return { ...row, id, name: string(row.name) || admin.node.nodeLabel.replace('{number}', id),
            checking: checking !== null && checking === row.job_id };
    });
    const target = remote.usbOpen ? remote.usbIdentity : null;
    const available = string(broadcast.data?.version ?? remote.data?.data.version);
    const usbVersion = remote.firmwareInfo.flash_ready === true ? string(remote.firmwareInfo.version) : '';
    const notes = remote.firmwareInfo.release_notes;
    const dirty = !!values['firmware-draft'] || remote.busy;
    useLayoutEffect(() => { onDirty?.(dirty); }, [onDirty, dirty]);
    const set = (key, value) => setValues(prev => ({ ...prev, [key]: value }));

    const post = async (path, body, message) => {
        await remote.post(endpoint + path, body, message);
        broadcast.refresh();
    };
    const action = async (name, row) => {
        if (!current) return;
        if (name === 'send') {
            setPending({
                title: admin.firmware.send, detail: admin.firmware.direct,
                execute: () => post('seleccion', {
                    origins: [Number(row.node_id)], expected_version: available, auto_install: false, allow_duty_override: false
                })
            });
            return;
        }
        if (!Object.hasOwn(paths, name)) return;
        if (name === 'check') setChecking(row.job_id);
        try {
            await post(paths[name], { id: row.job_id, origin: row.node_id }, results[name]);
        } finally {
            setChecking(null);
        }
    };
    function install(row) {
        if (!current || !row.can_install) return;
        const detail = copy.installSummary.replace('{node}', row.name)
            .replace('{installed}', string(row.installed_version, admin.unknown).split('+')[0])
            .replace('{version}', string(record(row.operation).version, admin.unknown).split('+')[0]);
        setPending({
            title: admin.firmware.install, detail, confirm: copy.start,
            execute: () => post(row.broadcast ? 'difusion/instalar' : 'instalar',
                { id: row.job_id, origin: row.node_id })
        });
    }
    function confirmUsb(radio) {
        if (!target || !current || (!radio && !usbVersion)) return;
        const name = string(target.name ?? target.node_name, copy.unnamed);
        const title = radio ? copy.updateRak : admin.firmware.install;
        const detail = radio ? operations.nodeRadio.confirm : copy.usbConfirm.replace('{node}', name)
            .replace('{installed}', string(target.version, admin.unknown).split('+')[0]).replace('{version}', usbVersion.split('+')[0]);
        setPending({
            title, detail, confirm: radio ? title : copy.start, protected: true, usb: !radio,
            execute: () => radio ? remote.prepareRak() : remote.firmwareUsb(usbVersion)
        });
    }

    if ((!remote.data && remote.loading) || (!broadcast.data && broadcast.loading)) return <LoadingPanel />;
    return <div className="firmware39">
      {remote.error && <p role="alert">{remote.error}</p>}
      <FirmwareUpdate values={values} set={set} nodes={nodes} current={current}
        usb={!!target} usbIdentity={target} available={usbVersion}
        notes={Array.isArray(notes) ? notes.join('\n') : ''}
        onIdentifyUsb={remote.identify} onInstallUsb={() => confirmUsb(false)} onPrepareRak={() => confirmUsb(true)}
        onInstall={install} onAction={action} onCampaignSaved={() => set('firmware-draft', '')}/>
      <AtomUsbPicker ref={atomPicker} identifyOnOpen/>
      <AdminConfirmation confirmation={pending} operationBusy={remote.busy}
        operationText={description} firmwareProgress={pending?.usb ? remote.flashProgress : null}
        operationProgress={pending?.usb ? null : remote.operationProgress}
        close={() => { if (!remote.busy) setPending(null); }}/>
    </div>;
}
