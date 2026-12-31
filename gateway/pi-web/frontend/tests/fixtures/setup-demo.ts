import { SetupRequestError } from '../../src/setup/setup-client.ts'
import type { Locale, Platform, SetupClient, SetupJob } from '../../src/setup/setup-client'

export const demoCode = '48720516'
export const demoAddress = '192.0.2.24'
export const demoOrigin = 'https://' + demoAddress
export const demoSshFingerprint = 'SHA256:43fNJrOO1bm5Haw8M0Vy3gYv0IRtBY7xnYX4fcauFZ4'
export const demoStartupStage = 'gateway_communications'
const demoFailures = {
  identity: { phase: 'failed', error: 'setup_install_step_failed', failedStage: 'keycloak', lastCompleted: 'api', confirmed: ['radio'] },
  connection: { phase: 'uncertain', error: 'setup_install_status_unknown', lastCompleted: 'connection', recovery: 'check_status', confirmed: ['radio'] },
  services: { phase: 'failed', error: 'setup_server_unreachable', failedStage: 'gateway_checks', lastCompleted: 'server_installation', recovery: 'check_services', confirmed: ['radio', 'server'] },
  docker: { phase: 'failed', error: 'setup_docker_required', confirmed: ['radio'] },
} satisfies Record<string, SetupJob>

export function simulatedFailure(search: string) {
  const name = new URLSearchParams(search).get('failure')
  if (name === 'gateway') return name
  return name && Object.hasOwn(demoFailures, name) ? name as keyof typeof demoFailures : null
}
const demoSshKey = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA modulinkr-demo'

export function createSetupDemo(failure: ReturnType<typeof simulatedFailure> = null): SetupClient & {
  choosePlatform: (platform: Platform) => void
  initialJob: SetupJob
} {
  let platform: Platform = 'native'
  let locale: Locale | null = failure && failure !== 'gateway' ? 'es' : null
  let deploymentStarted = 0
  let gatewayAuthority = true
  let radioConfirmed = Boolean(failure && failure !== 'gateway')
  let job: SetupJob | null = failure && failure !== 'gateway' ? demoFailures[failure] : null
  const trusted = new Set(failure ? [demoAddress] : [])

  const snapshot = () => ({ platform, locale })
  const requireSession = () => {
    if (!locale) throw new SetupRequestError('setup_session_required')
  }

  return {
    initialJob: job ?? { phase: 'checking' },
    choosePlatform: (value) => { platform = value },
    status: async () => snapshot(),
    unlock: async (code, selectedLocale) => {
      if (locale) throw new SetupRequestError('setup_code_required')
      if (code !== demoCode) throw new SetupRequestError('setup_code_invalid')
      locale = selectedLocale
      return snapshot()
    },
    locale: async (value) => {
      requireSession()
      locale = value
      return snapshot()
    },
    prepareRadio: async () => {
      requireSession()
      return { id: 'preview', phase: 'ready', port: '/dev/ttyUSB0', installed: '1.0.0' }
    },
    radio: async profile => {
      requireSession()
      radioConfirmed = profile.confirmed
      return { ok: radioConfirmed }
    },
    radioHardware: async hardware => {
      requireSession()
      return { ok: hardware.confirmed }
    },
    sshHost: async address => {
      requireSession()
      return { host: address, port: 22, algorithm: 'ssh-ed25519', fingerprint: demoSshFingerprint,
        trust: trusted.has(address) ? 'known' : 'new' }
    },
    sshTrust: async (address, fingerprint, expected) => {
      requireSession()
      if (fingerprint !== demoSshFingerprint || expected !== null && expected !== fingerprint) {
        throw new SetupRequestError('setup_host_unverified')
      }
      trusted.add(address)
      return { fingerprint }
    },
    sshKey: async () => {
      requireSession()
      return { publicKey: demoSshKey }
    },
    preflight: async (details, sudoPassword = '') => {
      requireSession()
      if (details.mode !== 'existing' && !trusted.has(details.address.trim())) throw new SetupRequestError('setup_host_unverified')
      if (details.mode === 'native') {
        await new Promise(resolve => window.setTimeout(resolve, 500))
        if (!sudoPassword) throw new SetupRequestError('setup_sudo_password_required')
        if (sudoPassword !== demoCode) throw new SetupRequestError('setup_sudo_password_invalid')
      }
      return { verified: true }
    },
    deploy: async details => {
      requireSession()
      if (!radioConfirmed) throw new SetupRequestError('setup_radio_required')
      if (details.mode !== 'existing' && !trusted.has(details.address)) throw new SetupRequestError('setup_host_unverified')
      gatewayAuthority = details.gatewayCertificate.mode === 'local'
      deploymentStarted = Date.now()
      job = null
      return { phase: 'checking' }
    },
    recover: async action => {
      requireSession()
      if (job?.recovery !== action) throw new SetupRequestError('setup_request_invalid')
      if (action === 'check_status') {
        job = { ...job, phase: 'failed', error: 'setup_install_incomplete', recovery: 'resume' }
        return job
      }
      job = null
      deploymentStarted = Date.now() - (action === 'check_services' ? 3000 : 0)
      return { phase: action === 'check_services' ? 'connecting' : 'checking' }
    },
    complete: async () => ({ phase: 'ready', origin: demoOrigin }),
    job: async () => {
      requireSession()
      if (job) return job
      const elapsed = Date.now() - deploymentStarted
      const phase: SetupJob['phase'] = elapsed < 1200 ? 'checking'
        : elapsed < 3000 ? 'installing'
        : elapsed < 4600 ? 'connecting' : 'ready'
      return phase === 'ready' ? { phase, gatewayAuthority } : { phase }
    },
  }
}
