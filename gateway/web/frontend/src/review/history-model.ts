import { isNodeCountChannel, nodeCountAxis } from "../lib/equipment-history.ts";
import { historyInterpolation } from "../lib/history-downsampling.ts";
import type { HistoryPreset } from "../lib/history-period.ts";

export type ViewPeriod = { preset: HistoryPreset | "custom"; start: number; end: number };
export type HistoryPoint = { timestamp: number; value: number | null; source: string };
export type TransportSegment = { source: string; points: HistoryPoint[] };

const historyPalette = ['var(--chart-1)', 'var(--series-2)', 'var(--series-3)', 'var(--series-4)', 'var(--series-5)'];

export function allocateHistoryColorSlots(preferences: ReadonlyMap<string, number>, previous?: ReadonlyMap<string, number>) {
  const available = new Set(historyPalette.keys());
  const assigned = new Map<string, number>();
  const collisions: [string, number][] = [];
  const ids = [...preferences.keys()].sort();

  // Se conservan los colores de las curvas que siguen visibles al cambiar la selección.
  if (previous && ids.length > 1) {
    for (const id of ids) {
      const slot = previous.get(id);
      if (slot !== undefined && available.delete(slot)) assigned.set(id, slot);
    }
  }
  for (const id of ids) {
    if (assigned.has(id)) continue;
    const preferred = preferences.get(id)! % historyPalette.length;
    if (available.delete(preferred)) assigned.set(id, preferred);
    else collisions.push([id, preferred]);
  }

  const freeSlots = [...available];
  collisions.forEach(([id, preferred], index) => assigned.set(id, freeSlots[index] ?? preferred));
  return assigned;
}

export function historySelectionColors(ids: string[], previous: ReadonlyMap<string, number>) {
  if (previous.size === ids.length && ids.every(id => previous.has(id))) return previous;
  return allocateHistoryColorSlots(new Map(ids.map((id, index) => [id, index])), previous);
}

export function historySeriesColor(slot = 0): string {
  return historyPalette[slot];
}

export function splitTransportSeries(points: HistoryPoint[]): TransportSegment[] {
  const segments: TransportSegment[] = [];
  let current: TransportSegment | null = null;
  let previous: HistoryPoint | null = null;
  for (const point of points) {
    if (point.value === null || !Number.isFinite(point.value)) {
      current = null;
      previous = null;
      continue;
    }
    if (!current || current.source !== point.source) {
      current = { source: point.source, points: previous ? [previous, point] : [point] };
      segments.push(current);
    } else current.points.push(point);
    previous = point;
  }
  return segments;
}

export function unitPanels(units: string[]): string[][] {
  const unique = [...new Set(units)];
  return unique.length <= 2 ? [unique] : unique.map(unit => [unit]);
}

const pad = (value: number) => String(value).padStart(2, "0");
export function localDate(value: number): string {
  const date = new Date(value);
  return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate());
}
export function localTime(value: number): string {
  const date = new Date(value);
  return pad(date.getHours()) + ":" + pad(date.getMinutes()) + ":" + pad(date.getSeconds());
}
export function parseLocalDateTime(date: string, time: string): number {
  if (!date || !time) return NaN;
  const value = new Date(date + "T" + time).getTime();
  return Number.isFinite(value) && localDate(value) === date ? value : NaN;
}
export function intervalError(start: number, end: number, now: number) {
  if (!Number.isFinite(start) || !Number.isFinite(end)) return "incomplete";
  if (start >= end) return "order";
  if (end > now) return "future";
  return null;
}

export function splitIndependentSources(points: HistoryPoint[]): TransportSegment[] {
  const at = new Map<number, HistoryPoint[]>();
  for (const point of points) {
    if (!at.has(point.timestamp)) at.set(point.timestamp, []);
    if (point.value !== null && Number.isFinite(point.value)) at.get(point.timestamp)!.push(point);
  }
  const times = [...at.keys()].sort((a, b) => a - b);
  const indexes = new Map(times.map((time, index) => [time, index]));
  return [...new Set(points.map(point => point.source))].flatMap(source => splitTransportSeries(points.filter(point => point.source === source)).map(segment => {
    const first = segment.points[0], index = indexes.get(first.timestamp)!, previous = at.get(times[index - 1]) ?? [];
    if (index > 0 && at.get(first.timestamp)?.length === 1 && previous.length === 1 && previous[0].source !== source) return { ...segment, points: [previous[0], ...segment.points] };
    return segment;
  }));
}

export function historySegments(points: HistoryPoint[]): TransportSegment[] {
  // La API entrega una fila por transporte y por instante, incluso cuando uno de ellos no tiene lectura.
  const concurrent = points.some((point, index) => index > 0 && point.timestamp === points[index - 1].timestamp);
  return concurrent ? splitIndependentSources(points) : splitTransportSeries(points);
}

type UnitMeasure = { unit: string; channel?: number };

export function historyUnitLabel(measure: UnitMeasure, labels: { single: string; many: string }, value?: number) {
  if (!measure.unit || measure.channel == null || !isNodeCountChannel(measure.channel)) return measure.unit;
  // Como en Topología, solo un nodo usa el singular. WebKit no lo distingue en aranés.
  return value === 1 ? labels.single : labels.many;
}

export function historyUnitAxis(measures: readonly { unit: string; channel: number }[], unit: string) {
  const visible = measures.filter(measure => measure.unit === unit);
  return visible.length && visible.every(measure => isNodeCountChannel(measure.channel))
    ? nodeCountAxis
    : { domain: ["auto", "auto"] };
}

// Cada tramo ya termina ante un hueco real. Las filas vacías dentro del tramo son de otras medidas.
export function historySegmentCurve(channel: number, points: readonly HistoryPoint[], millisecondsPerPixel: number) {
  const type = isNodeCountChannel(channel) ? "stepAfter" : historyInterpolation(points, millisecondsPerPixel);
  return { type, connectNulls: true } as const;
}
