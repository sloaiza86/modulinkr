import './components/ui/loading-symbol.css'
import './interface/boot.css'
import { prepareMcpRequest } from './lib/mcp-request.ts'
import { initializeLocale } from './lib/locale.ts'

async function openInterface() {
  await initializeLocale()
  const path = location.pathname.replace(/\/$/, '') || '/'
  const root = document.getElementById('root')!
  const invalidOrigin = document.documentElement.dataset.invalidOrigin === 'true'
  if (!invalidOrigin) prepareMcpRequest(path)
  if (invalidOrigin || path !== '/') {
    const { mountPortal } = await import('./interface/access/portal-entry.jsx')
    mountPortal(root, path, invalidOrigin)
    return
  }
  const { mount } = await import('./interface/runtime.js')
  await mount(root)
}

void openInterface()
