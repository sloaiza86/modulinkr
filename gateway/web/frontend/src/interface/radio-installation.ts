import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { useSession } from './session'
import { GatewayRequestError, gatewayPost, gatewayRequest } from '@/lib/workspace-api'
import copy from '@/review/admin-copy.catalog'
import updates from '@/review/updates-copy.catalog'

export type RadioImage = { version: string; sha256: string; port?: string }
export type RadioState = {
  available_version?: string
  available_image_id?: string
  update_available?: boolean
  comparison?: string
  port?: string
  updating?: boolean
}
type Report = { id: string; version?: string; state: 'running' | 'done' | 'failed'; code?: string; phase: string }

export function radioReady(info?: RadioState | null) {
  return info?.update_available === true && !info.updating && info.comparison === 'different' &&
    !!info.available_image_id && !!info.available_version
}

type Reference = { id: string; version: string }

function readReference(key: string | null): Reference | null {
  if (!key) return null
  try {
    const value = JSON.parse(sessionStorage.getItem(key) ?? 'null')
    if (typeof value?.id === 'string' && /^[a-zA-Z0-9_-]{1,64}$/.test(value.id) &&
        typeof value.version === 'string' && value.version.length > 0 && value.version.length <= 128) return value
  } catch { /* La consulta en curso también funciona sin almacenamiento local. */ }
  return null
}

export function useRadioInstallation(refresh: () => void, source: 'radio' | 'updates') {
  const { account, access } = useSession()
  const key = account?.actorId && access.allowed('firmware.install')
    ? 'modulinkr.radio.' + JSON.stringify([account.actorId, source]) : null
  const [scope, setScope] = useState(key)
  const [resumed, setResumed] = useState(() => readReference(key))
  const [phase, setPhase] = useState('')
  const [outcome, setOutcome] = useState<{ ok: boolean; text: string } | null>(null)
  const setResult = (text: string, ok = false) => setOutcome(text ? { ok, text } : null)
  const active = useRef<AbortController | null>(null)
  const resume = useEffectEvent((reference: Reference) => {
    void observe({ reference })
  })
  if (scope !== key) {
    setScope(key)
    setResumed(readReference(key))
    setOutcome(null)
    setPhase('')
  }
  useEffect(() => {
    if (resumed) resume(resumed)
    return () => {
      active.current?.abort()
      active.current = null
    }
  }, [key, resumed])

  function status(id: string, signal: AbortSignal) {
    return gatewayRequest<Report>('/api/radio/firmware/status?id=' + encodeURIComponent(id), { signal })
  }

  async function observe(request: { reference: Reference } | { image: RadioImage; recovery: boolean }) {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(180000)])
    setResult('')
    setPhase(copy.radio.phases.preparing)
    try {
      let state: Report
      let reference: Reference
      if ('reference' in request) {
        reference = request.reference
        state = await status(reference.id, signal)
      } else {
        const { image, recovery } = request
        const current = await gatewayRequest<RadioState>('/api/radio/estado', { signal })
        if ((image.port && image.port !== current.port) || (!recovery && !radioReady(current)) ||
            current.available_version !== image.version || current.available_image_id !== image.sha256) {
          setResult(copy.radio.errors.radio_image_changed)
          return
        }
        state = await gatewayPost<Report>('/api/radio/firmware/update', {
          expected_version: image.version, expected_image_id: image.sha256, recovery,
        }, {}, signal)
        if (!state?.id) throw new Error('radio_update_unconfirmed')
        reference = { id: state.id, version: image.version }
        // Solo se recupera la consulta. La orden de instalación no se repite.
        if (key) {
          try { sessionStorage.setItem(key, JSON.stringify(reference)) }
          catch { /* El seguimiento continúa en esta vista. */ }
        }
      }
      for (;;) {
        signal.throwIfAborted()
        if (state.id !== reference.id || (state.version && state.version !== reference.version))
          throw new Error('radio_update_unconfirmed')
        if (state.state === 'done') {
          setResult(copy.radio.phases.completed, true)
          break
        }
        if (state.state === 'failed') {
          setResult(radioFailure(state.code))
          break
        }
        if (state.state !== 'running') throw new Error('radio_update_unconfirmed')
        const phases = copy.radio.phases
        if (Object.hasOwn(phases, state.phase)) setPhase(phases[state.phase as keyof typeof phases])
        await new Promise(resolve => setTimeout(resolve, 1000))
        signal.throwIfAborted()
        state = await status(reference.id, signal)
      }
    } catch (reason) {
      if (!controller.signal.aborted) {
        setResult(reason instanceof GatewayRequestError && reason.status < 500 && reason.status !== 404
          ? radioFailure(reason.code ?? reason.message) : updates.resultUnconfirmed)
      }
    } finally {
      if (active.current === controller) active.current = null
      if (!controller.signal.aborted) {
        setPhase('')
        refresh()
      }
    }
  }

  const report = phase ? { phase: 'preparing', label: phase }
    : outcome ? { phase: outcome.ok ? 'completed' : 'failed', label: outcome.text } : null
  function start(image: RadioImage, recovery = false) {
    if (image.version && image.sha256 && !resumed) return observe({ image, recovery })
  }
  function reset() {
    if (key) {
      try { sessionStorage.removeItem(key) }
      catch { /* El navegador puede impedir el acceso al almacenamiento. */ }
    }
    setResumed(null)
    setOutcome(null)
  }
  return { start, phase, report, result: outcome?.text, reset, resumed }
}

export function radioFailure(code?: string) {
  const errors = copy.radio.errors
  return code && Object.hasOwn(errors, code) ? errors[code as keyof typeof errors] : errors.radio_update_failed
}
