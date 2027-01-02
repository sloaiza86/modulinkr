import { useEffect, useRef, useState } from 'react'
import { RefreshCw, RotateCcw, ShieldCheck } from 'lucide-react'
import { Card, CardContent } from '@/components/ui/card'
import { AdminConfirmation } from '@/interface/controls/review/admin-primitives.jsx'
import { changeServerAddress, serverHost } from '@/lib/server-address'
import text from '@/locales/interface.catalog'
import admin from '@/review/admin-copy.catalog'
import { Action43 } from './Shared43.jsx'
import { Header, Line43 } from './serviceForms43.jsx'
import { notify, useTask } from './service-form.js'

const copy = text.serverAddress
const field = 'admin-server-host'

function review(current, pending) {
  return <span className="grid gap-3 wrap-anywhere">
    <span>{copy.transition.replace('{current}', current).replace('{host}', pending.host)}</span>
    {!!pending.nodes.length && <span>{copy.nodes.replace('{list}', pending.nodes.join(', '))}</span>}
    {!!pending.clients.length && <span>{copy.clients.replace('{list}', pending.clients.join(', '))}</span>}
    {pending.incomplete && <span>{copy.incomplete}</span>}
  </span>
}

export function ServerAddress({ sources, onDirty }) {
  const { address } = sources
  const { data, error, loading } = address
  const pending = data?.pending
  const recovery = error === 'server_address_recovery_required'
  const retry = !loading && !address.legacy && error !== 'server_address_forbidden' && (!data || recovery)
  const [confirmation, ask] = useState(null)
  const origin = useRef(null)
  const active = useRef(null)
  const task = useTask(() => ({ host: '' }), onDirty)
  const host = task.draft.host.trim().toLowerCase()
  const message = Object.hasOwn(copy.errors, error) ? copy.errors[error] : copy.errors.server_address_unavailable
  function restoreFocus() {
    return origin.current?.querySelector('button[type=submit]:enabled') ?? document.getElementById(field) ??
      document.getElementById('server-address-status')
  }
  useEffect(() => () => active.current?.abort(), [])

  function clearError() {
    if (error) address.setResult({ data, error: '' })
  }
  function show(state) {
    ask({
      title: copy.review, detail: review(state.host, state.pending), confirm: copy.confirm,
      protected: true, execute: () => run('confirm', state),
    })
  }
  function run(action, state) {
    const prepare = action === 'prepare'
    const invalid = prepare && (!serverHost(host) ? copy.errors.server_address_invalid :
      host === state.host.toLowerCase() && copy.errors.server_address_unchanged)
    task.run(action, { [field]: invalid }, async () => {
      const controller = new AbortController()
      active.current = controller
      try {
        const result = await changeServerAddress(action, state, host, controller.signal)
        if (controller.signal.aborted) return false
        address.setResult(result)
        if (!prepare) {
          sources.mqtt.refresh()
          sources.database.refresh()
          sources.system.refresh()
        }
        if (result.error) {
          if (result.data?.pending || result.error === 'server_address_forbidden') task.setSaved({ host: '' })
          return false
        }
        task.setSaved({ host: '' })
        if (prepare) show(result.data)
        else notify(action === 'confirm' ? copy.updated : copy.cancelled)
      } finally {
        if (!prepare) ask(null)
        active.current = null
      }
    })
  }

  return <Card className="svcPage43">
    <Header title={copy.title}/>
    <CardContent className="svcStack43">
      {data?.host && <p className="wrap-anywhere">{copy.current} <strong>{data.host}</strong></p>}
      {loading && <p role="status">{admin.serverSettings.checking}</p>}
      {error && <p id="server-address-status" tabIndex={-1} role="alert" className={address.legacy ? 'serviceHelp43' : 'text-destructive'}>{message}</p>}
      {retry &&
        <div className="actions43"><Action43 icon={RefreshCw} variant="outline" onClick={address.refresh}>{copy.status}</Action43></div>}
      {data && !data.can_change && !error && <p className="serviceHelp43">{copy.errors.server_address_forbidden}</p>}
      {data?.can_change && !retry && error !== 'server_address_forbidden' && <form className="svcStack43" noValidate onInput={clearError} onSubmit={event => {
        event.preventDefault()
        if (pending) show(data)
        else run('prepare', data)
      }}>
        {pending ? <p className="wrap-anywhere">{copy.pending} <strong>{pending.host}</strong></p> :
          <Line43 state={task} id={field} name="host" label={copy.newAddress} help={copy.hint} required/>}
        <div className="actions43" ref={origin}>
          {!pending && <Action43 icon={RotateCcw} variant="ghost" className="reset43" onClick={() => { clearError(); task.reset() }} disabled={!task.dirty || !!task.busy}>{admin.actions.reset}</Action43>}
          <Action43 icon={ShieldCheck} type="submit" disabled={!!task.busy || (!pending && !host)} busy={task.busy === 'prepare'}>
            {pending ? copy.review : copy.check}
          </Action43>
        </div>
      </form>}
      <AdminConfirmation confirmation={task.busy === 'cancel' ? { ...confirmation, resumed: true, confirm: admin.actions.cancel } : confirmation}
        finalFocus={restoreFocus} operationBusy={!!task.busy} operationText={task.busy === 'cancel' ? copy.cancelling : copy.applying}
        close={() => { if (!active.current && pending) run('cancel', data) }}/>
    </CardContent>
  </Card>
}
