/* Simulación del emisor USB para revisar progreso sin escribir hardware. */
export class Transport {
  constructor(port) { this.port = port; }
  async disconnect() {}
}
export class ESPLoader {
  constructor() { this.chip = { CHIP_NAME: 'ESP32' }; }
  async main() {}
  async writeFlash({ fileArray, reportProgress }) {
    for (let index=0; index<fileArray.length; index++) {
      const total=fileArray[index].data.length;
      for (let step=1; step<=4; step++) {
        reportProgress(index,Math.floor(total*step/4),total);
        await new Promise(resolve=>setTimeout(resolve,250));
      }
    }
  }
  async hardReset() {
    globalThis.__modulinkrTestUsbIdentity.version = globalThis.__modulinkrTestUsbScenario === 'gui-final-updates'
      ? '0.0.145+fixture' : '0.0.91+fixture';
    globalThis.__modulinkrTestUsbBooting = true;
  }
}
