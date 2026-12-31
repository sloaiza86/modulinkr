import assert from 'node:assert/strict'
import test from 'node:test'
import { liveNetwork, unobservedNetwork } from '../src/lib/network-api.ts'
const now = 2000000000
const route = (source, path, updates = {}) => ({ source, path, at: now - 3, until: now + 60, captured_ts: now - 3, seq: 1, ...updates })
const base = (updates = {}) => ({ origin: 7, delivery_online: true, lora_route_online: true, datos_s: 60, ...updates })
const sample = (codes = [0, 0], values = [0, 24.6], updates = {}) => ({ origin: 7, captured_ts: now - 3, channels: values.map((value, index) => ({ read_id: String(index), value, st_code: codes[index] })), ...updates })
const payload = (nodes = [base()], state = {}, report = sample(), definitions = [{ id: '0' }, { id: '1' }]) => ({ state: { generated_at: now, service_online: true, lora_link: true, mqtt_connected: true, nodes, ...state }, catalogs: [{ origin: 7, reads: definitions }], latest: { nodes: [report] } })
const adapt = (data) => liveNetwork(data, null, [], null, 'Sin datos')
const technology = (data, origin, protocol) => adapt(data).equipment.find((entry) => entry.origin === origin).technologies.find((entry) => entry.technology === protocol)
const gateway = (fields, protocol) => adapt(payload([], fields)).equipment[0].technologies.find((entry) => entry.technology === protocol)

test('servicio caducado no acusa avería física; desactivación y fallos confirmados se distinguen', () => {
  for (const protocol of ['lora', 'mqtt']) {
    const link = gateway({ service_online: false, lora_link: false, mqtt_connected: false }, protocol)
    assert.equal(link.state, 'unknown'); assert.equal(link.signal, 'unconfirmed'); assert.match(link.label, /sin información reciente/)
    assert.equal(gateway({ service_online: null }, protocol).signal, 'missing')
  }
  assert.equal(gateway({ mqtt_enabled: false }, 'mqtt').signal, 'disabled')
  assert.match(gateway({ mqtt_enabled: false }, 'mqtt').label, /desactivado/)
  assert.equal(gateway({ lora_link: false }, 'lora').state, 'offline')
  assert.match(gateway({ lora_link: false }, 'lora').label, /desconectado/)
  assert.equal(gateway({ mqtt_connected: true }, 'mqtt').state, 'connected')
  assert.equal(gateway({ mqtt_connected: false }, 'mqtt').state, 'offline')
})

test('origen saliente, intermediario y publicador entrante se resuelven por recorrido, sin alterar la respuesta', () => {
  const data = payload([base({ observed_routes: [route('nbiot', [7, 9, 23])], transport: 'relay', via_publisher: 23, lora_route_online: false }), base({ origin: 9, role: 'supernode', relay_active: true }), base({ origin: 23, name: 'Salida', role: 'supernode', relay_active: true, nbiot_state: 'up', mqtt_state: 'up' })], { lora_link: false })
  const original = structuredClone(data)
  assert.equal(technology(data, 7, 'lora').mode, 'outgoing'); assert.match(technology(data, 7, 'lora').label, /Salida.*NB-IoT/)
  assert.equal(technology(data, 9, 'lora').mode, 'relay'); assert.match(technology(data, 9, 'lora').label, /Salida.*NB-IoT/)
  assert.equal(technology(data, 23, 'lora').mode, 'incoming'); assert.match(technology(data, 23, 'lora').label, /recibe.*otros nodos/)
  assert.match(technology(data, 23, 'nbiot').label, /reenv.*otros nodos/)
  assert.doesNotMatch(technology(data, 9, 'nbiot').label, /en uso/)
  assert.deepEqual(data, original)
  assert.equal(technology(payload([base({ role: 'supernode', observed_routes: [route('nbiot', [7, 23])] })]), 7, 'lora').mode, 'outgoing')
})

test('una ruta caducada, futura o sin plazo no acredita retransmisión; perder observación no acusa al nodo', () => {
  for (const change of [{ until: now }, { at: now + 10 }, { until: null }]) {
    const data = payload([base({ lora_route_online: false, observed_routes: [route('nbiot', [7, 23], change)] })])
    assert.equal(technology(data, 7, 'lora').mode, undefined); assert.equal(technology(data, 7, 'lora').state, 'unknown')
  }
  for (const state of [{ service_online: false }, { observation_lost: true }, { lora_link: false, mqtt_connected: false }]) {
    const data = payload([base({ observed_routes: [route('nbiot', [7, 23])] })], state)
    assert.equal(technology(data, 7, 'lora').mode, undefined)
    assert.equal(technology(data, 7, 'modbus').signal, 'unconfirmed')
    assert.equal(adapt(data).equipment[1].communicationNotice.kind, 'unconfirmed')
  }
})

