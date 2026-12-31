import { useEffect, useMemo, useRef, useState } from 'react'
import { operationUuid } from '@/lib/operation-uuid'
import { localizedDateFormat } from '@/lib/locale'
import { accessSession, identityCsrf } from '@/lib/login-api'
import { gatewayPost, GatewayRequestError } from '@/lib/workspace-api'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import copy from '@/review/certificates-copy.catalog'

export type Action = keyof typeof copy.actions
export type CandidateAction = 'upload' | 'validate' | 'install'
export type ChainCertificate = { role: 'leaf' | 'issuer' | 'root'; fingerprint: string; subject: string; issuer: string; not_after: number }
export type Certificate = {
  id: string
  purpose: string
  service: string
  location: string
  device_uid?: string | null
  mode: string | null
  state: string
  evidence?: string
  fingerprint: string | null
  issuer: string | null
  not_after: number | null
  renewal_at: number | null
  warning_at?: number | null
  critical_at?: number | null
  automatic_renewal: boolean | null
  recovery: string
  trust_download: string | null
  chain?: ChainCertificate[]
  renewal_group?: 'shared_public' | null
  issuer_modes?: string[]
  actions: { id: string; available: boolean; reason?: string | null }[]
}
export type Operation = {
  certificate_id: string
  request_id: string
  action: string
  state: string
  reason?: string | null
  updated_at: number
  mode?: string | null
  expected_fingerprint?: string | null
  candidate_fingerprint?: string | null
  candidate?: { fingerprint: string; issuer: string; not_before?: number; not_after: number; root_fingerprint?: string; root_requires_approval?: boolean } | null
  candidate_actions?: Partial<Record<CandidateAction, boolean>>
  retry_allowed?: boolean
  retry_at?: number | null
  csr_download?: string | null
  trust_download?: string | null
}
export type Inventory = {
  vm: { state: string; viewer_request?: { request_id?: string | null; state: string; evidence?: string; fingerprint?: string | null } | null }
  certificates: Certificate[]
  operations: Operation[]
  operations_available?: boolean
  viewer_modes?: { current: string | null; allowed: string[] }
}

const endpoint = '/api/certificates'
const operationEndpoint = endpoint + '/operations'
const UUID = /^[a-f0-9]{32}$/
const dateFormat = localizedDateFormat({ dateStyle: 'medium', timeStyle: 'short' })
const pendingStates = new Set(['requested', 'running', 'pending', 'waiting', 'installing'])
const publicTlsServices = new Set(['api_server', 'mqtt_server', 'keycloak_server'])
const publicTrustPending = 'certificate_service_trust_destinations_unverified'
const certificateFileLimit = 32768

function textFor(labels: Record<string, string>, key?: string | null, fallback = copy.unknown) {
  return key && Object.hasOwn(labels, key) ? labels[key] : fallback
}
export function formatDate(timestamp?: number | null) {
  const value = new Date((timestamp ?? NaN) * 1000)
  return Number.isFinite(value.getTime()) ? dateFormat.format(value) : copy.unknown
}

function isAction(value: string): value is Action {
  return Object.hasOwn(copy.actions, value)
}

export function badgeVariant(state: string) {
  switch (state) {
    case 'active':
    case 'valid': return 'success'
    case 'not_yet_valid':
    case 'expiring': return 'warning'
    case 'critical':
    case 'expired':
    case 'revoked': return 'destructive'
    default: return 'secondary'
  }
}

export function attentionPriority(state: string) {
  const variant = badgeVariant(state)
  return variant === 'destructive' ? 0 : variant === 'warning' ? 1 : variant === 'secondary' ? 2 : 3
}

export function recoveryFor(certificate: Certificate) {
  if (certificate.service === 'viewer') {
    const viewerRecovery: Record<string, string> = {
      modulinkr_private: copy.recovery.viewer_private,
      organization: copy.recovery.viewer_organization,
      public_acme: copy.recovery.viewer_public,
    }
    return textFor(viewerRecovery, certificate.mode, copy.recovery.viewer_local)
  }
  return textFor(copy.recovery, certificate.purpose, textFor(copy.recovery, certificate.recovery, copy.recovery.provider))
}

export function renewalFor(certificate: Certificate) {
  if (certificate.automatic_renewal === true) {
    return certificate.renewal_at ? copy.renewOn.replace('{date}', formatDate(certificate.renewal_at)) : copy.renewAutomatic
  }
  return certificate.automatic_renewal === false ? copy.renewManual : copy.unknown
}

function operationDownload(operation: Operation | undefined, kind: 'csr' | 'trust') {
  if (!operation || !UUID.test(operation.request_id)) return null
  const path = operationEndpoint + '/' + operation.request_id + '/' + kind
  return (kind === 'csr' ? operation.csr_download : operation.trust_download) === path ? path : null
}


export function issuerModes(item: Certificate, inventory: Inventory) {
  const sources = item.purpose === 'viewer_https' ? inventory.viewer_modes?.allowed : item.issuer_modes
  return (sources ?? []).filter(mode => Object.hasOwn(copy.modes, mode) &&
    (!publicTlsServices.has(item.purpose) || mode !== 'organization_manual' || item.mode === mode))
}

const isPublicManualChange = (item: Certificate, mode?: string | null) =>
  publicTlsServices.has(item.purpose) && mode === 'organization_manual' && item.mode !== mode

