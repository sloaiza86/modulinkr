import { operationUuid } from '../lib/operation-uuid.ts'
import { nodeConfigurationSchema, normalizeNodeConfiguration } from "../lib/node-configuration.ts";
import { applyLocationValues, locationValues } from '../lib/node-location.ts';
import copy from "./admin-copy.catalog.ts";
import type { Values } from "./admin-primitives";

export type Operation = {
  key: string;
  kind: "read" | "write";
  family: string;
  values: Values;
  options: { label: string; value: number }[];
  readIds: string[];
  documentedDescription?: string;
  raw?: Record<string, unknown>;
};
export type Device = {
  key: string;
  values: Values;
  operations: Operation[];
  raw?: Record<string, unknown>;
};

export function duplicateReadId(devices: Device[]): string | undefined {
  const seen = new Set<string>();
  for (const device of devices) {
    for (const operation of device.operations) {
      if (operation.kind !== "read") continue;
      const id = String(operation.values["operation-id"]);
      if (seen.has(id)) return id;
      seen.add(id);
    }
  }
}

const paths: Record<string, string> = {
  "f-id": "node.id",
  "f-type": "node.type",
  "f-name": "node.name",
  "f-desc": "node.description",
  "f-class": "node.class",
  "f-region": "transport.lora.region",
  "f-freq": "transport.lora.frequency_hz",
  "f-sf": "transport.lora.sf",
  "f-bw": "transport.lora.bw_khz",
  "f-txpow": "transport.lora.tx_power_dbm",
  "f-netid": "transport.lora.network_id",
  "f-interval": "transport.lora.send_interval_ms",
  "f-ack": "transport.lora.ack_enabled",
  "f-acktimeout": "transport.lora.ack_timeout_ms",
  "f-retries": "transport.lora.max_retries",
  "f-sec": "transport.lora.security.enabled",
  "f-seckey": "transport.lora.security.key",
  "f-relay": "transport.mesh.relay_enabled",
  "f-ttl": "transport.lora.max_ttl",
  "f-beacon": "transport.mesh.beacon_timeout_ms",
  "f-minrssi": "transport.mesh.parent_min_rssi",
  "f-hyst": "transport.mesh.parent_hysteresis_db",
  "f-missed": "transport.mesh.parent_missed_frames",
  "f-snwait": "transport.mesh.sn_offer_wait_ms",
  "f-gatewaywait": "transport.mesh.gateway_wait_ms",
  "f-apn": "transport.nbiot.apn",
  "f-apnuser": "transport.nbiot.apn_user",
  "f-apnpass": "transport.nbiot.apn_pass",
  "f-mbroker": "transport.mqtt.host",
  "f-mport": "transport.mqtt.port",
  "f-mtls": "transport.mqtt.tls",
  "f-mdebug": "transport.nbiot.debug",
  "f-nbrelay": "transport.nbiot.relay_enabled",
  "f-relayqueue": "transport.nbiot.relay_queue_max",
  "f-baud": "modbus.baudrate",
  "f-parity": "modbus.parity",
  "f-stopbits": "modbus.stopbits",
  "f-mbdebug": "modbus.debug",
};
const textual = new Set([
  "f-type",
  "f-name",
  "f-desc",
  "f-class",
  "f-region",
  "f-seckey",
  "f-apn",
  "f-apnuser",
  "f-apnpass",
  "f-mbroker",
  "f-parity",
  "f-mbdebug",
]);
function object(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}
function read(root: unknown, path: string): unknown {
  return path
    .split(".")
    .reduce<unknown>((value, key) => object(value)[key], root);
}
function put(root: Record<string, unknown>, path: string, value: unknown) {
  const parts = path.split(".");
  let at = root;
  parts.slice(0, -1).forEach((key) => {
    at[key] = object(at[key]);
    at = at[key] as Record<string, unknown>;
  });
  at[parts.at(-1)!] = value;
}
export function createDevice(index = 1): Device {
  return {
    key: operationUuid(),
    values: {
      "device-name": index === 1 ? copy.previewData.environmentalSensor : copy.operationDefaults.device.replace("{index}", String(index)),
      "device-description": "",
      "device-address": String(index),
      "device-read-mode": "grouped",
      "device-pause": "250",
    },
    operations: [],
  };
}
export function createOperation(kind: "read" | "write"): Operation {
  return {
    key: operationUuid(),
    kind,
    family: kind === "read" ? "read_input_registers" : "holding_registers",
    values: {
      "operation-id": kind === "read" ? "temp" : "cor_temp",
      "operation-name":
        copy.operationDefaults[kind],
      "operation-address": "0",
      "operation-count": "1",
      "operation-type": "int16",
      "operation-unit": "°C",
      "operation-order": "ABCD",
      "operation-scale": "0.1",
      "operation-offset": "0",
      "operation-function": "write_single_register",
      "operation-kind": "auto",
      "operation-location": "auto",
      "operation-confirm": "auto",
      "operation-min": "",
      "operation-max": "",
      "operation-step": "",
      "operation-value": "",
      "coil-labels": "",
      "result-read": "",
    },
    options: [],
    readIds: [],
  };
}
export function mergeConfirmedOperations(
  existing: Operation[],
  proposals: Operation[],
): Operation[] {
  const confirmed = new Set([
    "operation-id",
    "operation-name",
    "operation-address",
    "operation-count",
    "operation-type",
    "operation-unit",
    "operation-order",
    "operation-scale",
    "operation-offset",
    "operation-function",
  ]);
  const same = (a: Operation, b: Operation) =>
    a.kind === b.kind && a.values["operation-id"] === b.values["operation-id"];
  return existing
    .map((operation) => {
      const proposal = proposals.find((candidate) =>
        same(operation, candidate),
      );
      return proposal
        ? {
            ...operation,
            family: proposal.family,
            values: {
              ...operation.values,
              ...Object.fromEntries(
                Object.entries(proposal.values).filter(([key]) =>
                  confirmed.has(key),
                ),
              ),
            },
          }
        : operation;
    })
    .concat(
      proposals.filter(
        (proposal) => !existing.some((operation) => same(operation, proposal)),
      ),
    );
}
export function operationConfig(op: Operation) {
  const v = op.values;
  const bits = ["read_coils", "read_discrete_inputs", "coils"].includes(
    op.family,
  );
  const result: Record<string, unknown> = {
    ...op.raw,
    id: String(v["operation-id"]),
    name: String(v["operation-name"]),
    function: op.kind === "read" ? op.family : v["operation-function"],
    address: Number(v["operation-address"]),
    count: Number(v["operation-count"] || 1),
  };
  if (v["operation-unit"]) result.unit = v["operation-unit"];
  else delete result.unit;
  if (!bits) {
    result.type = v["operation-type"];
    if (["uint32", "int32", "float32"].includes(String(v["operation-type"]))) {
      result.byte_order = v["operation-order"];
    } else delete result.byte_order;
    result.scale = Number(v["operation-scale"] || 1);
    result.offset = Number(v["operation-offset"] || 0);
  } else {
    delete result.type;
    delete result.byte_order;
    const scale = Number(v["operation-scale"] || 1);
    const offset = Number(v["operation-offset"] || 0);
    if (op.kind === "read" && (scale !== 1 || offset !== 0)) {
      result.scale = scale;
      result.offset = offset;
    } else {
      delete result.scale;
      delete result.offset;
    }
  }
  if (op.kind === "write" && v["operation-custom"]) {
    const ui: Record<string, unknown> = { ...object(op.raw?.ui) };
    for (const key of [
      "kind",
      "advanced",
      "confirm",
      "min",
      "max",
      "step",
      "value",
      "options",
      "labels",
      "read_ids",
    ])
      delete ui[key];
    if (v["operation-kind"] !== "auto") ui.kind = v["operation-kind"];
    if (typeof v["operation-description"] === "string") {
      if (v["operation-description"].trim()) ui.description = v["operation-description"];
      else delete ui.description;
    }
    if (v["operation-location"] !== "auto")
      ui.advanced = v["operation-location"] === "advanced";
    if (v["operation-confirm"] !== "auto")
      ui.confirm = v["operation-confirm"] === "yes";
    for (const key of ["min", "max", "step", "value"]) {
      if (v[`operation-${key}`] !== "" && v[`operation-${key}`] !== undefined)
        ui[key] = Number(v[`operation-${key}`]);
    }
    if (v["operation-kind"] === "select") ui.options = op.options;
    if (v["coil-labels"]) ui.labels = String(v["coil-labels"]).split("\n");
    if (op.readIds.length) ui.read_ids = op.readIds;
    result.ui = ui;
  } else delete result.ui;
  return result;
}
export function deviceConfig(device: Device) {
  const v = device.values;
  const raw = { ...device.raw };
  delete raw.addressing;
  return {
    ...raw,
    name: String(v["device-name"]),
    description: String(v["device-description"] ?? ""),
    slave_id: Number(v["device-address"]),
    read_mode: v["device-read-mode"],
    inter_read_ms: Number(v["device-pause"]),
    reads: device.operations
      .filter((o) => o.kind === "read")
      .map(operationConfig),
    writes: device.operations
      .filter((o) => o.kind === "write")
      .map(operationConfig),
  };
}
export function buildNodeExample(
  values: Values,
  devices: Device[],
  base: Record<string, unknown> = {},
) {
  const result = normalizeNodeConfiguration(base);
  result.schema_version = nodeConfigurationSchema;
  for (const [key, path] of Object.entries(paths)) {
    if (key === "f-class" && !values["f-class-enabled"]) continue;
    if (
      (path.startsWith("transport.nbiot.") || path.startsWith("transport.mqtt.")) &&
      values["f-type"] !== "super_node"
    )
      continue;
    const value = values[key];
    if (value !== undefined)
      put(
        result,
        path,
        typeof value === "boolean" || textual.has(key) ? value : Number(value),
      );
  }
  delete object(read(result, "transport.mesh")).max_ttl;
  if (!values["f-class-enabled"]) delete object(result.node).class;
  if (values["f-type"] !== "super_node") { delete object(result.transport).nbiot; delete object(result.transport).mqtt; }
  else {
    const mqtt = object(read(result, 'transport.mqtt'))
    put(result, 'transport.mqtt', { host: mqtt.host, port: mqtt.port, tls: true, authentication: 'client_certificate' })
  }
  if (!values["f-sec"]) delete object(read(result, "transport.lora")).security;
  if (!values["f-mbdebug"] || values["f-mbdebug"] === "off")
    delete object(result.modbus).debug;
  put(result, "modbus.devices", devices.map(deviceConfig));
  applyLocationValues(object(result.node), values);
  return result;
}
export function importOperation(kind: "read" | "write", rawOp: Record<string, unknown>): Operation {
  const r = object(rawOp),
    op = createOperation(kind),
    ui = object(r.ui);
  op.values["operation-unit"] = "";
  op.values["operation-scale"] = "1";
  op.values["operation-order"] = "";
  op.raw = structuredClone(r);
  op.family =
    kind === "read"
      ? String(r.function)
      : String(r.function).includes("coil")
        ? "coils"
        : "holding_registers";
  for (const [key, name] of Object.entries({
    id: "id",
    name: "name",
    address: "address",
    count: "count",
    type: "type",
    unit: "unit",
    order: "byte_order",
    scale: "scale",
    offset: "offset",
    function: "function",
  })) {
    if (r[name] !== undefined)
      op.values[`operation-${key}`] = String(r[name]);
  }
  op.values["operation-custom"] = r.ui !== undefined;
  if (typeof ui.description === "string") op.values["operation-description"] = ui.description;
  op.values["operation-kind"] = String(ui.kind ?? "auto");
  op.values["operation-location"] =
    ui.advanced === undefined
      ? "auto"
      : ui.advanced
        ? "advanced"
        : "main";
  op.values["operation-confirm"] =
    ui.confirm === undefined ? "auto" : ui.confirm ? "yes" : "no";
  for (const key of ["min", "max", "step", "value"])
    op.values[`operation-${key}`] =
      ui[key] === undefined ? "" : String(ui[key]);
  op.options = (ui.options as Operation["options"]) ?? [];
  op.readIds = (ui.read_ids as string[]) ?? [];
  op.values["coil-labels"] = Array.isArray(ui.labels)
    ? ui.labels.join("\n")
    : "";
  return op;
}

