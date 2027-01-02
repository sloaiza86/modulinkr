import { useEffect, useRef, useState } from 'react'
import { ArrowRight, Check, Globe, LogIn, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Field, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/interface/controls/components/ui/dialog.jsx'
import { addressFragment, addressPath, changeAddress, checkMcpViewer, readAddress, secureOrigin, viewerDomain } from '@/lib/viewer-address'
import { signOut } from '@/lib/login-api'
import { forgetExchanges } from '@/interface/exchange-session'
import messages from '@/locales/messages.catalog'
import { Action43 } from './Shared43.jsx'

const copy = messages.network.viewerAddress

export function ViewerAddress({ address, onChange }) {
  const { current_origin: current, configured_origin: configured, pending_origin: pending } = address
  const here = pending && current === pending && location.origin === pending
  const confirm = here && address.can_confirm
  const [open, setOpen] = useState(() => !!pending && location.hash === addressFragment)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [result, setResult] = useState('')
  const [warning, setWarning] = useState('')
  const trigger = useRef(null)
  const title = useRef(null)
  const active = useRef(null)
  useEffect(() => {
    if (location.hash === addressFragment) history.replaceState(history.state, '', location.pathname + location.search)
    return () => active.current?.abort()
  }, [])
  useEffect(() => {
    if (open && !busy && (pending || result || error)) title.current?.focus()
  }, [open, busy, pending, result, error])
  useEffect(() => {
    if (!open || result !== 'confirm') return
    const controller = new AbortController()
    checkMcpViewer(configured, controller.signal).catch(() => 'unverified').then(value => {
      if (!controller.signal.aborted) setWarning(value)
    })
    return () => controller.abort()
  }, [open, result, configured])

  const show = value => {
    if (active.current) return
    if (value) {
      setDraft(current !== configured && current === location.origin && viewerDomain(current) ? current : '')
      setError('')
      setResult('')
      setWarning('')
    }
    setOpen(value)
  }
  const run = async action => {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setBusy(action)
    setError('')
    try {
      if (action === 'login') {
        forgetExchanges()
        const closed = await signOut()
        location.replace((closed ? '/login' : '/login?logout=pending') + addressFragment)
        return
      }
      const next = await changeAddress(action, draft.trim(), controller.signal)
      if (controller.signal.aborted) return
      onChange(next)
      if (action !== 'prepare') setResult(action)
    } catch (reason) {
      if (controller.signal.aborted) return
      const code = reason.code ?? reason.message
      setError(Object.hasOwn(copy.errors, code) ? copy.errors[code] : copy.errors.viewer_address_unavailable)
      if (action !== 'prepare' || code === 'viewer_address_pending') {
        const latest = await readAddress(controller.signal).catch(() => null)
        if (latest && !controller.signal.aborted) onChange(latest)
      }
    } finally {
      active.current = null
      if (!controller.signal.aborted) setBusy('')
    }
  }

  const back = result === 'cancel' && current !== configured && secureOrigin(configured)
  const destination = back ? configured : !result && !here && secureOrigin(pending) ? pending : null
  const description = result ? configured : !pending ? copy.requirements
    : confirm ? copy.ready : here ? copy.reauthenticate : copy.signIn
  return <>
    <Button ref={trigger} variant="link" className="h-auto max-w-full p-0 text-right whitespace-normal" onClick={() => show(true)}>
      {pending ? copy.review : copy.change}
    </Button>
    <Dialog open={open} onOpenChange={show}>
      <DialogContent className="sm:max-w-lg" showCloseButton={!busy} finalFocus={trigger}>
        <DialogHeader>
          <DialogTitle ref={title} tabIndex={-1}>{result === 'confirm' ? copy.updated : result ? copy.cancelled : pending ? copy.review : copy.change}</DialogTitle>
          <DialogDescription className="wrap-anywhere">{description}</DialogDescription>
        </DialogHeader>
        {!result && (pending ? <p className="wrap-anywhere font-medium">{pending}</p> :
          <form id="viewer-address" noValidate onSubmit={event => { event.preventDefault(); if (draft.trim()) void run('prepare') }}>
            <Field>
              <FieldLabel htmlFor="viewer-origin">{copy.newAddress}</FieldLabel>
              <Input id="viewer-origin" type="url" required autoComplete="url" spellCheck={false} disabled={!!busy}
                value={draft} onChange={event => { setDraft(event.target.value); setError('') }}/>
            </Field>
          </form>)}
        {error && <p role="alert" className="text-destructive">{error}</p>}
        {warning && <p role="status">{copy.mcp[warning]}</p>}
        <DialogFooter className="actions43">
          {pending ? <Action43 icon={X} variant="outline" disabled={!!busy} busy={busy === 'cancel'} onClick={() => run('cancel')}>{copy.cancel}</Action43>
            : <Button variant="outline" disabled={!!busy} onClick={() => show(false)}>{result ? messages.common.close : messages.common.cancel}</Button>}
          {destination && !busy && <Action43 icon={ArrowRight} nativeButton={false}
            render={<a href={destination + addressPath} rel="noreferrer" referrerPolicy="no-referrer"/>}>{back ? copy.back : copy.open}</Action43>}
          {confirm && <Action43 icon={Check} disabled={!!busy} busy={busy === 'confirm'} onClick={() => run('confirm')}>{copy.confirm}</Action43>}
          {here && !confirm && <Action43 icon={LogIn} disabled={!!busy} busy={busy === 'login'} onClick={() => run('login')}>{messages.access.expiredTitle}</Action43>}
          {!pending && !result && <Action43 icon={Globe} type="submit" form="viewer-address" disabled={!draft.trim()} busy={busy === 'prepare'}>{copy.check}</Action43>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </>
}
