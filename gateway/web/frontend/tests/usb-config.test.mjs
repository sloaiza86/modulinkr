import test from 'node:test'
import assert from 'node:assert/strict'
import workspaceOperationsCopy from '../src/locales/workspace-operations.catalog.ts'
import { UsbConfig, nodeFlashParts } from '../src/lib/usb-config.ts'

test('el editor recibe la desconexión del puerto y la reapertura sin esperar otra acción', async () => {
  let stream
  const port = {
    async open() {
      this.readable = new ReadableStream({ start(controller) { stream = controller } })
      this.writable = new WritableStream()
    },
    async close() {},
    async setSignals() {},
  }
  const session = new UsbConfig(port)
  const changes = []
  session.onConnectionChange = value => changes.push(value)
  await session.open()
  const disconnected = new Promise(resolve => session.startMonitor(() => {}, resolve))
  stream.close()
  await disconnected
  assert.equal(session.isOpen(), false)
  assert.deepEqual(changes, [true, false])
  await session.close()
  await session.open()
  await session.close()
  assert.deepEqual(changes, [true, false, true, false])
})

test('la identificación admite la pausa máxima al abrir o reabrir y conserva doce segundos tras responder', async () => {
  const originalNow = Date.now
  let now = 0
  Date.now = () => now
  try {
    const port = {
      async open() {
        this.readable = new ReadableStream()
        this.writable = new WritableStream()
      },
      async close() {},
      async setSignals() {},
    }
    const session = new UsbConfig(port)
    let readyAt
    session.send = async command => assert.equal(command, 'CFG.HELLO')
    session.waitLine = async (matches, timeout) => {
      if (readyAt > now + timeout) {
        now += timeout
        throw new Error('sin respuesta')
      }
      now = Math.max(now, readyAt)
      const reply = 'CFG:HELLO {"device_uid":"aaaaaaaaaaaa"}'
      assert.equal(matches(reply), true)
      return reply
    }
    try {
      await session.open()
      readyAt = now + 20_000
      assert.equal((await session.hello()).device_uid, 'aaaaaaaaaaaa')
      await session.close()

      await session.open()
      readyAt = now
      assert.equal((await session.hello()).device_uid, 'aaaaaaaaaaaa')
      readyAt = Infinity
      const stable = now
      await assert.rejects(session.hello(), /CFG\.HELLO/)
      assert.equal(now - stable, 12_000)
      await session.close()

      await session.open()
      const reopened = now
      await assert.rejects(session.hello(), /CFG\.HELLO/)
      assert.equal(now - reopened, 32_000)
    } finally {
      await session.close()
    }
  } finally {
    Date.now = originalNow
  }
})

test('la imagen USB conserva NVS y rechaza una tabla de particiones incompatible', () => {
  const image = new Uint8Array(0x11000), view = new DataView(image.buffer)
  view.setUint16(0x8000, 0x50AA, true); image[0x8002] = 1; image[0x8003] = 2
  view.setUint32(0x8004, 0x9000, true); view.setUint32(0x8008, 0x5000, true)
  const parts = nodeFlashParts(image)
  assert.deepEqual(parts.map(part => part.address), [0, 0xE000]); assert.equal(parts[0].data.length, 0x9000); assert.equal(parts[1].data.length, image.length - 0xE000)
  view.setUint32(0x8008, 0x6000, true)
  assert.throws(() => nodeFlashParts(image), { message: workspaceOperationsCopy.usb.invalidPartitions })
  assert.throws(() => nodeFlashParts(new Uint8Array(10)), { message: workspaceOperationsCopy.usb.imageTruncated })
})
test('guardar por USB rechaza un cambio de identidad antes de escribir o contactar el backend', async () => {
  const session = new UsbConfig({})
  session.hello = async () => ({ device_uid: 'bbbbbbbbbbbb', schemas: '3.8' })
  session.send = async () => assert.fail('No debe enviar CFG.PUT')
  await assert.rejects(session.put({ schema_version: '3.8' }, 'aaaaaaaaaaaa', () => {}), /ha cambiado/)
})
test('guardar por USB conserva la puerta de formato del firmware', async () => {
  const session = new UsbConfig({})
  session.hello = async () => ({ device_uid: 'aaaaaaaaaaaa', schemas: '3.3' })
  session.send = async () => assert.fail('No debe enviar CFG.PUT')
  await assert.rejects(session.put({ schema_version: '3.8' }, 'aaaaaaaaaaaa', () => {}), /no admite el formato/)
})

test('el alta instala firmware solo cuando V1 también necesita preparación', async () => {
  const { usbPreparationNeeded } = await import('../src/lib/usb-config.ts')
  assert.equal(usbPreparationNeeded(null,{version:'0.0.91'}),false)
  assert.equal(usbPreparationNeeded({},{version:'0.0.91'}),true)
  assert.equal(usbPreparationNeeded({fw:'ModuLinkr/nodo',version:'0.0.80',rak_maintenance:0},{version:'0.0.91'}),true)
  assert.equal(usbPreparationNeeded({fw:'ModuLinkr/nodo',version:'0.0.90',rak_maintenance:1},{version:'0.0.91'}),true)
  assert.equal(usbPreparationNeeded({fw:'ModuLinkr/nodo',version:'0.0.92',rak_maintenance:1},{version:'0.0.91'}),false)
})

