import operationLabels from '../locales/node-operations.catalog.ts'
import { operationUuid } from './operation-uuid.ts'
import '../../../static/rak-onboarding.js'
import { GatewayRequestError, gatewayPost, gatewayRequest } from './workspace-api.ts'
import type { Data } from './settings-api.ts'
import { string, record } from './settings-api.ts'
import { firmwareVersionLabel, isNewerFirmware } from './firmware-version.ts'
import { attemptCopy } from './firmware-attempts.ts'
import { recognizedFirmwareUid, UsbFirmwareFailure, type UsbFirmwareReason } from './firmware-usb-attempt.ts'
import { nodeConfigurationSchema } from './node-configuration.ts'
import { usbEvent } from './usb-events.ts'
import type { NodeRecovery } from './node-backup.ts'
import { nodeBackupCopy, nodeBackupPost, recordUsbNodeBackup } from './node-backup.ts'
import { flashPercentage } from './usb-flash-progress.ts'
import type { UsbFlashProgress } from './usb-flash-progress.ts'
import { mqttIdentityCopy, mqttIdentityMessage } from './mqtt-identity.ts'
import usbConfigurationCopy from '../locales/usb-configuration.catalog.ts'
import { browserSerial, type AtomPort } from './atom-usb-ports.ts'
import workspaceOperationsCopy from '../locales/workspace-operations.catalog.ts'

const usbCopy = workspaceOperationsCopy.usb
const radioCopy = workspaceOperationsCopy.nodeRadio

function radioReason(state: string) {
  switch (state) {
    case 'update_required': return radioCopy.updateRequired
    case 'wrong_model': return radioCopy.wrongModel
    case 'unsupported': return radioCopy.unsupported
    case 'newer_unvalidated': return radioCopy.newerUnvalidated
    default: return radioCopy.unverified
  }
}

function radioProgress(report: Data) {
  const phase = report.phase
  const label = phase === 'receiving' || phase === 'installing' || phase === 'starting' ||
    phase === 'complete' || phase === 'downloading' ? radioCopy[phase] : radioCopy.checking
  const { done, total } = report
  const value = (phase === 'receiving' || phase === 'installing') &&
    typeof done === 'number' && typeof total === 'number' && Number.isFinite(done) &&
    Number.isFinite(total) && total > 0 && done >= 0 && done <= total
    ? Math.floor(100 * done / total) : null
  return { description: value === null ? label : `${label} · ${value} %`, value }
}

type RakApi = { inspect: (session: UsbConfig) => Promise<Data>; classify: (version: unknown, policy: Data) => string; canPrepare: (value: Data, policy: Data) => boolean; prepareLocal: (session: UsbConfig, policy: Data, image: () => Promise<ArrayBuffer>, progress: (value: Data) => void) => Promise<Data> }
const rak = () => (globalThis as typeof globalThis & { RakOnboarding: RakApi }).RakOnboarding
const pause = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))
const configurationStates = ['saved', 'confirmed', 'reverted', 'failed', 'unconfirmed'] as const
type ConfigurationState = typeof configurationStates[number]
type ConfigurationReceipt = { origin: number; device_uid: string; operation_id: string; config_hash: string; state: ConfigurationState; reason: string }
const configurationErrors: Record<string, string> = {
  ...usbConfigurationCopy.errors,
  remote_backup_delivery_pending: nodeBackupCopy.waitingForUsb,
  remote_backup_operation_pending: nodeBackupCopy.unconfirmed,
  usb_config_backup_pending: nodeBackupCopy.waitingForUsb,
}
const configurationReason = (value: unknown) => typeof value === 'string' && Object.hasOwn(configurationErrors, value) ? value : 'unknown_reason'
const configurationMessage = (state: ConfigurationState, reason: string) =>
  [usbConfigurationCopy[state], reason ? configurationErrors[configurationReason(reason)] : ''].filter(Boolean).join(' ')
const configurationReceiptPrefix = 'CFG:CONFIG.STATUS '
const usbHelloTimeoutMs = 12_000
const usbMaximumBootPauseMs = 20_000
type ConfigurationPreflight = { operationId: string; config: string; previousOrigin?: number }

function previousOrigin(identity: Data, config: Data): number | undefined {
  if (identity.configured !== true) return undefined
  const number = identity.node_id
  if (typeof number !== 'number' || !Number.isInteger(number) || number < 1 || number > 254) {
    throw new Error(usbConfigurationCopy.errors.renumbering_identity_unverified)
  }
  const node = record(config.node)
  if (number === node.id) return undefined
  if (identity.type !== node.type) throw new Error(usbConfigurationCopy.errors.renumbering_type_changed)
  return number
}

class ConfigurationRejected extends Error {
  readonly reason: string
  constructor(reason: string) {
    super(configurationMessage('failed', reason))
    this.reason = reason
  }
}

async function logConfiguration(receipt: ConfigurationReceipt | Omit<ConfigurationReceipt, 'state' | 'reason'> & { state: 'requested'; reason: '' }) {
  const { state, reason, operation_id, config_hash, device_uid, origin } = receipt
  const phase = state === 'unconfirmed' ? 'failed' : state
  await usbEvent(`node.config.usb.${phase}`, { device_uid, id: origin },
    { state, operation_id, config_hash, kind: 'node', ...(reason ? { reason_code: configurationReason(reason) } : {}) })
}

