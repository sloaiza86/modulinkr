import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { gatewayRequest } from '@/lib/workspace-api'
import { useSession } from './session'

export function useChatStorage() {
  const { account } = useSession()
  const actor = account?.actorId
  // La primera identificación conserva el borrador. Otra cuenta abre su propio chat.
  const [initialActor, setInitialActor] = useState(actor)
  if (actor && !initialActor) setInitialActor(actor)
  const [storage, setStorage] = useState<{ actor: string; key: string }>()
  const [selected, setSelected] = useState<{ actor: string; value: number }>()
  useEffect(() => {
    if (!actor) return
    const controller = new AbortController()
    void gatewayRequest<{key:string}>('/api/ai/chat?preference=true', {signal: controller.signal})
      .then(reply => {
        if (!controller.signal.aborted && reply.key) setStorage({actor, key: 'modulinkr-lirki:' + reply.key})
      }).catch(() => {})
    return () => controller.abort()
  }, [actor])
  const key = storage?.actor === actor ? storage?.key : undefined
  const position = selected?.actor === actor ? selected?.value : undefined
  // La clave puede llegar después del gesto. Solo se guarda la elección de esa cuenta.
  useEffect(() => {
    if (key && position !== undefined) {
      try { localStorage.setItem(key, String(position)) } catch {}
    }
  }, [key, position])
  return {
    chatKey: actor === initialActor ? '' : actor,
    storage: key,
    position,
    savePosition(value: number) {
      if (actor) setSelected({actor, value})
    },
  }
}

function chatViewport() {
  const view = window.visualViewport
  return {
    height: view?.height ?? window.innerHeight,
    top: view?.offsetTop ?? 0,
    right: view ? Math.max(0, document.documentElement.clientWidth - view.offsetLeft - view.width) : 0,
  }
}

export function useChatViewport(active = true) {
  const [area, setArea] = useState(chatViewport)
  useLayoutEffect(() => {
    if (!active) return
    const view = window.visualViewport
    const update = () => setArea(chatViewport())
    update()
    window.addEventListener('resize', update)
    view?.addEventListener('resize', update)
    view?.addEventListener('scroll', update)
    return () => {
      window.removeEventListener('resize', update)
      view?.removeEventListener('resize', update)
      view?.removeEventListener('scroll', update)
    }
  }, [active])
  return area
}

export function useChatField(screen: string, page: string) {
  const field = useRef('')
  useEffect(() => {
    field.current = ''
    const focused = (event: FocusEvent) => {
      const item = event.target
      if (!(item instanceof HTMLElement) || item.closest('[data-lirki-chat],[data-lirki-toggle]')) return
      if (!item.matches('input,textarea,select,[role=combobox],[role=checkbox],[role=switch]')) return
      const id = item.id.replace(/^admin-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}-(?=device-|operation-)/, '')
        .replace(/^(?:admin|alarm)-/, '')
      if (item.matches('[type=password],[type=hidden],[autocomplete*=password]') || /pass|key|token|secret|user|ssid|auth/.test(id)) {
        field.current = ''
        return
      }
      field.current = /^(?:f-|r-|device-|operation-|mqtt-|ia-|tz-|radio-|dbg-|bc-|ai-|mantenimiento-|quar-|diagnostic-|firmware-)[a-z-]{1,28}$/.test(id) ||
        ['threshold','hysteresis','after_seconds','pending_seconds','notify_recovery','recipients','api-url','node-choice','result-read','coil-labels'].includes(id) ? id : ''
    }
    document.addEventListener('focusin',focused)
    return () => document.removeEventListener('focusin',focused)
  }, [page, screen])
  return () => field.current
}