test('el envío USB requiere READY y OK y transmite el tamaño y SHA-256 exactos', async () => {
  const session = new UsbConfig({}), identity = {device_uid:'aaaaaaaaaaaa',schemas:'3.8',usb_config_status:1}
  session.hello = async () => identity
  session.prepare = async () => identity
  const sent = [], writes = []
  session.send = async line => sent.push(line)
  session.writer = { write: async bytes => writes.push(bytes) }
  let reply = 0
  session.waitLine = async predicate => {
    const operation = sent[0].split(' ').at(-1)
    const line = ++reply === 1 ? `CFG:READY ${operation}` : `CFG:OK ${operation} saved`
    assert.equal(predicate(line), true)
    assert.equal(predicate(`CFG:OK ${'0'.repeat(32)} saved`), false)
    return line
  }
  const original = globalThis.fetch
  const config = {schema_version:'3.8',node:{id:7}}
  const events = []
  globalThis.fetch = async (path, options) => {
    assert.equal(JSON.parse(options.body).device_uid,identity.device_uid)
    if (path === '/api/logs/usb') { events.push(JSON.parse(options.body)); return new Response(JSON.stringify({state:'recorded'})) }
    assert.equal(path,'/api/identidad/configurar'); return new Response(JSON.stringify({config:JSON.stringify(config)}))
  }
  try {
    assert.equal((await session.put(config,identity.device_uid,()=>{})).state,'saved')
    const bytes = new TextEncoder().encode(JSON.stringify(config))
    const sha = [...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))].map(b=>b.toString(16).padStart(2,'0')).join('')
    assert.match(events[0].data.operation_id,/^[0-9a-f]{32}$/)
    assert.deepEqual(sent,[`CFG.PUT ${bytes.length} ${sha} ${events[0].data.operation_id}`]); assert.deepEqual(writes,[bytes])
    assert.deepEqual(events.map(event => event.code), ['node.config.usb.requested','node.config.usb.saved'])
    assert.equal(events[0].data.operation_id,events[1].data.operation_id)
    assert.equal(events[0].data.config_hash,sha)
    assert.equal(events[0].origin,7)
    assert.equal('config' in events[0].data,false)
  } finally {globalThis.fetch=original}
})

test('large configuration reports actual transferred bytes and waits for the node confirmation', async () => {
  const session=new UsbConfig({}),identity={device_uid:'aaaaaaaaaaaa',schemas:'3.8',usb_config_status:1}
  const config={schema_version:'3.8',node:{id:7,description:'a'.repeat(1400)}}
  const raw=new TextEncoder().encode(JSON.stringify(config)),chunks=[],progress=[]
  session.hello=async()=>identity
  session.prepare=async()=>identity
  let operation
  session.send=async line=>{operation=line.split(' ').at(-1)}
  session.writer={write:async bytes=>chunks.push(Uint8Array.from(bytes))}
  let replies=0
  session.waitLine=async()=>{
    if (++replies===1)return `CFG:READY ${operation}`
    assert.deepEqual(progress.at(-1),[raw.length,raw.length,true])
    return `CFG:OK ${operation} saved`
  }
  const previous=globalThis.fetch
  globalThis.fetch=async path=>new Response(JSON.stringify(path==='/api/identidad/configurar'?{config:JSON.stringify(config)}:{state:'recorded'}))
  try {
    await session.put(config,identity.device_uid,()=>{},(...args)=>progress.push(args))
    assert.deepEqual(Uint8Array.from(chunks.flatMap(chunk=>[...chunk])),raw)
    assert.ok(chunks.length>1)
    assert.deepEqual(progress.slice(0,-1).map(item=>item[0]),[512,1024,raw.length])
  } finally {globalThis.fetch=previous}
})

