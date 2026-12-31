/* Dispositivos serie de prueba sin acceso a puertos físicos. */
(() => {
  const scenario = globalThis.__modulinkrTestUsbScenario;
  const version = scenario === 'gui-final-updates' ? '0.0.144+fixture'
    : scenario === 'firmware-usb' || scenario?.startsWith('firmware-rak-') ? '0.0.90+fixture' : '0.0.91+fixture';
  const rakReports = {
    'firmware-rak-update-required': { version: 'RUI_4.0.6_RAK3172-E', state: 'update_required', approved: false, recoverable: false },
    'firmware-rak-unknown': { version: '', state: 'unknown', approved: false, recoverable: false },
    'firmware-rak-recoverable': { version: '', state: 'unknown', approved: false, recoverable: true },
  };
  const rakReport = rakReports[scenario] ?? { version: 'RUI_4.3.0_RAK3172-E', state: 'approved', approved: true, recoverable: false };
  const trace = [];
  const encoder = new TextEncoder();
  const decoder = new TextDecoder();
  const diagnosticEvents = [
    ['INFO', 'node.lora', 'telemetry.sent', 'status=ok'],
    ['DEBUG', 'node.modbus', 'sample.read', 'function=04 status=ok'],
    ['INFO', 'node.outbox', 'sample.confirmed', 'pending=0'],
    ['WARN', 'node.lora', 'ack.delayed', 'wait_ms=850'],
    ['ERROR', 'node.modbus', 'sample.failed', 'status=timeout'],
    ['INFO', 'node.modbus', 'sample.read', 'function=03 status=ok'],
  ];
  const configured = (device_uid, node_id, name, type) => ({
    fw: 'ModuLinkr/nodo', version, device_uid, node_id, name, type, schemas: '3.8',
    configured: true, usb_config_status: 1, rak_maintenance: 1,
    rak: { ...rakReport },
  });

  class TestPort extends EventTarget {
    constructor(identity) {
      super();
      this.fixtureId = identity.node_id;
      this.identity = identity;
      this.connected = true;
      this.readable = null;
      this.writable = null;
    }
    getInfo() { return { usbVendorId: 0x10c4, usbProductId: 0xea60 }; }
    record(event, details = {}) { trace.push({ event, port: this.fixtureId, ...details }); }
    async open() {
      if (!this.connected) throw new DOMException('Puerto desconectado', 'NetworkError');
      if (this.readable) throw new DOMException('Puerto ocupado', 'InvalidStateError');
      this.record('open');
      globalThis.__modulinkrTestUsbIdentity = this.identity;
      this.pending = null;
      this.readable = new ReadableStream({
        start: controller => { this.controller = controller; },
        cancel: () => { this.stopDiagnostic(); this.controller = null; },
      });
      this.writable = new WritableStream({ write: bytes => this.receive(bytes) });
      if (globalThis.__modulinkrTestUsbReview && new URL(location.href).searchParams.get('section') === 'diagnostic') {
        let index = 0;
        const nextLine = () => {
          const [level, component, event, detail] = diagnosticEvents[index % diagnosticEvents.length];
          const stamp = (120 + index).toFixed(3).padStart(13, '0');
          return `up=${stamp}s ${level} ${component} event=${event} origin=${this.fixtureId} seq=${++index} ${detail}`;
        };
        this.send(Array.from({ length: 60 }, nextLine).join('\n'));
        this.diagnosticTimer = setInterval(() => this.send(nextLine()), 1000);
      }
    }
    stopDiagnostic() {
      clearInterval(this.diagnosticTimer);
      this.diagnosticTimer = null;
    }
    async close() {
      this.record('close');
      this.stopDiagnostic();
      this.controller?.close();
      this.controller = null;
      this.readable = null;
      this.writable = null;
    }
    async setSignals() {}
    send(text, delay = 0) {
      const controller = this.controller;
      const reply = () => {
        if (controller && controller === this.controller) controller.enqueue(encoder.encode(text + '\n'));
      };
      if (delay) setTimeout(reply, delay);
      else reply();
    }
    receive(bytes) {
      if (!this.connected) throw new DOMException('Puerto desconectado', 'NetworkError');
      if (this.pending) {
        const pending = this.pending;
        pending.bytes.push(...bytes);
        if (pending.bytes.length >= pending.length) {
          this.pending = null;
          const config = JSON.parse(decoder.decode(Uint8Array.from(pending.bytes)));
          this.receipt = {
            device_uid: this.identity.device_uid, origin: config.node.id, operation_id: pending.operation,
            config_hash: pending.hash, state: 'confirmed', reason: '',
          };
          this.send(pending.operation ? `CFG:OK ${pending.operation} saved` : 'CFG:OK saved', 1500);
        }
        return;
      }
      const [command, length, hash, operation] = decoder.decode(bytes).trim().split(' ');
      if (!/^CFG\.[A-Z.]+$/.test(command)) return;
      this.record('cfg', { command });
      if (command === 'CFG.HELLO') {
        const booting = globalThis.__modulinkrTestUsbBooting;
        globalThis.__modulinkrTestUsbBooting = false;
        this.send('CFG:HELLO ' + JSON.stringify(this.identity), booting ? 1500 : 0);
      } else if (command === 'CFG.GET') {
        const config = globalThis.__modulinkrTestNodeConfigs?.[this.fixtureId] ?? {
          schema_version: '3.8', node: { id: this.identity.node_id, type: this.identity.type, name: this.identity.name },
          transport: { lora: { region: 'EU868', frequency_hz: 869525000, network_id: 1, sf: 7, bw_khz: 125, max_ttl: 4,
            tx_power_dbm: 14, send_interval_ms: 5000, ack_enabled: true, ack_timeout_ms: 2000, max_retries: 3 },
          mesh: { relay_enabled: false } },
          modbus: { baudrate: 9600, parity: 'N', stopbits: 1, devices: [] },
        };
        this.send('CFG:DATA ' + btoa(String.fromCharCode(...encoder.encode(JSON.stringify(config)))), 1500);
      } else if (command === 'CFG.RAK.INFO') {
        if (scenario === 'firmware-rak-error') this.send('CFG:ERR RAK diagnostic unavailable');
        else this.send('CFG:RAK ' + JSON.stringify({ phase: 'checked', ...this.identity.rak }));
      } else if (command === 'CFG.PUT') {
        this.pending = { length: Number(length), hash, operation, bytes: [] };
        this.send(operation ? `CFG:READY ${operation}` : 'CFG:READY');
      } else if (command === 'CFG.CONFIG.STATUS') {
        this.send('CFG:CONFIG.STATUS ' + JSON.stringify(this.receipt ?? {}));
      }
    }
  }

  const ports = [
    new TestPort(configured(globalThis.__modulinkrTestNodeIds?.[7] ?? 'aaaaaaaaaaaa', 7, 'Sensor del laboratorio', 'node')),
    new TestPort(configured(globalThis.__modulinkrTestNodeIds?.[23] ?? 'bbbbbbbbbbbb', 23, 'Supernodo acelerómetro', 'super_node')),
  ];
  globalThis.__modulinkrTestUsbIdentity = ports[0].identity;
  const granted = new Set(scenario === 'usb-permission' ? [] : ports);
  let nextChoice;

  class TestSerial extends EventTarget {
    async getPorts() {
      const available = ports.filter(port => port.connected && granted.has(port));
      trace.push({ event: 'list', ports: available.map(port => port.fixtureId) });
      return available;
    }
    async requestPort() {
      if (new URL(location.href).searchParams.get('section') === 'radio') {
        throw new Error('browser_usb_forbidden_in_radio_fixture');
      }
      const choice = nextChoice;
      nextChoice = undefined;
      const selected = choice === undefined
        ? ports.find(port => port.connected && !granted.has(port)) ?? ports.find(port => port.connected)
        : choice;
      trace.push({ event: 'request', port: selected?.fixtureId ?? null });
      if (!selected?.connected) throw new DOMException('No se seleccionó ningún puerto', 'NotFoundError');
      granted.add(selected);
      return selected;
    }
    notify(event, port) {
      const change = new Event(event);
      Object.defineProperty(change, 'target', { value: port });
      this.dispatchEvent(change);
    }
  }

  const serial = new TestSerial();
  const findPort = number => {
    const port = ports.find(candidate => candidate.fixtureId === number);
    if (!port) throw new RangeError('Puerto de prueba inexistente');
    return port;
  };
  globalThis.__modulinkrTestUsb = {
    trace,
    clearTrace() { trace.length = 0; },
    chooseNext(number) { nextChoice = findPort(number); },
    cancelNext() { nextChoice = null; },
    disconnect(number) {
      const port = findPort(number);
      if (!port.connected) return;
      port.connected = false;
      port.record('disconnect');
      port.stopDiagnostic();
      port.controller?.error(new DOMException('Puerto desconectado', 'NetworkError'));
      port.controller = null;
      port.readable = null;
      port.writable = null;
      serial.notify('disconnect', port);
    },
    reconnect(number) {
      const port = findPort(number);
      if (port.connected) return;
      port.connected = true;
      port.record('connect');
      if (granted.has(port)) serial.notify('connect', port);
    },
  };
  Object.defineProperty(navigator, 'serial', { configurable: true, value: serial });
})();
