import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { canReviewModbus, isIconReview, reviewNetwork } from './fixtures/icon-state-review.ts'

const fixture = fileURLToPath(new URL('../../tests/gui_v2_icon_scenarios.py', import.meta.url))
const data = JSON.parse(execFileSync(process.env.MODULINKR_TEST_PYTHON || 'python3', [fixture], { maxBuffer: 4 * 1024 * 1024 }))
const scenario = (id) => data.scenarios.find((entry) => entry.id === id)
const equipment = (network, origin) => network.equipment.find((entry) => entry.origin === origin)
const link = (network, origin, protocol) => equipment(network, origin).technologies.find((entry) => entry.technology === protocol)
const adapt = (id, selections = {}) => reviewNetwork(scenario(id), data.reports, selections, 'Sin datos')

test('la revisión de iconos queda limitada al host local y al escenario solicitado', () => {
  for (const host of ['127.0.0.1', 'localhost', '[::1]']) assert.equal(isIconReview(host, '?scenario=icon-states'), true)
  for (const host of ['gateway.local', '192.168.1.50', 'localhost.example.com']) assert.equal(isIconReview(host, '?scenario=icon-states'), false)
  assert.equal(isIconReview('localhost', '?scenario=communications'), false)
})

test('los recorridos reales conservan las funciones de origen, intermediario y publicador', () => {
  assert.equal(link(adapt('relay'), 2, 'lora').mode, 'outgoing')
  assert.equal(link(adapt('relay'), 1, 'lora').mode, 'incoming')
  assert.equal(link(adapt('intermediate'), 1, 'lora').mode, 'relay')
  assert.equal(link(adapt('intermediate'), 3, 'lora').mode, 'incoming')
  assert.equal(equipment(adapt('supernode-outgoing'), 1).kind, 'supernode')
  assert.equal(link(adapt('supernode-outgoing'), 1, 'lora').mode, 'outgoing')
  assert.match(link(adapt('both-directions'), 1, 'lora').label, /recibe.*otros nodos/)
})

test('la revisión permite fallos Modbus independientes sin modificar el estado de red', () => {
  const network = adapt('relay', { 1: 'code-2', 2: 'valid' })
  assert.equal(link(network, 1, 'modbus').state, 'warning')
  assert.equal(link(network, 2, 'modbus').state, 'connected')
  assert.equal(link(network, 1, 'lora').mode, 'incoming')
  assert.equal(link(network, 2, 'lora').mode, 'outgoing')
  for (const report of data.reports) {
    const current = adapt('direct', { 1: report.id, 2: report.id })
    if (report.id.startsWith('code-') || report.id === 'partial') assert.equal(link(current, 2, 'modbus').state, 'warning', report.id)
    if (report.id.startsWith('expired')) assert.equal(link(current, 2, 'modbus').signal, 'missing', report.id)
  }
  assert.match(link(adapt('direct', { 2: 'no-catalog' }), 2, 'modbus').label, /catálogo/)
})

test('sin observación no se permite imponer lecturas válidas ni mantener el papel de relay', () => {
  for (const id of ['gateway-0-desconectado', 'gateway-0-desactivado', 'service-stale', 'no-heartbeat', 'query-error']) {
    const current = adapt(id, { 1: 'valid', 2: 'valid' })
    for (const origin of [1, 2]) {
      assert.equal(link(current, origin, 'modbus').state, 'unknown', id)
      assert.equal(link(current, origin, 'lora').mode, undefined, id)
    }
  }
  assert.equal(canReviewModbus(scenario('expired').payload, 2), false)
  assert.equal(link(adapt('expired', { 2: 'valid' }), 2, 'modbus').state, 'unknown')
})

test('los escenarios no combinan falta de registro celular con MQTT confirmado', () => {
  const original = structuredClone(data)
  for (const entry of data.scenarios) {
    const network = reviewNetwork(entry, data.reports, {}, 'Sin datos')
    for (const node of network.equipment.filter((entry) => entry.kind === 'supernode')) {
      const cell = node.technologies.find((entry) => entry.technology === 'nbiot')
      const mqtt = node.technologies.find((entry) => entry.technology === 'mqtt')
      if (cell.state === 'offline') assert.equal(mqtt.state, 'offline', entry.id)
      for (const technology of node.technologies) assert.ok(technology.label?.length > 12, entry.id)
    }
  }
  assert.deepEqual(data, original)
})