test('una confirmación tras el reinicio exige la operación y la huella del mismo Atom', async () => {
  const session = new UsbConfig({}), identity = { device_uid: 'aaaaaaaaaaaa', schemas: '3.8', usb_config_status: 1, usb_config_backup_ack: 1 }
  const config = { schema_version: '3.8', node: { id: 7, deployment_id: '001122334455', description: 'á' } }
  config.node.description += 'x'.repeat(16384 - Buffer.byteLength(JSON.stringify(config)))
  const chunks = []
  session.hello = async () => ({ ...identity, usb_config_backup_pending: Boolean(operation) })
  session.prepare = async () => {}
  session.isOpen = () => true
  session.writer = { write: async bytes => chunks.push(Buffer.from(bytes)) }
  let operation, hash, acknowledged, checks = 0
  session.send = async line => {
    if (line.startsWith('CFG.PUT ')) [, , hash, operation] = line.split(' ')
    if (line === `CFG.CONFIG.BACKUP.ACK ${operation} ${hash}`) {
      assert.equal(copies.length, 1)
      acknowledged = true
    }
  }
  session.waitLine = async predicate => {
    if (predicate('CFG:CONFIG.BACKUP.ACK.OK')) return 'CFG:CONFIG.BACKUP.ACK.OK'
    if (predicate(`CFG:READY ${operation}`)) return `CFG:READY ${operation}`
    if (predicate(`CFG:OK ${operation} saved`)) return `CFG:OK ${operation} saved`
    const actual = 'CFG:CONFIG.BACKUP.DATA ' + Buffer.concat(chunks).toString('base64')
    if (predicate(actual)) return actual
    const config_hash = ++checks === 1 ? '0'.repeat(64) : hash
    const receipt = { ...identity, origin: 7, operation_id: operation, config_hash, state: 'confirmed', reason: '' }
    return 'CFG:CONFIG.STATUS ' + JSON.stringify(receipt)
  }
  const previous = globalThis.fetch, events = [], copies = []
  globalThis.fetch = async (path, options) => {
    if (path === '/api/identidad/configurar') return new Response(JSON.stringify({ config: JSON.stringify(config) }))
    if (path === '/auth/session') return new Response(JSON.stringify({ csrf_token: 'fixture-csrf' }))
    if (path === '/api/node-backups/7/usb-confirmations') {
      copies.push(JSON.parse(options.body))
      return new Response(JSON.stringify({ state: 'queued', operation_id: operation }))
    }
    events.push(JSON.parse(options.body))
    return new Response(JSON.stringify({ state: 'recorded' }))
  }
  try {
    const result = await session.put(config, identity.device_uid, () => {})
    assert.equal(result.state, 'confirmed')
    assert.equal(result.backupQueued, true)
    assert.equal(Buffer.concat(chunks).length, 16384)
    assert.equal(acknowledged, true)
    assert.equal(checks, 2)
    assert.deepEqual(events.map(event => event.data.state), ['requested', 'saved', 'confirmed'])
    assert.ok(events.every(event => event.data.operation_id === operation && event.data.config_hash === hash))
    assert.deepEqual(copies, [{ device_uid: identity.device_uid, operation_id: operation, configuration: JSON.stringify(config) }])
  } finally { globalThis.fetch = previous }
})

test('al identificar de nuevo se recupera una reversión con su causa y origen candidato', async () => {
  const session = new UsbConfig({}), uid = 'aaaaaaaaaaaa'
  const receipt = { device_uid: uid, origin: 7, config_hash: '1'.repeat(64), operation_id: '2'.repeat(32), state: 'reverted', reason: 'network_timeout' }
  session.send = async line => assert.equal(line, 'CFG.CONFIG.STATUS')
  session.waitLine = async () => 'CFG:CONFIG.STATUS ' + JSON.stringify(receipt)
  const previous = globalThis.fetch, events = []
  globalThis.fetch = async (_, options) => {
    events.push(JSON.parse(options.body))
    return new Response(JSON.stringify({ state: 'recorded' }))
  }
  try {
    await session.recoverConfigurationResult({ device_uid: 'bbbbbbbbbbbb', usb_config_status: 1 })
    assert.equal(events.length, 0)
    await session.recoverConfigurationResult({ device_uid: uid, usb_config_status: 1, node_id: 3 })
    assert.equal(events[0].origin, 7)
    assert.equal(events[0].code, 'node.config.usb.reverted')
    assert.equal(events[0].data.reason_code, 'network_timeout')
  } finally { globalThis.fetch = previous }
})

