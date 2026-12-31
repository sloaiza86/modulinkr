import { useOperationAccess } from '@/hooks/use-operation-access'
import { operationUuid } from '@/lib/operation-uuid.ts'
import type { LiveEquipment } from '@/lib/network-api'
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { Toast as ToastPrimitive } from '@base-ui/react/toast'
import { CheckIcon } from 'lucide-react'
import { activityPresentation } from '@/lib/activity-presentation'
import { ControlApiError } from '@/lib/control-api'
import type { ActivityState, CatalogAction, ControlValue } from '@/lib/control-api'
import { LiveControlStore } from '@/lib/live-control-store'
import type { Completion } from '@/lib/live-control-store'
import { liveControlValue } from '@/lib/control-presentation'
import { lateReadbackState } from '@/lib/late-control-feedback'
import type { PendingReadback } from '@/lib/late-control-feedback'
import type { toast as toastService } from '@/components/ui/toast-manager'
import type { ToastPresentation } from '@/components/ui/toast'
import messages from '@/locales/messages.catalog.ts'

const t = messages.network
type ReadbackFeedback = PendingReadback & { token: string; title: string; description: string; target: string }
type NoticeManager = ReturnType<typeof ToastPrimitive.useToastManager<ToastPresentation>>

export function useNodeControls(node: LiveEquipment, manager: NoticeManager, toast: typeof toastService, visible: boolean) {
  const {write} = useOperationAccess()
  const { name, readings } = node
  const origin = node.origin!
  const [store] = useState(() => new LiveControlStore(origin))
  const snapshot = useSyncExternalStore(store.subscribe, store.getSnapshot)
  const readbacks = useRef(new Map<number, ReadbackFeedback>())
  const [feedbackVersion, setFeedbackVersion] = useState(0)
  useLayoutEffect(() => {
    const sync = () => store.setVisible((visible && !document.hidden) || readbacks.current.size > 0)
    sync()
    document.addEventListener('visibilitychange', sync)
    return () => document.removeEventListener('visibilitychange', sync)
  }, [store, visible, feedbackVersion])
  useEffect(() => { store.start(); return () => store.stop() }, [store])
  useEffect(() => { if (snapshot.error === 'session') location.assign('/login') }, [snapshot.error])
  useEffect(() => {
    if (snapshot.phase !== 'ready' || !snapshot.data) return
    for (const pending of readbacks.current.values()) {
      const state = lateReadbackState(pending, snapshot.data)
      if (state === 'waiting') continue
      readbacks.current.delete(pending.id)
      if (!readbacks.current.size) setFeedbackVersion(version => version + 1)
      if (state === 'discard') continue
      const presentation = state === 'verified'
        ? { title: pending.title, description: pending.description, type: 'success', data: { icon: CheckIcon, variant: 'default' as const }, timeout: 6000 }
        : { title: t.nodeDetail.activityStates.different, description: pending.target + '. ' + messages.liveControls.results.different,
          type: 'warning', data: { icon: activityPresentation.different.icon, variant: 'default' as const }, timeout: 6000 }
      const visible = manager.toasts.find((item) => item.data?.controlToken === pending.token && item.transitionStatus !== 'ending')
      if (visible) manager.update(visible.id, presentation)
      else manager.add(presentation)
    }
  }, [snapshot.data, snapshot.phase, feedbackVersion, manager])
  const submit = (action: CatalogAction, value: ControlValue) => {
    if (!write || store.isBusy() || snapshot.phase !== 'ready' || snapshot.data?.unavailable) return
    const target = t.operationTarget.replace('{equipment}', name).replace('{control}', action.label)
    const token = operationUuid()
    const identity = snapshot.data!.identity
    const title = t.controlResult.replace('{control}', action.label).replace('{value}', liveControlValue(action, value))
    const description = t.verifiedDescription.replace('{name}', name)
    let state: ActivityState | null = null
    let completion: Completion | null = null
    const operation = store.execute(action.key, value, action.fingerprint).then((result) => {
      completion = result
      state = result.state
      if (state !== 'verified' && state !== 'executed') throw new ControlApiError(state)
    })
    const associated = Array.isArray(action.definition.read_channels) && action.definition.read_channels.length > 0
    void toast.promise<void, ToastPresentation>(operation, {
      loading: { title: action.kind === 'action' ? t.executingAction : t.applyingChange, description: associated ? t.readbackWait.replace('{target}', target) : target, timeout: 0 },
      success: { title: action.kind === 'action' ? t.actionConfirmed : title, description: action.kind === 'action' ? target : description, data: { icon: CheckIcon, variant: 'default' }, timeout: 6000 },
      error: (reason) => {
        const code = reason instanceof ControlApiError ? reason.message : 'connection'
        if (code === 'interrupted') return { title: messages.liveControls.interrupted, timeout: 1 }
        const rejected = state === 'rejected' || state === 'error'
        const presentation = activityPresentation[state ?? (code === 'catalogChanged' ? 'catalogChanged' : code === 'blocked' ? 'error' : 'unknown')]
        return { title: state ? t.nodeDetail.activityStates[state] : messages.liveControls.sendNotConfirmed, description: `${target}. ${code === 'ambiguous' ? messages.liveControls.ambiguous : state ? messages.liveControls.results[state as keyof typeof messages.liveControls.results] ?? t.unverifiedDescription : messages.liveControls.errors[code as keyof typeof messages.liveControls.errors] ?? code}`, data: { controlToken: token, icon: presentation.icon, variant: rejected ? 'destructive' : 'default' }, timeout: 6000 }
      },
    }).catch(() => {
      if (completion?.state !== 'unverified' || completion.operation.verification !== 'pending') return
      readbacks.current.set(completion.operation.id, { id: completion.operation.id, key: action.key, identity, fingerprint: action.fingerprint, token, title, description, target })
      setFeedbackVersion((version) => version + 1)
    })
  }
  return { store, snapshot, submit, readings: node.allReadings, sensors: readings }
}
