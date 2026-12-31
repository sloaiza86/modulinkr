import { useCallback, useEffect, useRef, useState } from 'react'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Item, ItemContent, ItemDescription, ItemTitle } from '@/components/ui/item'
import { Spinner } from '@/components/ui/spinner'
import { setupClient } from '@/setup/setup-client'

const waiting = ['checking', 'disconnect', 'reconnect', 'writing', 'verifying']

export function FirstRadio({ copy, busy }) {
  const text = copy.firstRadio
  const [job, setJob] = useState({ phase: 'loading' })
  const [approved, approve] = useState(false)
  const [sending, setSending] = useState(false)
  const sequence = useRef(0)
  const heading = useRef(null)
  const focus = useRef(false)
  const phase = job.phase
  const pending = waiting.includes(phase)
  const blocked = busy || sending

  const request = useCallback(async action => {
    const current = ++sequence.current
    if (action) {
      focus.current = true
      setSending(true)
    }
    try {
      const result = await setupClient.firstRadio(action)
      if (current === sequence.current) setJob(result)
    } catch (error) {
      if (current !== sequence.current) return
      if (error.message === 'setup_closed') setJob({ phase: 'closed' })
      else setJob({ phase: 'failed', error: error.message === 'setup_radio_retry' ? 'busy' : 'interrupted' })
    } finally {
      if (current === sequence.current) {
        setSending(false)
        approve(false)
      }
    }
  }, [])

  useEffect(() => {
    const initial = window.setTimeout(() => void request(), 0)
    return () => window.clearTimeout(initial)
  }, [request])

  useEffect(() => {
    if (!pending || sending) return
    const timer = window.setTimeout(() => void request(), 1000)
    return () => window.clearTimeout(timer)
  }, [job, pending, sending, request])

  useEffect(() => {
    if (!focus.current || sending || phase === 'confirm') return
    const target = phase === 'ready' || phase === 'idle' ? document.getElementById('review-code') : heading.current
    if (document.activeElement === document.body || document.activeElement?.closest('[data-first-radio]')) {
      target?.focus({ preventScroll: true })
      target?.scrollIntoView({ block: 'nearest' })
    }
    if (!pending) focus.current = false
  }, [phase, pending, sending])

  if (phase === 'loading' || phase === 'closed') return null
  if (phase === 'confirm') return <AlertDialog open onOpenChange={open => {
    if (!open && !blocked) void request('cancel')
  }}>
    <AlertDialogContent data-first-radio="" className="max-h-[90svh] overflow-y-auto wrap-anywhere">
      <AlertDialogHeader>
        <AlertDialogTitle>{copy.heltec.unknown}</AlertDialogTitle>
        <AlertDialogDescription>{text.warning}</AlertDialogDescription>
      </AlertDialogHeader>
      <Field orientation="horizontal">
        <Checkbox id="first-radio-model" checked={approved} disabled={blocked}
          onCheckedChange={value => approve(value === true)}/>
        <FieldLabel htmlFor="first-radio-model">{text.approve}</FieldLabel>
      </Field>
      <AlertDialogFooter>
        <AlertDialogCancel disabled={blocked}>{copy.sshCheck.cancel}</AlertDialogCancel>
        <AlertDialogAction type="button" variant="destructive" className="h-auto min-h-9 whitespace-normal"
          disabled={blocked || !approved} onClick={() => void request('confirm')}>{text.confirm}</AlertDialogAction>
      </AlertDialogFooter>
    </AlertDialogContent>
  </AlertDialog>

  const cancel = phase === 'disconnect' || phase === 'reconnect'
  return <Item variant="outline" data-first-radio="" className="min-w-0">
    <ItemContent className="min-w-0 gap-3 wrap-anywhere">
      <div role="status" aria-atomic="true" tabIndex={-1} ref={heading} className="grid gap-1 rounded-sm outline-offset-2">
        <ItemTitle className="w-full whitespace-normal">{pending && <Spinner aria-hidden/>}
          {phase === 'idle' ? text.idle : phase === 'failed' ? text.problem :
            phase === 'checking' ? copy.heltec.checking : phase === 'writing' ? copy.heltec.writing :
            phase === 'verifying' ? copy.heltec.verifying : phase === 'ready' ? copy.heltec.ready : text[phase]}
        </ItemTitle>
        <ItemDescription className="line-clamp-none">
          {phase === 'idle' ? text.connect : phase === 'failed' ? (text[job.error] ?? text.failed) :
            phase === 'ready' ? text.read :
            phase === 'disconnect' || phase === 'reconnect' ? text.window : copy.heltec.keepConnected}
        </ItemDescription>
      </div>
      {(phase === 'idle' || phase === 'failed' || cancel) && <div className="flex flex-wrap gap-2">
        {cancel && <Button className="h-auto min-h-9 max-w-full whitespace-normal" type="button" variant="outline" disabled={blocked} onClick={() => void request('cancel')}>
          {copy.sshCheck.cancel}
        </Button>}
        {!cancel && <Button className="h-auto min-h-9 max-w-full whitespace-normal" type="button" variant="outline" disabled={blocked} onClick={() => void request('check')}>
          {phase === 'failed' ? copy.heltec.checkAgain : copy.heltec.prepare}
        </Button>}
      </div>}
      {phase === 'failed' && <FieldDescription>{text.hdmi}</FieldDescription>}
    </ItemContent>
  </Item>
}