test('recupera un guardado sin respuesta antes de que pueda repetirse la escritura USB', async () => {
  const session = new UsbConfig({}), identity = { device_uid: 'aaaaaaaaaaaa', usb_config_status: 1,
    usb_config_backup_ack: 1, usb_config_backup_pending: true, schemas: '3.8' }
  const configuration = JSON.stringify({ schema_version: '3.8', node: { id: 7 } })
  const sent = [], copies = [], events = []
  let command, operation_id, config_hash
  session.hello = async () => ({ ...identity, usb_config_backup_pending: Boolean(operation_id) })
  session.prepare = async () => {}
  session.isOpen = () => true
  session.writer = { write: async () => {} }
  session.send = async line => {
    command = line
    sent.push(line)
    if (line.startsWith('CFG.PUT ')) [, , config_hash, operation_id] = line.split(' ')
  }
  session.waitLine = async matches => {
    if (command.startsWith('CFG.PUT ')) {
      const ready = `CFG:READY ${operation_id}`
      if (matches(ready)) return ready
      throw new Error('Respuesta de guardado perdida')
    }
    if (command === 'CFG.CONFIG.STATUS') {
      return 'CFG:CONFIG.STATUS ' + JSON.stringify({ ...identity, origin: 7, operation_id, config_hash, state: 'confirmed' })
    }
    if (command.startsWith('CFG.CONFIG.BACKUP.GET ')) return `CFG:CONFIG.BACKUP.DATA ${Buffer.from(configuration).toString('base64')}`
    assert.equal(command, `CFG.CONFIG.BACKUP.ACK ${operation_id} ${config_hash}`)
    assert.equal(copies.length, 1)
    return 'CFG:CONFIG.BACKUP.ACK.OK'
  }
  const original = globalThis.fetch
  globalThis.fetch = async (path, options) => {
    if (path === '/api/identidad/configurar') return Response.json({ config: configuration })
    if (path === '/auth/session') return Response.json({ csrf_token: 'fixture-csrf' })
    if (path === '/api/node-backups/7/usb-confirmations') {
      copies.push(JSON.parse(options.body))
      return Response.json({ state: 'queued', operation_id })
    }
    assert.equal(path, '/api/logs/usb')
    events.push(JSON.parse(options.body).data)
    return Response.json({ state: 'recorded' })
  }
  try {
    const result = await session.put(JSON.parse(configuration), identity.device_uid, () => {})
    assert.equal(result.state, 'confirmed')
    assert.equal(result.backupQueued, true)
    assert.equal(sent.filter(line => line.startsWith('CFG.PUT ')).length, 1)
    assert.deepEqual(events.map(event => event.state), ['requested', 'saved', 'confirmed'])
    assert.deepEqual(copies, [{ device_uid: identity.device_uid, operation_id, configuration }])
  } finally { globalThis.fetch = original }
})

test('el reintento de recuperación comprueba el equipo sin repetir el envío de configuración', async () => {
  const identity = { device_uid: 'aaaaaaaaaaaa', node_id: 7, configured: true, usb_remote_backup_key: 1 }
  const key = 'b'.repeat(64)
  const requested = [], written = []
  const session = new UsbConfig({})
  let attached = identity, fail = true
  const retry = () => session.prepareRecovery(7, identity.device_uid)
  const previous = globalThis.fetch
  try {
    session.hello = async () => attached
    session.send = async line => written.push(line.split(' ')[0])
    session.waitLine = async () => {
      if (fail) attached = { ...identity, device_uid: 'bbbbbbbbbbbb' }
      return 'CFG:REMOTE.BACKUP.KEY.OK'
    }
    globalThis.fetch = async path => {
      if (path === '/auth/session') return new Response(JSON.stringify({ csrf: 'test' }))
      requested.push(path)
      return new Response(JSON.stringify(path.endsWith('/remote-backup-key')
        ? { device_uid: identity.device_uid, key } : { device_uid: identity.device_uid, state: 'confirmed' }))
    }
    assert.equal((await retry()).state, 'retry')
    assert.deepEqual(requested, ['/api/node-backups/7/remote-backup-key'])
    assert.equal((await retry()).state, 'retry')
    assert.equal(written.length, 1)
    fail = false
    attached = identity
    assert.deepEqual(await retry(), { state: 'waiting', deviceUid: identity.device_uid, nodeId: 7 })
    assert.deepEqual(written, ['CFG.REMOTE.BACKUP.KEY', 'CFG.REMOTE.BACKUP.KEY'])
    assert.deepEqual(requested.slice(1), ['/api/node-backups/7/remote-backup-key',
      '/api/node-backups/7/remote-backup-key-confirmation'])
    globalThis.fetch = async () => new Response('{}', { status: 403 })
    assert.equal((await retry()).state, 'unauthorized')
    assert.equal(written.length, 2)
  } finally { globalThis.fetch = previous }
})

