import assert from 'node:assert/strict'
import test from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

test('los controles representan los estados del backend con la gramática de símbolos aprobada', async () => {
  const server = await createServer({ server: { middlewareMode: true, hmr: false }, logLevel: 'silent' })
  try {
    const { operationState } = await server.ssrLoadModule('/src/lib/control-api.ts')
    const { activityPresentation } = await server.ssrLoadModule('/src/lib/activity-presentation.ts')
    const { ControlNotice } = await server.ssrLoadModule('/src/components/network/control-notice.tsx')
    const { TooltipProvider } = await server.ssrLoadModule('/src/components/ui/tooltip.tsx')
    const now = Date.now()
    const cases = [
      ['queued', 'pending', null, 'queued', 'lucide-hourglass'],
      ['sent', 'pending', null, 'sending', 'data-slot="spinner"'],
      ['accepted', 'pending', null, 'accepted', 'lucide-hourglass'],
      ['confirmed', 'pending', null, 'awaitingReading', 'lucide-hourglass'],
      ['confirmed', 'different', null, 'different', 'lucide-triangle-alert'],
      ['confirmed', 'verified', null, 'verified', 'lucide-check'],
      ['confirmed', 'unavailable', null, 'unverified', 'data-status-symbol="unknown"'],
      ['rejected', 'pending', null, 'rejected', 'lucide-triangle-alert'],
      ['confirmed', 'unavailable', { kind: 'action' }, 'executed', 'lucide-check'],
      ['uncertain', 'pending', null, 'uncertain', 'data-status-symbol="unknown"'],
      ['error', 'pending', null, 'error', 'lucide-triangle-alert'],
      ['confirmed', 'catalog_changed', null, 'catalogChanged', 'lucide-triangle-alert'],
      ['confirmed', 'superseded', null, 'superseded', 'lucide-replace'],
      ['not-recognized', 'pending', null, 'unknown', 'data-status-symbol="unknown"'],
    ]
    for (const [state, verification, action, expectedState, symbol] of cases) {
      const operation = { id: 1, key: '0:test', label: 'Escritura de prueba', value: 1, created: now, updated: now, state, verification, transport: 'LoRa', action, detail: null }
      const actualState = operationState(operation, 5000, now)
      const html = renderToStaticMarkup(createElement('span', { 'data-state':actualState }, createElement(activityPresentation[actualState].icon)))
      assert.ok(html.includes(`data-state="${expectedState}"`), expectedState)
      assert.ok(html.includes(symbol), expectedState)
      assert.doesNotMatch(html, /lucide-circle-(?:check|alert|dot)|lucide-loader-circle/, expectedState)
      if (['unverified', 'rejected', 'uncertain', 'error', 'catalogChanged', 'superseded', 'unknown'].includes(expectedState)) {
        const notice = renderToStaticMarkup(createElement(TooltipProvider, null, createElement(ControlNotice, { issue: expectedState, label: 'Escritura de prueba' })))
        assert.ok(notice.includes(symbol), `aviso ${expectedState}`)
        assert.doesNotMatch(notice, /lucide-circle-(?:check|alert|dot)|lucide-loader-circle/, `aviso ${expectedState}`)
      }
    }
  } finally {
    await server.close()
  }
})
