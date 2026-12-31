declare module "*interface/runtime.js" { export function mount(container: HTMLElement): Promise<void> }
declare module "*interface/access/portal-entry.jsx" {
  export function mountPortal(container: HTMLElement, path: string, invalidOrigin: boolean): void
}
