import { addressFragment, addressPath } from '@/lib/viewer-address'
import { forgetExchanges } from '../exchange-session'
import { useState, useCallback, useEffect, useRef } from 'react'
import { AccessError, accessRestart, accessSession, accessSubmit, recoveryRequest, recoverySession, signOut } from '@/lib/login-api'
import type { AccessView } from '@/lib/login-api'
import messages from '@/locales/messages.catalog'

export async function leaveSession() {
  forgetExchanges()
  const confirmed = await signOut()
  location.replace(confirmed ? '/login' : '/login?logout=pending')
}

export function useAccess() {
  const [recoveryToken] = useState(() => new URLSearchParams(location.hash.slice(1)).get('action'))
  const [forgot, setForgot] = useState(false), [delivery, setDelivery] = useState<'available' | 'unavailable'>('unavailable')
  const [state, setState] = useState<'idle' | 'loading' | 'connection' | 'credentials'>('loading')
  const [access, setAccess] = useState<AccessView | null>(null)
  const [providerUnavailable, setProviderUnavailable] = useState(false)
  const [error, setError] = useState(() => new URLSearchParams(location.search).get('logout') === 'pending' ? messages.access.logoutPending : '')
  const ready = useCallback(async (next: AccessView) => {
    setProviderUnavailable(false)
    if (next.step === 'authenticated') {
      setState('loading')
      location.replace(location.hash === addressFragment ? addressPath : '/')
    } else { setAccess(next); setState('idle') }
  }, [])
  const failure = useCallback((value: unknown) => {
    if (recoveryToken) {
      const invalid = value instanceof AccessError && value.code === 'identity_recovery_token_invalid'
      setAccess({ step: invalid ? 'expired' : 'error' })
      setState('idle')
      setError(invalid ? '' : messages.access.unavailable)
      return
    }
    const denied = value instanceof AccessError && value.code === 'identity_access_denied'
    setState(denied ? 'idle' : 'connection')
    setProviderUnavailable(value instanceof AccessError && value.code === 'identity_provider_unavailable')
    setError(denied ? messages.access.denied : messages.access.unavailable)
  }, [recoveryToken])
  useEffect(() => {
    document.title = messages.login.pageTitle
    let live = true
    if (recoveryToken) history.replaceState(null, '', location.pathname + location.search)
    const initialize = recoveryToken ? recoveryRequest('step', {token: recoveryToken}) : accessSession()
    void initialize.then(value => { if (live) void ready(value).catch(failure) }).catch(value => { if (live) failure(value) })
    return () => { live = false }
  }, [ready, failure, recoveryToken])
  const submit = async (fields: Record<string, string | boolean>, start = false) => {
    setState('loading'); setError('')
    try {
      const current = access ?? await accessSession()
      if (!recoveryToken && current.step === 'authenticated') {
        await ready(current)
        return
      }
      const next = recoveryToken ? await recoveryRequest('step', {fields}) : await accessSubmit(fields, start)
      await ready(next)
      if (next.step === 'credentials' && next.errors?.length) setState('credentials')
    } catch (value) {
      if (!recoveryToken) {
        const confirmed = await accessSession().catch(() => null)
        if (confirmed?.step === 'authenticated') { await ready(confirmed); return }
      }
      setAccess(null)
      failure(value)
    }
  }
  useEffect(() => {
    forgetExchanges()
  }, [])
  const restart = async () => {
    if (recoveryToken) {location.replace('/login'); return}
    setError(''); setState('loading'); setAccess(null)
    try { await ready(await accessRestart()) } catch (value) { failure(value) }
  }
  const pending = useRef(false)
  const run = async (action: () => Promise<void>) => {
    if (pending.current) return
    pending.current = true
    try { await action() } finally { pending.current = false }
  }
  const requestRecovery = () => run(async () => {
    try {
      const session = await recoverySession()
      setDelivery(session.emailDelivery)
      setError('')
      setForgot(true)
    } catch (e) { failure(e) }
  })
  const step = forgot ? 'forgot' : !access || access.step === 'credentials' ? 'login' : access.step
  return {
    step, access, error, state, delivery, providerUnavailable, requestRecovery,
    entering: Boolean(recoveryToken && !access),
    submit: (fields: Record<string, string | boolean>, start = false) => run(() => submit(fields, start)),
    restart: () => run(restart),
    back: () => { setForgot(false); setError('') },
    reset: () => { setState(previous => previous === 'loading' ? previous : 'idle'); setError('') },
  }
}
