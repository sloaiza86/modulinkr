import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  buildNodeExample,
  importNodeExample,
  createDevice,
  createOperation,
  operationConfig,
  deviceConfig,
  duplicateReadId,
  mergeConfirmedOperations,
} from "../src/review/settings-model.ts";
const catalog = JSON.parse(
  readFileSync(
    new URL("../src/review/admin-fields.es.json", import.meta.url),
    "utf8",
  ),
);

test("los ID de lectura son únicos en el catálogo completo del nodo", () => {
  const first = createDevice();
  const second = createDevice(2);
  first.operations = [createOperation("read")];
  second.operations = [createOperation("read")];
  assert.equal(duplicateReadId([first, second]), "temp");
  second.operations[0].values["operation-id"] = "temp_ext";
  assert.equal(duplicateReadId([first, second]), undefined);
  second.operations[0].kind = "write";
  second.operations[0].values["operation-id"] = "temp";
  assert.equal(duplicateReadId([first, second]), undefined);
});
const seed = () =>
  Object.fromEntries(
    Object.entries(catalog.fields).map(([key, s]) => [
      key,
      s.type === "checkbox" ? s.checked : s.value,
    ]),
  );

test("la descripción de escritura se conserva al importar, editar y exportar", () => {
  const ui = { description: "Selecciona la frecuencia del filtro.", kind: "select", options: [{ value: 0, label: "256 Hz" }, { value: 4, label: "20 Hz" }] };
  const original = { schema_version: "3.6", node: { id: 2, type: "super_node", name: "Supernodo" }, modbus: { devices: [{ name: "Sensor", slave_id: 80, reads: [], writes: [{ id: "band", name: "Filtro", function: "write_single_register", address: 31, count: 1, type: "uint16", scale: 1, ui }] }] } };
  const loaded = importNodeExample(original);
  loaded.devices[0].operations[0].values["operation-name"] = "Filtro editado";
  const result = buildNodeExample({ ...seed(), ...loaded.values }, loaded.devices, loaded.base);
  assert.deepEqual(result.modbus.devices[0].writes[0].ui, ui);
  assert.equal(result.modbus.devices[0].writes[0].name, "Filtro editado");
  const descriptionOnly = { ...original, modbus: { devices: [{ ...original.modbus.devices[0], writes: [{ ...original.modbus.devices[0].writes[0], ui: { description: "Ayuda sin personalización del editor." } }] }] } };
  const reloaded = importNodeExample(descriptionOnly);
  assert.deepEqual(buildNodeExample({ ...seed(), ...reloaded.values }, reloaded.devices, reloaded.base).modbus.devices[0].writes[0].ui, descriptionOnly.modbus.devices[0].writes[0].ui);
});

test("el borrador conserva identidad física y metadatos al importar, editar y exportar", () => {
  const original = {
    schema_version: "3.3",
    node: {
      id: 7,
      type: "node",
      name: "Sensor ambiental",
      deployment_id: "00000000-0000-4000-8000-000000000007",
      device_uid: "aabbccdd",
    },
    transport: {
      lora: {
        region: "EU868",
        frequency_hz: 869525000,
        sf: 7,
        bw_khz: 125,
        tx_power_dbm: 14,
        network_id: 1,
        send_interval_ms: 5000,
        ack_enabled: true,
        ack_timeout_ms: 3000,
        max_retries: 2,
      },
      mesh: { relay_enabled: true },
    },
    modbus: {
      baudrate: 9600,
      parity: "N",
      stopbits: 1,
      devices: [
        {
          name: "Sonda",
          custom_metadata: "conservar",
          addressing: { default_slave_id: 1, desired_slave_id: 1 },
          reads: [
            {
              id: "raw",
              name: "Valor bruto",
              function: "read_holding_registers",
              address: 4,
              type: "uint16",
            },
          ],
        },
      ],
    },
  };
  const loaded = importNodeExample(original);
  const result = buildNodeExample(
    { ...seed(), ...loaded.values, "f-name": "Nombre editado" },
    loaded.devices,
    loaded.base,
  );
  assert.equal(result.node.name, "Nombre editado");
  assert.equal(result.node.device_uid, original.node.device_uid);
  assert.equal(result.node.deployment_id, original.node.deployment_id);
  assert.equal(result.modbus.devices[0].custom_metadata, "conservar");
  assert.equal(result.modbus.devices[0].reads[0].scale, 1);
  assert.equal(result.modbus.devices[0].reads[0].unit, undefined);
  assert.equal(result.modbus.devices[0].reads[0].byte_order, undefined);
  assert.equal(original.node.name, "Sensor ambiental");
});

