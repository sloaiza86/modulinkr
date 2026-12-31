import test from 'node:test'
import assert from 'node:assert/strict'
import { AtomUsbPorts } from '../src/lib/atom-usb-ports.ts'

function port() {
  return {
    getInfo: () => ({ usbVendorId: 0x10c4, usbProductId: 0xea60 }),
    forget: () => assert.fail('El selector no debe revocar permisos del navegador'),
  }
}

function serial(ports, requestPort = () => assert.fail('No debe abrir el selector nativo')) {
  return Object.assign(new EventTarget(), { getPorts: async () => ports, requestPort })
}

const atom1 = { device_uid: 'aabbccddee01', node_id: 1, name: 'Atom 1', fw: 'ModuLinkr/nodo', version: '0.0.117' }
const atom2 = { ...atom1, device_uid: 'aabbccddee02', node_id: 2, name: 'Atom 2' }

test('enumerar conserva el orden de los puertos autorizados sin abrirlos ni solicitar permisos', async () => {
  const first = port(), second = port()
  const chooser = new AtomUsbPorts(serial([second, first]), () => assert.fail('No debe abrir puertos al enumerar'))

  const ports = await chooser.list()

  assert.equal(ports.length, 2)
  assert.equal(ports[0], second)
  assert.equal(ports[1], first)
  assert.deepEqual(first.getInfo(), second.getInfo())
})

test('autorizar llama al selector nativo antes de ceder el gesto y no abre el puerto', async () => {
  const selected = port()
  let requests = 0
  let grant
  const chooser = new AtomUsbPorts(serial([], () => {
    requests += 1
    return new Promise(resolve => { grant = resolve })
  }), () => assert.fail('El permiso no debe abrir el puerto'))

  const pending = chooser.authorize()

  assert.equal(requests, 1)
  grant(selected)
  assert.equal(await pending, selected)
})

test('cancelar el selector nativo conserva los puertos previamente autorizados', async () => {
  const available = port()
  const cancelled = new DOMException('No se seleccionó un puerto', 'NotFoundError')
  const chooser = new AtomUsbPorts(serial([available], async () => { throw cancelled }),
    () => assert.fail('La cancelación no debe abrir un puerto'))

  await assert.rejects(chooser.authorize(), error => error === cancelled)
  assert.equal((await chooser.list())[0], available)
})

test('identificar abre solo el puerto elegido y distingue adaptadores USB idénticos', async () => {
  const first = port(), second = port()
  const opened = []
  const sessions = new Map([[first, atom1], [second, atom2]].map(([selected, identity]) => [
    selected,
    {
      port: selected,
      hello: async () => identity,
      isOpen: () => true,
      close: async () => assert.fail('La sesión queda abierta para la operación que eligió el puerto'),
    },
  ]))
  const chooser = new AtomUsbPorts(serial([first, second]), async selected => {
    opened.push(selected)
    return sessions.get(selected)
  })

  const result = await chooser.identify(second)

  assert.deepEqual(opened, [second])
  assert.equal(result.session, sessions.get(second))
  assert.deepEqual(result.identity, atom2)
  assert.deepEqual(chooser.known(second), atom2)
  assert.equal(chooser.known(first), undefined)
  assert.deepEqual((await chooser.identify(first)).identity, atom1)
  assert.deepEqual(chooser.known(second), atom2)
})

test('una identidad ausente o inválida borra el UID anterior del puerto', async () => {
  const selected = port()
  let reply = atom1
  const session = {
    port: selected,
    hello: async () => reply,
    isOpen: () => true,
    close: async () => assert.fail('Un puerto abierto sin identidad sigue disponible para preparar el equipo'),
  }
  const chooser = new AtomUsbPorts(serial([selected]), async () => session)

  for (const invalid of [{}, { device_uid: 'incorrecto' }, { device_uid: '000000000000' }]) {
    reply = atom1
    await chooser.identify(selected)
    assert.deepEqual(chooser.known(selected), atom1)

    reply = invalid
    assert.deepEqual(await chooser.identify(selected), { session, identity: null })
    assert.equal(chooser.known(selected), undefined)
  }
  assert.equal((await chooser.list())[0], selected)
})

