import {
  Bell as BellIcon,
  ChartNoAxesCombined as ChartNoAxesCombinedIcon,
  CircleQuestionMark as CircleQuestionMarkIcon,
  LayoutDashboard as LayoutDashboardIcon,
  LogOut as LogOutIcon,
  MapPinned as MapPinnedIcon,
  Network as NetworkIcon,
  Settings2 as Settings2Icon,
  SquareTerminal as SquareTerminalIcon,
} from 'lucide-react'
import interfaceCopy from '@/locales/interface.catalog'
import { activeLocale as viewerLocale } from '@/lib/locale'
import { readingLabel, readingValue } from '@/lib/network-api'
import { formattedValue } from './formatting.js'
import { nodeLocationLabels, workspaceLabels, overviewLabels } from './labels.js'
function nodeBounds(e) {
  let t = e.filter(hasLocation)
  if (!t.length) return null
  let n = t.map((e) => e.latitude)
  let r = t.map((e) => (e.longitude < 0 ? e.longitude + 360 : e.longitude)).sort((e, t) => e - t)
  let i = -1
  let a = 0
  for (let e = 0; e < r.length; e++) {
    let t = (e + 1 === r.length ? r[0] + 360 : r[e + 1]) - r[e]
    if (t > i) {
      i = t
      a = (e + 1) % r.length
    }
  }
  let o = r[a]
  let s = o + 360 - i
  return [
    [o > 180 ? o - 360 : o, Math.min(...n)],
    [o > 180 ? s - 360 : s, Math.max(...n)],
  ]
}
const hasLocation = (e) =>
  typeof e.latitude == `number` &&
  Number.isFinite(e.latitude) &&
  Math.abs(e.latitude) <= 90 &&
  typeof e.longitude == `number` &&
  Number.isFinite(e.longitude) &&
  Math.abs(e.longitude) <= 180 &&
  [`fixed`, `initial`, `gps`, `last_known`].includes(e.status)