test('LoRa distingue ruta directa, varios saltos, ruta histórica y ausencia de ruta confirmada', () => {
  assert.equal(technology(payload([base({ observed_routes: [route('lora', [7, 255])] })]), 7, 'lora').mode, undefined)
  assert.equal(technology(payload([base({ observed_routes: [route('lora', [7, 23, 255])] })]), 7, 'lora').mode, 'relay')
  for (const historical of [false, true]) {
    const data = payload([base({ delivery_online: false, lora_route_online: false, last_activity_at: now - 100, observed_routes: historical ? [route('lora', [7, 255], { until: now - 1 })] : [] })])
    assert.equal(technology(data, 7, 'lora').signal, historical ? 'missing' : 'unconfirmed')
    assert.equal(adapt(data).equipment[1].communicationNotice.kind, 'incident')
  }
})

test('cada fallo Modbus explícito conserva su causa; CRC y excepción no equivalen a falta de conexión', () => {
  for (const [code, expected] of [[1, /tiempo de espera/], [2, /CRC/], [3, /excepciones en 2/], [4, /no válidas/], [5, /incompletas/], [6, /no está inicializado/], [15, /no reconocido/]]) {
    const link = technology(payload([base()], {}, sample([code, code], [null, null])), 7, 'modbus')
    assert.equal(link.state, 'warning'); assert.match(link.label, expected); assert.doesNotMatch(link.label, /Sin conexión/)
  }
  assert.match(technology(payload([base()], {}, sample([0, 1], [0, null])), 7, 'modbus').label, /1 de 2.*1 consulta/)
  assert.equal(technology(payload(), 7, 'modbus').state, 'connected')
  assert.match(technology(payload([base()], {}, sample([2, 0], [null, null])), 7, 'modbus').label, /0 de 2.*CRC/)
})

test('Modbus distingue incompleto, ausente, caducado, no observable y fecha inválida', () => {
  const cases = [
    [sample([0, 0], [null, 0]), [base()], 'unconfirmed', /incompleta/],
    [sample([], []), [base()], 'missing', /todavía/],
    [sample([0, 0], [0, 1], { captured_ts: now - 60 }), [base()], 'missing', /sin lecturas vigentes/],
    [sample([2, 2], [null, null], { captured_ts: now - 60 }), [base()], 'missing', /sin lecturas vigentes/],
    [sample(), [base({ delivery_online: false })], 'unconfirmed', /no se puede comprobar/],
    [sample([0, 0], [0, 1], { captured_ts: null }), [base()], 'unconfirmed', /vigencia/],
    [sample(), [base({ datos_s: null })], 'unconfirmed', /vigencia/],
  ]
  for (const [report, nodes, signal, label] of cases) {
    const link = technology(payload(nodes, {}, report), 7, 'modbus')
    assert.equal(link.state, 'unknown'); assert.equal(link.signal, signal); assert.match(link.label, label)
  }
  assert.match(technology(payload([base()], {}, sample([], []), []), 7, 'modbus').label, /catálogo/)
  assert.doesNotMatch(technology(payload([base()], {}, sample([], [], { captured_ts: -1 })), 7, 'modbus').label, /hace/)
  const rescued = sample(); rescued.channels.forEach((channel) => { channel.value_ago_s = 3 })
  assert.equal(technology(payload([base()], {}, rescued), 7, 'modbus').signal, 'unconfirmed')
  assert.match(technology(payload([base()], {}, rescued), 7, 'modbus').label, /incompleta/)
})

test('módem preparado no significa en uso, relay_active no identifica al publicador y ambas vías se conservan', () => {
  const ready = base({ role: 'supernode', nbiot_state: 'up', mqtt_state: 'up', transport: 'nbiot', relay_active: true })
  assert.match(technology(payload([ready]), 7, 'nbiot').label, /sin entrega confirmada/)
  assert.equal(technology(payload([ready]), 7, 'lora').mode, undefined)
  assert.match(technology(payload([{ ...ready, observed_routes: [route('lora', [7, 255])] }]), 7, 'nbiot').label, /Respaldo NB-IoT/)
  assert.match(technology(payload([{ ...ready, observed_routes: [route('nbiot', [7])] }]), 7, 'nbiot').label, /enviando datos/)
  assert.match(technology(payload([{ ...ready, observed_routes: [route('nbiot', [7]), route('lora', [7, 255])] }]), 7, 'nbiot').label, /misma muestra.*LoRa y NB-IoT/)
})

test('diagnóstico desconocido conserva la publicación observada sin afirmar disponibilidad actual', () => {
  const node = base({ role: 'supernode', nbiot_state: 'unknown', mqtt_state: 'unknown', nbiot_flags: 8, nbiot_ago_s: 1, lora_until: now + 60, observed_routes: [route('nbiot', [7])] })
  for (const protocol of ['nbiot', 'mqtt']) {
    const link = technology(payload([node]), 7, protocol)
    assert.equal(link.state, 'unknown'); assert.equal(link.signal, 'unconfirmed'); assert.match(link.label, /recibida|entrega confirmada/); assert.doesNotMatch(link.label, /hace|segundos/)
  }
  assert.match(technology(payload([{ ...node, observed_routes: [] }]), 7, 'nbiot').label, /no está confirmado/)
  assert.match(technology(payload([{ ...node, observed_routes: [] }]), 7, 'mqtt').label, /no está confirmado/)
})

