import { useEffect, useRef, useState } from 'react'
import { toast } from '@/components/ui/toast-manager'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import { useSession } from '@/interface/session'
import { activeLocale } from '@/lib/locale'
import { records, settingsBody, settingsValues, type Data } from '@/lib/settings-api'
import { gatewayFailureText, gatewayPost, gatewayRequest } from '@/lib/workspace-api'
import labels from '@/locales/interface.catalog'
import operations from '@/locales/workspace-operations.catalog'
import type { Values } from '@/review/admin-primitives'
import admin from '@/review/admin-copy.catalog'
import live from '@/review/live-copy.catalog'
import { setupCopy } from '@/setup/setup-copy'
import { bandwidths, frequencyRange, radioRegions, type RadioDraft } from '@/setup/setup-radio'

const statusPath = '/api/net/migracion'
const configPath = '/api/config/red'
const actions = {
  local: '/api/net/guardar', plan: statusPath, continue: statusPath + '/saltar',
  rescue: statusPath + '/rescatar', abort: statusPath + '/cerrar', close: statusPath + '/cerrar',
}
type Action = keyof typeof actions
const copy = labels.radioNetwork

function profileWarning(values: Values, base: Values) {
  const region = String(values['r-region']) as keyof typeof radioRegions
  const channel = String(values['r-bw']) as RadioDraft['bw_khz']
  const profile = radioRegions[region]
  const messages = setupCopy[activeLocale].errors
  if (!profile || !bandwidths.includes(channel)) return messages.setup_radio_profile_invalid
  if (base['r-hardware-band'] && base['r-hardware-band'] !== profile.band) return messages.setup_radio_band_mismatch
  const [minimum, maximum] = frequencyRange(region, channel)
  const hz = Number(values['r-freq'])
  if (!Number.isInteger(hz) || hz < minimum || hz > maximum) {
    return messages.setup_radio_channel_invalid.replace('{min}', String(minimum)).replace('{max}', String(maximum))
  }
  return ''
}

export function migrationNodes(status: Data, nodes: { origin: number; name: string }[]) {
  const dispatch = new Map(records(status.reparto).map(row => [Number(row.origin), row.state]))
  const heard = new Map(records(status.nodos).map(row => [Number(row.node_id), row.estado]))
  const names = new Map(nodes.map(node => [node.origin, node.name]))
  const origins = new Set([...dispatch.keys(), ...heard.keys()])
  const before = status.state === 'programada'
  return Array.from(origins).filter(id => Number.isInteger(id) && id > 0 && id < 255).sort((a, b) => a - b).map(id => {
    const confirmed = before ? dispatch.get(id) === 'done' : heard.get(id) === 'migrado'
    const failed = before && dispatch.get(id) === 'failed'
    const searching = !before && heard.get(id) === 'rezagado' && Number(status.rescate_s) > 0
    const name = names.get(id) || admin.node.nodeLabel.replace('{number}', String(id))
    const label = confirmed ? before ? admin.mesh.ready : copy.migrated : failed ? copy.failed : searching ? copy.searching : copy.waiting
    return { id, name, label, confirmed }
  })
}

