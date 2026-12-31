import copy from '@/review/admin-copy.catalog.ts'
import firmwareCopy from '@/review/firmware-copy.catalog.ts'
import usbConfigurationCopy from '@/locales/usb-configuration.catalog.ts'
import atomUsbCopy from '@/locales/atom-usb.catalog.ts'
import type { UsbFlashProgress } from '@/lib/usb-flash-progress'
import { toast } from '@/components/ui/toast-manager'
import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react'
import { useNodeBackupState } from './use-node-backup-state'
import { operationText } from '@/lib/node-operations'
import operationLabels from '@/locales/node-operations.catalog'
import { loadSettings, pollJob, queueConfiguration, record, saveSettings, settingsBody, string, nodeNetworkDifferences } from '@/lib/settings-api'
import type { Data, SettingsData } from '@/lib/settings-api'
import type { Values } from '@/review/admin-primitives'
import { gatewayFailureText, GatewayRequestError, gatewayPost, gatewayRequest } from '@/lib/workspace-api'
import workspaceOperationsCopy from '@/locales/workspace-operations.catalog'
import { firmwareVersionLabel } from '@/lib/firmware-version'
import { firmwareAttemptBlocked } from '@/lib/firmware-attempts'
import { UsbFirmwareFailure, usbFirmwareAttempt } from '@/lib/firmware-usb-attempt'
import { UsbConfig, flashNodeForConfiguration, installAtomFirmwareUsb, usbPreparationNeeded } from '@/lib/usb-config'
import { liveCopy } from '@/review/live-copy'
import type { AtomUsbPickerHandle } from '@/components/atom-usb-picker'
import { commitSignedNodeReplacement, nodeBackupCopy, nodeBackupPost, nodeBackupStatus, nodeReplacementMqttAck, nodeReplacementMqttCommit, nodeReplacementMqttIdentity, nodeReplacementMqttPrepare, nodeReplacementPermit, nodeReplacementPost, recordUsbNodeBackup, reserveNodeReplacement, restoreNodeBackup as fetchNodeBackup } from '@/lib/node-backup'
import { nodeReplacementMqttResumeCommit, nodeReplacementMqttResumePrepare, nodeReplacementMqttResumeStatus } from '@/lib/node-backup'
import type { NodeBackupControls, NodeBackupState, NodeBackupRevision, NodeReplacement } from '@/lib/node-backup'
import { importNodeExample } from '@/review/settings-model'
import { radioIssue, requireNodeRadio, type NodeRadioCheck, type RadioSelection } from '@/lib/node-radio'

type MeshRead = { id: number; queued: boolean }

const operationCopy = workspaceOperationsCopy.configuration