export function importNodeExample(input: unknown) {
  const root = normalizeNodeConfiguration(input);
  if (
    root.schema_version !== nodeConfigurationSchema ||
    !object(root.node).name ||
    !Array.isArray(read(root, "modbus.devices"))
  )
    throw new Error("invalid-node-config");
  const values: Values = {};
  const flags = new Set(["f-ack", "f-sec", "f-relay", "f-mtls", "f-mdebug", "f-nbrelay"]);
  for (const [key, path] of Object.entries(paths)) {
    const v = read(root, path);
    if (v === undefined) continue;
    if (flags.has(key) ? typeof v !== "boolean" : textual.has(key) ? typeof v !== "string" : !Number.isInteger(v))
      throw new Error("invalid-node-config");
    values[key] = typeof v === "boolean" ? v : String(v);
  }
  values["f-class-enabled"] = read(root, "node.class") !== undefined;
  Object.assign(values, locationValues(read(root, 'node.location')));
  values["f-sec"] = read(root, "transport.lora.security.enabled") === true;
  const devices = (read(root, "modbus.devices") as unknown[]).map(
    (raw, index) => {
      const d = object(raw),
        device = createDevice(index + 1);
      if (!Number.isInteger(d.slave_id) || !Array.isArray(d.reads) ||
          (d.inter_read_ms !== undefined && !Number.isInteger(d.inter_read_ms)))
        throw new Error("invalid-node-config");
      device.raw = structuredClone(d);
      device.values = {
        "device-name": String(d.name ?? ""),
        "device-description": String(d.description ?? ""),
        "device-address": String(d.slave_id ?? ""),
        "device-read-mode": String(d.read_mode ?? "grouped"),
        "device-pause": String(d.inter_read_ms ?? 250),
      };
      device.operations = (["read", "write"] as const).flatMap((kind) =>
        (((kind === "read" ? d.reads : d.writes) as unknown[]) ?? []).map(
          (rawOp) => {
            const op = object(rawOp);
            if (!Number.isInteger(op.address) || (op.count !== undefined && !Number.isInteger(op.count)) ||
                typeof op.id !== "string" || typeof op.name !== "string" || typeof op.function !== "string" ||
                [op.scale, op.offset].some(value => value !== undefined && !Number.isFinite(value)))
              throw new Error("invalid-node-config");
            return importOperation(kind, op);
          },
        ),
      );
      return device;
    },
  );
  return { values, devices, base: structuredClone(root) };
}
