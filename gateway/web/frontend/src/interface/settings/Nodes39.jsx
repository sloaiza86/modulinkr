import operationLabels from '@/locales/node-operations.catalog';
import { Changes52 } from "@/interface/settings/Work52.jsx";
import { AtomUsbPicker } from '@/components/atom-usb-picker';
import { useLiveSettings } from '@/hooks/use-live-settings';
import { useGatewayResource } from '@/hooks/use-gateway-resource';
import { nodeNetworkValues, nodeNetworkDifferences, record } from '@/lib/settings-api';
import { gatewayRequest } from '@/lib/workspace-api';
import { useCurrentNetwork, useSession } from '@/interface/session';
import { activationChoices } from '@/lib/node-activation';
import { workspaceTab } from '@/lib/help-destinations';
import { nodeBackupCopy } from '@/lib/node-backup';
import { nodeFieldErrors, nodeDraftErrors } from '@/review/node-validation';
import { deadlinePassed, reviewDeadline } from '@/review/lirki-model';
import lirki from '@/review/lirki.catalog';
import { ConfigurationTransfer } from "@/interface/settings/Transfer42.jsx";
import { transferCopy } from "@/interface/settings/transfer42.catalog.js";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { NodeEditorReview } from "@/interface/controls/review/settings-node.jsx";
import { AdminChoicesContext } from "@/review/admin-choices-context.ts";
import { AdminSurfaceContext } from "@/review/admin-surface-context.ts";
import { ReviewValidationContext } from "@/review/review-validation-context.ts";
import { AdminConfirmation } from "@/interface/controls/review/admin-primitives.jsx";
import { buildNodeExample, duplicateReadId, importNodeExample } from "@/review/settings-model";
import { emptyNodeValues, occupiedNodeId } from "@/lib/node-drafts";
import { locationValues, validateNodeLocation } from "@/lib/node-location.ts";
import catalog from "@/review/admin-fields.catalog";
import { liveCopy as copy } from '@/review/live-copy';
import { toast } from "@/interface/context.js";
import { Card } from "@/components/ui/card.tsx";
const f = catalog.fields;
const defaults = Object.fromEntries(Object.entries(f)
    .filter(([name]) => name.startsWith('f-') && name !== 'f-preview')
    .map(([name, row]) => [name, row.type === 'checkbox' ? row.checked : /pass|key|user|apn|broker/.test(name) ? '' : row.value]));
const cellKeys = ['f-apn', 'f-apnuser', 'f-apnpass', 'f-mdebug', 'f-nbrelay', 'f-relayqueue', 'f-mbroker', 'f-mport', 'f-mtls', 'f-muser', 'f-mpass'];
function makeDraft(profile = {}, source = 'local', target = '', config = null, uid) {
    const imported = config && Object.keys(record(config.node)).length ? importNodeExample(config) : null;
    const values = {
        ...emptyNodeValues(defaults, profile), ...locationValues({}), ...imported?.values,
        'f-fuente': source, 'f-lora-nodo': String(target),
    };
    const draft = imported ? { devices: imported.devices, base: imported.base } : { devices: [], base: {} };
    return { values, draft, step: 0, errors: {}, uid, originalId: imported?.base.node?.id,
        baseline: JSON.stringify([values, draft]) };
}

const emptyNodeChoices = [];

function useNodeChoices(options, taskTarget, activation) {
    return useMemo(() => {
        const list = taskTarget ? options.filter(row => Number(row.value) === taskTarget.origin &&
            (!taskTarget.identity || row.uid === taskTarget.identity)) : options;
        return { 'f-lora-nodo': activation
            ? activationChoices(list, activation, nodeBackupCopy.activation.inactive) : list };
    }, [options, activation, taskTarget]);
}