export function operationView(certificate: Certificate, operation?: Operation) {
  if (!operation) return undefined
  const candidate = operation.candidate
  const retry = !isPublicManualChange(certificate, operation.mode) && isAction(operation.action) &&
    (operation.action !== 'revoke' || certificate.actions.some(item => item.id === 'revoke' && item.reason !== 'certificate_administrator_required')) &&
    operation.retry_allowed === true && operation.state === 'waiting' && (operation.retry_at ?? 0) * 1000 <= Date.now()
  return {
    ...operation, phase: operation.reason === 'certificate_revocation_recorded' ? 'recorded' : operation.state,
    needsRoot: candidate?.root_requires_approval, rootFingerprint: candidate?.root_fingerprint,
    expiry: candidate?.not_after, issuer: candidate?.issuer,
    fingerprint: candidate?.fingerprint ?? operation.candidate_fingerprint,
    csr: operationDownload(operation, 'csr'), trust: operationDownload(operation, 'trust'),
    retry, waiting: pendingStates.has(operation.state), actions: operation.candidate_actions ?? {},
  }
}
export type CertificateJob = NonNullable<ReturnType<typeof operationView>>

export function canRequest(certificate: Certificate, operation: CertificateJob | undefined, action: string) {
  if (action === 'retry') return operation?.retry === true
  if (operation?.waiting) return false
  if (action === 'install' || action === 'validate' || action === 'upload') {
    return !!operation && UUID.test(operation.request_id) && operation.actions[action] === true
      && (action !== 'validate' || !operation.needsRoot || !!operation.rootFingerprint)
  }
  return isAction(action) && certificate.actions.some(entry => entry.id === action && entry.available)
}

export function useCertificates() {
  const resource = useGatewayResource<Inventory>(endpoint)
  const { data, refresh, loading, receivedAt } = resource
  const [submitted, setSubmitted] = useState<Operation | null>(null)
  const requestIds = useRef(new Map<string,string>())
  const jobs = useMemo(() => {
    const latest = new Map<string, Operation>()
    for (const op of [...(submitted ? [submitted] : []), ...(data?.operations ?? [])]) {
      const current = latest.get(op.certificate_id)
      if (!current || current.updated_at <= op.updated_at) latest.set(op.certificate_id, op)
    }
    const result: Record<string,CertificateJob> = {}
    for (const item of data?.certificates ?? []) {
      const job = operationView(item, latest.get(item.id))
      if (job) result[item.id] = job
    }
    return result
  }, [data, submitted])
  const waiting = Object.values(jobs).some(job => job.waiting || job.reason === publicTrustPending ||
    (job.state === 'validated' && publicTlsServices.has(job.certificate_id) && job.needsRoot))
  useEffect(() => {
    if (!waiting || loading) return
    const handle = setTimeout(refresh, 8000)
    return () => clearTimeout(handle)
  }, [waiting, loading, receivedAt, refresh])
  const unavailable = !!resource.error || !data || data.operations_available === false
  async function submit(certificate: Certificate, action: string, selected?: string, file?: File, root?: File) {
    const job = jobs[certificate.id]
    if (unavailable || !canRequest(certificate, job, action)) throw new Error('certificate_operation_not_applicable')
    if ((file?.size ?? 0) > certificateFileLimit || (root?.size ?? 0) > certificateFileLimit) {
      throw new Error('certificate_material_too_large')
    }
    await accessSession()
    const headers = { 'X-Modulinkr-CSRF': identityCsrf() }
    let id: string
    let response: { operation: Operation }
    try {
      if (job && (action === 'upload' || action === 'validate' || action === 'install')) {
        id = job.request_id
        response = await gatewayPost(operationEndpoint + '/' + id + '/candidate', {
          action,
          ...(action === 'upload' && file ? { certificate: await file.text() } : {}),
          ...(action === 'upload' && root ? { issuer_root: await root.text() } : {}),
          ...(action === 'validate' && job.needsRoot ? { approved_root_sha256: job.rootFingerprint } : {}),
        }, headers)
      } else {
        const retry = action === 'retry' ? job : undefined
        const verb = retry?.action ?? action
        const mode = retry ? retry.mode : verb === 'stage_viewer' || verb === 'renew' ? selected : undefined
        if (isPublicManualChange(certificate, mode)) throw new Error('certificate_issuer_mode_changed')
        const expected = retry ? retry.expected_fingerprint ?? null : certificate.fingerprint ?? null
        const key = JSON.stringify([certificate.id, expected, verb, mode])
        id = retry?.request_id ?? requestIds.current.get(key) ?? operationUuid().replaceAll('-', '')
        requestIds.current.set(key, id)
        try {
          response = await gatewayPost(operationEndpoint, {
            request_id: id, certificate_id: certificate.id, action: verb, expected_fingerprint: expected,
            ...(mode ? { mode } : {}),
          }, headers)
          requestIds.current.delete(key)
        } catch (reason) {
          if (reason instanceof GatewayRequestError && reason.status < 500) requestIds.current.delete(key)
          throw reason
        }
      }
      const result = response.operation
      if (result?.certificate_id !== certificate.id || result.request_id !== id) throw new Error('certificate_operation_unknown')
      setSubmitted(result)
      return result
    } finally {
      refresh()
    }
  }
  return { resource, jobs, unavailable, submit }
}
