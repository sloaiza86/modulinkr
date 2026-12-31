import type { AccessState } from '@/lib/login-api'
import type { SetupRadioProfile } from './setup-radio'

export type ActivationResult = AccessState | {step: 'gateway_recovery'; code: string; confirmation: string}

export const locales = {
  es: 'Español',
  en: 'English',
  ca: 'Català',
  'ca-valencia': 'Valencià',
  eu: 'Euskara',
  gl: 'Galego',
  'oc-aranes': 'Aranés',
} as const

export type Locale = keyof typeof locales
export type Platform = 'native' | 'container'
export type ServerMode = 'existing' | 'native' | 'container' | 'cohosted'
export type SetupSession = {
  platform: Platform
  nativePc?: boolean
  firstRadio?: boolean
  locale: Locale | null
  startupFailure?: string
  welcome?: { locale: Locale; gatewayAuthority: boolean }
}
export type CertificateMode = 'local' | 'public_acme' | 'organization'
export type CertificateChoice = { mode: CertificateMode; host: string; certificate: string; key: string; authority: string }
export const localCertificate: CertificateChoice = { mode: 'local', host: '', certificate: '', key: '', authority: '' }

function validGatewayIp(host: string) {
  if (!/^((0|[1-9][0-9]{0,2})\.){3}(0|[1-9][0-9]{0,2})$/.test(host)) return false
  const octets = host.split('.').map(Number)
  return octets.every(value => value <= 255) && host !== '0.0.0.0' &&
    !(octets[0] >= 224 && octets[0] <= 239) && !(octets[0] === 169 && octets[1] === 254) &&
    host !== '255.255.255.255'
}

export function gatewayCertificateHost(input: string, installationAddress: string): string | null {
  const host = input.trim()
  // El campo vacío conserva la IPv4 de instalación. El nombre DNS se elige expresamente.
  if (!host) return validGatewayIp(installationAddress) ? '' : null
  if (validGatewayIp(host)) return host
  if (host.length > 253 || !host.includes('.')) return null
  const labels = host.split('.')
  if (labels.some(label => !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(label))) return null
  // El navegador interpreta un sufijo decimal o hexadecimal como parte de una dirección IP.
  const suffix = labels[labels.length - 1].toLowerCase()
  if (suffix === 'localhost' || /^(?:[0-9]+|0x[0-9a-f]*)$/.test(suffix)) return null
  return host.toLowerCase()
}

export type SshHost = { host: string; port: number; algorithm: string; fingerprint: string; trust: 'new' | 'known' | 'changed' }
export type ServerDetails = {
  mode: ServerMode
  address: string
  sshUser: string
  sshFingerprint: string
  administrator: string
  administratorPassword: string
  gatewayCertificate: CertificateChoice
  serverCertificate: CertificateChoice | null
}
export type SetupRecovery = 'check_status' | 'resume' | 'check_services' | 'check_gateway'
export type SetupService = 'server' | 'mqtt' | 'radio'
export type RadioPreparation = {
  id: string
  phase: 'queued' | 'checking' | 'install' | 'update' | 'writing' | 'verifying' | 'ready' | 'failed'
  port?: string
  installed?: string | null
  available?: string
  error?: string
}
export type SetupJob = {
  phase: 'checking' | 'installing' | 'connecting' | 'ready' | 'failed' | 'uncertain'
  error?: string
  gatewayAuthority?: boolean
  failedStage?: string
  lastCompleted?: string
  recovery?: SetupRecovery
  confirmed?: SetupService[]
}
export type FirstRadio = {
  phase: 'idle' | 'checking' | 'confirm' | 'disconnect' | 'reconnect' | 'writing' | 'verifying' | 'ready' | 'failed'
  error?: 'missing' | 'ambiguous' | 'identity' | 'changed' | 'timeout' | 'interrupted' | 'failed' | 'boot'
}
export type SetupClient = {
  status: () => Promise<SetupSession>
  unlock: (code: string, locale: Locale) => Promise<SetupSession>
  locale: (locale: Locale) => Promise<SetupSession>
  prepareRadio: (action?: 'check' | 'install' | 'update', confirmation?: string) => Promise<RadioPreparation>
  radio: (profile: SetupRadioProfile) => Promise<{ ok: boolean }>
  radioHardware: (hardware: Pick<SetupRadioProfile, 'band' | 'confirmed'>) => Promise<{ ok: boolean }>
  deploy: (details: ServerDetails) => Promise<SetupJob>
  sshHost: (address: string) => Promise<SshHost>
  sshTrust: (address: string, fingerprint: string, expected: string | null) => Promise<{ fingerprint: string }>
  sshKey: () => Promise<{ publicKey: string }>
  preflight: (details: ServerDetails, sudoPassword?: string) => Promise<{ verified: boolean }>
  job: () => Promise<SetupJob>
  recover: (action: SetupRecovery) => Promise<SetupJob>
  complete: () => Promise<{ phase: 'ready'; origin: string }>
}