export function Nodes39({ go, onDirty, equipment, onBusy52 }) {
    const { access, account } = useSession();
    const networkData = useCurrentNetwork();
    const host = useRef(null);
    const taskTarget = equipment?.live;
    const [restore] = useState(() => {
        if (equipment || workspaceTab('nodes') !== 'edit') return null;
        const params = new URLSearchParams(location.search);
        const node = Number(params.get('readNode')), id = Number(params.get('readId'));
        return Number.isInteger(node) && node > 0 && node < 255 && Number.isSafeInteger(id) && id > 0 ? { node, id } : null;
    });
    const firstRadio = restore?.node || (taskTarget?.radio && taskTarget.origin);
    const editing = taskTarget ? !!taskTarget.origin : workspaceTab('nodes') === 'edit';
    const initial = firstRadio ? 'edit:lora:' + firstRadio : editing ? 'edit:local' : 'new';
    const [key, setKey] = useState(initial);
    const [cache, write] = useState(() => ({
        [initial]: makeDraft({}, firstRadio ? 'lora' : 'local', firstRadio || ''),
    }));
    const lastEdit = useRef(editing ? initial : 'edit:local');
    const [confirmation, ask] = useState(null);
    const [reading, setReading] = useState(false);
    const [submitting, setSubmitting] = useState(false);
    const [finished, setFinished] = useState(false);
    const pending = useRef(null);
    const lock = useRef(false);
    const notice = title => { if (title) toast.add({ type: 'info', title, timeout: 6000 }); };
    const { atomPicker, ...remote } = useLiveSettings('nodes', true, notice, () => {});
    const { values, draft, step, errors, originalId, uid } = cache[key];
    const task = key === 'new' ? 'new' : 'edit';
    const source = values['f-fuente'];
    const local = source === 'local';
    const profile = remote.data?.data;
    const busy = remote.busy || submitting || reading;
    const allowActivation = !equipment && access.admin && !local;
    const registry = useGatewayResource(allowActivation ? '/api/node-backups/inactive' : null);
    const identities = useGatewayResource(local && remote.usbIdentity?.device_uid ? '/api/identidad/estado' : null);
    const origin = Number(values['f-id']);
    const binding = identities.data?.bindings.find(item => item.origin === origin);
    const existingUid = task === 'edit' && !identities.loading && !identities.error && !binding?.conflict
        ? binding?.device_uid : undefined;
    const connectedUid = remote.usbOpen && remote.usbIdentity?.device_uid;
    const checkRadio = local && connectedUid && existingUid !== connectedUid && profile?.source === 'gateway';
    const replacement = remote.nodeBackup.value;
    const reserved = !equipment && local && replacement?.replacementOperationId && replacement.nodeId === origin &&
        replacement.deviceUid === connectedUid && replacement.state !== 'unavailable';
    const replacing = reserved && (replacement.state === 'missing' ||
        replacement.state === 'replacementReady' && !replacement.revision?.credentials_complete);
    const refreshIdentity = identities.refresh;
    useEffect(() => {
        if (replacement?.replacementOperationId && replacement.state === 'pending') refreshIdentity();
    }, [replacement?.replacementOperationId, replacement?.state, refreshIdentity]);

    const options = remote.data?.choices['f-lora-nodo'] ?? emptyNodeChoices;
    const choices = useNodeChoices(options, taskTarget, allowActivation ? registry.data : null);
    const network = {
        valid: profile?.source === 'gateway' && !remote.error,
        differences: profile && Object.keys(draft.base).length
            ? nodeNetworkDifferences(values, profile).map(k => f[k]?.label || k) : [],
        adopt: () => { if (profile?.source === 'gateway') patch({values: {...values, ...nodeNetworkValues(profile)}}); },
    };
    const changed = entry => entry.baseline !== JSON.stringify([entry.values, entry.draft]);
    const dirty = Object.values(cache).some(changed);
    useLayoutEffect(() => onDirty?.(dirty), [dirty, onDirty]);
    useEffect(() => {
        onBusy52?.(busy || !!confirmation);
        return () => onBusy52?.(false);
    }, [busy, confirmation, onBusy52]);
    const update = apply => write(previous => ({ ...previous, [key]: apply(previous[key]) }));
    const patch = changes => update(entry => ({ ...entry, ...changes }));
    const set = (name, value) => update(entry => {
        const errors = { ...entry.errors };
        delete errors[name];
        return { ...entry, errors, values: { ...entry.values, [name]: value } };
    });
    const setDraft = next => update(entry => ({ ...entry, draft: typeof next === 'function' ? next(entry.draft) : next }));
    function move(next, entry) {
        if (next !== 'new') lastEdit.current = next;
        const radio = next.startsWith('edit:lora:');
        write(previous => ({ ...previous, [next]: entry ?? previous[next] ??
            makeDraft(remote.data?.values, radio ? 'lora' : 'local', radio ? next.split(':')[2] : '') }));
        setKey(next);
    }
    const setStep = step => {
        patch({ step });
        requestAnimationFrame(() => {
            const el = host.current?.querySelector('.node-layout39');
            if (el && el.getBoundingClientRect().top < 0)
                el.scrollIntoView({ block: 'start', behavior: 'instant' });
        });
    };
    const target = (_, value) => {
        if (busy || (equipment && value === 'lora' && !firstRadio)) return;
        move(value === 'local' ? 'edit:local' : 'edit:lora:' + (firstRadio || ''));
    };
    function resolveRead(edit) {
        const config = pending.current;
        pending.current = null;
        if (edit && config) move('edit:local', makeDraft(remote.data?.values, 'local', '', config));
        else move('new', makeDraft(remote.data?.values));
    }
    async function read(prepare, selectedId, originalRead) {
        if (lock.current || !network.valid) return null;
        const selected = local ? '' : String(selectedId ?? values['f-lora-nodo']);
        const device = options.find(row => row.value === selected);
        if (!local && (!device || (taskTarget && (Number(selected) !== taskTarget.origin || device.uid !== taskTarget.identity)))) {
            notice(lirki.tasks.ui.nodeMismatch);
            return null;
        }
        lock.current = true;
        setReading(true);
        try {
            let summary;
            const config = await remote.readNode({ ...values, 'f-lora-nodo': selected }, true, prepare, originalRead,
                message => { summary = message; });
            if (!config) return null;
            const configured = !!Object.keys(record(config.node)).length;
            const id = Number(record(config.node).id);
            if ((!prepare && !configured) || (!local && id !== Number(selected)) || (taskTarget?.origin && id !== taskTarget.origin)) {
                notice(lirki.tasks.ui.nodeMismatch);
                return null;
            }
            if (prepare) pending.current = config;
            else {
                const entry = makeDraft(remote.data?.values, source, selected, config, device?.uid);
                if (equipment?.answer.action === 'device_config') entry.step = 2;
                move(local ? 'edit:local' : 'edit:lora:' + selected, entry);
            }
            notice(summary || (configured ? copy.configurationRead.complete : copy.configurationRead.selected));
            return { configured };
        } catch { notice(copy.node.invalidJson); return null; }
        finally { lock.current = false; setReading(false); }
    }
    const restored = useRef(false);
    useEffect(() => {
        if (!restore || restored.current || !network.valid || busy || dirty || key !== initial ||
            !options.some(item => item.value === String(restore.node))) return;
        restored.current = true;
        void read(false, restore.node, restore.id);
    });
    function identify(_, prepare, selectedId, originalRead) {
        const nextKey = local ? key : 'edit:lora:' + selectedId;
        if (!cache[nextKey] || !changed(cache[nextKey])) return read(prepare, selectedId, originalRead);
        if (originalRead) { notice(operationLabels.draft); return null; }
        return new Promise(resolve => {
            let started = false;
            ask({ title: transferCopy.resetTitle, detail: transferCopy.resetDetail, confirm: copy.node.import, source42: source,
                execute: () => { started = true; resolve(read(prepare, selectedId)); },
                cancel: () => { if (!started) resolve(null); } });
        });
    }
    const validate = (all = false) => {
        const fields = all ? Object.keys(f).filter(name => name.startsWith('f-') && !['f-fuente', 'f-lora-nodo', 'f-seckey', 'f-class'].includes(name) && (values['f-type'] === 'super_node' || !cellKeys.includes(name))) :
            Array.from(host.current?.querySelectorAll('[id^="admin-f-"]:not([disabled]):not([readonly])') ?? []).map(el => el.id.slice(6));
        const next = nodeFieldErrors(values, fields);
        let duplicate;
        if (all || step >= 2) {
            duplicate = duplicateReadId(draft.devices);
            const current = buildNodeExample(values, draft.devices, draft.base);
            Object.assign(next, nodeDraftErrors(values, draft.devices, current), validateNodeLocation(current));
        }
        if (!replacing && occupiedNodeId(values['f-id'], options.map(entry => entry.value), originalId))
            next['f-id'] = copy.node.idOccupied;
        patch({ errors: next });
        const bad = Object.keys(next)[0];
        if (!bad && duplicate === undefined)
            return true;
        const first = ['f-id', 'f-name', 'f-type', 'f-desc'];
        setStep(!bad || !bad.startsWith("f-") || /^f-(location|baud|parity|stopbits|mbdebug)/.test(bad) ? 2 : first.includes(bad) ? 0 : 1);
        toast.add({ type: 'error', title: copy.validation.title, description: duplicate === undefined ? next[bad] || copy.validation.help : copy.node.duplicateReadId.replace('{id}', () => duplicate), timeout: 6000 });
        if (bad)
            requestAnimationFrame(() => document.getElementById('admin-' + bad)?.focus());
        return false;
    };
    async function send(deadline, prep) {
        if (lock.current || finished) return;
        lock.current = true;
        setSubmitting(true);
        let claimed = false;
        try {
            const config = buildNodeExample(values, draft.devices, draft.base);
            if (deadlinePassed(deadline)) return notice(lirki.tasks.state.expired);
            const selectedUid = local ? connectedUid : uid;
            if (!local || equipment) {
                const state = await gatewayRequest('/api/identidad/estado');
                const current = state.bindings.find(item => item.origin === origin);
                if (!selectedUid || ((!local || taskTarget?.origin) && !current) ||
                    (current && (current.conflict || current.device_uid !== selectedUid)) ||
                    (taskTarget?.origin && (origin !== taskTarget.origin || selectedUid !== taskTarget.identity)) ||
                    (!local && Number(values['f-lora-nodo']) !== origin)) {
                    notice(lirki.tasks.ui.nodeMismatch);
                    return;
                }
            }
            if (equipment) {
                if (local && prep !== remote.preparationNeeded) return notice(lirki.tasks.ui.nodeMismatch);
                await equipment.confirm(local ? 'usb' : 'lora');
                claimed = true;
                if (deadlinePassed(deadline)) return notice(lirki.tasks.state.expired);
            }
            const result = await remote.saveNode(values, config, existingUid);
            if (result) patch({ originalId: origin, baseline: JSON.stringify([values, draft]) });
            else if (claimed) notice(lirki.tasks.state.uncertain);
        } catch { notice(claimed ? lirki.tasks.state.uncertain : lirki.tasks.state.not_applied); }
        finally {
            if (claimed) setFinished(true);
            lock.current = false;
            setSubmitting(false);
        }
    }
    function save() {
        if (busy || !network.valid || finished || !validate(true)) return;
        if (local && (identities.loading || identities.error || !connectedUid ||
            (taskTarget?.identity && taskTarget.identity !== connectedUid) ||
            (!replacing && (binding?.conflict || (binding && binding.device_uid !== connectedUid))))) {
            notice(lirki.tasks.ui.nodeMismatch);
            return;
        }
        if (checkRadio && !remote.nodeRadio.verify(origin)) return;
        const detail = transferCopy.request.replace('{name}', () => values['f-name'] || String(origin))
            .replace('{channel}', local ? transferCopy.usb : transferCopy.mesh);
        const deadline = reviewDeadline(90);
        const warning = local ? (remote.preparationNeeded ? copy.usbPreparation : copy.usbRadioCheck) : copy.node.reviewHelp;
        ask({ title: transferCopy.send, detail: [detail, warning].filter(Boolean).join(' '),
            confirm: transferCopy.send, execute: () => void send(deadline, remote.preparationNeeded) });
    }
    function confirmBackup(action, execute) {
        const backup = remote.nodeBackup.value;
        if (busy || confirmation || !backup || !connectedUid || backup.deviceUid !== connectedUid) return;
        const revision = backup.revision?.revision;
        const messages = nodeBackupCopy.confirmation;
        let text = messages.restore;
        if (action === 'resume') text = messages.resume;
        else if (action === 'save') text = revision ? messages.save : messages.newBackup;
        else if (backup.replacementOperationId) text = messages.replace;
        const detail = text.replace('{node}', String(backup.nodeId))
            .replace('{uid}', backup.deviceUid).replace('{revision}', String(revision));
        ask({ title: nodeBackupCopy[action], detail, execute });
    }
    function identityWarning() {
        if (reserved || !local || !connectedUid || !binding || identities.loading || identities.error) return;
        const other = binding.device_uid !== connectedUid;
        if (!binding.conflict && !other) return binding.catalog_mismatch ? {detail: copy.nodeIdentity.catalogMismatch} : undefined;
        const action = other ? copy.nodeIdentity.replace : copy.nodeIdentity.resolve;
        return {
            detail: (binding.conflict ? copy.nodeIdentity.inDispute : copy.nodeIdentity.assigned).replace('{node}', String(origin)),
            action: equipment ? undefined : action,
            onResolve: () => ask({ title: action, detail: copy.nodeIdentity.confirm.replace('{node}', String(origin)),
                confirm: action, protected: true, execute: () => void remote.resolveNodeIdentity(origin, binding.device_uid).then(refreshIdentity) }),
        };
    }
    function resetTarget() {
        move('edit:lora:', makeDraft(remote.data?.values, 'lora'));
        registry.refresh();
        remote.refresh();
        networkData.refresh();
    }
    const canSend = !busy && !finished && (local || access.allowed('lora.configure'));
    return <div ref={host} className="nodes39" data-current-step={step}>
      <AdminSurfaceContext.Provider value={true}><AdminChoicesContext.Provider value={choices}><ReviewValidationContext.Provider value={errors}>
       {remote.error && <p role="alert">{remote.error}</p>}
       <Card className="node-card39">
        <NodeEditorReview
          transfer={busy && !confirmation?.protected && remote.operationProgress &&
            <ConfigurationTransfer progress={remote.operationProgress} reading={reading} local={local} cancelRead={remote.cancelRead}/>}
          review52={equipment ? <Changes52 entry={cache[key]}/> : null}
          choices={choices['f-lora-nodo']} registry={allowActivation ? registry : null} resetTarget={resetTarget}
          contextKey={[account?.actorId, equipment?.chat, key, uid || connectedUid].join(':')}
          task={task} fixedTask={!!equipment} onTaskChange={next => { if (!busy && !equipment) move(next === 'new' ? 'new' : lastEdit.current); }}
          step={step} onStepChange={setStep} onTargetChange={target} values={values} draft={draft} setDraft={setDraft}
          set={set} validate={() => validate(false)} save={canSend ? save : undefined} notice={notice}
          onNetwork={() => go('mesh')} onDirty={() => {}} identify={identify} resolveRead={resolveRead}
          canRead={network.valid && !busy && !finished} usbSelected={!!connectedUid}
          mqttIdentity={record(remote.usbIdentity?.mqtt)} network={profile ? network : null}
          recovery={local && remote.recovery?.nodeId === origin ? remote.recovery : null}
          retryRecovery={busy ? undefined : remote.retryRecovery}
          nodeBackup={equipment ? null : remote.nodeBackup} confirmBackup={confirmBackup} nodeRadio={checkRadio ? remote.nodeRadio : undefined}
          identityWarning={identityWarning()}/>
       </Card>
       <AdminConfirmation confirmation={confirmation} close={() => { confirmation?.cancel?.(); ask(null); }}
          operationBusy={busy} operationProgress={remote.operationProgress}/>
       <AtomUsbPicker ref={atomPicker} identifyOnOpen/>
      </ReviewValidationContext.Provider></AdminChoicesContext.Provider></AdminSurfaceContext.Provider>
    </div>;
}
