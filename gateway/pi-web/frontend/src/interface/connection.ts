import { useCallback, useEffect, useRef, useState } from 'react'
import { gatewayFailureText, gatewayPost, gatewayRequest, GatewayRequestError } from '@/lib/workspace-api'
import { toast } from '@/components/ui/toast-manager'
import copy from '@/review/admin-copy.catalog'

export type NetworkProfile = {
  interface: string; kind: 'wifi' | 'ethernet'; ssid?: string; method: string; address: string; prefix: number | string
  gateway: string; dns_auto: boolean; dns: string[]; vlan?: number | null
  auth?: string; identity?: string; domain?: string; ipv6_method?: string; address6?: string
  prefix6?: number | string; gateway6?: string; dns6_auto?: boolean; dns6?: string[]
}
export type NetworkInterface = { name: string; kind: 'wifi' | 'ethernet'; managed: boolean; connected: boolean; addresses: { address: string; prefix: number }[]; gateway: string; dns: string[]; profile: NetworkProfile | null; ssid?: string }
export type NetworkJob = { id: string; state: string; interface: string; remaining_s?: number; connected?: boolean; can_confirm?: boolean; offline?: boolean }
export type NetworkSnapshot = { interfaces: NetworkInterface[]; pending: NetworkJob | null; management?: 'host' }
type NetworkDraft = { key: string; profile: NetworkProfile; manualAddress: boolean; manualDns: boolean }
export const pendingJob = (job: NetworkJob | null | undefined) => !!job && ['prepared', 'applying'].includes(job.state)