test('el respaldo remoto recuperado por USB se acusa solo después de guardar la relectura confirmada', async () => {
  const identity = { device_uid: 'aaaaaaaaaaaa', node_id: 7, configured: true, usb_config_status: 1, usb_remote_backup_key: 1 }
  const configuration = '{"node":{"id":7}}'
  const bytes = new TextEncoder().encode(configuration)
  const config_hash = Buffer.from(await crypto.subtle.digest('SHA-256', bytes)).toString('hex')
  const receipt = { device_uid: identity.device_uid, origin: 7, operation_id: '2'.repeat(32), config_hash, state: 'confirmed', boot_id: 5 }
  const key = 'f'.repeat(64)
  const key_sha256 = Buffer.from(await crypto.subtle.digest('SHA-256', Buffer.from(key, 'hex'))).toString('hex')
  const original = globalThis.fetch
  try {
    for (const queued of [true, false]) {
      const session = new UsbConfig({}), trace = [], stages = []
      let command, acknowledged = false
      session.hello = async () => identity
      session.isOpen = () => true
      session.send = async line => { command = line; trace.push(line) }
      session.waitLine = async matches => {
        const reply = command === `CFG.REMOTE.BACKUP.KEY ${key}` ? 'CFG:REMOTE.BACKUP.KEY.OK'
          : command === 'CFG.REMOTE.BACKUP.STATUS' ? 'CFG:REMOTE.BACKUP.STATUS ' + JSON.stringify(acknowledged ? { ...receipt, state: 'unknown' } : receipt)
          : command === `CFG.REMOTE.BACKUP.GET ${receipt.operation_id}` ? 'CFG:REMOTE.BACKUP.DATA ' + Buffer.from(bytes).toString('base64')
          : command === `CFG.REMOTE.BACKUP.ACK ${receipt.operation_id}` ? 'CFG:REMOTE.BACKUP.ACK.OK'
          : 'CFG:CONFIG.STATUS {}'
        assert.ok(matches(reply), command)
        if (reply === 'CFG:REMOTE.BACKUP.ACK.OK') acknowledged = true
        return reply
      }
      globalThis.fetch = async (path, options) => {
        trace.push(path)
        if (path === '/auth/session') return new Response(JSON.stringify({ csrf_token: 'fixture-csrf' }))
        const value = JSON.parse(options.body)
        if (path === '/api/node-backups/7/remote-backup-key') {
          assert.deepEqual(value, { device_uid: identity.device_uid })
          return new Response(JSON.stringify({ device_uid: identity.device_uid, key }))
        }
        if (path === '/api/node-backups/7/remote-backup-key-confirmation') {
          assert.deepEqual(value, { device_uid: identity.device_uid, key_sha256 })
          return new Response(JSON.stringify({ device_uid: identity.device_uid, state: 'confirmed' }))
        }
        if (path === '/api/logs/usb') {
          assert.equal(value.data.config_hash, config_hash)
          assert.equal(value.data.operation_id, receipt.operation_id)
          assert.equal(value.device_uid, receipt.device_uid)
          assert.equal(value.origin, receipt.origin)
          assert.equal('configuration' in value.data, false)
          stages.push(value.data.state)
          if (value.code === 'node.config.usb.confirmed' && !stages.includes('requested')) {
            return new Response(JSON.stringify({ detail: 'previous_stage_required' }), { status: 409 })
          }
          return new Response(JSON.stringify({ state: 'recorded' }))
        }
        assert.equal(path, '/api/node-backups/7/remote-backup-usb')
        assert.deepEqual(value, { device_uid: identity.device_uid, operation_id: receipt.operation_id, config_hash, configuration })
        return new Response(JSON.stringify(queued ? { state: 'queued', operation_id: receipt.operation_id } : { detail: 'unavailable' }),
          { status: queued ? 200 : 503 })
      }
      await session.recoverConfigurationResult(identity)
      assert.deepEqual(stages, ['requested', 'confirmed'])
      assert.equal(acknowledged, queued)
      assert.ok(trace.indexOf('/api/node-backups/7/remote-backup-key-confirmation') > trace.indexOf(`CFG.REMOTE.BACKUP.KEY ${key}`))
      const capture = trace.indexOf('/api/node-backups/7/remote-backup-usb')
      assert.ok(capture > trace.indexOf('/api/logs/usb'))
      if (queued) assert.ok(trace.indexOf(`CFG.REMOTE.BACKUP.ACK ${receipt.operation_id}`) > capture)
    }
  } finally { globalThis.fetch = original }
})

test('un rechazo correlacionado y la falta de respuesta quedan como resultados distintos', async () => {
  const identity = { device_uid: 'aaaaaaaaaaaa', schemas: '3.8', usb_config_status: 1 }
  const config = { schema_version: '3.8', node: { id: 7 } }
  const previous = globalThis.fetch, events = []
  globalThis.fetch = async (path, options) => {
    if (path === '/api/identidad/configurar') return new Response(JSON.stringify({ config: JSON.stringify(config) }))
    events.push(JSON.parse(options.body))
    return new Response(JSON.stringify({ state: 'recorded' }))
  }
  try {
    for (const explicit of [true, false]) {
      const session = new UsbConfig({})
      let operation
      session.hello = async () => identity
      session.prepare = async () => {}
      session.send = async line => { operation = line.split(' ').at(-1) }
      session.waitLine = async predicate => {
        if (!explicit) throw new Error('timeout')
        const reply = `CFG:ERR ${operation} invalid_configuration`
        assert.equal(predicate(reply), true)
        return reply
      }
      await assert.rejects(session.put(config, identity.device_uid, () => {}),
        explicit ? /rechazó la configuración/ : /No se pudo confirmar/)
      assert.equal(events.at(-1).code, 'node.config.usb.failed')
      assert.equal(events.at(-1).data.state, explicit ? 'failed' : 'unconfirmed')
      assert.equal(events.at(-1).data.reason_code, explicit ? 'invalid_configuration' : 'confirmation_unavailable')
      assert.equal(events.at(-1).data.operation_id, operation)
    }
  } finally { globalThis.fetch = previous }
})