test('registro, sesión MQTT, falta de informe y dependencia celular mantienen mensajes propios', () => {
  const node = base({ role: 'supernode', nbiot_state: 'up', mqtt_state: 'up' })
  for (const [fields, protocol, state, pattern] of [
    [{ nbiot_state: 'down' }, 'nbiot', 'offline', /desconectado/],
    [{ nbiot_state: 'down', mqtt_state: 'down' }, 'mqtt', 'offline', /porque NB-IoT/],
    [{ mqtt_state: 'down' }, 'nbiot', 'connected', /MQTT no tiene conexión/],
    [{ mqtt_state: 'unknown' }, 'nbiot', 'connected', /se desconoce/],
    [{ mqtt_state: 'down' }, 'mqtt', 'offline', /no está conectada/],
    [{ nbiot_state: 'unknown', mqtt_state: 'unknown' }, 'nbiot', 'unknown', /sin confirmar/],
    [{ mqtt_state: 'unknown' }, 'mqtt', 'unknown', /sin confirmar/],
  ]) {
    const link = technology(payload([{ ...node, ...fields }]), 7, protocol)
    assert.equal(link.state, state); assert.match(link.label, pattern)
  }
  assert.equal(technology(payload([base()]), 7, 'nbiot'), undefined)
  assert.equal(gateway({ mqtt_connected: false }, 'mqtt').state, 'offline')
  assert.equal(technology(payload([node], { mqtt_connected: false }), 7, 'mqtt').state, 'connected')
})

test('un fallo HTTP conserva equipos y lecturas pero elimina disponibilidad y marcas de uso antiguas', () => {
  const previous = adapt(payload([base({ role: 'supernode', observed_routes: [route('nbiot', [7, 23])] })]))
  const original = structuredClone(previous), lost = unobservedNetwork(previous, now * 1000 + 5000)
  assert.equal(lost.stale, true); assert.equal(lost.known, false)
  assert.deepEqual(lost.equipment.map((entry) => entry.id), previous.equipment.map((entry) => entry.id))
  assert.equal(lost.equipment[1].readings[0].value, previous.equipment[1].readings[0].value)
  assert.equal(lost.equipment[1].lastReadingSeconds, previous.equipment[1].lastReadingSeconds + 5)
  for (const entry of lost.equipment) {
    assert.equal(entry.online, null)
    for (const link of entry.technologies) {
      assert.equal(link.state, 'unknown'); assert.equal(link.signal, 'unconfirmed'); assert.equal(link.mode, undefined); assert.match(link.label, /no se ha podido consultar/)
    }
  }
  assert.deepEqual(previous, original)
})

test('las variantes de cada logo conservan el mismo lienzo al cambiar de estado', async () => {
  const { readFile } = await import('node:fs/promises')
  for (const protocol of ['lora', 'mqtt', 'modbus', 'nbiot']) {
    const dimensions = []
    for (const state of ['connected', 'warning', 'offline']) {
      const png = await readFile(new URL(`../src/assets/network/${protocol}-${state}.png`, import.meta.url))
      assert.equal(png.toString('ascii', 1, 4), 'PNG')
      dimensions.push([png.readUInt32BE(16), png.readUInt32BE(20)])
    }
    assert.deepEqual(dimensions[1], dimensions[0]); assert.deepEqual(dimensions[2], dimensions[0])
  }
})

test('los tokens de marcas secundarias coinciden con el color de los recursos originales', async () => {
  const { readFile } = await import('node:fs/promises')
  const css = await readFile(new URL('../src/index.css', import.meta.url), 'utf8')
  for (const state of ['connected', 'warning', 'offline']) {
    const token = css.match(new RegExp(`--protocol-${state}:\\s*(#[0-9a-f]{6})`, 'i'))?.[1]
    assert.ok(token, state)
    const expected = [1, 3, 5].map((offset) => parseInt(token.slice(offset, offset + 2), 16))
    for (const protocol of ['lora', 'mqtt', 'modbus', 'nbiot']) {
      const png = await readFile(new URL(`../src/assets/network/${protocol}-${state}.png`, import.meta.url))
      let palette, alpha
      for (let offset = 8; offset < png.length;) {
        const length = png.readUInt32BE(offset), type = png.toString('ascii', offset + 4, offset + 8)
        const chunk = png.subarray(offset + 8, offset + 8 + length)
        if (type === 'PLTE') palette = chunk
        if (type === 'tRNS') alpha = chunk
        offset += length + 12
      }
      assert.ok(palette)
      for (let index = 0; index < palette.length / 3; index++) {
        if ((alpha?.[index] ?? 255) > 0) assert.deepEqual([...palette.subarray(index * 3, index * 3 + 3)], expected, `${protocol} ${state}`)
      }
    }
  }
})
