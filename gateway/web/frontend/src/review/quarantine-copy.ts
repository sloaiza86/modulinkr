import type copy from './admin-copy.catalog.ts'

export type QuarantineScope = 'selected' | 'filtered' | 'all'
export type RequestDeletion = (
  scope: QuarantineScope, count: number, trigger: HTMLButtonElement, execute: () => void,
) => void

export function quarantineConfirmation(
  text: typeof copy.quarantine, scope: QuarantineScope, count: number,
) {
  const title = { selected: text.deleteSelected, filtered: text.deleteFiltered, all: text.deleteAll }[scope]
  return { title, detail: text.deleteImpact.replace('{count}', String(count)) }
}
