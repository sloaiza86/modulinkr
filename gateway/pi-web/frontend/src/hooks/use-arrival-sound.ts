import { useEffect, useRef, useSyncExternalStore } from 'react'
import notify from '@/assets/notify.wav'

const soundKey = 'modulinkr-muted'
const event = 'modulinkr:sound'
let muted = false
try { muted = localStorage.getItem(soundKey) === '1' } catch { /* Preferencia de sesión. */ }
const read = () => muted
const subscribe = (update: () => void) => {
  window.addEventListener(event, update)
  return () => window.removeEventListener(event, update)
}
const sound = new Audio(notify)
sound.preload = 'none'

export function toggleSound() {
  muted = !muted
  if (muted) sound.pause()
  try { localStorage.setItem(soundKey, muted ? '1' : '0') } catch { /* Preferencia de sesión. */ }
  window.dispatchEvent(new Event(event))
}

export function useMuted() {
  return useSyncExternalStore(subscribe, read)
}

export function useArrivalSound(count: number, loading: boolean) {
  const last = useRef<number | null>(null)
  useEffect(() => {
    if (loading) return
    const before = last.current
    last.current = count
    if (before === null || before >= count || muted) return
    sound.currentTime = 0
    void sound.play().catch(() => undefined)
  }, [count,loading])
}
