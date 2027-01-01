import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { SetupRequestError } from './setup-client'
import type { SetupCopy } from './setup-copy'

export function SudoAuthorizationDialog({ copy, demoPassword, demoHelp, onCancel, onContinue, inline = false }: {
  copy: SetupCopy
  inline?: boolean
  demoPassword?: string
  demoHelp?: string
  onCancel: () => void
  onContinue: (password: string) => Promise<void>
}) {
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const labels = copy.sudoAuthorization
  const initial = demoPassword && demoHelp ? demoHelp.replace('{code}', demoPassword) : labels.help
  const messages = [initial, labels.checking, labels.invalid, labels.failed]

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!password || busy) return
    setBusy(true)
    setError('')
    try {
      await onContinue(password)
    } catch (failure) {
      setPassword('')
      setError(failure instanceof SetupRequestError && failure.message === 'setup_sudo_password_invalid'
        ? labels.invalid : labels.failed)
      input.current?.focus()
    } finally {
      setBusy(false)
    }
  }

  const body = <>
    <form className="grid gap-4" onSubmit={event => void submit(event)}>
      <Field data-invalid={!!error || undefined}>
        <FieldLabel htmlFor="setup-sudo-password">{labels.password}</FieldLabel>
        <Input id="setup-sudo-password" ref={input} type="password" required maxLength={1024}
          autoComplete="off" value={password} readOnly={busy} aria-invalid={!!error || undefined}
          aria-describedby="setup-sudo-status" onChange={event => { setPassword(event.target.value); setError('') }} />
        <div className="grid">
          {messages.map(message => <FieldDescription key={message} aria-hidden="true"
            className="invisible col-start-1 row-start-1">{message}</FieldDescription>)}
          <FieldDescription id="setup-sudo-status" aria-live="polite"
            className={error ? 'col-start-1 row-start-1 text-destructive' : 'col-start-1 row-start-1'}>
            {busy ? labels.checking : error || initial}
          </FieldDescription>
        </div>
      </Field>
      <DialogFooter>
        <Button type="button" variant="outline" disabled={busy} onClick={onCancel}>{copy.sshCheck.cancel}</Button>
        <Button type="submit" disabled={!password || busy} aria-busy={busy}>{copy.continue}</Button>
      </DialogFooter>
    </form>
  </>
  if (inline) return <div role="group" className="flex min-w-0 flex-col gap-3 rounded-lg border p-3">
    <h4 className="font-semibold">{labels.title}</h4>
    {body}
  </div>

  return (
    <Dialog open onOpenChange={open => { if (!open && !busy) onCancel() }}>
      <DialogContent showCloseButton={false} initialFocus={input} className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
        <DialogHeader><DialogTitle>{labels.title}</DialogTitle></DialogHeader>
        {body}
      </DialogContent>
    </Dialog>
  )
}