test('por USB renumera el supernodo con el certificado actual y una sola operación', async () => {
  const session = new UsbConfig({})
  const uid = 'aaaaaaaaaaaa', deployment = '112233445566', fingerprint = 'b'.repeat(64)
  const config = { schema_version: '3.8', node: { id: 8, type: 'super_node' },
    transport: { mqtt: { host: 'broker.example.test', port: 8883 } } }
  const normalized = JSON.stringify({ ...config, node: { ...config.node, deployment_id: deployment } })
  const identity = { configured: true, node_id: 7, type: 'super_node', device_uid: uid,
    schemas: '3.8', usb_config_status: 1, mqtt_identity_version: 1,
    mqtt: { device_uid: uid, deployment_id: deployment, broker_host: 'broker.example.test',
      broker_port: 8883, fingerprint, expires_at: Date.now() / 1000 + 3600 } }
  const calls = [], sent = [], events = [], writes = []
  let reply = 0
  session.hello = async () => identity
  session.prepare = async () => calls.push('RAK')
  session.installMqtt = async () => assert.fail('El cambio de número debe conservar el certificado')
  session.send = async line => sent.push(line)
  session.writer = { write: async bytes => writes.push(bytes) }
  session.waitLine = async predicate => {
    const operation = sent[0].split(' ').at(-1)
    const line = ++reply === 1 ? `CFG:READY ${operation}` : `CFG:OK ${operation} saved`
    assert.equal(predicate(line), true)
    return line
  }
  const original = globalThis.fetch
  globalThis.fetch = async (path, options) => {
    const body = JSON.parse(options.body)
    calls.push({ path, body })
    if (path === '/api/identidad/configurar') return new Response(JSON.stringify({ config: normalized }))
    if (path === '/api/mqtt/devices/identity-checks') return new Response(JSON.stringify({ state: 'valid' }))
    assert.equal(path, '/api/logs/usb')
    events.push(body)
    return new Response(JSON.stringify({ state: 'recorded' }))
  }
  try {
    const check = await session.preflightConfiguration(config, identity)
    assert.equal((await session.put(config, uid, () => {}, undefined, undefined, check)).state, 'saved')
    assert.deepEqual(calls.slice(0, 4), [
      { path: '/api/identidad/configurar', body: { config: JSON.stringify(config), device_uid: uid, previous_origin: 7 } },
      'RAK',
      { path: '/api/mqtt/devices/identity-checks', body: { device_uid: uid, publisher_id: 7, fingerprint } },
      { path: '/api/identidad/configurar', body: { config: JSON.stringify(config), device_uid: uid, previous_origin: 7, operation_id: check.operationId } },
    ])
    assert.equal(new TextDecoder().decode(writes[0]), normalized)
    assert.deepEqual(events.map(event => event.data.state), ['requested', 'saved'])
    assert.ok(events.every(event => event.origin === 8 && event.data.operation_id === check.operationId))
    assert.deepEqual(sent, [`CFG.PUT ${writes[0].length} ${events[0].data.config_hash} ${check.operationId}`])
  } finally { globalThis.fetch = original }
})

test('por USB conserva el número del Atom cuando hay muestras pendientes o se pierde la identidad antes de escribir', async () => {
  const uid = 'aaaaaaaaaaaa', identity = { configured: true, node_id: 7, type: 'node',
    device_uid: uid, schemas: '3.8', usb_config_status: 1 }
  const config = { schema_version: '3.8', node: { id: 8, type: 'node' } }
  const original = globalThis.fetch
  for (const reason of ['renumbering_pending_samples', 'renumbering_identity_unverified', 'mqtt_address_assignment_unconfirmed']) {
    const session = new UsbConfig({}), events = [], sent = []
    let reserved = false
    session.hello = async () => reserved && reason === 'renumbering_identity_unverified' ? { ...identity, node_id: 9 } : identity
    session.prepare = async () => {}
    session.send = async line => sent.push(line)
    session.writer = { write: async () => assert.fail('No debe transmitir la configuración') }
    session.waitLine = async predicate => {
      const operation = sent[0].split(' ').at(-1)
      const line = `CFG:ERR ${operation} ${reason}`
      assert.equal(predicate(line), true)
      return line
    }
    globalThis.fetch = async (path, options) => {
      const body = JSON.parse(options.body)
      if (path === '/api/identidad/configurar') {
        reserved = Boolean(body.operation_id)
        if (reserved && reason === 'mqtt_address_assignment_unconfirmed') {
          return new Response(JSON.stringify({ detail: reason }), { status: 409 })
        }
        return new Response(JSON.stringify({ config: JSON.stringify(config) }))
      }
      events.push(body)
      return new Response(JSON.stringify({ state: 'recorded' }))
    }
    try {
      const messages = { renumbering_pending_samples: /muestras pendientes/,
        renumbering_identity_unverified: /Vuelve a identificar/, mqtt_address_assignment_unconfirmed: /permisos NB-IoT/ }
      await assert.rejects(session.put(config, uid, () => {}), messages[reason])
      assert.equal(sent.length, reason === 'renumbering_pending_samples' ? 1 : 0)
      if (reason === 'mqtt_address_assignment_unconfirmed') assert.equal(events.length, 0)
      else {
        assert.deepEqual(events.map(event => event.data.state), ['requested', 'failed'])
        assert.equal(events[0].data.operation_id, events[1].data.operation_id)
        assert.equal(events[1].data.reason_code, reason)
      }
    } finally { globalThis.fetch = original }
  }
})