export class UsbConfig {
  port: AtomPort
  reader: ReadableStreamDefaultReader<Uint8Array> | null = null
  writer!: WritableStreamDefaultWriter<Uint8Array>
  lines: string[] = []
  private loop: Promise<void> | null = null
  private opened = false
  private keep = false
  private startupHelloDeadline = 0
  private startupLines: string[] | null = null
  private onDisconnect?: () => void
  onConnectionChange?: (open: boolean) => void
  onLine?: (line: string) => void
  constructor(port: AtomPort) { this.port = port }
  static async choose() {
    const serial = browserSerial()
    if (!serial) throw new Error(usbCopy.unsupported)
    return UsbConfig.openPort(await serial.requestPort())
  }
  static async openPort(port: AtomPort) {
    const session = new UsbConfig(port)
    session.startupLines = []
    try { await session.open(); return session }
    catch (reason) { await session.close().catch(() => {}); throw reason }
  }
  async open() {
    await this.port.open({ baudRate: 115200 }); this.opened = true
    this.startupHelloDeadline = Date.now() + usbHelloTimeoutMs + usbMaximumBootPauseMs
    await this.port.setSignals({ dataTerminalReady: false, requestToSend: false }).catch(() => {})
    this.writer = this.port.writable.getWriter()
    this.setConnected(true)
    this.loop = this.read().catch(() => { this.setConnected(false) })
  }
  isOpen() { return this.opened && this.keep }
  private setConnected(connected: boolean) {
    if (connected === this.keep) return
    this.keep = connected
    this.onConnectionChange?.(this.isOpen())
  }
  private async read() {
    const decoder = new TextDecoder(); let buffer = ''
    this.reader = this.port.readable.getReader()
    try {
      while (this.keep) {
        const { done, value } = await this.reader.read(); if (done) break
        buffer += decoder.decode(value, { stream: true })
        let at: number
        while ((at = buffer.indexOf('\n')) >= 0) {
          const line = buffer.slice(0, at).replace(/\r$/, ''); buffer = buffer.slice(at + 1)
          this.lines.push(line); if (this.lines.length > 5000) this.lines.shift()
          if (this.startupLines && !line.startsWith('CFG:')) {
            this.startupLines.push(line)
            if (this.startupLines.length > 2000) this.startupLines.shift()
          }
          this.onLine?.(line)
        }
        if (buffer.length > 1048576) throw new Error(usbCopy.responseTooLarge)
      }
    } finally {
      const disconnected = this.keep
      this.setConnected(false)
      this.reader.releaseLock()
      if (disconnected) this.onDisconnect?.()
    }
  }
  async close() {
    this.setConnected(false)
    this.startupLines = null
    this.onDisconnect = undefined
    if (!this.opened) return
    await this.reader?.cancel().catch(() => {}); await this.loop?.catch(() => {})
    this.writer?.releaseLock(); await this.port.close(); this.opened = false
  }
  startMonitor(receive: (line: string) => void, disconnected: () => void) {
    if (!this.isOpen()) { disconnected(); return }
    this.startupLines?.forEach(receive)
    this.startupLines = null
    this.onLine = receive
    this.onDisconnect = disconnected
  }
  discardStartupLines() { this.startupLines = null }
  send(line: string) { return this.writer.write(new TextEncoder().encode(line + '\n')) }
  async waitLine(predicate: (line: string) => boolean, ms = 10000) {
    const deadline = Date.now() + ms
    while (Date.now() < deadline) {
      while (this.lines.length) { const line = this.lines.shift()!; if (predicate(line)) return line }
      if (!this.keep) throw new Error(usbCopy.disconnected)
      await pause(25)
    }
    throw new Error(usbCopy.timeout)
  }
  async hello(signal?: AbortSignal): Promise<Data> {
    const deadline = Math.max(Date.now() + usbHelloTimeoutMs, this.startupHelloDeadline)
    while (Date.now() < deadline) {
      signal?.throwIfAborted()
      this.lines = []; await this.send('CFG.HELLO')
      try {
        const reply = await this.waitLine(line => line.startsWith('CFG:HELLO '), Math.min(700, deadline - Date.now()))
        const identity: Data = JSON.parse(reply.slice(10))
        this.startupHelloDeadline = 0
        return identity
      }
      catch (reason) { if (!this.keep) throw reason }
    }
    throw new Error(usbCopy.helloTimeout)
  }
  private async configurationText(command: string, prefix: string) {
    this.lines = []; await this.send(command)
    const line = await this.waitLine(line => line.startsWith(prefix) || line.startsWith('CFG:ERR'))
    if (line.startsWith('CFG:ERR')) throw new Error(line.slice(7))
    const bytes = Uint8Array.from(atob(line.slice(prefix.length)), char => char.charCodeAt(0))
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes)
  }
  async getText() {
    return this.configurationText('CFG.GET', 'CFG:DATA ')
  }
  async get() {
    return JSON.parse(await this.getText()) as Data
  }
  async inspectRak() {
    const policy = await gatewayRequest<Data>('/api/config/rak')
    const report = await rak().inspect(this)
    const state = rak().classify(report.version, policy)
    const approved = state === 'approved' && report.approved === true
    return { ...report, state, approved, can_prepare: rak().canPrepare(report, policy), reason: approved ? '' : radioReason(state) }
  }
  async prepare(progress: (text: string, value: number | null) => void) {
    progress(radioCopy.checking, null)
    const policy = await gatewayRequest<Data>('/api/config/rak')
    return rak().prepareLocal(this, policy, async () => {
      const response = await fetch('/api/config/rak/image', { credentials: 'same-origin' })
      if (!response.ok) throw new Error(usbCopy.rakImageUnavailable)
      return response.arrayBuffer()
    }, report => {
      const { description, value } = radioProgress(report)
      progress(description, value)
    })
  }
  async installMqtt(config: Data, expectedUid: string, progress: (text: string) => void, onIdentity?: (identity: Data) => void): Promise<Data> {
    let identity = await this.hello()
    if (identity.device_uid !== expectedUid) throw new Error(mqttIdentityMessage('mqtt_device_changed'))
    if (identity.mqtt_identity_version !== 1) throw new Error(mqttIdentityMessage('mqtt_identity_firmware_required'))
    const current = record(identity.mqtt), mqtt = record(record(config.transport).mqtt), node = record(config.node)
    const confirm = (value: Data) => gatewayPost('/api/mqtt/devices/identity-installations', {
      device_uid: expectedUid, publisher_id: node.id, fingerprint: value.fingerprint, state: value.state === 'connected' ? 'connected' : 'installed',
    })
    if (current.device_uid === expectedUid && current.deployment_id === node.deployment_id && current.broker_host === mqtt.host && current.broker_port === mqtt.port &&
      /^[0-9a-f]{64}$/.test(string(current.fingerprint)) && typeof current.expires_at === 'number' && current.expires_at - Date.now() / 1000 > 90 * 86400) {
      const checked = await gatewayPost<Data>('/api/mqtt/devices/identity-checks', { device_uid: expectedUid, publisher_id: node.id, fingerprint: current.fingerprint })
      if (checked.state === 'revoked') throw new Error(mqttIdentityMessage('mqtt_identity_revoked'))
      if (checked.state === 'valid') { await confirm(current); return identity }
    }
    progress(mqttIdentityCopy.progress.requesting)
    this.lines = []; await this.send('CFG.MQTT.CSR')
    const line = await this.waitLine(value => value.startsWith('CFG:MQTT.CSR ') || value.startsWith('CFG:ERR'), 90000)
    if (line.startsWith('CFG:ERR')) throw new Error(mqttIdentityMessage(line.slice(7).trim()))
    const match = /^CFG:MQTT.CSR ([0-9a-f]{32}) ([A-Za-z0-9+/=]{1,3000})$/.exec(line)
    if (!match) throw new Error(mqttIdentityMessage('mqtt_request_encoding_failed'))
    const csr = new TextDecoder().decode(Uint8Array.from(atob(match[2]), value => value.charCodeAt(0)))
    if (csr.length > 4096 || !csr.startsWith('-----BEGIN CERTIFICATE REQUEST-----')) throw new Error(mqttIdentityMessage('mqtt_request_encoding_failed'))
    if ((await this.hello()).device_uid !== expectedUid) throw new Error(mqttIdentityMessage('mqtt_device_changed'))
    progress(mqttIdentityCopy.progress.issuing)
    const issued = await gatewayPost<Data>('/api/mqtt/devices/enrollments', { request_id: match[1], device_uid: expectedUid, config: JSON.stringify(config), csr })
    if (issued.device_uid !== expectedUid || issued.request_id !== match[1] || !/^[0-9a-f]{64}$/.test(string(issued.fingerprint))) throw new Error(mqttIdentityMessage('mqtt_identity_installation_unconfirmed'))
    onIdentity?.({...identity, mqtt:{state:'issued', device_uid:expectedUid, fingerprint:issued.fingerprint, expires_at:issued.expires_at}})
    if ((await this.hello()).device_uid !== expectedUid) throw new Error(mqttIdentityMessage('mqtt_device_changed'))
    const bytes = new TextEncoder().encode(JSON.stringify(issued))
    if (bytes.length > 24576) throw new Error(mqttIdentityMessage('mqtt_install_request_invalid'))
    const digest = await crypto.subtle.digest('SHA-256', bytes)
    const sha = [...new Uint8Array(digest)].map(value => value.toString(16).padStart(2, '0')).join('')
    progress(mqttIdentityCopy.progress.installing)
    this.lines = []; await this.send(`CFG.MQTT.PUT ${bytes.length} ${sha}`)
    const ready = await this.waitLine(value => value.startsWith('CFG:READY') || value.startsWith('CFG:ERR'), 5000)
    if (!ready.startsWith('CFG:READY')) throw new Error(mqttIdentityMessage(ready.slice(7).trim()))
    for (let sent = 0; sent < bytes.length; sent += 512) await this.writer.write(bytes.subarray(sent, sent + 512))
    const installed = await this.waitLine(value => value === 'CFG:MQTT.OK' || value.startsWith('CFG:ERR'), 30000)
    if (installed !== 'CFG:MQTT.OK') throw new Error(mqttIdentityMessage(installed.slice(7).trim()))
    identity = await this.hello()
    if (identity.device_uid !== expectedUid || record(identity.mqtt).fingerprint !== issued.fingerprint) throw new Error(mqttIdentityMessage('mqtt_identity_installation_unconfirmed'))
    onIdentity?.(identity)
    await confirm(record(identity.mqtt))
    progress(mqttIdentityCopy.progress.installed)
    return identity
  }
  private async verifyRenumberingMqtt(identity: Data, config: Data, uid: string, publisherId: number) {
    const current = record(identity.mqtt), node = record(config.node), mqtt = record(record(config.transport).mqtt)
    if (identity.mqtt_identity_version !== 1 || current.device_uid !== uid || current.deployment_id !== node.deployment_id ||
        current.broker_host !== mqtt.host || current.broker_port !== mqtt.port || !/^[0-9a-f]{64}$/.test(string(current.fingerprint)) ||
        typeof current.expires_at !== 'number' || current.expires_at <= Date.now() / 1000) {
      throw new Error(usbConfigurationCopy.errors.renumbering_mqtt_identity_required)
    }
    const checked = await gatewayPost<Data>('/api/mqtt/devices/identity-checks', {
      device_uid: uid, publisher_id: publisherId, fingerprint: current.fingerprint,
    })
    if (checked.state === 'revoked') throw new Error(mqttIdentityMessage('mqtt_identity_revoked'))
    if (checked.state !== 'valid') throw new Error(usbConfigurationCopy.errors.renumbering_mqtt_identity_required)
  }
  private async prepareConfiguration(config: Data, uid: string, origin?: number, operationId?: string) {
    try {
      return await gatewayPost<{ config: string }>('/api/identidad/configurar', {
        config: JSON.stringify(config), device_uid: uid,
        ...(origin === undefined ? {} : { previous_origin: origin }),
        ...(operationId === undefined ? {} : { operation_id: operationId }),
      })
    } catch (reason) {
      if (reason instanceof Error && Object.hasOwn(configurationErrors, reason.message)) {
        throw new Error(configurationErrors[reason.message])
      }
      throw reason
    }
  }
  async preflightConfiguration(config: Data, identity: Data): Promise<ConfigurationPreflight> {
    const origin = previousOrigin(identity, config)
    const checked = await this.prepareConfiguration(config, string(identity.device_uid), origin)
    return { operationId: operationUuid().replaceAll('-', ''), previousOrigin: origin, config: checked.config }
  }
  private async readConfigurationStatus() {
    this.lines = []
    await this.send('CFG.CONFIG.STATUS')
    const line = await this.waitLine(value => value.startsWith(configurationReceiptPrefix), 900)
    return record(JSON.parse(line.slice(configurationReceiptPrefix.length)))
  }
  private async configurationReceipt(result?: Data): Promise<ConfigurationReceipt | null> {
    result ??= await this.readConfigurationStatus()
    const receipt = {
      device_uid: string(result.device_uid), origin: Number(result.origin), operation_id: string(result.operation_id),
      config_hash: string(result.config_hash), state: result.state as ConfigurationState, reason: string(result.reason),
    }
    if (!/^[0-9a-f]{12}$/.test(receipt.device_uid) || !/^[0-9a-f]{32}$/.test(receipt.operation_id) ||
        !/^[0-9a-f]{64}$/.test(receipt.config_hash) || !Number.isInteger(receipt.origin) ||
        receipt.origin < 1 || receipt.origin > 254 || !configurationStates.includes(receipt.state)) return null
    return receipt
  }
  async confirmedBackupReceipt(identity: Data, configuration?: string, knownReceipt?: ConfigurationReceipt) {
    if (identity.usb_config_status !== 1) return null
    const receipt = knownReceipt ?? await this.configurationReceipt()
    if (!receipt || receipt.state !== 'confirmed' || receipt.device_uid !== identity.device_uid) return null
    if (configuration === undefined && identity.usb_config_backup_recovery_required === true) return null
    const readback = configuration ?? (identity.usb_config_backup_ack === 1 && identity.usb_config_backup_pending === true
      ? await this.configurationText(`CFG.CONFIG.BACKUP.GET ${receipt.operation_id} ${receipt.config_hash}`, 'CFG:CONFIG.BACKUP.DATA ')
      : await this.getText())
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(readback))
    const capturedHash = [...new Uint8Array(digest)].map(value => value.toString(16).padStart(2, '0')).join('')
    return capturedHash === receipt.config_hash ? { receipt, readback } : null
  }
  private async confirmBackup(identity: Data, backup: { receipt: ConfigurationReceipt; readback: string }) {
    const { receipt, readback } = backup
    if (identity.device_uid !== receipt.device_uid) throw new Error(usbCopy.deviceChanged)
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        const registered = await recordUsbNodeBackup(receipt, readback)
        if (!registered || !['queued', 'archived'].includes(registered.state) || registered.operation_id !== receipt.operation_id) continue
        await this.acknowledgeUsbBackup(identity, receipt)
        return
      } catch {
        if (attempt || !this.isOpen()) break
        const current = await this.hello()
        if (current.device_uid !== receipt.device_uid) throw new Error(usbCopy.deviceChanged)
      }
    }
    throw new Error(operationLabels.usbPending)
  }
  private async acknowledgeUsbBackup(identity: Data, receipt: ConfigurationReceipt) {
    if (identity.usb_config_backup_ack !== 1) return
    this.lines = []
    await this.send(`CFG.CONFIG.BACKUP.ACK ${receipt.operation_id} ${receipt.config_hash}`)
    await this.expectRemoteBackupAck('CFG:CONFIG.BACKUP.ACK.OK')
  }
  private async heldReplacementStatus() {
    const prefix = 'CFG:REPLACEMENT.STATUS '
    this.lines = []
    await this.send('CFG.REPLACEMENT.STATUS')
    const reply = await this.waitLine(line => line.startsWith(prefix) || line.startsWith('CFG:ERR'))
    if (!reply.startsWith(prefix)) throw new Error(usbConfigurationCopy.firmwareRequired)
    return record(JSON.parse(reply.slice(prefix.length)))
  }
  async readHeldReplacement(operationId: string, expectedUid: string) {
    const before = await this.heldReplacementStatus()
    if (before.device_uid !== expectedUid) throw new Error(usbCopy.deviceChanged)
    if (before.state !== 'held' || before.operation_id !== operationId) return null
    const { boot_id, config_hash, origin } = before
    if (typeof boot_id !== 'number' || !Number.isInteger(boot_id) || boot_id < 1 || boot_id > 0xffffffff
        || typeof origin !== 'number' || !Number.isInteger(origin) || origin < 1 || origin > 254
        || typeof config_hash !== 'string' || !/^[0-9a-f]{64}$/.test(config_hash)) return null
    const readback = await this.configurationText('CFG.REPLACEMENT.GET', 'CFG:REPLACEMENT.DATA ')
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(readback))
    const capturedHash = [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('')
    if (capturedHash !== config_hash) return null
    const after = await this.heldReplacementStatus()
    if (after.state !== 'held' || after.device_uid !== expectedUid || after.operation_id !== operationId
        || after.boot_id !== boot_id || after.origin !== origin || after.config_hash !== config_hash) return null
    const tag = string(after.catalog_tag)
    const nonce = string(after.network_nonce)
    const network = /^[0-9a-f]{16}$/.test(tag) && /^[0-9a-f]{32}$/.test(nonce) ? { catalog_tag: tag, nonce } : null
    return { boot_id, origin, config_hash, readback, ...(network ? { network } : {}) }
  }
  async installReplacementPermit(operationId: string, expectedUid: string, authority: string, ticket: string) {
    const status = await this.heldReplacementStatus()
    if (status.device_uid !== expectedUid || status.operation_id !== operationId || status.state !== 'held') {
      throw new Error(usbCopy.identityChanged)
    }
    if (!/^04[0-9a-f]{128}$/.test(authority) || !/^[A-Za-z0-9+/]{202}==$/.test(ticket)) {
      throw new Error(usbConfigurationCopy.firmwareRequired)
    }
    const bytes = new Uint8Array(216)
    bytes.set(Uint8Array.from(authority.match(/../g)!, pair => Number.parseInt(pair, 16)))
    bytes.set(Uint8Array.from(atob(ticket), char => char.charCodeAt(0)), 65)
    await this.sendReplacementPayload('PERMIT', bytes)
  }
  async requestReplacementMqttIdentity(operationId: string, expectedUid: string) {
    if (await this.replacementStatus(operationId, expectedUid) !== 'held') throw new Error(usbCopy.identityChanged)
    const prefix = 'CFG:REPLACEMENT.MQTT.CSR '
    this.lines = []
    await this.send('CFG.REPLACEMENT.MQTT.CSR')
    const reply = await this.waitLine(line => line.startsWith(prefix) || line.startsWith('CFG:ERR '), 60000)
    if (!reply.startsWith(prefix)) throw new ConfigurationRejected(configurationReason(reply.slice(8)))
    const fields = /^([0-9a-f]{32}) ([0-9a-f]{16}) ([A-Za-z0-9+/]+={0,2})$/.exec(reply.slice(prefix.length))
    if (!fields) throw new Error(usbCopy.identityChanged)
    return { request_id: fields[1], catalog_tag: fields[2], csr: atob(fields[3]) }
  }
  async proveReplacementMqtt(stage: 'PROBE' | 'PREPARE', payload: Data) {
    const prefix = stage === 'PROBE' ? 'CFG:REPLACEMENT.MQTT.ACK ' : 'CFG:REPLACEMENT.MQTT.CUTOVER_ACK '
    const reply = await this.sendReplacementPayload(`MQTT.${stage}`, new TextEncoder().encode(JSON.stringify(payload)),
      prefix, 270000, true)
    const signature = reply.slice(prefix.length)
    if (!/^[A-Za-z0-9+/]+={0,2}$/.test(signature)) throw new Error(usbCopy.identityChanged)
    return signature
  }
  async applyReplacementMqtt(ticket: string) {
    await this.sendReplacementPayload('MQTT.COMMIT', new TextEncoder().encode(JSON.stringify({ ticket })),
      'CFG:REPLACEMENT.MQTT.COMMIT.OK')
  }
  async requestReplacementMqttResume(operationId: string, expectedUid: string) {
    if (await this.replacementStatus(operationId, expectedUid) !== 'held') throw new Error(usbCopy.identityChanged)
    const prefix = 'CFG:REPLACEMENT.MQTT.RESUME '
    this.lines = []
    await this.send('CFG.REPLACEMENT.MQTT.RESUME')
    const reply = await this.waitLine(line => line.startsWith(prefix) || line.startsWith('CFG:ERR '))
    if (!reply.startsWith(prefix)) throw new ConfigurationRejected(configurationReason(reply.slice(8)))
    const fields = /^([0-9a-f]{32}) ([0-9a-f]{16}) ([0-9a-f]{32})$/.exec(reply.slice(prefix.length))
    if (!fields) throw new Error(usbCopy.identityChanged)
    return { request_id: fields[1], catalog_tag: fields[2], nonce: fields[3] }
  }
  async proveReplacementMqttResume(ticket: string, fingerprint: string) {
    const prefix = 'CFG:REPLACEMENT.MQTT.RESUME.ACK '
    const payload = new TextEncoder().encode(JSON.stringify({ ticket, fingerprint }))
    const reply = await this.sendReplacementPayload('MQTT.RESUME.PROVE', payload, prefix, 25000, true)
    const signature = reply.slice(prefix.length)
    if (!/^[A-Za-z0-9+/]+={0,2}$/.test(signature)) throw new Error(usbCopy.identityChanged)
    return signature
  }
  async applyReplacementMqttResume(ticket: string) {
    await this.sendReplacementPayload('MQTT.RESUME.COMMIT', new TextEncoder().encode(JSON.stringify({ ticket })))
  }
  private async configureReplacementAuthority(identity: Data) {
    if (identity.configured !== true || identity.replacement_authority_installed !== false) return
    const { deployment_id, public_key } = await gatewayRequest<{ deployment_id: string; public_key: string }>(
      '/api/node-backups/replacement-authority',
    )
    if (!/^[0-9a-f]{12}$/.test(deployment_id) || !/^04[0-9a-f]{128}$/.test(public_key)) {
      throw new Error(usbConfigurationCopy.firmwareRequired)
    }
    const attached = await this.hello()
    if (attached.device_uid !== identity.device_uid) throw new Error(usbCopy.deviceChanged)
    if (attached.replacement_authority_installed !== false) return
    const payload = (deployment_id + public_key).match(/../g)!
    await this.sendReplacementPayload('AUTHORITY', Uint8Array.from(payload, pair => Number.parseInt(pair, 16)))
  }
  async prepareRecovery(nodeId: number, deviceUid: string): Promise<NodeRecovery> {
    const target = { nodeId, deviceUid }
    try {
      const current = await this.hello()
      if (current.node_id !== nodeId || current.device_uid !== deviceUid) return { ...target, state: 'retry' }
      await this.configureRemoteBackup(current)
      return { ...target, state: 'waiting' }
    } catch (error) {
      return { ...target, state: error instanceof GatewayRequestError && error.status === 403 ? 'unauthorized' : 'retry' }
    }
  }

  private async configureRemoteBackup(identity: Data) {
    const nodeId = identity.node_id
    const uid = string(identity.device_uid)
    if (identity.usb_remote_backup_key !== 1 || identity.configured !== true ||
        typeof nodeId !== 'number' || !Number.isInteger(nodeId) || nodeId < 1 || nodeId > 254 || !/^[0-9a-f]{12}$/.test(uid)) {
      throw new Error(usbConfigurationCopy.firmwareRequired)
    }
    const { device_uid, key } = await nodeBackupPost<{ device_uid: string; key: string }>(
      nodeId, 'remote-backup-key', { device_uid: uid },
    )
    if (device_uid !== uid || !/^[0-9a-f]{64}$/.test(key)) throw new Error(usbCopy.deviceChanged)
    const attached = await this.hello()
    if (attached.device_uid !== uid || attached.node_id !== nodeId || attached.configured !== true ||
        attached.usb_remote_backup_key !== 1) throw new Error(usbCopy.deviceChanged)
    this.lines = []
    await this.send(`CFG.REMOTE.BACKUP.KEY ${key}`)
    await this.expectRemoteBackupAck('CFG:REMOTE.BACKUP.KEY.OK')
    const acknowledged = await this.hello()
    if (acknowledged.device_uid !== uid || acknowledged.node_id !== nodeId || acknowledged.configured !== true) {
      throw new Error(usbCopy.deviceChanged)
    }
    const material = Uint8Array.from(key.match(/../g)!, pair => Number.parseInt(pair, 16))
    const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', material))
    material.fill(0)
    const keyHash = Array.from(digest, value => value.toString(16).padStart(2, '0')).join('')
    const confirmed = await nodeBackupPost<{ device_uid: string; state: string }>(nodeId, 'remote-backup-key-confirmation', {
      device_uid: uid, key_sha256: keyHash,
    })
    if (confirmed.device_uid !== uid || confirmed.state !== 'confirmed') throw new Error(usbCopy.deviceChanged)
  }
  private async expectRemoteBackupAck(expected: string) {
    const reply = await this.waitLine(line => line === expected || line.startsWith('CFG:ERR'))
    if (reply !== expected) throw new Error(usbConfigurationCopy.firmwareRequired)
  }
  private async remoteBackupStatus(uid: string): Promise<Data> {
    const prefix = 'CFG:REMOTE.BACKUP.STATUS '
    this.lines = []
    await this.send('CFG.REMOTE.BACKUP.STATUS')
    const line = await this.waitLine(value => value.startsWith(prefix) || value.startsWith('CFG:ERR'))
    if (!line.startsWith(prefix)) throw new Error(usbConfigurationCopy.firmwareRequired)
    const result = record(JSON.parse(line.slice(prefix.length)))
    if (result.device_uid !== uid) throw new Error(usbCopy.deviceChanged)
    return result
  }
  private async recoverRemoteBackups(identity: Data) {
    if (identity.usb_remote_backup_key !== 1 || identity.configured !== true) return
    const expectedUid = string(identity.device_uid)
    for (let remaining = 4; remaining > 0 && this.isOpen(); remaining--) {
      const before = await this.remoteBackupStatus(expectedUid)
      if (before.state !== 'confirmed') return
      const { operation_id: operation, config_hash: hash, origin, boot_id: boot } = before
      if (typeof operation !== 'string' || !/^[0-9a-f]{32}$/.test(operation) ||
          typeof hash !== 'string' || !/^[0-9a-f]{64}$/.test(hash) ||
          typeof origin !== 'number' || !Number.isInteger(origin) || origin !== identity.node_id ||
          typeof boot !== 'number' || !Number.isInteger(boot) || boot < 1 || boot > 0xffffffff) throw new Error(usbCopy.deviceChanged)
      const configuration = await this.configurationText(`CFG.REMOTE.BACKUP.GET ${operation}`, 'CFG:REMOTE.BACKUP.DATA ')
      const bytes = new TextEncoder().encode(configuration)
      const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
      const capturedHash = Array.from(digest, value => value.toString(16).padStart(2, '0')).join('')
      if (capturedHash !== hash) throw new Error(usbConfigurationCopy.firmwareRequired)
      const after = await this.remoteBackupStatus(expectedUid)
      if (after.state !== 'confirmed' || after.operation_id !== operation || after.config_hash !== hash ||
          after.origin !== origin || after.boot_id !== boot) throw new Error(usbCopy.deviceChanged)
      const receipt = { origin, device_uid: expectedUid, operation_id: operation, config_hash: hash, reason: '' as const }
      await logConfiguration({ ...receipt, state: 'requested' })
      await logConfiguration({ ...receipt, state: 'confirmed' })
      const result = await nodeBackupPost<{ state: string; operation_id: string }>(origin, 'remote-backup-usb', {
        device_uid: expectedUid, operation_id: operation, config_hash: hash, configuration,
      })
      if (result.state !== 'queued' || result.operation_id !== operation) throw new Error(usbConfigurationCopy.firmwareRequired)
      this.lines = []
      await this.send(`CFG.REMOTE.BACKUP.ACK ${operation}`)
      await this.expectRemoteBackupAck('CFG:REMOTE.BACKUP.ACK.OK')
    }
  }
  private async sendReplacementPayload(command: 'PERMIT' | 'AUTHORITY' | 'MQTT.PROBE' | 'MQTT.PREPARE' | 'MQTT.COMMIT'
    | 'MQTT.RESUME.PROVE' | 'MQTT.RESUME.COMMIT',
    bytes: Uint8Array<ArrayBuffer>, result = `CFG:REPLACEMENT.${command}.OK`, timeout = 25000, resultIsPrefix = false) {
    const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
    const sha = Array.from(digest, byte => byte.toString(16).padStart(2, '0')).join('')
    const reply = (target: string, wait: number, prefix = false) => this.waitLine(
      line => (prefix ? line.startsWith(target) : line === target) || line.startsWith('CFG:ERR '), wait,
    ).then(line => {
      if (line.startsWith('CFG:ERR ')) throw new ConfigurationRejected(configurationReason(line.slice(8)))
      return line
    })
    this.lines = []
    await this.send(`CFG.REPLACEMENT.${command} ${bytes.length} ${sha}`)
    await reply('CFG:READY', 5000)
    for (let sent = 0; sent < bytes.length; sent += 512) await this.writer.write(bytes.subarray(sent, sent + 512))
    return reply(result, timeout, resultIsPrefix)
  }
  async replacementStatus(operationId: string, expectedUid: string) {
    const status = await this.heldReplacementStatus()
    if (status.device_uid !== expectedUid) throw new Error(usbCopy.deviceChanged)
    if (status.state === 'none' && status.operation_id === '') return 'none'
    if (status.operation_id !== operationId) return 'unverified'
    if (status.state === 'released' && status.config_hash) return 'released'
    return status.state === 'held' ? 'held' : 'unverified'
  }
  async putHeldReplacement(
    config: string, operationId: string, expectedUid: string,
    progress: (description: string) => void, onWriteRequest: () => void,
  ) {
    const attached = await this.hello()
    if (!/^[0-9a-f]{32}$/.test(operationId) || attached.device_uid !== expectedUid) {
      throw new Error(usbCopy.deviceChanged)
    }
    if (attached.usb_replacement_status !== 1) throw new Error(usbConfigurationCopy.firmwareRequired)
    const prior = await this.heldReplacementStatus()
    if (prior.device_uid !== expectedUid) throw new Error(usbCopy.deviceChanged)
    const bytes = new TextEncoder().encode(config)
    const digest = await crypto.subtle.digest('SHA-256', bytes)
    const sha = [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('')
    if (prior.state === 'held') {
      if (prior.operation_id !== operationId || prior.config_hash !== sha) throw new Error(usbCopy.identityChanged)
      return this.readHeldReplacement(operationId, expectedUid)
    }
    await this.prepare(progress)
    const fresh = await this.hello()
    if (fresh.device_uid !== expectedUid || fresh.usb_replacement_status !== 1) throw new Error(usbCopy.deviceChanged)
    const beforeWrite = await this.heldReplacementStatus()
    if (beforeWrite.device_uid !== expectedUid || typeof beforeWrite.boot_id !== 'number'
        || !Number.isInteger(beforeWrite.boot_id) || beforeWrite.boot_id < 1 || beforeWrite.boot_id > 0xffffffff) {
      throw new Error(usbCopy.deviceChanged)
    }
    await logConfiguration({ state: 'requested', reason: '', operation_id: operationId, device_uid: expectedUid,
      origin: Number(record(record(JSON.parse(config)).node).id), config_hash: sha })
    onWriteRequest()
    const reject = `CFG:ERR ${operationId} `
    const waitReply = async (target: string, timeout: number) => {
      const reply = await this.waitLine(line => line === target || line.startsWith(reject), timeout)
      if (reply !== target) throw new ConfigurationRejected(configurationReason(reply.slice(reject.length)))
    }
    this.lines = []
    await this.send(`CFG.REPLACEMENT.PUT ${bytes.length} ${sha} ${operationId}`)
    await waitReply(`CFG:READY ${operationId}`, 5000)
    for (let sent = 0; sent < bytes.length; sent += 512) await this.writer.write(bytes.subarray(sent, sent + 512))
    await waitReply(`CFG:OK ${operationId} held`, 15000)
    progress(usbConfigurationCopy.checkingRestart)
    const deadline = Date.now() + usbMaximumBootPauseMs
    do {
      await pause(450)
      const verified = await this.readHeldReplacement(operationId, expectedUid).catch(() => null)
      if (verified && verified.boot_id > beforeWrite.boot_id && verified.config_hash === sha) return verified
    } while (this.isOpen() && Date.now() < deadline)
    return null
  }
  async recoverConfigurationResult(identity: Data) {
    if (identity.usb_config_status !== 1) return
    await this.configureReplacementAuthority(identity).catch(() => {})
    await this.recoverRemoteBackups(identity).catch(() => {})
    const receipt = await this.configurationReceipt()
    if (receipt && receipt.device_uid === identity.device_uid) {
      await logConfiguration(receipt)
      if (receipt.state === 'confirmed') {
        const backup = await this.confirmedBackupReceipt(identity, undefined, receipt)
        if (backup) {
          await this.confirmBackup(identity, backup)
        } else if (identity.usb_config_backup_pending === true) throw new Error(operationLabels.usbPending)
      }
    }
    if (identity.configured === true && typeof identity.node_id === 'number') {
      return this.prepareRecovery(identity.node_id, string(identity.device_uid))
    }
  }
  private async confirmConfiguration(saved: ConfigurationReceipt, saveAcknowledged = true): Promise<ConfigurationReceipt | null> {
    const deadline = Date.now() + 10000
    let evidence = saveAcknowledged ? saved : null
    while (this.isOpen() && Date.now() < deadline) {
      await pause(450)
      const receipt = await this.configurationReceipt().catch(() => null)
      if (receipt && receipt.device_uid !== saved.device_uid) break
      if (receipt?.operation_id === saved.operation_id && receipt.config_hash === saved.config_hash &&
          receipt.origin === saved.origin) {
        if (receipt.state !== 'saved') return receipt
        evidence = receipt
      }
    }
    return evidence
  }
  async put(config: Data, expectedUid: string, progress: (text: string) => void, report?: (sent: number, total: number, awaitingConfirmation?: boolean) => void, onIdentity?: (identity: Data) => void, preflight?: ConfigurationPreflight) {
    const identity = await this.hello()
    if (!/^[0-9a-f]{12}$/.test(expectedUid) || expectedUid === '000000000000') throw new Error(usbCopy.identityUnverified)
    if (identity.device_uid !== expectedUid) throw new Error(usbCopy.identityChanged)
    const schema = string(config.schema_version)
    if (schema !== nodeConfigurationSchema || !string(identity.schemas).split(',').map(value => value.trim()).includes(schema)) throw new Error(usbCopy.unsupportedSchema)
    if (identity.usb_config_status !== 1) throw new Error(usbConfigurationCopy.firmwareRequired)
    await this.recoverRemoteBackups(identity)
    if (identity.usb_config_backup_ack === 1 && identity.usb_config_backup_pending === true) {
      const backup = await this.confirmedBackupReceipt(identity)
      if (backup) {
        await logConfiguration(backup.receipt)
        await this.confirmBackup(identity, backup)
      }
    }
    const origin = previousOrigin(identity, config)
    if (preflight && preflight.previousOrigin !== origin) throw new Error(usbConfigurationCopy.errors.renumbering_identity_unverified)
    const operationId = preflight?.operationId ?? operationUuid().replaceAll('-', '')
    const supernode = record(config.node).type === 'super_node'
    const checked = preflight && origin !== undefined
      ? preflight : await this.prepareConfiguration(config, expectedUid, origin)
    await this.prepare(progress)
    if (supernode && origin === undefined) {
      const updated = await this.installMqtt(JSON.parse(checked.config) as Data, expectedUid, progress, onIdentity)
      onIdentity?.(updated)
    }
    const fresh = await this.hello()
    if (fresh.device_uid !== expectedUid) throw new Error(usbCopy.deviceChanged)
    if (fresh.usb_config_status !== 1) throw new Error(usbConfigurationCopy.firmwareRequired)
    if (previousOrigin(fresh, config) !== origin) throw new Error(usbConfigurationCopy.errors.renumbering_identity_unverified)
    if (supernode && origin !== undefined) await this.verifyRenumberingMqtt(fresh, JSON.parse(checked.config) as Data, expectedUid, origin)
    const prepared = origin === undefined ? checked : await this.prepareConfiguration(config, expectedUid, origin, operationId)
    const bytes = new TextEncoder().encode(prepared.config)
    const digest = await crypto.subtle.digest('SHA-256', bytes)
    const sha = [...new Uint8Array(digest)].map(value => value.toString(16).padStart(2, '0')).join('')
    const operation = {
      device_uid: expectedUid, origin: Number(record(config.node).id),
      operation_id: operationId, config_hash: sha,
    }
    const saved: ConfigurationReceipt = { ...operation, state: 'saved', reason: '' }
    await logConfiguration({ ...operation, state: 'requested', reason: '' })
    const rejected = `CFG:ERR ${operation.operation_id} `
    const waitReply = async (success: string, timeout: number) => {
      const reply = await this.waitLine(line => line === success || line.startsWith(rejected), timeout)
      if (reply !== success) throw new ConfigurationRejected(configurationReason(reply.slice(rejected.length)))
    }
    let awaitingSave = false
    let recovered: ConfigurationReceipt | null = null
    try {
      if (origin !== undefined) {
        const attached = await this.hello().catch(() => null)
        if (!attached || attached.device_uid !== expectedUid || attached.configured !== true ||
            attached.node_id !== origin || attached.usb_config_status !== 1 || attached.type !== fresh.type) {
          throw new ConfigurationRejected('renumbering_identity_unverified')
        }
      }
      this.lines = []
      await this.send(`CFG.PUT ${bytes.length} ${sha} ${operation.operation_id}`)
      await waitReply(`CFG:READY ${operation.operation_id}`, 5000)
      for (let sent = 0; sent < bytes.length; sent += 512) {
        const end = Math.min(sent + 512, bytes.length)
        awaitingSave = end === bytes.length
        await this.writer.write(bytes.subarray(sent, end))
        report?.(end, bytes.length)
      }
      report?.(bytes.length, bytes.length, true)
      await waitReply(`CFG:OK ${operation.operation_id} saved`, 15000)
    } catch (reason) {
      const reasonCode = reason instanceof ConfigurationRejected ? reason.reason : 'confirmation_unavailable'
      const explicit = reason instanceof ConfigurationRejected && reasonCode !== 'save_interrupted' && reasonCode !== 'operation_id_used'
      if (awaitingSave && !explicit) recovered = await this.confirmConfiguration(saved, false)
      if (!recovered) {
        await logConfiguration({ ...operation, state: explicit ? 'failed' : 'unconfirmed',
          reason: reasonCode }).catch(() => {})
        throw explicit ? reason : new Error(configurationMessage('unconfirmed', reasonCode))
      }
    }
    const stored = recovered?.state !== 'failed' && recovered?.state !== 'unconfirmed'
    if (stored) progress(usbConfigurationCopy.checkingRestart)
    const savedRecord = stored ? logConfiguration(saved).then(() => true, () => false) : true
    const result = recovered ?? await this.confirmConfiguration(saved) ?? saved
    const savedRecorded = await savedRecord
    const finalRecorded = result.state === 'saved' || await logConfiguration(result)
      .catch(() => logConfiguration(result)).then(() => true, () => false)
    const recorded = savedRecorded && finalRecorded
    const message = [configurationMessage(result.state, result.reason), recorded ? '' : usbConfigurationCopy.recordUnavailable].filter(Boolean).join(' ')
    if (result.state !== 'saved' && result.state !== 'confirmed') throw new Error(message)
    let backupQueued = false
    if (result.state === 'confirmed' && finalRecorded) {
      try {
        const active = await this.hello()
        if (active.device_uid === expectedUid) await this.configureReplacementAuthority(active).catch(() => {})
        const backup = active.device_uid === expectedUid ? await this.confirmedBackupReceipt(active, undefined, result) : null
        if (backup?.receipt.operation_id === operationId) {
          await this.confirmBackup(active, backup)
          backupQueued = true
        }
      } catch { /* La confirmación del dispositivo queda disponible al reconectar. */ }
    }
    const recovery = result.state === 'confirmed' ? await this.prepareRecovery(operation.origin, expectedUid) : null
    return { state: result.state, message: result.state === 'confirmed' && !backupQueued ? operationLabels.usbPending : message,
      backupQueued, recovery }
  }
}
export function nodeFlashParts(bytes: Uint8Array) {
  if (bytes.length <= 0x10000) throw new Error(usbCopy.imageTruncated)
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength), nvs: number[][] = []
  for (let at = 0x8000; at < 0x9000; at += 32) {
    if (view.getUint16(at, true) !== 0x50AA) break
    if (bytes[at + 2] === 1 && bytes[at + 3] === 2) nvs.push([view.getUint32(at + 4, true), view.getUint32(at + 8, true)])
  }
  if (nvs.length !== 1 || nvs[0][0] !== 0x9000 || nvs[0][1] !== 0x5000) throw new Error(usbCopy.invalidPartitions)
  return [{ address: 0, data: binary(bytes.subarray(0, 0x9000)) }, { address: 0xE000, data: binary(bytes.subarray(0xE000)) }]
}
function binary(bytes: Uint8Array) {
  let result = ''
  for (let at = 0; at < bytes.length; at += 0x8000) result += String.fromCharCode(...bytes.subarray(at, at + 0x8000))
  return result
}
export async function flashNodeForConfiguration(session: UsbConfig, expected: string, identified: Data, progress: (text: string) => void) {
  const eventData = { operation_id: operationUuid(), version: expected, kind: 'node' }
  await usbEvent('firmware.usb.requested', identified, { ...eventData, state: 'requested' })
  let result: Data
  try {
    result = await installAtomFirmwareUsb(session, expected, identified, progress)
  } catch (reason) {
    await usbEvent('firmware.usb.failed', identified, { ...eventData, state: 'unconfirmed' }).catch(() => {})
    throw reason
  }
  try { await usbEvent('firmware.usb.confirmed', result, { ...eventData, state: 'confirmed' }) }
  catch { throw new Error(usbCopy.versionRecordUnavailable) }
  return result
}