const mapNumberFormat = new Intl.NumberFormat(viewerLocale, {
  maximumFractionDigits: 1,
})
const formatMapReading = (e) => formattedValue(mapNumberFormat.format(e.value), e.unit)
const nodeTypeIndex = (e) => (e.kind === `supernode` ? 3 : 2)
const nodeTitle = (e) => e.name || nodeLocationLabels.nodeName.replace(`{id}`, String(e.id))
const notificationTime = new Intl.DateTimeFormat(viewerLocale, {
  dateStyle: `short`,
  timeStyle: `medium`,
})
const artwork = window.art
const hostLabels = [
  overviewLabels.gateway,
  workspaceLabels.server,
  overviewLabels.node,
  overviewLabels.supernode,
]
const navigationIcons = [
  LayoutDashboardIcon,
  NetworkIcon,
  MapPinnedIcon,
  ChartNoAxesCombinedIcon,
  SquareTerminalIcon,
  BellIcon,
  Settings2Icon,
  CircleQuestionMarkIcon,
  LogOutIcon,
]
const movement = {
  type: `spring`,
  stiffness: 355,
  damping: 34,
  mass: 1,
}
const fleet = interfaceCopy.fleet
const networkFilters = {
  kinds: [
    fleet.all,
    fleet.number,
    fleet.options,
    fleet.dropdown,
    fleet.toggle,
    fleet.group,
    fleet.action,
    fleet.advanced,
    fleet.readingsOnly,
    fleet.outputsOnly,
    fleet.noReadback,
  ],
  scope: fleet.scope,
  open: `Ver nodos`,
  family: [`Nodo`, `Supernodo`],
  active: `Cambio confirmado`,
  executed: `Acción ejecutada`,
  extraMeasures: [`Temperatura del suelo`, `Humedad del suelo`, `Presión de línea`],
  channels: [
    `Luz`,
    `Bomba`,
    `Ventilación`,
    `Riego norte`,
    `Riego sur`,
    `Válvula auxiliar`,
    `Baliza`,
    `Extracción`,
  ],
  outputsOnly: fleet.outputsOnly,
  digitalOutputsOnly: fleet.digitalOutputsOnly,
  test: `Acción de prueba`,
  adjust: `Corrección de temperatura`,
  adjust2: `Corrección de humedad`,
  filterName: `Filtro`,
  save: `Guardar configuración`,
  unlock: `Desbloquear registros`,
  auto: `Automático`,
  manual: `Manual`,
  eco: `Económico`,
  filterHelp: `Frecuencia de corte del filtro.`,
  saveHelp: `Guarda los parámetros actuales del dispositivo.`,
  pump: `Bomba`,
  write: `Escritura`,
  read: `Lectura`,
  outputs: `Salidas digitales`,
  one: `Salida digital`,
  exit: `Volver al resumen`,
}
const iconCache = new Map()
function iconData(e, t, n) {
  let r =
    e.slice(0, 125) + `|` + t + `|` + n + `|` + e.length + `|` + (e === artwork.logos[0] ? `night` : `light`)
  if (!iconCache.has(r)) {
    let i = atob(e.split(`,`)[1])
      .replace(/width="[\d.]+"/, `width="` + t + `"`)
      .replace(/height="[\d.]+"/, `height="` + n + `"`)
    iconCache.set(r, `data:image/svg+xml;base64,` + btoa(i))
  }
  return iconCache.get(r)
}
function locationItem(node, dark) {
  return {
    id: node.origin,
    node_id: node.origin,
    name: node.name,
    detail: node.subtitle,
    kind: node.kind,
    symbol: markerIcons[Number(dark)][node.kind === 'supernode' ? 1 : 0],
    device_uid: node.deviceUid,
    online: node.online,
    writes: node.controls ?? [],
    sensors: node.readings,
    readings: node.readings
      .map((reading) => ({
        id: reading.id,
        label: readingLabel(reading, overviewLabels),
        unit: reading.unit,
        value: readingValue(reading),
      }))
      .filter((reading) => reading.value !== null),
  }
}
const panelTransition = {
  duration: 0.23,
  ease: [0.22, 1, 0.36, 1],
}
const markerIcons = [
  [
    `data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20width%3D%2296%22%20height%3D%2296%22%20viewBox%3D%220%200%2048%2048%22%3E%3Crect%20width%3D%2248%22%20height%3D%2248%22%20rx%3D%2213%22%20fill%3D%22%2347494e%22%2F%3E%3Csvg%20x%3D%228%22%20y%3D%228%22%20width%3D%2232%22%20height%3D%2232%22%20viewBox%3D%220%200%2024%2024%22%20fill%3D%22none%22%20stroke%3D%22%23faf9f5%22%20stroke-width%3D%221.8%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%3E%0A%20%3Cpath%20d%3D%22M6%208V2.4%22%20stroke%3D%22%23fbbd01%22%20stroke-width%3D%222.4%22%2F%3E%0A%20%3Crect%20x%3D%225.6%22%20y%3D%227.9%22%20width%3D%2212.8%22%20height%3D%2213.5%22%20rx%3D%222.6%22%2F%3E%3Cpath%20d%3D%22M9.3%2012.1h5.4M9.3%2016.8h.1%22%2F%3E%0A%20%3C%2Fsvg%3E%3C%2Fsvg%3E`,
    `data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20width%3D%2296%22%20height%3D%2296%22%20viewBox%3D%220%200%2048%2048%22%3E%3Crect%20width%3D%2248%22%20height%3D%2248%22%20rx%3D%2213%22%20fill%3D%22%2347494e%22%2F%3E%3Csvg%20x%3D%228%22%20y%3D%228%22%20width%3D%2232%22%20height%3D%2232%22%20viewBox%3D%220%200%2024%2024%22%20fill%3D%22none%22%20stroke%3D%22%23faf9f5%22%20stroke-width%3D%221.8%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%3E%0A%20%3Cpath%20d%3D%22M6%208V2.4%22%20stroke%3D%22%23fbbd01%22%20stroke-width%3D%222.4%22%2F%3E%3Cpath%20d%3D%22M18%208V2.4%22%20stroke%3D%22%23fbbd01%22%20stroke-width%3D%222.4%22%2F%3E%0A%20%3Crect%20x%3D%225.6%22%20y%3D%227.9%22%20width%3D%2212.8%22%20height%3D%2213.5%22%20rx%3D%222.6%22%2F%3E%3Cpath%20d%3D%22M9.3%2012.1h5.4M9.3%2016.8h.1%22%2F%3E%3Cpath%20d%3D%22M13.0%2016.8h.1%22%20stroke%3D%22%23fbbd01%22%2F%3E%0A%20%3C%2Fsvg%3E%3C%2Fsvg%3E`,
  ],
  [
    `data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20width%3D%2296%22%20height%3D%2296%22%20viewBox%3D%220%200%2048%2048%22%3E%3Crect%20width%3D%2248%22%20height%3D%2248%22%20rx%3D%2213%22%20fill%3D%22%232d2e32%22%2F%3E%3Csvg%20x%3D%228%22%20y%3D%228%22%20width%3D%2232%22%20height%3D%2232%22%20viewBox%3D%220%200%2024%2024%22%20fill%3D%22none%22%20stroke%3D%22%23faf9f5%22%20stroke-width%3D%221.8%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%3E%0A%20%3Cpath%20d%3D%22M6%208V2.4%22%20stroke%3D%22%23fbbd01%22%20stroke-width%3D%222.4%22%2F%3E%0A%20%3Crect%20x%3D%225.6%22%20y%3D%227.9%22%20width%3D%2212.8%22%20height%3D%2213.5%22%20rx%3D%222.6%22%2F%3E%3Cpath%20d%3D%22M9.3%2012.1h5.4M9.3%2016.8h.1%22%2F%3E%0A%20%3C%2Fsvg%3E%3C%2Fsvg%3E`,
    `data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20width%3D%2296%22%20height%3D%2296%22%20viewBox%3D%220%200%2048%2048%22%3E%3Crect%20width%3D%2248%22%20height%3D%2248%22%20rx%3D%2213%22%20fill%3D%22%232d2e32%22%2F%3E%3Csvg%20x%3D%228%22%20y%3D%228%22%20width%3D%2232%22%20height%3D%2232%22%20viewBox%3D%220%200%2024%2024%22%20fill%3D%22none%22%20stroke%3D%22%23faf9f5%22%20stroke-width%3D%221.8%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%3E%0A%20%3Cpath%20d%3D%22M6%208V2.4%22%20stroke%3D%22%23fbbd01%22%20stroke-width%3D%222.4%22%2F%3E%3Cpath%20d%3D%22M18%208V2.4%22%20stroke%3D%22%23fbbd01%22%20stroke-width%3D%222.4%22%2F%3E%0A%20%3Crect%20x%3D%225.6%22%20y%3D%227.9%22%20width%3D%2212.8%22%20height%3D%2213.5%22%20rx%3D%222.6%22%2F%3E%3Cpath%20d%3D%22M9.3%2012.1h5.4M9.3%2016.8h.1%22%2F%3E%3Cpath%20d%3D%22M13.0%2016.8h.1%22%20stroke%3D%22%23fbbd01%22%2F%3E%0A%20%3C%2Fsvg%3E%3C%2Fsvg%3E`,
  ],
]
export {
  hasLocation,
  formatMapReading,
  movement,
  panelTransition,
  nodeBounds,
  navigationIcons,
  iconData,
  nodeTypeIndex,
  notificationTime,
  artwork,
  markerIcons,
  nodeTitle,
  networkFilters,
  hostLabels,
  locationItem,
}