test('el respaldo USB requiere la huella de la lectura actual y un comprobante confirmado', async () => {
  const session = new UsbConfig({})
  const reading = '{"node":{"id":7}}'
  const id = 'a'.repeat(12)
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(reading))
  let receipt = {
    device_uid: id, origin: 7, operation_id: '01'.repeat(16), config_hash: Buffer.from(bytes).toString('hex'),
    state: 'saved', reason: '',
  }
  session.send = async command => assert.equal(command, 'CFG.CONFIG.STATUS')
  session.waitLine = async () => 'CFG:CONFIG.STATUS ' + JSON.stringify(receipt)
  const identity = { device_uid: id, usb_config_status: 1 }
  assert.equal(await session.confirmedBackupReceipt(identity, reading), null)
  receipt = { ...receipt, state: 'confirmed' }
  assert.equal(await session.confirmedBackupReceipt({ ...identity, device_uid: 'b'.repeat(12) }, reading), null)
  assert.equal(await session.confirmedBackupReceipt(identity, reading + '\n'), null)
  assert.deepEqual(await session.confirmedBackupReceipt(identity, reading), { receipt, readback: reading })
})

test('el reemplazo retiene el perfil exacto y reutiliza su recibo después de reconectar', async () => {
  const operationId = 'c'.repeat(32), uid = 'a'.repeat(12)
  const identity = { device_uid: uid, schemas: '3.8', usb_replacement_status: 1 }
  const encoded = '{\r\n  "schema_version":"3.8", "node":{"id":7,"type":"node"}\r\n}'
  const bytes = new TextEncoder().encode(encoded)
  const hash = Buffer.from(await crypto.subtle.digest('SHA-256', bytes)).toString('hex')
  const session = new UsbConfig({})
  const sent = [], writes = [], events = []
  const status = () => 'CFG:REPLACEMENT.STATUS ' + JSON.stringify({
    origin: writes.length ? 7 : 0, device_uid: uid, operation_id: writes.length ? operationId : '',
    config_hash: writes.length ? hash : '', state: writes.length ? 'held' : 'none', boot_id: writes.length ? 12 : 11,
  })
  let last, requested = false
  session.hello = async () => identity
  session.prepare = async () => identity
  session.isOpen = () => true
  session.writer = { write: async chunk => writes.push(chunk) }
  session.send = async command => { last = command; sent.push(command) }
  session.waitLine = async predicate => {
    let reply
    if (last === 'CFG.REPLACEMENT.STATUS') reply = status()
    else if (last === 'CFG.REPLACEMENT.GET') reply = 'CFG:REPLACEMENT.DATA ' + Buffer.from(encoded).toString('base64')
    else reply = writes.length ? `CFG:OK ${operationId} held` : `CFG:READY ${operationId}`
    assert.equal(predicate(reply), true)
    return reply
  }
  const originalFetch = globalThis.fetch
  globalThis.fetch = async (path, options) => {
    assert.equal(path, '/api/logs/usb')
    const event = JSON.parse(options.body)
    assert.equal(requested, event.code !== 'node.config.usb.requested')
    events.push(event)
    return Response.json({})
  }
  try {
    const stored = await session.putHeldReplacement(encoded, operationId, uid, () => {}, () => { requested = true })
    assert.equal(stored.readback, encoded)
    assert.equal(stored.boot_id, 12)
    assert.deepEqual(sent.filter(command => command.startsWith('CFG.REPLACEMENT.PUT ')),
      [`CFG.REPLACEMENT.PUT ${bytes.length} ${hash} ${operationId}`])
    assert.deepEqual(writes, [bytes])
    assert.deepEqual(await session.putHeldReplacement(encoded, operationId, uid, () => {}, () => assert.fail()), stored)
    assert.equal(writes.length, 1)
    assert.deepEqual(events.map(event => event.code), ['node.config.usb.requested'])
  } finally { globalThis.fetch = originalFetch }
})

