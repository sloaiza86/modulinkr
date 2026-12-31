import test from "node:test";
import assert from "node:assert/strict";
import { allocateHistoryColorSlots, historySelectionColors, historySeriesColor, splitTransportSeries, unitPanels, parseLocalDateTime, intervalError } from "../src/review/history-model.ts";
import { measureColorSlot } from "../src/lib/workspace-api.ts";

test("la primera medida conserva la paleta elegida y las demás conservan su color al cambiar la selección", () => {
  const first = historySelectionColors(['b'], new Map());
  const three = historySelectionColors(['b', 'a', 'c'], first);
  assert.equal(historySeriesColor(three.get('b')), 'var(--chart-1)');
  assert.equal(three.get('b'), first.get('b'));
  assert.equal(historySeriesColor(three.get('a')), 'var(--series-2)');
  const changed = historySelectionColors(['b', 'c', 'd'], three);
  assert.equal(changed.get('c'), three.get('c'));
  assert.equal(changed.get('d'), three.get('a'));
  assert.equal(historySelectionColors(['d', 'c', 'b'], changed), changed);
  assert.equal(historySelectionColors(['c'], changed).get('c'), 0);
  assert.equal(historySelectionColors([], changed).size, 0);
});

const sample = (timestamp, source, value = timestamp) => ({ timestamp, source, value });

test("las cinco medidas del simulador conservan colores distintos al reordenar la selección", () => {
  const ids = ["81", "82", "83", "91", "92"];
  const preferences = ids.map(id => [id, measureColorSlot(id)]);
  assert.deepEqual(preferences.map(([, slot]) => slot), [0, 1, 2, 0, 1]);

  const assigned = allocateHistoryColorSlots(new Map(preferences));
  assert.deepEqual(ids.map(id => assigned.get(id)), [0, 1, 2, 3, 4]);
  assert.deepEqual(allocateHistoryColorSlots(new Map([...preferences].reverse())), assigned);
});

test("se agotan los cinco colores antes de reutilizar uno cuando coinciden las preferencias", () => {
  const ids = ["11", "21", "31", "41", "51", "61"];
  const assigned = allocateHistoryColorSlots(new Map(ids.map(id => [id, measureColorSlot(id)])));
  assert.deepEqual(ids.map(id => assigned.get(id)), [0, 1, 2, 3, 4, 0]);
});

test("el cambio de transporte comparte solo la muestra de borde y conserva los datos", () => {
  const points = [sample(0, "LoRa"), sample(1, "LoRa"), sample(2, "NB-IoT"), sample(3, "NB-IoT"), sample(4, "LoRa")];
  const original = structuredClone(points);
  const segments = splitTransportSeries(points);
  assert.deepEqual(segments.map(s => [s.source, s.points.map(p => p.timestamp)]), [
    ["LoRa", [0, 1]], ["NB-IoT", [1, 2, 3]], ["LoRa", [3, 4]],
  ]);
  assert.deepEqual(points, original);
});

test("un hueco sin lectura no se une al segmento siguiente aunque coincida el transporte", () => {
  const segments = splitTransportSeries([sample(0, "LoRa"), sample(1, "LoRa", null), sample(2, "LoRa"), sample(3, "NB-IoT", NaN), sample(4, "NB-IoT")]);
  assert.deepEqual(segments.map(s => s.points.map(p => p.timestamp)), [[0], [2], [4]]);
  assert.deepEqual(splitTransportSeries([]), []);
});

test("dos unidades comparten ejes y tres o más usan franjas internas", () => {
  assert.deepEqual(unitPanels(["°C", "°C"]), [["°C"]]);
  assert.deepEqual(unitPanels(["°C", "% HR", "°C"]), [["°C", "% HR"]]);
  assert.deepEqual(unitPanels(["°C", "% HR", "m/s²", "°C"]), [["°C"], ["% HR"], ["m/s²"]]);
});

test("el periodo rechaza fechas imposibles, intervalos vacíos, invertidos y futuros", () => {
  assert.ok(Number.isNaN(parseLocalDateTime("2026-02-30", "10:00:00")));
  assert.ok(Number.isNaN(parseLocalDateTime("", "10:00:00")));
  const start = parseLocalDateTime("2026-10-20", "10:00:01");
  const end = parseLocalDateTime("2026-10-21", "11:00:02");
  assert.equal(new Date(start).getSeconds(), 1);
  assert.equal(intervalError(start, end, end), null);
  assert.equal(intervalError(start, start, end), "order");
  assert.equal(intervalError(end, start, end), "order");
  assert.equal(intervalError(start, end, start), "future");
  assert.equal(intervalError(NaN, end, end), "incomplete");
});
