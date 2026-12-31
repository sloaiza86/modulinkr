import { useRef, useState } from 'react'
import { PencilIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { gatewayPost } from '@/lib/workspace-api'
import messages from '@/locales/messages.catalog'
import admin from './admin-copy.catalog'

const copy = messages.network

export function GatewayName({ name, configure, refresh }: { name: string; configure: boolean; refresh: () => void }) {
  const [draft, setDraft] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const finish = () => {
    setDraft(null)
    setFailed(false)
    requestAnimationFrame(() => trigger.current?.focus())
  }
  const save = async () => {
    const value = draft?.trim()
    if (!value || busy || !configure) return
    setBusy(true)
    setFailed(false)
    try {
      const result = await gatewayPost<{ok: boolean; gateway_name: string}>('/api/ajustes', { gateway_name: value })
      if (!result.ok || result.gateway_name !== value) throw new Error('gateway_name_unconfirmed')
      refresh()
      finish()
    } catch { setFailed(true) }
    finally { setBusy(false) }
  }
  if (!configure || draft === null) return <>
    <span className="min-w-0 wrap-anywhere">{name}</span>
    {configure && <Button ref={trigger} variant="ghost" size="icon" aria-label={copy.editGatewayName} onClick={() => setDraft(name)}>
      <PencilIcon />
    </Button>}
  </>
  return <>
    <Input autoFocus aria-label={copy.gatewayDisplayName} value={draft} maxLength={80}
      className="w-full min-w-0 sm:w-64" disabled={busy} onChange={event => setDraft(event.target.value)}
      onKeyDown={event => {
        if (event.nativeEvent.isComposing) return
        if (event.key === 'Escape') { event.preventDefault(); finish() }
        if (event.key === 'Enter') { event.preventDefault(); void save() }
      }} />
    <Button variant="outline" disabled={busy} onClick={finish}>{admin.actions.cancel}</Button>
    <Button busy={busy} disabled={!draft.trim() || draft.trim() === name} onClick={save}>{admin.actions.save}</Button>
    {failed && <span className="text-destructive" role="alert">{copy.gatewayNameFailed}</span>}
  </>
}
