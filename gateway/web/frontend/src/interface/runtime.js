import './resources.js'
import * as React from 'react'
import * as ReactClient from 'react-dom/client'
import workspaceStyles from './workspace.css?raw'
import { settingsViews } from './view/settings-registry.js'
import { Toaster } from './view/controls.jsx'
import { Application } from './view/application.js'
export async function mount(container) {
  const sheet = document.createElement('style')
  sheet.textContent = workspaceStyles
  document.head.appendChild(sheet)
  Object.assign(settingsViews, await import('./settings/index.js'))
  const root = ReactClient.createRoot(container)
  root.render(React.createElement(Toaster, null, React.createElement(Application)))
}