test('una espera agotada con el puerto abierto conserva la sesión para la primera instalación', async () => {
  const selected = port()
  let timedOut = false
  const session = {
    port: selected,
    hello: async () => {
      if (timedOut) throw new Error('El nodo no respondió a CFG.HELLO')
      return atom1
    },
    isOpen: () => true,
    close: async () => assert.fail('La sesión abierta debe conservarse'),
  }
  const chooser = new AtomUsbPorts(serial([selected]), async () => session)
  await chooser.identify(selected)

  timedOut = true

  assert.deepEqual(await chooser.identify(selected), { session, identity: null })
  assert.equal(chooser.known(selected), undefined)
})

test('la desconexión durante la identificación invalida el UID y rechaza con el error original', async () => {
  const selected = port()
  const disconnected = new Error('Se perdió la conexión USB')
  let connected = true
  let closes = 0
  const chooser = new AtomUsbPorts(serial([selected]), async () => ({
    port: selected,
    hello: async () => {
      if (!connected) throw disconnected
      return atom1
    },
    isOpen: () => connected,
    close: async () => {
      closes += 1
      throw new Error('No se pudo liberar el puerto desconectado')
    },
  }))
  await chooser.identify(selected)

  connected = false

  await assert.rejects(chooser.identify(selected), error => error === disconnected)
  assert.equal(closes, 1)
  assert.equal(chooser.known(selected), undefined)
})

test('un HELLO válido no confirma una sesión que ya se desconectó', async () => {
  const selected = port()
  let disconnectAfterReply = false
  let closed = 0
  const chooser = new AtomUsbPorts(serial([selected]), async () => {
    let open = true
    return {
      port: selected,
      hello: async () => {
        if (disconnectAfterReply) open = false
        return atom1
      },
      isOpen: () => open,
      close: async () => { closed += 1 },
    }
  })
  await chooser.identify(selected)
  assert.deepEqual(chooser.known(selected), atom1)

  disconnectAfterReply = true

  await assert.rejects(chooser.identify(selected))
  assert.equal(closed, 1)
  assert.equal(chooser.known(selected), undefined)
})

test('cancelar la identificación impide abrir un puerto o reutilizar una respuesta tardía', async () => {
  const selected = port()
  const alreadyCancelled = new AbortController()
  const cancelledDuringRead = new AbortController()
  const reason = new DOMException('Se canceló la identificación USB', 'AbortError')
  let opened = 0, closed = 0
  const chooser = new AtomUsbPorts(serial([selected]), async () => {
    opened += 1
    return {
      port: selected,
      hello: async signal => {
        assert.equal(signal, cancelledDuringRead.signal)
        cancelledDuringRead.abort(reason)
        return atom1
      },
      isOpen: () => true,
      close: async () => { closed += 1 },
    }
  })

  alreadyCancelled.abort(reason)
  await assert.rejects(chooser.identify(selected, alreadyCancelled.signal), error => error === reason)
  assert.equal(opened, 0)

  await assert.rejects(chooser.identify(selected, cancelledDuringRead.signal), error => error === reason)
  assert.equal(opened, 1)
  assert.equal(closed, 1)
  assert.equal(chooser.known(selected), undefined)
})

test('olvidar una identidad limpia solo la memoria de ese puerto', async () => {
  const first = port(), second = port()
  const chooser = new AtomUsbPorts(serial([first, second]), async selected => ({
    port: selected,
    hello: async () => selected === first ? atom1 : atom2,
    isOpen: () => true,
    close: async () => {},
  }))
  await chooser.identify(first)
  await chooser.identify(second)

  chooser.forgetIdentity(first)

  assert.equal(chooser.known(first), undefined)
  assert.deepEqual(chooser.known(second), atom2)
  const available = await chooser.list()
  assert.equal(available[0], first)
  assert.equal(available[1], second)
})