export async function installAtomFirmwareUsb(
  session: UsbConfig,
  expected: string,
  previous: Data,
  progress: (text: string) => void,
  report?: (state: UsbFlashProgress) => void,
) {
  if (!firmwareVersionLabel(expected)) throw new UsbFirmwareFailure('preparation', 'image_invalid', attemptCopy.reasons.image_invalid.title)
  if (isNewerFirmware(string(previous.version), expected)) throw new UsbFirmwareFailure('preparation', 'downgrade_blocked', attemptCopy.reasons.downgrade_blocked.title)
  const url = '/api/config/nodo-bin'
  const response = await fetch(url, { credentials: 'same-origin' }).catch(error => { throw new UsbFirmwareFailure('preparation', 'image_unavailable', error) })
  const downloadMessage = usbCopy.firmwareDownloadUnavailable
  if (!response.ok) throw new UsbFirmwareFailure('preparation', response.status === 409 ? 'image_invalid' : 'image_unavailable', downloadMessage)
  const downloadedVersion = response.headers.get('X-Modulinkr-Firmware-Version')
  if (downloadedVersion !== expected) throw new UsbFirmwareFailure('preparation', firmwareVersionLabel(downloadedVersion) ? 'firmware_version_changed' : 'image_invalid', downloadMessage)
  const bytes = new Uint8Array(await response.arrayBuffer().catch(error => { throw new UsbFirmwareFailure('preparation', 'image_unavailable', error) }))
  let fileArray: ReturnType<typeof nodeFlashParts>
  try { fileArray = nodeFlashParts(bytes) }
  catch (error) { throw new UsbFirmwareFailure('preparation', 'image_invalid', error) }
  if (previous?.device_uid) {
    const attached = await session.hello().catch(error => { throw new UsbFirmwareFailure('preparation', session.isOpen() ? 'unknown_failure' : 'usb_disconnected', error) })
    if (attached.device_uid !== previous.device_uid) throw new UsbFirmwareFailure('preparation', recognizedFirmwareUid(attached.device_uid) ? 'device_changed' : 'unknown_failure', usbCopy.deviceChanged)
  }
  await session.close()
  const esptoolPath = '/static/vendor/esptool-bundle.js'
  const { Transport, ESPLoader } = await import(/* @vite-ignore */ esptoolPath)
  const transport = new Transport(session.port, false)
  let wrote = false
  let installationFailure: UsbFirmwareReason = 'bootloader_unavailable'
  try {
    const loader = new ESPLoader({ transport, baudrate: 115200, romBaudrate: 115200, terminal: { clean() {}, write() {}, writeLine() {} } })
    await loader.main()
    if (loader.chip?.CHIP_NAME !== 'ESP32') throw new UsbFirmwareFailure('installation', 'chip_mismatch', usbCopy.chipMismatch)
    installationFailure = 'flash_write_failed'
    await loader.writeFlash({ fileArray, flashSize: 'keep', flashMode: 'keep', flashFreq: 'keep', eraseAll: false, compress: true, reportProgress: (index: number, written: number, total: number) => {
      const percent = flashPercentage(fileArray.map(part => part.data.length), index, written, total)
      report?.({ phase: 'writing', percent })
      progress(percent == null ? usbCopy.installing : usbCopy.installingPercent.replace('{percent}', String(percent)))
    } })
    wrote = true; await loader.hardReset()
  } catch (reason) {
    await transport.disconnect().catch(() => {})
    if (reason instanceof UsbFirmwareFailure) throw reason
    if (!wrote) throw new UsbFirmwareFailure('installation', installationFailure, reason)
    const message = reason instanceof Error ? reason.message : String(reason)
    throw new UsbFirmwareFailure('boot', 'boot_confirmation_failed', usbCopy.bootUnconfirmed.replace('{detail}', () => message))
  }
  let fresh: Data
  let reopened = false
  try {
    await transport.disconnect()
    report?.({ phase: 'verifying' })
    await pause(1000); await session.open()
    reopened = true
    fresh = await session.hello()
  } catch (error) { throw new UsbFirmwareFailure('boot', reopened && !session.isOpen() ? 'usb_disconnected' : 'boot_confirmation_failed', error) }
  const verificationMessage = usbCopy.verificationUnconfirmed
  if (previous?.device_uid && fresh.device_uid !== previous.device_uid) throw new UsbFirmwareFailure('boot', recognizedFirmwareUid(fresh.device_uid) ? 'device_changed' : 'boot_confirmation_failed', verificationMessage)
  if (fresh.version !== expected) throw new UsbFirmwareFailure('boot', 'boot_confirmation_failed', verificationMessage)
  return record(fresh)
}

export function usbPreparationNeeded(identity: Data | null, available: Data): boolean {
  if (!identity) return false
  if (identity.fw !== 'ModuLinkr/nodo' || identity.rak_maintenance !== 1) return true
  return isNewerFirmware(string(available.version), string(identity.version))
}