test("las cuatro familias de lectura y las escrituras no inventan conversión en bits", () => {
  for (const family of [
    "read_discrete_inputs",
    "read_coils",
    "read_input_registers",
    "read_holding_registers",
  ]) {
    const row = createOperation("read");
    row.family = family;
    const result = operationConfig(row);
    assert.equal(result.function, family);
    assert.equal(
      "type" in result,
      !["read_discrete_inputs", "read_coils"].includes(family),
    );
  }
  const coil = createOperation("write");
  coil.family = "coils";
  coil.values["operation-function"] = "write_multiple_coils";
  coil.values["operation-count"] = "3";
  const result = operationConfig(coil);
  assert.equal(result.function, "write_multiple_coils");
  assert.equal(result.count, 3);
  assert.equal("scale" in result, false);
});

test("el orden de bytes se emite para valores de 32 bits y se retira para registros simples", () => {
  const row = createOperation("read");
  row.values["operation-type"] = "float32";
  row.values["operation-count"] = "2";
  assert.equal(operationConfig(row).byte_order, "ABCD");
  row.values["operation-type"] = "int16";
  row.raw = { byte_order: "DCBA" };
  assert.equal(operationConfig(row).byte_order, undefined);
});

test("retirar una unidad o un cambio de dirección elimina el valor importado anterior", () => {
  const row = createOperation("read");
  row.raw = { unit: "°C" };
  row.values["operation-unit"] = "";
  assert.equal(operationConfig(row).unit, undefined);
  const device = createDevice();
  device.raw = {
    addressing: {
      default_slave_id: 1,
      desired_slave_id: 2,
      change_function: "write_single_register",
      change_address: 12,
    },
  };
  assert.equal(deviceConfig(device).slave_id, 1);
  assert.equal(deviceConfig(device).addressing, undefined);
  assert.equal(device.raw.addressing.change_address, 12);
});

test("se conservan opciones y lecturas de resultado sin conservar límites que se han retirado", () => {
  const d = createDevice();
  const row = createOperation("write");
  row.values = {
    ...row.values,
    "operation-custom": true,
    "operation-kind": "select",
    "operation-confirm": "yes",
    "operation-min": "-5",
    "operation-max": "5",
  };
  row.options = [
    { label: "Frío", value: -2 },
    { label: "Neutro", value: 0 },
  ];
  row.readIds = ["temp"];
  d.operations = [row];
  const loaded = importNodeExample(buildNodeExample(seed(), [d]));
  const restored = loaded.devices[0].operations[0];
  assert.deepEqual(restored.options, row.options);
  assert.deepEqual(restored.readIds, ["temp"]);
  restored.values["operation-min"] = "";
  restored.values["operation-confirm"] = "auto";
  const exported = operationConfig(restored);
  assert.equal(exported.ui.min, undefined);
  assert.equal(exported.ui.confirm, undefined);
});

test("cambiar supernodo a nodo retira únicamente la configuración celular y la clase no habilitada", () => {
  const values = {
    ...seed(),
    "f-type": "super_node",
    "f-apn": "APN de ejemplo",
    "f-mbroker": "broker.example",
    "f-class-enabled": true,
    "f-class": "C",
  };
  const original = buildNodeExample(values, [createDevice()]);
  assert.equal(original.transport.nbiot.apn, "APN de ejemplo");
  assert.equal(original.transport.nbiot.mqtt_broker, undefined);
  assert.equal(original.transport.mqtt.host, "broker.example");
  assert.equal(importNodeExample(original).values["f-mbroker"], "broker.example");
  assert.equal(original.node.class, "C");
  const node = buildNodeExample(
    { ...values, "f-type": "node", "f-class-enabled": false },
    [createDevice()],
    original,
  );
  assert.equal(node.transport.nbiot, undefined);
  assert.equal(node.transport.mqtt, undefined);
  assert.equal(node.node.class, undefined);
  assert.equal(node.transport.lora.frequency_hz, 869525000);
});

test("la importación no acepta un objeto arbitrario como configuración de nodo", () => {
  for (const input of [
    null,
    [],
    { node: { name: "incompleto" } },
    {
      schema_version: "3.3",
      node: { name: "nodo" },
      modbus: { devices: null },
    },
  ])
    assert.throws(() => importNodeExample(input));
});

test("la propuesta confirmada conserva las otras operaciones, su orden y su presentación", () => {
  const first = createOperation("read"),
    other = createOperation("read"),
    write = createOperation("write");
  other.values["operation-id"] = "hum";
  write.values["operation-custom"] = true;
  write.values["operation-kind"] = "select";
  write.options = [{ label: "Normal", value: 0 }];
  const proposal = createOperation("read");
  proposal.values["operation-address"] = "10";
  const result = mergeConfirmedOperations([first, other, write], [proposal]);
  assert.equal(result.length, 3);
  assert.equal(result[0].key, first.key);
  assert.equal(result[0].values["operation-address"], "10");
  assert.equal(result[1], other);
  assert.equal(result[2], write);
  assert.deepEqual(result[2].options, [{ label: "Normal", value: 0 }]);
});
