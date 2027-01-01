import { activeLocale, localizedDateFormat } from '../lib/locale.ts'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { toast } from '@/components/ui/toast-manager'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import { accessSession, identityCsrf } from '@/lib/login-api'
import { GatewayRequestError, gatewayPost } from '@/lib/workspace-api'
import { versionWithoutBuild } from '@/lib/firmware-version'
import copy from '@/review/updates-copy.catalog'
import type { Schedule } from '@/lib/update-schedule'
import { useSession } from './session'
import { useRadioInstallation } from './radio-installation'

type Component = keyof typeof copy.targets
type Phase = keyof typeof copy.phases
type PackageAction = 'download' | 'install'
type UpdateAction = PackageAction | 'installRadio' | 'details'
type ComponentUpdate = {
  component: Component
  installed: string[]
  available: string | null
  newer: boolean
  sha256: string | null
  notes: string[]
  blocked_by: Component[]
  downloaded?: boolean
}
type UpdateStatus = {
  schedule?: Schedule | null
  checked_at: number | null
  error: string | null
  checking: boolean
  automatic: boolean
  server_busy?: boolean
  gateway_busy?: boolean
  components: ComponentUpdate[]
  progress: UpdateProgress | null
  operations?: Partial<Record<Component, UpdateProgress>>
}
type UpdateProgress = {
  component: Component
  phase: Phase
  action?: PackageAction
  sha256?: string | null
  version?: string | null
  received?: number
  size?: number
  space?: GatewayRequestError['space']
  code?: string | null
  updated_at?: number
}
type PackageOperation = {
  id: symbol
  component: Component
  version: string
  sha256: string | null
  action: PackageAction
  baseline: UpdateProgress | null
  progress: UpdateProgress | null
  confirmationSize?: { height: number; footerHeight: number }
  result?: { title: string; description?: string; unconfirmed?: boolean }
}

const endpoint = '/api/updates'
const dateFormat = localizedDateFormat({ dateStyle: 'medium', timeStyle: 'short' })
const activePhases: Phase[] = ['downloading', 'preparing', 'installing', 'migrating', 'checking_boot']
const observationTimeout = 180000
const emptyRows = (Object.keys(copy.targets) as Component[]).map(component => ({
  component, installed: [], available: null, newer: false, sha256: null, notes: [], blocked_by: [],
}))
function supportsPackageOperations(row: ComponentUpdate) {
  return row.component === 'nodes' || row.component === 'radio' || typeof row.downloaded === 'boolean'
}

function progressPercent(progress: UpdateProgress | null) {
  if (progress?.phase !== 'downloading') return null
  const { size, received } = progress
  if (typeof size !== 'number' || !Number.isFinite(size) || size <= 0 ||
    typeof received !== 'number' || !Number.isFinite(received)) return null
  return Math.round(Math.min(1, Math.max(0, received / size)) * 100)
}

function sameProgress(left: UpdateProgress | null, right: UpdateProgress) {
  return !!left && left.component === right.component && left.phase === right.phase && left.version === right.version &&
    left.action === right.action && left.sha256 === right.sha256 && left.received === right.received &&
    left.size === right.size && left.updated_at === right.updated_at && left.code === right.code
}

function operationProgress(operation: PackageOperation, progress: UpdateProgress | null) {
  if (!progress || progress.component !== operation.component) return null
  if (progress.action && progress.action !== operation.action) return null
  if (progress.sha256 ? progress.sha256 !== operation.sha256 : progress.version !== operation.version) return null
  const latest = operation.progress?.updated_at ?? operation.baseline?.updated_at
  if (latest != null && progress.updated_at != null && progress.updated_at < latest) return null
  return sameProgress(operation.baseline, progress) ? null : progress
}

function downloadFailure(code?: string | null) {
  return code === 'update_node_image_untrusted' ? copy.nodeVerificationFailed : copy.prepareFailed
}

function updateErrorDescription(code?: string | null, space?: GatewayRequestError['space']) {
  if (code === 'update_space_insufficient') {
    if (!space || typeof space.volume !== 'string' || !space.volume.startsWith('/') ||
        !Number.isSafeInteger(space.missing_bytes) || space.missing_bytes <= 0) return copy.errors.update_space_unavailable
    const amount = new Intl.NumberFormat(activeLocale).format(Math.ceil(space.missing_bytes / (1024 * 1024)))
    return copy.errors.update_space_insufficient.replace('{amount}', amount).replace('{volume}', () => space.volume)
  }
  return code && Object.hasOwn(copy.errors, code) ? copy.errors[code as keyof typeof copy.errors] : undefined
}

