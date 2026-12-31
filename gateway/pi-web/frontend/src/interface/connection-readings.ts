import { useEffect, useMemo, useRef, useState } from 'react'
import { useGatewayResource } from '@/hooks/use-gateway-resource'
import { gatewayRequest } from '@/lib/workspace-api'
import type { NetworkSnapshot } from './connection'
import type { IdentitySnapshot } from '@/review/identity-connection'

type ProxySettings = {
  revision: number; mode: 'manual' | 'direct'; host: string; port: number | null
  username: string; password_configured: boolean; bypass: string[]
}

const options = (signal: AbortSignal): RequestInit => ({
  priority: 'low', signal: AbortSignal.any([signal, AbortSignal.timeout(20000)]),
})

// Solo se conservan los campos públicos de consulta. El perfil editable se pide al abrir su diálogo.
async function readNetwork(path: string, signal: AbortSignal): Promise<NetworkSnapshot> {
  const { interfaces, pending, management } = await gatewayRequest<NetworkSnapshot>(path, options(signal))
  if (!Array.isArray(interfaces) || interfaces.some(item => !item.name || !item.kind)) throw new Error('invalid_interfaces')
  return {
    management,
    interfaces: interfaces.map(({ name, kind, connected, managed, addresses, gateway, dns, ssid, profile }) => ({
      name, kind, connected, managed, addresses: addresses.map(({ address, prefix }) => ({ address, prefix })),
      gateway, dns, ssid,
      profile: profile && {
        interface: name, kind, ssid: profile.ssid, method: profile.method, address: profile.address,
        prefix: profile.prefix, gateway: profile.gateway, dns_auto: profile.dns_auto, dns: profile.dns,
      },
    })),
    pending: pending && {
      id: pending.id, state: pending.state, interface: pending.interface, remaining_s: pending.remaining_s,
      // Solo el sondeo de la operación en curso permite confirmar el cambio.
      offline: pending.offline, connected: pending.connected, can_confirm: false,
    },
  }
}

async function readProxy(path: string, signal: AbortSignal) {
  const { revision, mode, host, port, username, password_configured, bypass } = await gatewayRequest<ProxySettings>(path, options(signal))
  if (!Number.isInteger(revision) || !['direct', 'manual'].includes(mode) || !Array.isArray(bypass)) throw new Error('invalid_proxy')
  return { revision, mode, host, port, username, password_configured, bypass }
}

// La entrada en una sección no interrumpe una consulta pendiente ni repite una lectura recién recibida.
function useReading<T>(path: string, load: (path: string, signal: AbortSignal) => Promise<T>,
  scope: object | null, view: string, interval: number, transient: (data: T) => boolean) {
  const [deferred, defer] = useState<object | null>(null)
  const enabled = scope && (view || deferred !== scope)
  const resource = useGatewayResource(enabled ? path : null, 0, load, { clearOnDenied: true, scope: scope ?? undefined })
  // Fuera de la vista no se mantienen fallos, operaciones pendientes ni cuentas de proxy.
  if (deferred && (deferred !== scope || view)) defer(null)
  else if (enabled && !view && (resource.error || (resource.data && transient(resource.data)))) defer(scope)
  const { receivedAt, loading, error, refresh } = resource
  const previous = useRef('')
  useEffect(() => {
    const entered = previous.current !== view
    previous.current = view
    if (!scope || !view || loading) return
    let timer: ReturnType<typeof setTimeout>
    const schedule = () => {
      clearTimeout(timer)
      if (document.hidden) return
      const age = Date.now() - receivedAt
      const delay = entered && (error || age >= 1500) ? 0 : Math.max(0, interval - age)
      timer = setTimeout(refresh, delay)
    }
    schedule()
    document.addEventListener('visibilitychange', schedule)
    return () => { clearTimeout(timer); document.removeEventListener('visibilitychange', schedule) }
  }, [scope, view, interval, loading, receivedAt, error, refresh])
  return resource
}

export function useConnectionReadings(account: IdentitySnapshot | null, permitted: boolean, page: string) {
  const actor = permitted && account?.actorId
  const permissions = actor && JSON.stringify([actor, account.canManage, [...(account.permissions ?? [])].sort()])
  const scope = useMemo(() => permissions ? {} : null, [permissions])
  const ports = page === 'wifi' || page === 'ethernet'
  const network = useReading('/api/conexiones/red', readNetwork, scope,
    ports || page === 'home' || page === 'bacnet' ? page : '', ports ? 5000 : 30000, data => !!data.pending)
  const proxy = useReading('/api/conexiones/proxy', readProxy, scope,
    page === 'proxy' ? page : '', 30000, data => !!data.username)
  return { network, proxy }
}
