export type NodeDiagnostic = {
  firmware: string | null
  delivery: 'lora-direct' | 'lora-relay' | 'nbiot-direct' | 'nbiot-relay' | null
  rssi: number | null
  snr: number | null
  hops: number | null
  dutyCycle: number | null
  modemFlags: number | null
  cellularSignalCsq: number | null
  diagnosticSeconds?: number
  publicationSeconds?: number
  health: {
    fault: number | null
    resetReason: number | null
    boots: number | null
    probes: number | null
    reinits: number | null
    resets: number | null
    radioBootsObserved?: number
    radioBootsSinceSeconds?: number
    radioRecovery?: {
      attemptedAtSeconds?: number
      cause?: string
      outcome?: string
    }
    radioLinkRecoveredAtSeconds?: number
    reboots: number | null
    countersSinceSeconds?: number
    ageSeconds?: number
  } | null
}

export function modemRegistrationState(data: Pick<NodeDiagnostic, 'modemFlags' | 'diagnosticSeconds'>) {
  const { modemFlags: flags, diagnosticSeconds: seconds } = data
  if (flags === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return 'missing'
  if (seconds >= 135) return 'stale'
  if (!Number.isInteger(flags) || flags < 0 || flags > 15 || (flags & 8) !== 0) return 'unknown'
  return (flags & 1) !== 0 ? 'registered' : 'unregistered'
}

export function cellularSignalDbm(csq: number | null) {
  return csq !== null && Number.isInteger(csq) && csq >= 0 && csq <= 31 ? -113 + 2 * csq : null
}