export function useLiveSettings(page: string, enabled: boolean, notice: (text: string) => void,
                                onLoaded: (settings: SettingsData) => void) {
  const receive = useEffectEvent(onLoaded)
  const [usbOpen, setUsbOpen] = useState(false)
  const [snapshot, setSnapshot] = useState<{ page: string; revision: number; value: SettingsData } | null>(null)
  const [issue, setIssue] = useState<{ page: string; revision: number; message: string } | null>(null), [busy, setBusy] = useState(false)
  const [revision, setRevision] = useState(0), [usbIdentity, setUsbIdentity] = useState<Data | null>(null)
  const [operationProgress, setOperationProgress] = useState<{
    description: string
    value: number | null
    meshRead?: MeshRead
    transport?: string
  } | null>(null)
  const [flashProgress, setFlashProgress] = useState<UsbFlashProgress | null>(null)
  const [firmwareInfo, setFirmwareInfo] = useState<Data>({})
  const activePage = useRef({ page, enabled })
  const atomPicker = useRef<AtomUsbPickerHandle | null>(null)
  const operationTrigger = useRef<HTMLElement | null>(null)
  const busyRef = useRef(false), usb = useRef<UsbConfig | null>(null), lifetime = useRef(new AbortController())
  const refresh = useCallback(() => setRevision(value => value + 1), [])
  const { backup: nodeBackupValue, setBackup: setNodeBackupValue, recovery, setRecovery } =
    useNodeBackupState(page === 'nodes' && enabled)
  const [radioSelection, setRadioSelection] = useState<RadioSelection | null>(null)
  const nodeRadio: NodeRadioCheck = {
    deviceUid: string(usbIdentity?.device_uid), region: string(snapshot?.value.data.region),
    selected: radioSelection, change: setRadioSelection,
    verify(origin) {
      const { deviceUid, region } = nodeRadio
      if (!radioIssue(radioSelection, deviceUid, region)) return true
      void run(() => requireNodeRadio(radioSelection, deviceUid, region, origin))
      return false
    },
  }
  const nodeBackupRead = useRef(0)
  const nodeReplacement = useRef<NodeReplacement | null>(null)
  useEffect(() => {
    lifetime.current = new AbortController()
    return () => { lifetime.current.abort(); void usb.current?.close().catch(() => {}); usb.current = null }
  }, [])
  useEffect(() => {
    if (activePage.current.page !== page || activePage.current.enabled !== enabled) atomPicker.current?.cancel()
    activePage.current = { page, enabled }
    if ((!enabled || !["nodes", "firmware", "diagnostic"].includes(page)) && !busyRef.current) { void usb.current?.close().catch(() => {}); usb.current = null }
    if (!enabled) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    const load = async () => {
      try {
        const signal = page === 'radio' ? AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]) : controller.signal
        const value = await loadSettings(page, signal)
        if (!controller.signal.aborted) {
          setSnapshot({ page, revision, value })
          setIssue(null)
          receive(value)
        }
      } catch (reason) {
        if (!controller.signal.aborted) {
          setIssue({ page, revision, message: gatewayFailureText(reason, 'read') })
        }
      } finally {
        if (page === 'radio' && !controller.signal.aborted) timer = setTimeout(load, 5000)
      }
    }
    void load()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [page, enabled, revision])
  const run = async <T,>(operation: () => Promise<T>, message?: string, transient = true): Promise<T | null> => {
    if (busyRef.current) return null
    const trigger = document.activeElement instanceof HTMLElement ? document.activeElement : null
    operationTrigger.current = trigger
    busyRef.current = true; setBusy(true); setOperationProgress(null); notice('')
    try { const result = await operation(); if (!lifetime.current.signal.aborted) { if (message) { if (transient) { notice(''); toast.add({ type: 'success', title: message, timeout: 6000 }) } else notice(message) }; refresh() } return result }
    catch (reason) {
      if (!lifetime.current.signal.aborted) {
        if (reason instanceof DOMException && reason.name === 'NotFoundError') {
          requestAnimationFrame(() => { if (trigger?.isConnected && !trigger.matches(':disabled')) trigger.focus() })
          return null
        }
        const message = gatewayFailureText(reason, 'write')
        setOperationProgress({description:message,value:null}); notice(''); toast.add({ type: 'error', title: message, timeout: 6000 })
      }
      refresh(); return null
    }
    finally { busyRef.current = false; if (!activePage.current.enabled || !["nodes", "firmware", "diagnostic"].includes(activePage.current.page)) { void usb.current?.close().catch(() => {}); usb.current = null } if (!lifetime.current.signal.aborted) setBusy(false) }
  }
  const releaseUsb = async () => {
    const current = usb.current
    usb.current = null
    setUsbIdentity(null)
    setUsbOpen(false)
    await current?.close().catch(() => {})
  }
  const chooseAtom = async (allowPreparation = false) => {
    const context = activePage.current
    const signal = lifetime.current.signal
    setRadioSelection(null)
    await releaseUsb()
    const picker = atomPicker.current
    const stillActive = () => !signal.aborted && activePage.current.enabled && activePage.current.page === context.page
    if (!picker || !stillActive()) throw new DOMException('USB selection cancelled', 'NotFoundError')
    const chosen = await picker.choose(allowPreparation, operationTrigger.current)
    if (!stillActive()) {
      await chosen.session.close().catch(() => {})
      throw new DOMException('USB selection cancelled', 'NotFoundError')
    }
    usb.current = chosen.session
    chosen.session.onConnectionChange = open => {
      if (!signal.aborted && usb.current === chosen.session) setUsbOpen(open)
    }
    setUsbOpen(chosen.session.isOpen())
    return chosen
  }
  const replacementState = (replacement: NodeReplacement, state: NodeBackupState['state']) => {
    setNodeBackupValue({ nodeId: replacement.nodeId, deviceUid: replacement.deviceUid, state,
      revision: replacement.revision, replacementOperationId: replacement.operationId })
  }
  const replacementCompleted = async (session: UsbConfig, replacement: NodeReplacement, config: Data) => {
    setRecovery(await session.prepareRecovery(replacement.nodeId, replacement.deviceUid))
    nodeReplacement.current = null
    nodeBackupRead.current++
    replacementState(replacement, 'pending')
    const description = replacement.revision?.credentials_complete ? nodeBackupCopy.restored : copy.configurationWrite.complete
    setOperationProgress({ description, value: 100 })
    return config
  }
  const waitForReplacement = async <T,>(session: UsbConfig, request: () => Promise<T>, ready: (result: T) => boolean) => {
    const deadline = Date.now() + 15000
    while (session.isOpen() && !lifetime.current.signal.aborted && Date.now() < deadline) {
      const result = await request()
      if (ready(result)) return result
      await new Promise(resolve => setTimeout(resolve, 750))
    }
    return null
  }
  const resumeMqttNodeReplacement = async (session: UsbConfig, replacement: NodeReplacement, bootId: number, configuration: string) => {
    const challenge = await session.requestReplacementMqttResume(replacement.operationId, replacement.deviceUid)
    const scope = { ...challenge, boot_id: bootId, configuration }
    const prepared = await nodeReplacementMqttResumePrepare(replacement, scope)
    const signature = await session.proveReplacementMqttResume(prepared.ticket, prepared.fingerprint)
    const committed = await waitForReplacement(session, () => nodeReplacementMqttResumeCommit(replacement, scope, signature),
      result => result.state === 'transfer_recorded')
    if (!committed || committed.state !== 'transfer_recorded') return false
    await session.applyReplacementMqttResume(committed.ticket)
    return true
  }
  const confirmMqttNodeReplacement = async (session: UsbConfig, replacement: NodeReplacement, bootId: number,
                                            configuration: string, canResume: boolean) => {
    if (canResume) {
      const { state } = await nodeReplacementMqttResumeStatus(replacement, bootId, configuration)
      if (state === 'resume_ready') return resumeMqttNodeReplacement(session, replacement, bootId, configuration)
      if (state === 'waiting_for_expiry') return false
    }
    const { request_id, csr, catalog_tag } = await session.requestReplacementMqttIdentity(replacement.operationId, replacement.deviceUid)
    const scope = { boot_id: bootId, request_id, configuration }
    const offer = await waitForReplacement(session,
      () => nodeReplacementMqttIdentity(replacement, scope, { csr, catalog_tag }),
      result => result.replacement_state === 'cutover_pending' || result.probe_policy_applied === true)
    if (!offer) return false
    if (offer.replacement_state === 'pending_probe') {
      const probe = await session.proveReplacementMqtt('PROBE', { authority: offer.public_key, permit: offer.ticket, identity: offer.identity })
      if (!await waitForReplacement(session, () => nodeReplacementMqttAck(replacement, scope, 'probe', probe), Boolean)) return false
      const { ticket, cutover_challenge } = await nodeReplacementMqttPrepare(replacement, scope)
      const armed = await session.proveReplacementMqtt('PREPARE', { ticket, cutover_challenge })
      if (!await waitForReplacement(session, () => nodeReplacementMqttAck(replacement, scope, 'cutover', armed), Boolean)) return false
    }
    const committed = await waitForReplacement(session, () => nodeReplacementMqttCommit(replacement, scope),
      result => result.state === 'transfer_recorded')
    if (!committed || committed.state !== 'transfer_recorded') return false
    await session.applyReplacementMqtt(committed.ticket)
    return true
  }
  const finishNodeReplacement = async (session: UsbConfig, attached: Data, replacement: NodeReplacement) => {
    if (attached.device_uid !== replacement.deviceUid) throw new Error(nodeBackupCopy.identityChanged)
    if (attached.usb_replacement_network !== 1) throw new Error(usbConfigurationCopy.firmwareRequired)
    replacementState(replacement, 'waitingForUsb')
    const { operationId, deviceUid } = replacement
    const condition = await session.replacementStatus(operationId, deviceUid)
    if (condition === 'released') return replacementCompleted(session, replacement, await session.get())
    if (condition === 'none') {
      replacement.writeRequested = false
      replacementState(replacement, replacement.revision ? 'replacementReady' : 'missing')
      return null
    }
    let held = await session.readHeldReplacement(operationId, deviceUid)
    if (!held || held.origin !== replacement.nodeId) {
      setOperationProgress({ description: nodeBackupCopy.unconfirmed, value: null })
      return null
    }
    replacementState(replacement, 'waitingForNetwork')
    setOperationProgress({ description: copy.configurationWrite.confirming, value: null })
    const supernode = record(record(JSON.parse(held.readback)).node).type === 'super_node'
    if (supernode) {
      if (attached.usb_replacement_mqtt !== 1) throw new Error(usbConfigurationCopy.firmwareRequired)
      if (!await confirmMqttNodeReplacement(session, replacement, held.boot_id, held.readback,
        attached.usb_replacement_mqtt_resume === 1)) return null
    } else if (!held.network) {
      const { public_key, ticket } = await nodeReplacementPermit(replacement, held.boot_id, held.readback)
      await session.installReplacementPermit(operationId, deviceUid, public_key, ticket)
      const deadline = Date.now() + 12000
      while (session.isOpen() && !lifetime.current.signal.aborted && Date.now() < deadline) {
        await new Promise(resolve => setTimeout(resolve, 750))
        held = await session.readHeldReplacement(operationId, deviceUid)
        if (!held || held.network) break
      }
    }
    if (!supernode && (!held?.network || held.origin !== replacement.nodeId
          || !await commitSignedNodeReplacement(replacement, held.boot_id, held.readback, held.network))) return null
    const released = await waitForReplacement(session, () => session.replacementStatus(operationId, deviceUid).catch(() => null),
      result => result === 'released')
    return released === 'released' ? replacementCompleted(session, replacement, await session.get()) : null
  }
  const writeNodeReplacement = async (session: UsbConfig, attached: Data, replacement: NodeReplacement, config: Data) => {
    if (replacement.writeRequested) return finishNodeReplacement(session, attached, replacement)
    const type = record(config.node).type
    if (type !== 'node' && type !== 'super_node') throw new Error(nodeBackupCopy.identityChanged)
    if (attached.usb_replacement_network !== 1 || (type === 'super_node' && attached.usb_replacement_mqtt !== 1))
      throw new Error(usbConfigurationCopy.firmwareRequired)
    if (attached.configured === true && attached.type !== type) throw new Error(nodeBackupCopy.identityChanged)
    const prepared = await nodeReplacementPost<{ operation_id: string; config: string }>(
      replacement, 'prepare',
      { configuration: JSON.stringify(config) },
    )
    if (prepared.operation_id !== replacement.operationId) throw new Error(nodeBackupCopy.identityChanged)
    if (attached.configured === true) {
      const current = record((await session.get()).node)
      const preparedNode = record(record(JSON.parse(prepared.config)).node)
      if (current.id !== replacement.nodeId || current.deployment_id !== preparedNode.deployment_id) {
        throw new Error(operationCopy.networkChanged)
      }
    }
    const onWriteRequest = () => {
      replacement.writeRequested = true
      replacementState(replacement, 'waitingForUsb')
    }
    const progress = (description: string) => setOperationProgress({ description, value: null })
    await session.putHeldReplacement(prepared.config, replacement.operationId, replacement.deviceUid, progress, onWriteRequest)
    return finishNodeReplacement(session, await session.hello(), replacement)
  }
  const chooseUsb = async (allowPreparation = false) => {
    const { session, identity: detected } = await chooseAtom(allowPreparation)
    session.discardStartupLines()
    let identity: Data = detected ?? {}
    if (page === 'firmware' && identity.device_uid && identity.rak_maintenance === 1) {
      try { identity = { ...identity, rak: await usb.current!.inspectRak() } }
      catch (reason) { identity = { ...identity, rak: { ...((identity.rak ?? {}) as Data), state: 'error', approved: false, can_prepare: false, reason: reason instanceof Error ? reason.message : String(reason) } } }
    }
    setFirmwareInfo({})
    setUsbIdentity(identity)
    setFirmwareInfo(await gatewayRequest<Data>('/api/config/firmware'))
    return identity
  }
  const identify = () => run(async () => { const identity = await chooseUsb(true); toast.add({type:'success',title:firmwareCopy.usbConnected.replace('{node}',string(identity.name ?? identity.node_name,identity.configured === false ? firmwareCopy.unconfigured : firmwareCopy.unnamed)),timeout:6000}); return identity })
  const checkNodeBackup = async (session: UsbConfig, identity: Data, config: Data, readback: string,
                                 sourceReceipt: NodeBackupState['sourceReceipt'], generation: number) => {
    const nodeId = Number(record(config.node).id)
    const deviceUid = string(identity.device_uid)
    if (!Number.isInteger(nodeId) || nodeId < 1 || nodeId > 254 || !deviceUid) return
    const target = { nodeId, deviceUid }
    const current = () => !lifetime.current.signal.aborted && activePage.current.page === 'nodes'
      && usb.current === session && generation === nodeBackupRead.current
    try {
      const status = await nodeBackupStatus(nodeId)
      if (!current()) return
      if (status.pending && ['pending', 'retrying', 'sending'].includes(status.pending.state)) {
        setNodeBackupValue({ ...target, state: 'pending' })
        return
      }
      if (!status.server_available) {
        setNodeBackupValue({ ...target, state: 'unavailable' })
        return
      }
      const comparison = await nodeBackupPost<{ state: 'match' | 'missing' | 'different' | 'device_mismatch'; revision: NodeBackupRevision | null }>(
        nodeId, 'comparison', { device_uid: deviceUid, configuration: readback },
      )
      const canSave = ['missing', 'different'].includes(comparison.state) && !!sourceReceipt
      if (current()) {
        const state = status.pending?.state === 'conflict' && comparison.state === 'match' ? 'conflict' : comparison.state
        setNodeBackupValue({ ...target, ...comparison, state, canSave, sourceReceipt })
      }
    } catch (error) {
      if (!current()) return
      if (error instanceof GatewayRequestError && error.status === 403) return
      setNodeBackupValue({ ...target, state: 'unavailable' })
    }
  }
  const cancelRead = async (id: number) => {
    if (!operationProgress?.meshRead?.queued || operationProgress.meshRead.id !== id) return
    try {
      await gatewayPost('/api/config/mesh/leer/cancelar', { id }, {}, AbortSignal.any([lifetime.current.signal, AbortSignal.timeout(10000)]))
    } catch (reason) {
      // La consulta de estado resuelve también la carrera entre la salida de la cola y la cancelación.
      if (lifetime.current.signal.aborted || (reason instanceof GatewayRequestError && reason.status === 409)) return
      toast.add({ type: 'error', title: copy.configurationRead.cancelError })
    }
  }
  const readNode = (values: Values, read: boolean, allowPreparation = false, originalRead?: number, onReceived?: (message: string) => void) => run(async () => {
    const reportRead = (description: string, value: number | null = null, meshRead?: MeshRead, transport?: string) => {
      if (!read || lifetime.current.signal.aborted) return
      setOperationProgress({ description, value, meshRead, transport })
    }
    const backupGeneration = ++nodeBackupRead.current
    if (read) { setNodeBackupValue(null); setRecovery(null) }
    let recoveringReplacement = false
    try {
    if (values['f-fuente'] !== 'lora') {
      reportRead(copy.configurationRead.selectUsb)
      let identity = usbIdentity
      if (read || !usb.current?.isOpen()) identity = await chooseUsb(allowPreparation)
      else { try { identity = await usb.current.hello() } catch (reason) { if (!allowPreparation || !usb.current.isOpen()) throw reason; identity = {} } }
      setUsbIdentity(identity)
      const session = usb.current!
      const replacement = nodeReplacement.current
      if (replacement && identity && replacement.deviceUid === identity.device_uid) {
        recoveringReplacement = replacement.writeRequested
        if (recoveringReplacement) return await finishNodeReplacement(session, identity, replacement)
        replacementState(replacement, 'replacementReady')
        return read ? null : identity
      }
      if (!read) return identity
      let synchronize = activePage.current.page === 'nodes'
      if (synchronize && identity?.configured === true) {
        const registry = await gatewayRequest<{ bindings: { origin: number; device_uid: string; conflict: boolean }[] }>(
          '/api/identidad/estado',
        )
        const binding = registry.bindings.find(entry => entry.origin === identity.node_id)
        // Un número en disputa debe resolverse antes de sincronizar una copia o preparar la recuperación.
        synchronize = !binding || (!binding.conflict && binding.device_uid === identity.device_uid)
      }
      if (synchronize && identity && usb.current === session && !lifetime.current.signal.aborted) {
        const prepared = await session.recoverConfigurationResult(identity).catch(reason => {
          if (reason instanceof Error && reason.message === operationLabels.usbPending) {
            synchronize = false
            setNodeBackupValue({ nodeId: Number(identity.node_id), deviceUid: string(identity.device_uid), state: 'usbPending' })
          }
          return null
        })
        if (backupGeneration === nodeBackupRead.current) setRecovery(prepared ?? null)
      }
      if (allowPreparation && !identity?.device_uid) throw new Error(liveCopy.usbSelected)
      if (allowPreparation && identity?.configured === false) return {} as Data
      reportRead(copy.configurationRead.usb)
      const text = await session.getText()
      const config = JSON.parse(text) as Data
      reportRead(copy.configurationRead.validating, 100)
      if (synchronize && identity && activePage.current.page === 'nodes') {
        const confirmed = await session.confirmedBackupReceipt(identity, text).catch(() => null)
        void checkNodeBackup(session, identity, config, text, confirmed?.receipt, backupGeneration)
      }
      return config
    }
    const origin = Number(values['f-lora-nodo'])
    if (!Number.isInteger(origin) || origin < 1 || origin > 254) throw new Error(operationCopy.selectNode)
    reportRead(operationLabels.pending)
    const queued = originalRead ? { id: originalRead, transport: undefined }
      : await queueConfiguration('/api/config/mesh/leer', { origin }, lifetime.current.signal)
    reportRead(operationLabels.pending, null, { id: queued.id, queued: false }, queued.transport)
    const result = await pollJob('/api/config/lora/leer/estado', queued.id, lifetime.current.signal, state => {
      const route = string(state.transport) || queued.transport
      const meshRead = { id: queued.id, queued: state.state === 'pending' && route === 'lora' }
      if (state.origin != null && state.origin !== origin) throw new Error(operationLabels.readMissing)
      if (state.state === 'pending') return reportRead(copy.configurationRead.pending, null, meshRead, route)
      const received = state.received_fragments, total = state.total_fragments
      const known = typeof received === 'number' && typeof total === 'number' && total > 0 && received >= 0 && received <= total
      const description = known ? copy.configurationRead.fragments.replace('{received}', String(received)).replace('{total}', String(total)) : operationLabels.receiving
      reportRead(description, known ? Math.floor(received / total * 100) : null, meshRead, route)
    }, true)
    if (result.state === 'cancelled') {
      notice(copy.configurationRead.cancelled)
      return null
    }
    reportRead(copy.configurationRead.validating, 100, undefined, string(result.transport) || queued.transport)
    const config = JSON.parse(string(result.config)) as Data
    if (result.outcome === 'received') onReceived?.(operationText(result, true).message)
    setNodeBackupValue({ nodeId: origin, deviceUid: '', state: 'partial' })
    const transport = record(config.transport)
    const security = record(record(transport.lora).security)
    if (security.enabled === true) security.key = ''
    if (transport.nbiot) {
      const cellular = record(transport.nbiot)
      cellular.apn_user = ''
      cellular.apn_pass = ''
    }
    return config
    } finally { if (!recoveringReplacement) setOperationProgress(null) }
  }, read ? undefined : copy.configurationRead.selected, true)
  const resolveNodeIdentity = (origin: number, previousUid: string) => run(async () => {
    if (!usb.current || !usbIdentity?.device_uid) throw new Error(copy.nodeIdentity.identifyFirst)
    const attached = await usb.current.hello()
    if (attached.device_uid !== usbIdentity.device_uid) throw new Error(copy.nodeIdentity.deviceChanged)
    const deviceUid = string(attached.device_uid)
    if (deviceUid !== previousUid) {
      if (attached.configured === true && attached.node_id !== origin) {
        throw new Error(usbConfigurationCopy.errors.renumbering_identity_unverified)
      }
      const reservation = await reserveNodeReplacement(origin, deviceUid, previousUid)
      if (!/^[0-9a-f]{32}$/.test(reservation.operation_id) || reservation.state !== 'reserved'
          || typeof reservation.write_requested !== 'boolean') throw new Error(nodeBackupCopy.unavailable)
      const replacement = {
        nodeId: origin, deviceUid, operationId: reservation.operation_id,
        revision: reservation.revision, writeRequested: reservation.write_requested,
      }
      nodeReplacement.current = replacement
      nodeBackupRead.current++
      if (replacement.writeRequested) {
        await finishNodeReplacement(usb.current, attached, replacement)
      } else {
        const state = !reservation.server_available ? 'unavailable' : reservation.revision ? 'replacementReady' : 'missing'
        replacementState(replacement, state)
        setOperationProgress({ description: nodeBackupCopy[state], value: 100 })
      }
      return reservation
    }
    const result = await gatewayPost('/api/identidad/resolver', {
      origin, device_uid: attached.device_uid, expected_device_uid: previousUid,
      reason: copy.nodeIdentity.resolutionNote, disconnected_other_equipment: true,
    }, { 'X-ModuLinkr-Identity': '1' })
    if (!lifetime.current.signal.aborted) {
      toast.add({ type: 'success', title: copy.nodeIdentity.resolved, timeout: 6000 })
    }
    return result
  })
  const saveNode = (values: Values, config: Data, existingUid?: string) => run(async () => {
    let completion = copy.configurationWrite.complete
    let waitingForRestart = false
    setOperationProgress({ description: values['f-fuente'] === 'lora' ? operationLabels.pending : copy.configurationWrite.usb, value: null })
    const profile = await gatewayRequest<Data>('/api/config/red')
    if (profile.source !== 'gateway') throw new Error(liveCopy.networkUnknown)
    if (nodeNetworkDifferences(values, profile).length) throw new Error(operationCopy.networkChanged)
    if (values['f-fuente'] === 'lora') {
      const migration = await gatewayRequest<Data>('/api/net/migracion')
      const candidate = structuredClone(config)
      const security = record(record(record(candidate.transport).lora).security)
      delete security.key
      const body: Data = { origin: Number(values['f-lora-nodo']), config: JSON.stringify(candidate) }
      if (migration.activa && migration.state === 'programada' && Number(migration.faltan_s) > 0) body.apply_at = migration.apply_at
      const queued = await queueConfiguration('/api/config/mesh/enviar', body, lifetime.current.signal)
      setOperationProgress({ description: operationLabels.pending, value: null, transport: queued.transport })
      const result = await pollJob('/api/config/lora/estado', queued.id, lifetime.current.signal, state => {
        if (state.origin != null && state.origin !== body.origin) throw new Error(operationLabels.no_response)
        setOperationProgress({ description: state.state === 'pending' ? operationLabels.pending
          : ['committing', 'done'].includes(string(state.state)) ? copy.configurationWrite.confirming : operationLabels.transferring,
          value: state.outcome === 'applied' ? 100 : null, transport: string(state.transport) || queued.transport })
      })
      completion = operationText(result, false).message
    } else {
      if (!usb.current || !usbIdentity) throw new Error(operationCopy.selectUsbNode)
      if (!existingUid || existingUid !== nodeRadio.deviceUid) {
        await requireNodeRadio(radioSelection, nodeRadio.deviceUid, string(profile.region), Number(record(config.node).id))
      }
      const attached = await usb.current.hello()
      if (!usbIdentity.device_uid || attached.device_uid !== usbIdentity.device_uid) throw new Error(copy.nodeIdentity.deviceChanged)
      const replacement = nodeReplacement.current
      if (replacement && replacement.deviceUid === attached.device_uid && replacement.nodeId === Number(record(config.node).id)) {
        if (replacement.revision?.credentials_complete && !replacement.writeRequested) {
          throw new Error(nodeBackupCopy.replacementReady)
        }
        return Boolean(await writeNodeReplacement(usb.current, attached, replacement, config))
      }
      let identity = attached
      const preflight = await usb.current.preflightConfiguration(config, attached)
      const metadata = await gatewayRequest<Data>('/api/config/firmware')
      if (usbPreparationNeeded(identity, metadata)) {
        if (!metadata.flash_ready || !metadata.version || firmwareInfo.version !== metadata.version) throw new Error(operationCopy.firmwareChanged)
        const version = string(metadata.version)
        if ((firmwareVersionLabel(version) ?? '').localeCompare('0.0.85', undefined, { numeric: true }) < 0) throw new Error(operationCopy.rakMaintenanceUnavailable)
        identity = await flashNodeForConfiguration(usb.current, version, identity, description => setOperationProgress({ description, value: null }))
        setUsbIdentity(identity)
      }
      const result = await usb.current.put(config, string(identity.device_uid), description => setOperationProgress({ description, value: null }), (sent, total, awaitingSave) => {
        if (awaitingSave) {
          setOperationProgress({ description: usbConfigurationCopy.awaitingSave, value: null })
          return
        }
        const percent = Math.floor(sent / total * 100)
        setOperationProgress({ description: copy.configurationWrite.bytes.replace('{sent}', String(sent)).replace('{total}', String(total)), value: percent })
      }, setUsbIdentity, preflight)
      completion = result.message
      waitingForRestart = result.state === 'saved' || !result.backupQueued
      setNodeBackupValue({ nodeId: Number(record(config.node).id), deviceUid: string(identity.device_uid),
        state: result.backupQueued ? 'pending' : result.state === 'confirmed' ? 'usbPending' : 'waitingForUsb' })
      setRecovery(result.recovery)
      if (!result.recovery || result.recovery.state === 'waiting') await releaseUsb()
    }
    setOperationProgress({ description: completion, value: waitingForRestart ? null : 100 })
    if (!lifetime.current.signal.aborted) toast.add({ type: waitingForRestart ? 'info' : 'success', title: completion, timeout: 6000 })
    return true
  })
  const retryRecovery = () => run(async () => {
    if (page !== 'nodes' || recovery?.state !== 'retry') return
    const session = usb.current?.isOpen() ? usb.current : (await chooseAtom()).session
    const identity = await session.hello()
    if (identity.device_uid !== recovery.deviceUid || identity.node_id !== recovery.nodeId) {
      await releaseUsb()
      throw new Error(nodeBackupCopy.identityChanged)
    }
    setUsbIdentity(identity)
    const next = await session.prepareRecovery(recovery.nodeId, recovery.deviceUid)
    if (usb.current !== session || lifetime.current.signal.aborted) return
    setRecovery(next)
    if (next.state === 'retry') throw new Error(nodeBackupCopy.recovery.retry)
  })
  const saveNodeBackup = () => run(async () => {
    const state = nodeBackupValue
    const session = usb.current
    if (!state?.canSave || !session?.isOpen()) return null
    const attached = await session.hello()
    if (attached.device_uid !== state.deviceUid) throw new Error(nodeBackupCopy.identityChanged)
    const backup = await session.confirmedBackupReceipt(attached)
    if (!backup || backup.receipt.origin !== state.nodeId) throw new Error(nodeBackupCopy.unconfirmed)
    if (backup.receipt.operation_id !== state.sourceReceipt?.operation_id ||
        backup.receipt.config_hash !== state.sourceReceipt.config_hash) throw new Error(nodeBackupCopy.sourceChanged)
    await recordUsbNodeBackup(backup.receipt, backup.readback, state.revision ?? null)
    setNodeBackupValue({ ...state, state: 'pending', canSave: false })
    return true
  })
  const resumeNodeReplacement = () => run(async () => {
    const session = usb.current
    const replacement = nodeReplacement.current
    if (!session?.isOpen()) throw new Error(copy.nodeIdentity.identifyFirst)
    if (!replacement?.writeRequested || !nodeBackupValue ||
        replacement.operationId !== nodeBackupValue.replacementOperationId ||
        replacement.deviceUid !== nodeBackupValue.deviceUid || replacement.nodeId !== nodeBackupValue.nodeId) {
      throw new Error(nodeBackupCopy.identityChanged)
    }
    return finishNodeReplacement(session, await session.hello(), replacement)
  })
  const restoreNodeBackup = () => run(async () => {
    const state = nodeBackupValue
    const session = usb.current
    if (!state?.revision?.credentials_complete || !session?.isOpen()) return null
    const replacement = nodeReplacement.current
    const replacing = replacement && replacement.operationId === state.replacementOperationId
    if (state.replacementOperationId && !replacing) throw new Error(nodeBackupCopy.identityChanged)
    if (replacing && !replacement.writeRequested) {
      await requireNodeRadio(radioSelection, state.deviceUid, nodeRadio.region, state.nodeId)
    }
    const attached = await session.hello()
    if (attached.device_uid !== state.deviceUid) throw new Error(nodeBackupCopy.identityChanged)
    if (replacing && replacement.writeRequested) return finishNodeReplacement(session, attached, replacement)
    const old = replacing
      ? await nodeReplacementPost<{ configuration: Data; device_uid: string }>(
        replacement, 'restore', {},
      )
      : await fetchNodeBackup(state.nodeId, state.deviceUid, state.revision)
    if (old.device_uid !== attached.device_uid) throw new Error(nodeBackupCopy.identityChanged)
    const profile = await gatewayRequest<Data>('/api/config/red')
    if (profile.source !== 'gateway') throw new Error(liveCopy.networkUnknown)
    if (nodeNetworkDifferences(importNodeExample(old.configuration).values, profile).length) {
      throw new Error(operationCopy.networkChanged)
    }
    if (replacing) {
      await requireNodeRadio(radioSelection, state.deviceUid, string(profile.region), state.nodeId)
      return writeNodeReplacement(session, attached, replacement, old.configuration)
    }
    const result = await session.put(old.configuration, state.deviceUid,
      description => setOperationProgress({ description, value: null }), undefined, setUsbIdentity)
    if (result.state !== 'confirmed') {
      setNodeBackupValue({ ...state, state: 'waitingForUsb', canSave: false })
      setOperationProgress({ description: nodeBackupCopy.unconfirmed, value: null })
      return null
    }
    setRecovery(result.recovery)
    const fresh = await session.hello()
    if (fresh.device_uid !== state.deviceUid) throw new Error(nodeBackupCopy.identityChanged)
    const backup = await session.confirmedBackupReceipt(fresh)
    if (!backup) throw new Error(nodeBackupCopy.unconfirmed)
    setNodeBackupValue({ ...state, state: result.backupQueued ? 'pending' : 'waitingForUsb', canSave: false })
    setOperationProgress({ description: nodeBackupCopy.restored, value: 100 })
    return JSON.parse(backup.readback) as Data
  })
  const nodeBackup: NodeBackupControls = {
    value: nodeBackupValue, busy, save: saveNodeBackup, restore: restoreNodeBackup, resume: resumeNodeReplacement,
  }
  const save = (values: Values) => run(() => saveSettings(page, values), liveCopy.configurationSaved)
  const post = (path: string, body: Data = {}, message?: string, headers?: Record<string, string>) => run(() => gatewayPost<Data>(path, body, headers),
    path.startsWith('/api/mantenimiento/') ? operationCopy.maintenanceRequested :
    ['/api/config/lora/firmware/seleccion', '/api/config/lora/firmware/instalar', '/api/config/lora/firmware/difusion/instalar', '/api/net/migracion', '/api/net/migracion/saltar', '/api/net/migracion/rescatar'].includes(path) ? operationCopy.requestSent : message)
  const firmwareRadio = (recovery = false) => run(async () => {
    setFlashProgress({ phase: 'preparing' })
    try {
      const metadata = snapshot?.page === 'radio' ? snapshot.value.data : null
      if (!metadata) throw new Error('radio_image_changed')
      const job = await gatewayPost<{id:string}>('/api/radio/firmware/update', { expected_version: metadata.available_version, expected_image_id: metadata.available_image_id, recovery })
      for (;;) {
        const state = await gatewayRequest<Data>('/api/radio/firmware/status?id=' + encodeURIComponent(job.id), { signal: lifetime.current.signal })
        const phase = string(state.phase)
        if (state.state === 'failed') throw new Error(string(state.code, 'radio_update_failed'))
        if (state.state === 'done') { setFlashProgress({ phase: 'completed' }); break }
        setFlashProgress({ phase: phase === 'writing' || phase === 'verifying' || phase === 'restoring' ? phase : 'preparing' })
        await new Promise(resolve => setTimeout(resolve, 1000))
      }
      toast.add({ type: 'success', title: copy.radio.phases.completed, timeout: 6000 })
    } catch (reason) {
      const code = reason instanceof Error ? reason.message : ''
      const message = (copy.radio.errors as Record<string,string>)[code] ?? copy.radio.errors.radio_update_failed
      setFlashProgress({ phase: 'failed', error: message })
      throw new Error(message)
    }
  })
  const firmwareUsb = (expectedVersion: string) => run(async () => {
    setFlashProgress({ phase: 'preparing' })
    const attempt = usbFirmwareAttempt(usbIdentity, expectedVersion)
    let version = ''
    try {
      await attempt({ state: 'requested' }).catch(() => { throw new Error(firmwareCopy.usbAttemptStartUnavailable) })
      const install = async () => {
        const session = usb.current
        if (!session?.isOpen()) throw new UsbFirmwareFailure('preparation', 'usb_disconnected', atomUsbCopy.selectAgain)
        if (!usbIdentity) throw new UsbFirmwareFailure('preparation', 'unknown_failure', atomUsbCopy.selectAgain)
        const metadata = await gatewayRequest<Data>('/api/config/firmware').catch(error => {
          throw new UsbFirmwareFailure('preparation', 'firmware_unavailable', error)
        })
        version = string(metadata?.available_version ?? metadata?.version)
        if (!version) throw new UsbFirmwareFailure('preparation', 'firmware_unavailable', operationCopy.firmwareUnavailable)
        if (expectedVersion && version !== expectedVersion) throw new UsbFirmwareFailure('preparation', 'firmware_version_changed', operationCopy.checkFirmwareAgain)
        if (metadata.flash_ready === false) throw new UsbFirmwareFailure('preparation', 'image_unavailable', operationCopy.firmwareUnavailable)
        const identity = await installAtomFirmwareUsb(session, version, usbIdentity, notice, setFlashProgress)
        return { identity, session }
      }
      const { identity, session } = await install().catch(async error => {
        const failure = error instanceof UsbFirmwareFailure ? error : new UsbFirmwareFailure('preparation', 'unknown_failure', error)
        await attempt({ state: 'failed', phase: failure.phase, reason: failure.reason }, version).catch(() => {
          throw new UsbFirmwareFailure(failure.phase, failure.reason, `${failure.message} ${firmwareCopy.usbAttemptFailureUnavailable}`)
        })
        throw failure
      })
      const confirmationRecorded = await attempt({ state: 'confirmed' }, version).then(() => true, () => false)
      setUsbIdentity(identity)
      await session.close().catch(() => {})
      usb.current = null
      setFlashProgress({ phase: 'completed' })
      notice('')
      const title = confirmationRecorded
        ? firmwareCopy.usbUpdated.replace('{node}', string(identity.name ?? identity.node_name, firmwareCopy.unnamed)).replace('{version}', firmwareVersionLabel(version) ?? version)
        : firmwareCopy.usbAttemptConfirmationUnavailable
      toast.add({ type: confirmationRecorded ? 'success' : 'info', title, timeout: 6000 })
      return identity
    } catch (reason) {
      const cancelled = reason instanceof DOMException && reason.name === 'NotFoundError'
      let phase: UsbFlashProgress['phase'] = 'failed'
      if (reason instanceof UsbFirmwareFailure) {
        if (reason.phase === 'boot') phase = 'boot_unconfirmed'
        else if (firmwareAttemptBlocked(reason.reason, reason.phase)) phase = 'blocked'
      }
      setFlashProgress(cancelled ? null : { phase, error: reason instanceof Error ? reason.message : String(reason) })
      throw reason
    }
  })
  const inspectConnectedRak = useEffectEvent(() => {
    if (!enabled || page !== 'firmware' || !usb.current?.isOpen() || !usbIdentity?.device_uid || busyRef.current) return
    void run(async () => {
      const report = await usb.current!.inspectRak()
      setUsbIdentity(previous => previous ? { ...previous, rak: report } : previous)
    })
  })
  useEffect(() => { if (enabled && page === 'firmware') inspectConnectedRak() }, [page, enabled])
  const prepareRak = () => run(async () => {
    const session = usb.current
    const uid = usbIdentity?.device_uid
    if (!session?.isOpen() || !uid || (await session.hello()).device_uid !== uid) throw new Error(atomUsbCopy.selectAgain)
    const result = await session.prepare((description, value) => setOperationProgress({ description, value }))
    const identity = await session.hello()
    if (identity.device_uid !== uid) throw new Error(atomUsbCopy.selectAgain)
    const rak = await session.inspectRak()
    setUsbIdentity({ ...identity, rak })
    if (!rak.approved) throw new Error(rak.reason)
    return result
  }, operationCopy.rakChecked)
  const error = issue?.page === page && issue.revision === revision ? issue.message : null
  const loading = enabled && !error && (snapshot?.page !== page || snapshot.revision !== revision)
  return { firmwareRadio, firmwareInfo, operationProgress, flashProgress, nodeBackup, nodeRadio, recovery, retryRecovery, data: snapshot?.page === page ? snapshot.value : null, loading, error, busy, refresh, run, save, post, identify, readNode, saveNode, resolveNodeIdentity, usbIdentity, firmwareUsb, prepareRak, cancelRead, preparationNeeded: usbPreparationNeeded(usbIdentity, firmwareInfo), networkBody: (values: Values) => settingsBody('mesh', values), setUsbIdentity, usbOpen, atomPicker }
}