function packageResult(title: string, code?: string | null, space?: GatewayRequestError['space']) {
  if (code === 'update_runtime_invalid' || code === 'update_runtime_mismatch') {
    return { title: copy.errors.update_runtime_invalid }
  }
  return { title, description: updateErrorDescription(code, space) }
}

export function useUpdateCatalog() {
  const { access } = useSession()
  const configure = access.allowed('gateway.configure')
  const manageServer = access.allowed('updates.install')
  const install = access.allowed('firmware.install')
  const live = access.allowed('readings.view')
  const resource = useGatewayResource<UpdateStatus>(live ? endpoint : null, 2000)
  const [busy, setBusy] = useState<'check' | 'preferences' | null>(null)
  const [operation, setOperation] = useState<PackageOperation | null>(null)
  const [detail, setDetail] = useState<{ row: ComponentUpdate; action: UpdateAction } | null>(null)
  const detailTrigger = useRef<HTMLButtonElement | null>(null)
  const checkTrigger = useRef<HTMLButtonElement | null>(null)
  const dismissedProgress = useRef<UpdateProgress | null>(null)
  const status = resource.data
  const progress = status?.progress ?? null
  const progressActive = status?.server_busy === true || status?.gateway_busy === true || !!progress && activePhases.includes(progress.phase)
  const operationActive = operation !== null && !operation.result

  const checking = busy === 'check' || status?.checking
  const updatesBusy = !!(busy || checking || operationActive || progressActive || resource.loading)
  const needsMetadata = (component: Component) => status?.components.some(row =>
    row.component === component && row.newer && typeof row.downloaded !== 'boolean')
  const nodeMetadata = useGatewayResource<{ version?: string; flash_ready?: boolean }>(
    live && install && needsMetadata('nodes') ? '/api/config/firmware' : null, 5000)
  const radioMetadata = useGatewayResource<{ available_version?: string; available_image_id?: string }>(
    live && install && configure && needsMetadata('radio') ? '/api/radio/estado' : null, 5000)

  function packageReady(row: ComponentUpdate) {
    if (!row.sha256 || !row.available) return false
    if (typeof row.downloaded === 'boolean') return row.downloaded
    if (row.component === 'nodes') {
      return !nodeMetadata.loading && !nodeMetadata.error && nodeMetadata.data?.flash_ready === true &&
        nodeMetadata.data.version === row.available
    }
    if (row.component === 'radio') {
      return !radioMetadata.loading && !radioMetadata.error && radioMetadata.data?.available_image_id === row.sha256 &&
        radioMetadata.data.available_version === row.available
    }
    return false
  }

  function observeOperation(current: PackageOperation, snapshot: UpdateStatus): PackageOperation {
    if (current.result) return current
    const reported = operationProgress(current, snapshot.operations?.[current.component] ?? snapshot.progress)
    const matchingRow = snapshot.components?.find(row => row.component === current.component && row.available === current.version && row.sha256 === current.sha256)
    if (reported && activePhases.includes(reported.phase)) {
      if (sameProgress(current.progress, reported) || current.progress &&
        (activePhases.indexOf(reported.phase) < activePhases.indexOf(current.progress.phase) ||
          reported.phase === current.progress.phase && (progressPercent(reported) ?? -1) < (progressPercent(current.progress) ?? -1))) return current
      return { ...current, progress: reported }
    }
    if (current.action === 'download') {
      if ((matchingRow && packageReady(matchingRow)) || (reported?.action === 'download' && reported.phase === 'completed')) {
        return { ...current, result: { title: copy.downloaded } }
      }
    } else if (!snapshot.operations && matchingRow?.installed.includes(current.version)) {
      return { ...current, result: { title: copy.phases.completed } }
    }
    if (reported && (current.action !== 'download' || reported.phase !== 'completed')) {
      const title = current.action === 'download' && reported.phase === 'failed'
        ? downloadFailure(reported.code) : copy.phases[reported.phase]
      return { ...current, result: packageResult(title, reported.code, reported.space) }
    }
    return current
  }

  const applyUpdateStatus = useEffectEvent((snapshot: UpdateStatus) => {
    const reported = snapshot.progress
    const dismissed = reported && sameProgress(dismissedProgress.current, reported)
    if (!dismissed) dismissedProgress.current = null
    setOperation(current => {
      if (current) return observeOperation(current, snapshot)
      if (dismissed || !reported || !activePhases.includes(reported.phase)) return null
      const row = snapshot.components.find(item => item.component === reported.component &&
        (reported.sha256 ? item.sha256 === reported.sha256 : item.available === reported.version))
      if (!row?.available || !supportsPackageOperations(row) || !canManage(row)) return null
      const downloading = reported.phase === 'downloading' || reported.phase === 'preparing' && row.downloaded !== true
      return { id: Symbol(), component: reported.component, version: row.available, sha256: row.sha256,
        action: reported.action ?? (downloading ? 'download' : 'install'), baseline: null, progress: reported }
    })
  })

  useEffect(() => {
    if (status && !resource.loading && !resource.error) applyUpdateStatus(status)
  }, [status, resource.loading, resource.error, nodeMetadata.data, nodeMetadata.loading, nodeMetadata.error,
    radioMetadata.data, radioMetadata.loading, radioMetadata.error])

  useEffect(() => {
    if (!operation || operation.result) return
    const timer = setTimeout(() => {
      setOperation(current => current === operation
        ? { ...operation, result: { title: copy.resultUnconfirmed, unconfirmed: true } } : current)
    }, observationTimeout)
    return () => clearTimeout(timer)
  }, [operation])

  function updateAction(row: ComponentUpdate): UpdateAction {
    if (!row.newer || !row.sha256 || !supportsPackageOperations(row) || !canManage(row)) return 'details'
    if (!packageReady(row)) return 'download'
    if (row.component === 'nodes') return 'details'
    if (row.component === 'radio') return 'installRadio'
    return 'install'
  }

  function canManage(row: ComponentUpdate) {
    if (row.component === 'server') return manageServer
    if (row.component === 'gateway') return manageServer || access.allowed('updates.gateway')
    return install && (row.component === 'nodes' || configure)
  }

  function openAction(row: ComponentUpdate, trigger: HTMLButtonElement) {
    const action = updateAction(row)
    detailTrigger.current = trigger
    setDetail({ row, action })
  }

  async function check() {
    setBusy('check')
    try {
      await gatewayPost(endpoint + '/check')
    } catch {
      toast.add({ type: 'error', title: copy.checkFailed, timeout: 6000 })
    } finally {
      setBusy(null)
      resource.refresh()
    }
  }

  async function changeAutomatic(value: boolean) {
    setBusy('preferences')
    try {
      await gatewayPost(endpoint + '/preferences', { automatic: value })
    } catch {
      toast.add({ type: 'error', title: copy.preferencesFailed, timeout: 6000 })
    } finally {
      setBusy(null)
      resource.refresh()
    }
  }

  async function runPackageAction(row: ComponentUpdate, action: PackageAction, trigger: HTMLButtonElement) {
    if (!row.sha256 || !row.available || !supportsPackageOperations(row) || !canManage(row)) return
    const installing = action === 'install'
    const id = Symbol()
    const height = trigger.closest<HTMLElement>('[data-slot="dialog-content"]')?.offsetHeight
    const footerHeight = trigger.closest<HTMLElement>('[data-slot="dialog-footer"]')?.offsetHeight
    const confirmationSize = height && footerHeight ? { height, footerHeight } : undefined
    setOperation({ id, component: row.component, version: row.available, sha256: row.sha256, action, baseline: status?.operations?.[row.component] ?? progress, progress: null, confirmationSize })
    try {
      const headers: Record<string, string> = {}
      if (row.component === 'server') {
        await accessSession()
        headers['X-Modulinkr-CSRF'] = identityCsrf()
      }
      const response = await gatewayPost<UpdateStatus>(`${endpoint}/${installing ? 'install' : 'prepare'}/${row.component}`,
        { sha256: row.sha256 }, headers, AbortSignal.timeout(observationTimeout))
      setOperation(current => {
        if (current?.id !== id || current.result) return current
        if (action === 'download' && typeof row.downloaded !== 'boolean') return { ...current, result: { title: copy.downloaded } }
        return response ? observeOperation(current, response) : current
      })
      if (row.component === 'nodes') nodeMetadata.refresh()
      if (row.component === 'radio') radioMetadata.refresh()
    } catch (error) {
      setOperation(current => {
        if (current?.id !== id || current.result) return current
        if (!(error instanceof GatewayRequestError) || error.status === 502 || error.status === 504) return current
        const code = error.code ?? error.message
        return { ...current, result: packageResult(installing ? copy.installFailed : downloadFailure(code), code, error.space) }
      })
    } finally {
      resource.refresh()
    }
  }

  function closeDialog() {
    if (operation?.result?.unconfirmed) dismissedProgress.current = operation.progress ?? progress
    setDetail(null)
    setOperation(null)
  }

  const radio = useRadioInstallation(() => { resource.refresh(); radioMetadata.refresh() }, 'updates')
  const resumed = radio.resumed
  const detailRow = resumed ? status?.components.find(row => row.component === 'radio' && row.available === resumed.version) : detail?.row
  const detailAction = resumed ? 'installRadio' : detail?.action
  const currentDetailRow = detailRow && status?.components.find(row => row.component === detailRow.component && row.sha256 === detailRow.sha256)
  const detailBlockers = (currentDetailRow ?? detailRow)?.blocked_by ?? []
  const detailCanRun = !!currentDetailRow && !resource.error && !updatesBusy && currentDetailRow.newer &&
    currentDetailRow.blocked_by.length === 0 && updateAction(currentDetailRow) === detailAction
  const operationPhase = operation?.progress?.phase ?? (operation?.action === 'install' ? 'installing' : 'downloading')
  const operationTitle = operation?.result?.title ?? copy.phases[operationPhase]
  const operationValue = progressPercent(operation?.progress ?? null)
  const confirmationSize = operationActive ? operation.confirmationSize : undefined
  const locked = updatesBusy || !!radio.phase
  const available = !!status && !resource.error
  const rows = emptyRows.map((empty: ComponentUpdate) => {
    const row = status?.components.find(candidate => candidate.component === empty.component) ?? empty
    const action = updateAction(row)
    const metadataLoading = row.component === 'nodes' && nodeMetadata.loading || row.component === 'radio' && radioMetadata.loading
    const versions = [...new Set(row.installed.map(versionWithoutBuild))]
    return {
      ...row, key: row.component, title: copy.targets[row.component], action, installed: versions.join(', ') || copy.notConfirmed,
      ready: packageReady(row), blocked: blockers(row.blocked_by),
      version: row.available ? versionWithoutBuild(row.available) : status?.checked_at ? copy.notAvailable : copy.notSearched,
      disabled: locked || !!metadataLoading,
      open: (button: HTMLButtonElement) => openAction(row, button),
    }
  })
  const selected = operation ? status?.components.find(row => row.component === operation.component &&
    row.sha256 === operation.sha256 && row.available === operation.version) ?? detailRow : detailRow
  const key = resumed ? 'radio' : operation?.component ?? selected?.component
  const version = resumed?.version ?? operation?.version ?? selected?.available
  const active = !!radio.phase || !!operationActive
  const row = key ? {
    key, title: copy.targets[key], available: version ? versionWithoutBuild(version) : copy.notAvailable,
    action: operation?.action ?? detailAction, blocked: blockers(detailBlockers), notes: selected?.notes ?? [],
    external: !!selected?.available && selected.newer && !supportsPackageOperations(selected),
    readOnly: !!selected && !canManage(selected), sha256: selected?.sha256,
    active, status: radio.phase || radio.result || operationTitle,
    description: operation?.result?.description, progress: operationValue,
    done: !!radio.result || !!operation?.result,
    runnable: detailCanRun && !radio.phase && !radio.result,
    confirmationSize,
  } : null

  function run(button: HTMLButtonElement) {
    if (!currentDetailRow || !detailCanRun || radio.phase || radio.result || operation) return
    if (detailAction === 'installRadio' && currentDetailRow.available && currentDetailRow.sha256) {
      void radio.start({ version: currentDetailRow.available, sha256: currentDetailRow.sha256 })
    } else if (detailAction === 'download' || detailAction === 'install') {
      void runPackageAction(currentDetailRow, detailAction, button)
    }
  }

  return {
    operations: Object.values(status?.operations ?? (progress ? { [progress.component]: progress } : {})).map(item => ({
      ...item, active: activePhases.includes(item.phase), percent: progressPercent(item),
      label: item.action === 'download' && item.phase === 'completed' ? copy.downloaded :
        item.action === 'download' && item.phase === 'failed' ? downloadFailure(item.code) : copy.phases[item.phase] ?? copy.resultUnconfirmed,
    })),
    rows, row, active, run, trigger: detailTrigger, fallback: checkTrigger, checking, locked,
    check, canCheck: live, changeAutomatic, savingPreferences: busy === 'preferences', automatic: !!status?.automatic,
    canConfigure: available && configure, canSchedule: available && manageServer,
    schedule: status?.schedule, refresh: resource.refresh, error: resource.error ? copy.loadFailed : status?.error ? copy.checkFailed : '',
    lastCheck: status?.checked_at ? copy.lastCheck + ' · ' + dateFormat.format(status.checked_at * 1000)
      : resource.loading ? copy.loading : copy.notChecked,
    close() { if (!active) { radio.reset(); closeDialog() } },
  }
}

function blockers(values: Component[]) {
  return values.map(name => copy.targets[name]).join(', ')
}
