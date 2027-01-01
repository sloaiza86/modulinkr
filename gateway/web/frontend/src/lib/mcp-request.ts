const key = 'modulinkr.mcp.request'
const valid = /^[0-9a-f]{64}$/

// El Gateway redirige a /login antes de cargar el visor. Solo se conserva la solicitud durante la identificación.
export function receiveMcpRequest(path: string, hash: string, storage: Storage | undefined) {
  const incoming = hash.startsWith('#mcp-request=')
  const id = incoming ? hash.slice('#mcp-request='.length) : ''
  try {
    if (path === '/login' && incoming && valid.test(id)) storage?.setItem(key, id)
    else if (path === '/' || path === '/logout' || incoming) {
      const saved = storage?.getItem(key) ?? ''
      storage?.removeItem(key)
      if (path === '/' && !hash && valid.test(saved)) return saved
    }
  } catch { /* Una pestaña sin almacenamiento puede atender una sesión ya abierta. */ }
  return path === '/' && valid.test(id) ? id : ''
}

export let pendingMcpRequest = ''

export function clearMcpRequest() {
  pendingMcpRequest = ''
}

export function prepareMcpRequest(path: string) {
  if (!['/', '/login', '/logout'].includes(path)) return
  // Al abrir otra solicitud en la misma raíz el navegador solo cambia el fragmento.
  if (path === '/') window.addEventListener('hashchange', () => {
    if (location.hash.startsWith('#mcp-request=')) location.reload()
  })
  let storage: Storage | undefined
  try { storage = window.sessionStorage } catch { /* Acceso restringido por el navegador. */ }
  pendingMcpRequest = receiveMcpRequest(path, location.hash, storage)
  if (pendingMcpRequest) history.replaceState(null, '', '/?screen=settings&section=external-mcp')
  else if (location.hash.startsWith('#mcp-request=')) history.replaceState(null, '', location.pathname + location.search)
}
