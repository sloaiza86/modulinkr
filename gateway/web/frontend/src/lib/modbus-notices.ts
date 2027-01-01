export type ErrorToast = { id: string; message: string }
type ErrorToastManager = { add(options: { type: string; title: string }): string; close(id: string): void }

export function syncErrorToasts(current: Map<string, ErrorToast>, errors: Record<string, string | null | undefined>, manager: ErrorToastManager) {
  for (const key of new Set([...current.keys(), ...Object.keys(errors)])) {
    const message = errors[key] || null
    const previous = current.get(key)
    if (previous?.message === message) continue
    if (previous) manager.close(previous.id)
    if (message) current.set(key, { id: manager.add({ type: 'error', title: message }), message })
    else current.delete(key)
  }
}