test('la lectura retenida comprueba el SHA y la sesión de arranque sin leer el perfil activo', async () => {
  const operation = '7'.repeat(32), uid = 'a'.repeat(12)
  const readback = '{"schema_version":"3.8","node":{"id":7,"name":"Medición"}}'
  const bytes = Buffer.from(readback)
  const digest = Buffer.from(await crypto.subtle.digest('SHA-256', bytes)).toString('hex')
  const session = new UsbConfig({})
  const commands = []
  let boot = 58, changeDuringRead = false
  session.send = async command => { commands.push(command) }
  session.waitLine = async predicate => {
    let response
    if (commands.at(-1) === 'CFG.REPLACEMENT.GET') {
      if (changeDuringRead) boot++
      response = 'CFG:REPLACEMENT.DATA ' + bytes.toString('base64')
    } else {
      response = 'CFG:REPLACEMENT.STATUS ' + JSON.stringify({
        origin: 7, device_uid: uid, operation_id: operation, config_hash: digest, state: 'held', boot_id: boot,
      })
    }
    assert.equal(predicate(response), true)
    return response
  }
  assert.deepEqual(await session.readHeldReplacement(operation, uid),
    { boot_id: boot, origin: 7, config_hash: digest, readback })
  assert.deepEqual(commands, ['CFG.REPLACEMENT.STATUS', 'CFG.REPLACEMENT.GET', 'CFG.REPLACEMENT.STATUS'])
  changeDuringRead = true
  assert.equal(await session.readHeldReplacement(operation, uid), null)
  await assert.rejects(session.readHeldReplacement(operation, 'b'.repeat(12)))
})

test('USB envía los bytes exactos del permiso solo al candidato retenido', async () => {
  const operation = '7'.repeat(32), uid = 'a'.repeat(12)
  const authority = Buffer.alloc(65, 17)
  authority[0] = 4
  const permit = Buffer.alloc(151, 23)
  const expected = Buffer.concat([authority, permit])
  const digest = Buffer.from(await crypto.subtle.digest('SHA-256', expected)).toString('hex')
  const session = new UsbConfig({})
  const commands = [], bytes = []
  session.send = async command => { commands.push(command) }
  session.writer = { write: async value => { bytes.push(Buffer.from(value)) } }
  const lines = [`CFG:REPLACEMENT.STATUS ${JSON.stringify({ device_uid: uid, operation_id: operation, state: 'held' })}`,
    'CFG:READY', 'CFG:REPLACEMENT.PERMIT.OK']
  session.waitLine = async predicate => {
    const reply = lines.shift()
    assert.equal(predicate(reply), true)
    return reply
  }
  await session.installReplacementPermit(operation, uid, authority.toString('hex'), permit.toString('base64'))
  assert.deepEqual(commands, ['CFG.REPLACEMENT.STATUS', `CFG.REPLACEMENT.PERMIT ${expected.length} ${digest}`])
  assert.deepEqual(bytes, [expected])
  lines.push(`CFG:REPLACEMENT.STATUS ${JSON.stringify({ device_uid: 'b'.repeat(12), operation_id: operation, state: 'held' })}`)
  await assert.rejects(session.installReplacementPermit(operation, uid, authority.toString('hex'), permit.toString('base64')))
  assert.equal(bytes.length, 1)
})

test('USB conserva el alcance del nodo y distingue los acuses MQTT de la activación', async () => {
  const operation = '7'.repeat(32), uid = 'a'.repeat(12), request = 'b'.repeat(32), tag = 'e'.repeat(16)
  const session = new UsbConfig({})
  const commands = [], bytes = []
  session.send = async command => { commands.push(command) }
  session.writer = { write: async value => { bytes.push(Buffer.from(value)) } }
  const status = `CFG:REPLACEMENT.STATUS ${JSON.stringify({ device_uid: uid, operation_id: operation, state: 'held' })}`
  const lines = [status, `CFG:REPLACEMENT.MQTT.CSR ${request} ${tag} cGVt`,
    'CFG:READY', 'CFG:REPLACEMENT.MQTT.ACK Zmlyc3Q=', 'CFG:READY', 'CFG:REPLACEMENT.MQTT.CUTOVER_ACK c2Vjb25k',
    'CFG:READY', 'CFG:REPLACEMENT.MQTT.COMMIT.OK']
  session.waitLine = async predicate => {
    const reply = lines.shift()
    assert.equal(predicate(reply), true)
    return reply
  }
  assert.deepEqual(await session.requestReplacementMqttIdentity(operation, uid), { request_id: request, catalog_tag: tag, csr: 'pem' })
  const offer = { authority: 'public', permit: 'permit', identity: { pem: 'certificate' } }
  const prepare = { ticket: 'prepare', cutover_challenge: 'challenge' }
  assert.equal(await session.proveReplacementMqtt('PROBE', offer), 'Zmlyc3Q=')
  assert.equal(await session.proveReplacementMqtt('PREPARE', prepare), 'c2Vjb25k')
  await session.applyReplacementMqtt('commit')
  for (const [index, [step, expected]] of [['PROBE', offer], ['PREPARE', prepare], ['COMMIT', { ticket: 'commit' }]].entries()) {
    const exact = Buffer.from(JSON.stringify(expected))
    const digest = Buffer.from(await crypto.subtle.digest('SHA-256', exact)).toString('hex')
    assert.equal(commands[index + 2], `CFG.REPLACEMENT.MQTT.${step} ${exact.length} ${digest}`)
    assert.deepEqual(bytes[index], exact)
  }
})