export function useRadioNetwork(nodes: { origin: number; name: string }[]) {
  const { access } = useSession()
  const writable = access.allowed('lora.configure')
  const profile = useGatewayResource<Data>(configPath)
  const migration = useGatewayResource<Data>(writable ? statusPath : null, 3000)
  const status = migration.data ?? {}
  const active = status.activa === true
  const scheduled = active && status.state === 'programada'
  const switched = active && status.state === 'saltada'
  const rows = migrationNodes(status, nodes)
  const pending = rows.filter(node => !node.confirmed).length
  const rescuing = Number(status.rescate_s) > 0
  // El primer rescate permite oír a los nodos pendientes en el perfil anterior.
  const canRescue = switched && !rescuing && pending > 0
  const [requested, requestChange] = useState<unknown>(null)
  const [draft, setDraft] = useState<Values | null>(null)
  const [busy, setBusy] = useState<Action | ''>('')
  const [completed, setCompleted] = useState<Action | ''>('')
  const running = useRef(false)
  const previous = useRef(false)
  const base = settingsValues('mesh', profile.data ?? {})
  const values = draft ?? base
  const validSource = profile.data?.source === 'gateway'
  const problem = profile.error || migration.error || (!validSource ? copy.unavailable : profileWarning(values, base))
  const changed = Object.keys(base).filter(key => values[key] !== base[key])
  const blocked = !writable || !!problem || profile.loading || migration.loading || !migration.data || !!busy
  const warning = problem || (values['r-region'] !== base['r-region'] ? setupCopy[activeLocale].errors.setup_radio_region_change : admin.mesh.warning)
  const phase = rescuing ? copy.rescue : scheduled ? requested === status.id ? copy.requested : copy.scheduled
    : !rows.length ? copy.empty : pending ? copy.applied : copy.done
  const reset = () => setDraft(null)

  const refreshProfile = profile.refresh
  useEffect(() => {
    if (previous.current && !active) refreshProfile()
    previous.current = active
  }, [active, refreshProfile])
  useEffect(() => {
    if (!completed) return
    const id = setTimeout(() => setCompleted(''), 2150)
    return () => clearTimeout(id)
  }, [completed])

  function edit(name: string, value: string | boolean) {
    if (busy || active || !validSource || !writable) return
    const changes: Values = { [name]: name === 'r-seckey' && value === '' ? base[name] : value }
    if (name === 'r-region' && value !== values[name] && typeof value === 'string' && Object.hasOwn(radioRegions, value)) {
      changes['r-freq'] = String(radioRegions[value as keyof typeof radioRegions].frequency)
    }
    setDraft(old => ({ ...(old ?? base), ...changes }))
    setCompleted('')
  }

  async function submit(action: Action) {
    if (running.current || blocked) return false
    const newProfile = action === 'local' || action === 'plan'
    if (newProfile && (active || !changed.length)) return false
    if (action === 'rescue' && !canRescue) return false
    running.current = true
    setBusy(action)
    setCompleted('')
    try {
      const current = await gatewayRequest<Data>(statusPath)
      const sameStatus = current.activa === status.activa && current.id === status.id && current.state === status.state
      if (!sameStatus) {
        migration.refresh()
        throw new Error(operations.configuration.networkChanged)
      }
      if (newProfile) {
        const profileNow = await gatewayRequest<Data>(configPath)
        const fresh = settingsValues('mesh', profileNow)
        if (profileNow.source !== 'gateway' || Object.keys(fresh).some(key => fresh[key] !== base[key])) {
          throw new Error(operations.configuration.networkChanged)
        }
      }
      const payload = newProfile ? settingsBody('mesh', values) : action === 'abort' ? { abortar: true } : {}
      const response = await gatewayPost<Data>(actions[action], payload)
      if (action === 'continue' && response.saltar_igual === true) requestChange(response.id)
      if (newProfile) reset()
      if (action === 'local' || action === 'close') profile.refresh()
      migration.refresh()
      setCompleted(action)
      const title = action === 'local' ? live.configurationSaved : action === 'abort' ? copy.canceled
        : action === 'close' ? copy.closed : operations.configuration.requestSent
      toast.add({ type: 'success', title, timeout: 6000 })
      return true
    } catch (reason) {
      toast.add({ type: 'error', title: gatewayFailureText(reason, 'write'), timeout: 6000 })
      return false
    } finally {
      running.current = false
      setBusy('')
    }
  }

  return { base, values, active, scheduled, switched, busy, completed, rows, pending, changed, canRescue,
    rescuing, blocked, validSource, writable, warning, phase, submit, edit, reset, loading: !profile.data && profile.loading }
}