export class SetupRequestError extends Error {}

export async function waitForSetupLogin(url: string) {
  const deadline = Date.now() + 30_000
  await new Promise(resolve => setTimeout(resolve, 6500))
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url, {
        cache: 'no-store', credentials: 'omit', mode: 'no-cors', redirect: 'error',
        signal: AbortSignal.timeout(1800),
      })
      if (response.ok || response.type === 'opaque') return response.ok
    } catch {
      // El visor puede estar reiniciando con el certificado definitivo.
    }
    await new Promise(resolve => setTimeout(resolve, 850))
  }
  return false
}

async function setupRequest<Response>(path = '', body?: object, timeout = 12_000): Promise<Response> {
  const result = await fetch('/api/setup' + path, {
    method: body === undefined ? 'GET' : 'POST',
    keepalive: path === '/complete',
    cache: 'no-store',
    credentials: 'same-origin',
    redirect: 'error',
    signal: AbortSignal.timeout(timeout),
    ...(body === undefined ? {} : {
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  })
  if (!result.ok) {
    const value = await result.json().catch(() => null)
    throw new SetupRequestError(value?.detail ?? 'setup_request_failed')
  }
  return result.json()
}

export const setupClient = {
  status: () => setupRequest(),
  firstRadio: action => setupRequest<FirstRadio>('/first-radio', action === 'confirm'
    ? { action, model: 'Heltec WiFi LoRa 32 V3', replace: true }
    : action ? { action } : undefined),
  unlock: (code, locale) => setupRequest('/unlock', { code, locale }),
  locale: (locale) => setupRequest('/locale', { locale }),
  prepareRadio: (action, confirmation) => setupRequest<RadioPreparation>('/radio-preparation',
    action ? { action, confirmation: confirmation ?? null } : undefined),
  // El servicio consulta la radio, aplica el perfil y espera la confirmación del receptor.
  radio: profile => setupRequest('/radio', profile, 120_000),
  radioHardware: ({ band, confirmed }) => setupRequest('/radio-hardware', { band, confirmed }),
  deploy: (details) => setupRequest('/deployment', details),
  sshHost: address => setupRequest('/ssh-host', { address }),
  sshTrust: (address, fingerprint, expected) => setupRequest('/ssh-trust', { address, fingerprint, expected }),
  sshKey: () => setupRequest('/ssh-key', {}),
  job: () => setupRequest('/deployment'),
  recover: action => setupRequest('/deployment/recovery', { action }, 65_000),
  complete: () => setupRequest('/complete', {}),
  preflight: ({mode, address, sshUser, sshFingerprint}, sudoPassword = '') =>
    setupRequest('/preflight', {mode, address: address.trim(), sshUser, sudoPassword, sshFingerprint}, 65_000),
  activation: () => setupRequest<AccessState>('/activation'),
  activate: (fields: Record<string, string | boolean>, start = false) =>
    setupRequest<ActivationResult>(start ? '/activation/start' : '/activation/step', {fields}, 45_000),
} satisfies SetupClient & {
  firstRadio: (action?: 'check' | 'confirm' | 'cancel') => Promise<FirstRadio>
  activation: () => Promise<AccessState>
  activate: (fields: Record<string, string | boolean>, start?: boolean) => Promise<ActivationResult>
}