export function useConnection({ kind, snapshot, port, initialSSID, connect, onDirty, onSaved }: {
  kind: NetworkInterface['kind']
  snapshot: NetworkSnapshot
  port: string
  initialSSID: string
  connect: boolean
  onDirty: () => void
  onSaved: (ssid: string) => void
}) {
  const t = copy.networkConnection
  const interfaces = snapshot.interfaces.filter(item => item.kind === kind)
  const [interfaceChoice, setInterfaceChoice] = useState<string | null>(null)
  const chosen = interfaceChoice ?? port
  const selected = interfaces.find(item => item.name === chosen)
  const [ssid, setSSID] = useState(initialSSID), [password, setPassword] = useState('')
  const [vlan, setVlan] = useState('')
  const validTag = /^[0-9]{1,4}$/.test(vlan) && Number(vlan) >= 1 && Number(vlan) <= 4094
  const key = `${chosen ?? ''}:${kind === 'wifi' ? ssid : vlan}`
  const [loaded, setLoaded] = useState<NetworkDraft | null>(null)
  const [profileFailure, setProfileFailure] = useState<{ key: string; message: string } | null>(null), [errors, setErrors] = useState<Record<string, string>>({})
  const [message, setMessage] = useState(''), [busy, setBusy] = useState(false), [localJob, setLocalJob] = useState<NetworkJob | null>(null)
  const [receivedAt, setReceivedAt] = useState(Date.now), [now, setNow] = useState(Date.now), [unreachable, setUnreachable] = useState(false)
  const job = localJob ?? (pendingJob(snapshot.pending) && snapshot.pending?.interface === selected?.name ? snapshot.pending : null)
  const pending = pendingJob(job), disabled = busy || pending
  const currentJob = useRef(job), finished = useRef('')
  const callbacks = useRef({ onSaved, ssid })
  useEffect(() => { currentJob.current = job; callbacks.current = { onSaved, ssid } }, [job, onSaved, ssid])
  const selectedName = selected?.name, jobId = job?.id
  const profileError = profileFailure?.key === key ? profileFailure.message : ''
  const draft = loaded?.key === key ? loaded : null
  const profile = draft?.profile ?? null
  const manualAddress = draft?.manualAddress ?? profile?.method === 'manual'
  const manualDns = draft?.manualDns ?? profile?.dns_auto === false
  const receiveJob = useCallback((next: NetworkJob) => {
    const previous = currentJob.current
    if (previous?.id === next.id && ((!pendingJob(previous) && pendingJob(next)) || (previous.state !== 'prepared' && next.state === 'prepared'))) return
    currentJob.current = next
    setLocalJob(next); setReceivedAt(Date.now()); setNow(Date.now()); setUnreachable(false)
    if (pendingJob(next) || finished.current === `${next.id}:${next.state}`) return
    finished.current = `${next.id}:${next.state}`
    if (next.state === 'confirmed') {
      toast.add({ type: 'success', title: t.saved, timeout: 6000 })
      setPassword(''); callbacks.current.onSaved(callbacks.current.ssid)
    } else if (next.state === 'rolled_back') {
      setMessage(t.restored)
      toast.add({ type: 'warning', title: t.restored, timeout: 6000 })
    } else if (next.state === 'unconfirmed') setMessage(t.unconfirmed)
  }, [t, setPassword, setLocalJob, setReceivedAt, setNow, setUnreachable, setMessage])
  useEffect(() => {
    if (!selectedName || !selected?.managed || pending || loaded?.key === key || (vlan && !validTag)) return
    const controller = new AbortController()
    const timer = setTimeout(() => {
      void gatewayPost<NetworkProfile>('/api/conexiones/red/perfil', { interface: selectedName, ssid: kind === 'wifi' ? ssid : undefined, vlan: validTag ? Number(vlan) : undefined }, {}, controller.signal).then(profile => {
        if (!controller.signal.aborted) {
          setLoaded({ key, profile, manualAddress: profile.method === 'manual', manualDns: !profile.dns_auto })
          setProfileFailure(null)
        }
      }).catch(error => { if (!controller.signal.aborted) setProfileFailure({ key, message: gatewayFailureText(error, 'network') }) })
    }, vlan || (connect && ssid) ? 250 : 0)
    return () => { clearTimeout(timer); controller.abort() }
  }, [key, loaded?.key, selectedName, selected?.managed, kind, ssid, pending, vlan, validTag, connect])
  useEffect(() => {
    if (!pending || !jobId) return
    const identifier = jobId, controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      try {
        const next = await gatewayRequest<NetworkJob | null>('/api/conexiones/red/estado', { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(4000)]) })
        if (!controller.signal.aborted && currentJob.current?.id === identifier) {
          if (next?.id === identifier) receiveJob(next)
          else receiveJob({ ...currentJob.current, state: 'unconfirmed', connected: false, can_confirm: false })
        }
      } catch { if (!controller.signal.aborted) setUnreachable(true) }
      finally { if (!controller.signal.aborted) timer = setTimeout(poll, 1500) }
    }
    void poll()
    const tick = setInterval(() => setNow(Date.now()), 1000)
    return () => { controller.abort(); clearTimeout(timer); clearInterval(tick) }
  }, [pending, jobId, receiveJob])
  const edit = (values: Partial<NetworkProfile>, modes?: Partial<Pick<NetworkDraft, 'manualAddress' | 'manualDns'>>) => {
    if (!profile) return
    setLoaded({ key, profile: { ...profile, ...values }, manualAddress, manualDns, ...modes })
    setErrors({}); setMessage(''); onDirty()
  }
  const editCredentials = (name: string, value: string | boolean) => {
    if (name === 'wifi-ssid') {
      setSSID(String(value)); setPassword(''); setLoaded(null)
    }
    else setPassword(String(value))
    setErrors({}); setMessage(''); onDirty()
  }
  const error = (reason: unknown) => {
    const text = gatewayFailureText(reason, 'network')
    const field = reason instanceof GatewayRequestError ? reason.field : undefined
    const visibleFields = connect ? ['ssid', 'password', 'identity', 'domain'] : ['address', 'prefix', 'gateway', 'dns', 'address6', 'gateway6', 'prefix6', 'dns6']
    if (field && visibleFields.includes(field)) setErrors({ [field]: text })
    else setMessage(text)
  }
  const apply = async () => {
    if (!profile || !selected?.managed || disabled || pendingJob(snapshot.pending) || Boolean(vlan && !validTag)) return
    setBusy(true); setMessage(''); setErrors({})
    let prepared: NetworkJob | null = null
    try {
      const auth = connect ? profile.auth ?? 'personal' : undefined
      prepared = await gatewayPost<NetworkJob>('/api/conexiones/red/preparar', {
        ...profile, kind, interface: selected.name, ssid, password, auth, vlan: validTag ? Number(vlan) : undefined,
        dns: profile.dns.filter(value => value.trim()),
        dns6: profile.dns6?.filter(value => value.trim()),
      })
      if (!prepared.id || prepared.interface !== selected.name || prepared.state !== 'prepared') throw new Error('network_job_invalid')
      receiveJob(prepared); setPassword('')
      try {
        const activated = await gatewayPost<NetworkJob>('/api/conexiones/red/activar', { id: prepared.id })
        if (activated.id === prepared.id) receiveJob(activated)
        else setUnreachable(true)
      }
      catch (reason) { if (reason instanceof GatewayRequestError) error(reason); else setUnreachable(true) }
    } catch (reason) { error(reason) }
    finally { setBusy(false) }
  }
  const confirm = async () => {
    if (!job || job.state !== 'applying' || busy || !job.can_confirm || !seconds || unreachable) return
    setBusy(true); setMessage('')
    try {
      const confirmed = await gatewayPost<NetworkJob>('/api/conexiones/red/conservar', { id: job.id })
      if (confirmed.id === job.id) receiveJob(confirmed)
      else setUnreachable(true)
    }
    catch (reason) { error(reason) }
    finally { setBusy(false) }
  }
  const seconds = Math.max(0, Math.ceil((job?.remaining_s ?? 0) - Math.max(0, now-receivedAt)/1000))
  const activeInterface = selected?.connected && !vlan && (kind === 'ethernet' || ssid === selected.ssid)
  const actual = activeInterface ? selected.addresses[0] : undefined
  const actualDns = activeInterface ? selected.dns : []
  const invalidTag = !!vlan && !validTag
  const changeAddressMode = (method: string) => {
    if (method === 'manual' && !manualAddress) {
      edit({
        method,
        address: actual?.address ?? profile?.address ?? '',
        prefix: actual?.prefix ?? (profile?.address ? profile.prefix : ''),
        gateway: actual && selected ? selected.gateway : profile?.gateway ?? '',
      }, { manualAddress: true })
    } else edit({ method })
  }
  const changeDnsMode = (mode: string) => {
    if (mode === 'manual' && !manualDns) {
      edit({ dns_auto: false, dns: actualDns.length ? actualDns : profile?.dns ?? [] }, { manualDns: true })
    } else edit({ dns_auto: mode === 'auto' })
  }
  function changeInterface(value: string) {
    setInterfaceChoice(value)
    if (!connect) setSSID(interfaces.find(item => item.name === value)?.ssid ?? '')
    setPassword('')
    setLoaded(null)
    setVlan('')
    setErrors({})
    setMessage('')
    onDirty()
  }
  function changeVlan(value: string) {
    setVlan(value)
    setLoaded(null)
    setErrors({})
    setMessage('')
    onDirty()
  }
  function changeAuth(auth: string) {
    edit({ auth })
    setPassword('')
  }
  return {
    interfaceChoice, selected, interfaces, pending, job, busy, unreachable, seconds, apply, confirm,
    profile, profileError, edit, ssid, password, editCredentials, errors, message,
    changeAddressMode, changeDnsMode, changeInterface, changeVlan, changeAuth,
    vlan, invalidTag, actual, actualDns,
  }
}
