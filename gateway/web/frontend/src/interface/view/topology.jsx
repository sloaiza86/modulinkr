import {
  ChevronRight as ChevronRightIcon,
  Expand as ExpandIcon,
  RotateCcw as RotateCcwIcon,
  Route as RouteIcon,
  X as XIcon,
} from 'lucide-react'
import { topologyData, positionUnits } from '../geography'
import networkCopy from '@/review/review-copy.catalog'
import liveLabels from '@/review/live-copy.catalog'
import * as React from 'react'
import { motion } from 'framer-motion'
import nbiotConnectedImage from '@/assets/network/nbiot-connected.png'
import { WorkspaceButton } from './controls.jsx'
import { Empty, EmptyHeader, EmptyTitle } from './feedback.jsx'
import { networkText, geoLabels, nodeLocationLabels } from './labels.js'
import { useSmallViewport } from './context.js'
import { ChoiceList } from './combobox.jsx'
import { markerIcons } from './protocols.js'
import graphUrl from '../../../../static/vendor/vis-network.min.js?url'

let networkLoad

function loadTopologyNetwork() {
  if (networkLoad) return networkLoad
  networkLoad = new Promise((resolve, reject) => {
    const script = document.createElement('script')
    script.src = graphUrl
    const fail = () => {
      script.remove()
      reject(new Error('topology_network_unavailable'))
    }
    script.onerror = fail
    script.onload = () => {
      if (typeof window.vis?.Network === 'function') resolve(window.vis.Network)
      else fail()
    }
    document.head.appendChild(script)
  }).catch((error) => {
    networkLoad = undefined
    throw error
  })
  return networkLoad
}

function topologyLevels(e) {
  let t = {}
  let n = new Map(
    e.edges
      .filter((e) => e.online)
      .sort((e, t) => String(e.to).localeCompare(String(t.to)))
      .map((e) => [String(e.from), String(e.to)]),
  )
  let r = (t, i = new Set()) => {
    if (i.has(t))
      return {
        root: `gateway`,
        depth: 0,
      }
    i.add(t)
    let a = e.nodes.find((e) => String(e.id) === t)
    if (a?.role === `cellular` || a?.role === `gateway`)
      return {
        root: a.role,
        depth: 0,
      }
    let o = n.get(t)
    let s = o
      ? r(o, i)
      : {
          root: `gateway`,
          depth: 0,
        }
    return {
      root: s.root,
      depth: s.depth + 1,
    }
  }
  let i = e.nodes
    .filter((e) => e.role !== `gateway` && e.role !== `cellular`)
    .sort((e, t) =>
      String(e.id).localeCompare(String(t.id), `en`, {
        numeric: true,
      }),
    )
    .map((e) => ({
      id: String(e.id),
      ...r(String(e.id)),
    }))
  let a = Object.fromEntries(
    [`gateway`, `cellular`].map((e) => [
      e,
      Math.max(
        1,
        ...i
          .filter((t) => t.root === e)
          .map((t) => i.filter((n) => n.root === e && n.depth === t.depth).length),
      ) * 180,
    ]),
  )
  let o = {
    gateway: e.nodes.some((e) => e.role === `cellular`) ? -(a.cellular + 240) / 2 : 0,
    cellular: (a.gateway + 240) / 2,
  }
  e.nodes.forEach((e) => {
    if (e.role === `gateway` || e.role === `cellular`) {
      t[String(e.id)] = {
        x: o[e.role],
        y: -180,
      }
    }
  })
  for (let e of i) {
    let n = i.filter((t) => t.root === e.root && t.depth === e.depth)
    t[e.id] = {
      x: o[e.root] + (n.indexOf(e) - (n.length - 1) / 2) * 180,
      y: -180 + e.depth * 260,
    }
  }
  return t
}
const topologyLabels = networkCopy.topology
const cellularRoute = 'cellular'
function topologyLayout(e, t) {
  let { width: n, height: r } = t
  let i = e.nodes.length > 14
  let a = e.nodes.length <= 4
  let o = !i && !a && r > 320 && (n / r < 1.65 || (n >= 630 && n < 970 && r >= 365))
  let s = r < 320 || n < (o ? 630 : a ? 460 : 970)
  let c = {}
  let l = topologyLevels(e)
  let u = (t) =>
    e.edges
      .filter((e) => e.online && e.to === t)
      .map((e) => e.from)
      .sort((e, t) => l[e].x - l[t].x)
  let d = s ? 78 : Math.max(158, Math.min(203, (n - 28) / (a ? 2 : o ? 3.8 : 6) - 16))
  let f = s ? (r < 320 ? 46 : 69) : 58
  let p = s ? 99 : d + 18
  let m = s ? 94 : 80
  let h = Math.min(218, Math.max(r < 320 ? 63 : 128, (r - f - 52) / (a ? 1 : 2)))
  let g = s ? 124 : Math.min(372, Math.max(235, (n - d - 68) / 2))
  let _ = r > n
  ;[`255`, cellularRoute].forEach((e, t) => {
    let r = u(e)
    if (i) {
      let n = (t - 0.5) * 1820
      let i = {
        x: _ ? 0 : n,
        y: _ ? n : 0,
      }
      c[e] = i
      let a = (e, t, n) => {
        c[e] = {
          x: i.x + Math.cos(t) * n,
          y: i.y + Math.sin(t) * n,
        }
      }
      let o = (2 * Math.PI) / Math.max(1, r.length)
      r.forEach((e, t) => {
        let n = o * t - Math.PI / 2
        a(e, n, 282)
        u(e).forEach((e, t) => {
          let r = n + ((t - 1) * o) / 3
          a(e, r, 526)
          let i = u(e)
          i.forEach((t, n) => {
            let a = r + 0.82 * ((n + 0.5) / i.length - 0.5)
            let o = 262 + (n % 2) * 89
            c[t] = {
              x: c[e].x + Math.cos(a) * o,
              y: c[e].y + Math.sin(a) * o,
            }
          })
        })
      })
      return
    }
    let l = (t - 0.5) * (a ? Math.max(135, Math.min(380, n * 0.44)) : (o ? m : p) * 3 + (s ? 12 : 32))
    c[e] = o
      ? {
          x: -g,
          y: l,
        }
      : {
          x: l,
          y: 0,
        }
    r.forEach((e, t) => {
      let n = l + (t - (r.length - 1) / 2) * (o ? m : p)
      c[e] = o
        ? {
            x: 0,
            y: n,
          }
        : {
            x: n,
            y: h,
          }
      let i = u(e)
      i.forEach((e, t) => {
        let r = n + (t - (i.length - 1) / 2) * (o ? m : p)
        c[e] = o
          ? {
              x: g,
              y: r,
            }
          : {
              x: r,
              y: h * 2,
            }
      })
    })
  })
  for (let { id: t } of e.nodes) c[t] ??= l[t]
  return {
    points: positionUnits(e.nodes, c, 94, 94),
    sideways: o,
    compact: s,
    large: i,
    cardWidth: d,
    cardHeight: f,
  }
}
function drawEquipment(e, t, n, r, i, a) {
  if (t.id === `255`) {
    e.fillStyle = `#24262a`
    e.beginPath()
    e.roundRect(r, i, a, a, a * 0.28)
    e.fill()
    e.drawImage(n, r + a * 0.16, i + a * 0.16, a * 0.68, a * 0.68)
  } else {
    if (t.id === cellularRoute) {
      e.fillStyle = `#edf6f1`
      e.beginPath()
      e.roundRect(r, i, a, a, a * 0.28)
      e.fill()
      e.drawImage(n, 6, 28, 52, 56, r + a * 0.18, i + a * 0.15, a * 0.64, a * 0.7)
    } else {
      e.drawImage(n, r, i, a, a)
    }
  }
}
const readColor = (e, t) => {
  let n = getComputedStyle(e)
  let r = (e) => n.getPropertyValue(e).trim()
  return {
    surface: r(`--geo-surface`),
    muted: r(`--geo-muted`),
    ink: r(`--geo-ink`),
    border: r(`--geo-border`),
    lora: r(`--route-lora`),
    cell: r(`--route-cell`),
    active: r(`--geo-active`),
    old: r(`--route-old`),
    shadow: t ? `#00000028` : `#151c2d10`,
  }
}
const reducedMotion = () => window.matchMedia(`(prefers-reduced-motion: reduce)`).matches
function topologyGraph(e) {
  let t = new Map(e.nodes.map((e) => [e.id, e]))
  let n = new Map()
  let r = new Map(e.edges.filter((e) => e.online).map((e) => [e.from, e.to]))
  let i = {
    255: 0,
    [cellularRoute]: 0,
  }
  for (let a of e.nodes) {
    let e = [a]
    let o = a
    for (; r.has(o.id);) {
      let n = t.get(r.get(o.id))
      if (!n || e.includes(n)) break
      e.push(n)
      o = n
    }
    n.set(a.id, e)
    if (e.length > 1 && o.id in i) {
      i[o.id]++
    }
  }
  return {
    units: t,
    paths: n,
    totals: i,
  }
}
function compactNodeText({ id, label, role }) {
  const node = nodeLocationLabels.nodeName.replace('{id}', id)
  const detail = role === 'supernode' ? nodeLocationLabels.supernode + ' ' + id : node
  const name = label.trim()
  const fallback = [id, node, detail, 'nodo ' + id].some(value => value.toLowerCase() === name.toLowerCase())
  return !name || fallback ? { title: detail } : { title: name, detail }
}

function fitName(ctx, name, width) {
  if (ctx.measureText(name).width <= width) return name
  let prefix = ''
  for (const letter of name) {
    if (ctx.measureText(prefix + letter + '…').width > width) break
    prefix += letter
  }
  return prefix + '…'
}

function fitTopology(e, t, mobile) {
  let { width: n, height: r } = t
  let i = e.nodes.length <= 4
  if (e.nodes.length > 14) return topologyLayout(e, t)
  let a = mobile || n < 720 || r < 335
  let o = i ? Math.max(92, Math.min(250, r * 0.45)) : Math.max(34, Math.min(122, (r - (a ? 12 : 32)) / 6.3))
  let s = a
    ? Math.max(66, Math.min(128, (n - 45) / (i ? 2.45 : 3.85)))
    : Math.max(176, Math.min(238, n * 0.217))
  let c = a ? Math.max(27, Math.min(52, o * 0.78)) : Math.min(68, Math.max(41, o * 0.78))
  if (mobile) {
    s = Math.max(s, i ? 122 : 106)
    c = Math.max(c, 42)
  }
  let l = Math.max(s + (mobile && i ? 16 : 29), (n - s - (a ? 22 : 78)) * 0.5)
  let u = {}
  let d = (t) => e.edges.filter((e) => e.to === t && e.online).map((e) => e.from)
  ;[`255`, cellularRoute].forEach((e, t) => {
    let n = (t - 0.5) * (i ? o : o * 3.35)
    u[e] = {
      x: i ? l * 0.71 : l,
      y: n,
    }
    let r = d(e)
    r.forEach((e, t) => {
      let a = n + (t - (r.length - 1) / 2) * o
      u[e] = {
        x: i ? -l * 0.71 : 0,
        y: a,
      }
      for (let t of d(e))
        u[t] = {
          x: -l,
          y: a,
        }
    })
  })
  return {
    points: positionUnits(e.nodes, u, s + 3, c + 4),
    sideways: true,
    compact: a,
    large: false,
    cardWidth: s,
    cardHeight: c,
  }
}
function NetworkTopology({ nodes: units, graph, gateway, dark: t }) {
  // Se conserva el intento durante esta visita, incluso si cambia el tamaño de la vista.
  const networkAttempt = React.useRef(null)
  const topology = topologyData(graph, units, gateway, topologyLabels.server, {
    gateway: window.art.glyphs[1][0],
    cellular: nbiotConnectedImage,
    node: markerIcons[Number(t)][0],
    supernode: markerIcons[Number(t)][1],
  })
  const e = topology.nodes.filter((point) => point.role !== 'gateway' && point.role !== 'cellular')
  let n = React.useRef(null)
  let r = React.useRef(null)
  let i = React.useRef(false)
  let a = React.useRef(() => {})
  let o = React.useRef(null)
  let s = React.useRef({
    key: '',
    pos: {},
  })
  let [c, l] = React.useState(null)
  let [u, d] = React.useState('')
  let [f, p] = React.useState({
    width: 0,
    height: 0,
  })
  let [m, h] = React.useState(false)
  const mobile = useSmallViewport()
  let _ = JSON.stringify(topology)
  let v = React.useMemo(() => JSON.parse(_), [_])
  let y = React.useMemo(() => fitTopology(v, f, mobile), [v, f, mobile])
  let b = React.useMemo(
    () =>
      v.nodes.map((e) => ({
        value: e.id,
        label: e.detail ? e.label + ` · ` + e.detail : e.label,
      })),
    [v],
  )
  let S = React.useMemo(() => topologyGraph(v), [v])
  let C = c && S.paths.get(c)
  let w = React.useRef(() => {})
  let T = !!e.length && !m
  let E = mobile || f.width < 560
  let D = React.useCallback(() => {
    let e = r.current
    if (!e || !n.current) return
    a.current()
    let t = Object.values(e.getPositions())
    let i = t.map((e) => e.x)
    let o = t.map((e) => e.y)
    let s = Math.min(...i)
    let c = Math.max(...i)
    let l = Math.min(...o)
    let u = Math.max(...o)
    let d = y.large
      ? f.width < 480
        ? 21
        : 48
      : f.height < 270
        ? 9
        : f.width < 480
          ? 20
          : f.height < 440
            ? 25
            : 45
    let p = Math.min(
      1.04,
      (f.width - d) / (c - s + (y.large ? 62 : y.cardWidth)),
      (f.height - d) / (u - l + (y.large ? 62 : y.cardHeight)),
    )
    e.moveTo({
      position: {
        x: (s + c) / 2,
        y: (l + u) / 2,
      },
      scale: Math.max(0.035, p),
      animation: false,
    })
  }, [y, f])
  function O(e, t) {
    let n = r.current
    let i = n?.getPositions()[e]
    if (!i) return
    if ((a.current(), t)) {
      let t = S.paths.get(e)?.map((e) => e.id) || [e]
      let r = Object.values(y.large ? n.getPositions(t) : n.getPositions())
      let a = r.map((e) => e.x)
      let o = r.map((e) => e.y)
      let s = Math.min(...a)
      let c = Math.max(...a)
      let l = Math.min(...o)
      let u = Math.max(...o)
      let d = y.large ? Math.min(130, f.width * 0.38) : f.width < 480 ? 20 : 52
      let p = y.large ? Math.min(f.height * 0.38, 96) : f.height < 360 ? 16 : 42
      let m = Math.max(
        0.035,
        Math.min(
          y.large ? Math.max(n.getScale(), 0.94) : n.getScale(),
          (f.width - d) / (c - s + (y.large ? 95 : y.cardWidth)),
          (f.height - p) / (u - l + (y.large ? 105 : y.cardHeight)),
        ),
      )
      let h = ((f.width - d) / m - (y.large ? 95 : y.cardWidth)) / 2
      let g = ((f.height - p) / m - (y.large ? 105 : y.cardHeight)) / 2
      let _ = y.large ? Math.min(s + h, Math.max(i.x, c - h)) : (s + c) / 2
      let v = y.large ? Math.min(l + g, Math.max(i.y, u - g)) : (l + u) / 2
      n.moveTo({
        position: {
          x: _,
          y: v,
        },
        scale: m,
        animation: !reducedMotion() && {
          duration: 320,
          easingFunction: `easeOutCubic`,
        },
      })
    }
    o.current = e
    l(e)
    let s = b.find((t) => t.value === e)?.label ?? ``
    d(s)
    w.current()
    n.redraw()
  }
  function k() {
    o.current = null
    l(null)
    d(``)
    w.current()
    r.current?.redraw()
  }
  function A() {
    k()
    s.current = {
      key: ``,
      pos: {},
    }
    Object.entries(y.points).forEach(([e, t]) => r.current?.moveNode(e, t.x, t.y))
    D()
  }
  React.useEffect(() => {
    let e = (e) => {
      if (e.key === `Escape` && !document.querySelector(`[role=listbox],[role=dialog]`) && o.current) {
        k()
      }
    }
    window.addEventListener(`keydown`, e)
    return () => window.removeEventListener(`keydown`, e)
  }, [])
  const hasNodes = e.length > 0
  React.useEffect(() => {
    if (!n.current) return
    let e = new ResizeObserver(([e]) => {
      let t = Math.round(e.contentRect.width)
      let n = Math.round(e.contentRect.height)
      p((e) =>
        e.width === t && e.height === n
          ? e
          : {
              width: t,
              height: n,
            },
      )
    })
    e.observe(n.current)
    return () => e.disconnect()
  }, [hasNodes])
  const [count, setCount] = React.useState(e.length)
  if (count !== e.length) {
    setCount(e.length)
    l(null)
    d('')
  }
  React.useLayoutEffect(() => {
    o.current = null
  }, [e.length])
  const selectFromGraph = React.useEffectEvent((id, restore) => O(id, restore))
  React.useEffect(() => {
    let c = n.current
    if (!c || !f.width || !f.height || !e.length) return
    let l = false
    let u = [e.length, y.sideways, y.compact, y.large, f.width < f.height].join(`/`)
    let d = [...new Set(v.nodes.map((e) => e.image))]
    let p = new Map()
    networkAttempt.current ??= loadTopologyNetwork()
    Promise.all([
      networkAttempt.current,
      ...d.map(async (e) => {
        let t = new Image()
        t.src = e
        await t.decode()
        p.set(e, t)
      }),
    ])
      .then(([Network]) => {
        if (l || !n.current) return
        let e = readColor(c, t)
        let { large: d, cardWidth: m, cardHeight: g } = y
        let _ = v.nodes.map((t) => {
          let n = t.id
          let i = y.points[n]
          let a = s.current.key === u ? s.current.pos[n] : void 0
          let c = n === `255` || n === cellularRoute
          let l = p.get(t.image)
          const card = mobile && !c && !d ? compactNodeText(t) : null
          let f = y.compact
          let h = d ? (c ? 105 : v.edges.some((e) => e.to === n) ? 59 : 41) : 0
          let _ = d
            ? {
                width: h,
                height: h,
              }
            : {
                width: m,
                height: g,
              }
          return {
            id: n,
            x: i.x + (a?.x || 0),
            y: i.y + (a?.y || 0),
            shape: `custom`,
            size: _.height / 2,
            ctxRenderer: ({ ctx: i, x: a, y: s }) => {
              let u = r.current?.getScale() || 1
              let p = o.current
              let m =
                !p ||
                (p === cellularRoute || p === `255`
                  ? S.paths.get(n)?.at(-1)?.id === p
                  : S.paths.get(p)?.some((e) => e.id === n))
              let h = p === n
              let g = m ? 1 : 0.58
              let v = n === cellularRoute ? e.cell : e.lora
              function y() {
                let r = _.width
                let o = _.height
                let y = a - r / 2
                let b = s - o / 2
                i.save()
                i.globalAlpha = g
                function x(e, t, n, r, a, o) {
                  i.beginPath()
                  i.roundRect(e, t, n, r, a)
                  i.fillStyle = o
                  i.fill()
                }
                if (((i.textBaseline = `middle`), d)) {
                  if (h || (p && m)) {
                    let t = (h ? 4 : 2) / u
                    x(y - t, b - t, r + 2 * t, o + 2 * t, r * 0.32, h ? e.active : v)
                  }
                  drawEquipment(i, t, l, y, b, r)
                  i.restore()
                  return
                }
                let C = f ? 11 : 16
                if (c) {
                  i.save()
                  i.globalAlpha = g * 0.105
                  let e = f ? 5 : 10
                  x(y - e, b - e, r + e * 2, o + e * 2, C + e, v)
                  i.restore()
                }
                i.shadowColor = e.shadow
                i.shadowOffsetY = 2
                i.shadowBlur = 6
                i.globalAlpha = 1
                x(y, b, r, o, C, h ? e.active : e.surface)
                i.globalAlpha = g
                i.shadowColor = `transparent`
                i.strokeStyle = h ? e.active : c ? v : p && m ? e.lora : e.border
                i.lineWidth = c || (p && m) ? 1.55 : 1
                i.stroke()
                const narrow = card && r < 115
                let w = narrow ? 21 : f ? Math.min(27, o - 10) : Math.min(40, o - 18)
                let T = narrow ? 5 : f ? 7 : 12
                let E = y + T + w + (narrow ? 4 : f ? 6 : 11)
                let D = r - (E - y) - T
                let O = card ? card.title : f ? (c ? (n === cellularRoute ? `NB-IoT` : topologyLabels.gateway) : t.id) : t.label
                let k = card ? !!card.detail : !f || (r >= 115 && c && o > 39)
                let A = f && c && r < 115
                if (!A) {
                  drawEquipment(i, t, l, y + T, s - w / 2, w)
                }
                i.textAlign = A ? `center` : `left`
                i.fillStyle = h ? `#191a1c` : e.ink
                let j = c || card ? 765 : 690
                let M = f ? (c || card ? 12 : 14) : c ? 16 : o < 46 ? 13 : 14
                i.font = j + ` ` + M + `px "Manrope Variable", sans-serif`
                if (!f && i.measureText(O).width > D * 1.08) i.font = j + ` 12px "Manrope Variable", sans-serif`
                if (card?.detail) O = fitName(i, O, D)
                i.fillText(O, A ? a : E, k ? s - 9 : s, A ? r - 8 : D)
                if (k) {
                  let r = S.totals[n]
                  let a = c ? r + ` ` + (r === 1 ? geoLabels.single : geoLabels.many) : card?.detail ?? t.detail
                  i.fillStyle = h ? `#453810` : e.muted
                  i.font = `540 ` + (f ? 10.5 : 12) + `px "Geist Variable", sans-serif`
                  i.fillText(a, E, s + 10, D)
                }
                i.restore()
              }
              function b() {
                if (!d || (!h && !c && u < 1.5) || (!m && u < 0.21)) return
                let n = h || c || u > 3 ? t.label : t.id
                i.save()
                i.globalAlpha = g
                i.translate(a, s + _.height / 2)
                i.scale(1 / u, 1 / u)
                i.textAlign = `center`
                i.textBaseline = `middle`
                i.font = `680 12px "Manrope Variable", sans-serif`
                let r = i.measureText(n).width + 14
                i.fillStyle = e.surface
                i.shadowColor = `transparent`
                i.lineWidth = 1
                i.beginPath()
                i.roundRect(-r / 2, 4, r, 22, 6)
                i.fill()
                i.strokeStyle = e.border
                i.stroke()
                i.fillStyle = e.ink
                i.fillText(n, 0, 15)
                i.restore()
              }
              return {
                drawNode: y,
                drawExternalLabel: b,
                nodeDimensions: _,
              }
            },
          }
        })
        let b = () =>
          v.edges.map((t, n) => {
            let r = o.current
            let i =
              r &&
              t.online &&
              ([cellularRoute, `255`].includes(r)
                ? S.paths.get(t.from)?.at(-1)?.id === r
                : S.paths.get(r)?.some((e) => e.id === t.from))
            let a = t.online ? (t.transport === `nbiot` ? e.cell : e.lora) : e.old
            return {
              id: n + 1,
              from: t.from,
              to: t.to,
              color: {
                color: a,
                highlight: a,
                inherit: false,
                opacity: r ? (i ? 1 : t.online ? 0.22 : 0.58) : 1,
              },
              width: d ? (i ? 7 : 3.8) : t.online ? (i ? 3.5 : 2) : 1.45,
              dashes: !t.online && [5, 5],
              smooth: !d && {
                enabled: true,
                type: `cubicBezier`,
                forceDirection: `horizontal`,
                roundness: t.online ? 0.55 : 0.25,
              },
            }
          })
        let x = new Network(
          c,
          {
            nodes: _,
            edges: b(),
          },
          {
            physics: false,
            interaction: {
              hover: true,
              multiselect: false,
              selectConnectedEdges: false,
              navigationButtons: false,
            },
            nodes: {
              chosen: false,
            },
            edges: {
              arrows: {
                middle: {
                  enabled: true,
                  type: `arrow`,
                  scaleFactor: d ? 0.65 : y.compact ? 0.28 : 0.49,
                },
              },
              chosen: false,
            },
            layout: {
              improvedLayout: false,
            },
          },
        )
        r.current = x
        for (let e of _) {
          let t = x.body.nodes[e.id]?.shape
          if (t) {
            t.customSizeWidth = d ? e.size * 2 : m
            t.customSizeHeight = d ? e.size * 2 : g
            t.refreshNeeded = true
          }
        }
        if (
          ((w.current = () => {
            x.body.data.edges.update(b())
          }),
          x.on(`click`, ({ nodes: e }) => {
            if (!e.length || o.current === String(e[0])) {
              k()
            } else {
              selectFromGraph(String(e[0]), false)
            }
          }),
          x.on(`hoverNode`, () => {
            c.style.cursor = `pointer`
          }),
          x.on(`blurNode`, () => {
            c.style.cursor = `grab`
          }),
          x.on(`dragStart`, () => {
            c.style.cursor = `grabbing`
          }),
          x.on(`dragEnd`, () => {
            c.style.cursor = `grab`
          }),
          x.redraw(),
          h(false),
          D(),
          o.current && y.large)
        ) {
          let e = o.current
          if (S.paths.has(e)) {
            selectFromGraph(e, true)
          }
        }
        if (!i.current) {
          i.current = true
          let e = window.matchMedia(`(prefers-reduced-motion: reduce)`)
          if (!e.matches) {
            let t = x.getScale()
            x.moveTo({
              scale: t * 0.96,
              animation: false,
            })
            x.moveTo({
              scale: t,
              animation: {
                duration: 300,
                easingFunction: `easeOutCubic`,
              },
            })
            let n = () => {
              x.moveTo({
                scale: x.getScale(),
                animation: false,
              })
              r()
            }
            let r = () => {
              clearTimeout(i)
              c.removeEventListener(`pointerdown`, n)
              c.removeEventListener(`wheel`, n)
              c.removeEventListener(`keydown`, n)
              e.removeEventListener(`change`, n)
              a.current = () => {}
            }
            let i = window.setTimeout(r, 320)
            a.current = n
            c.addEventListener(`pointerdown`, n, {
              passive: true,
            })
            c.addEventListener(`wheel`, n, {
              passive: true,
            })
            c.addEventListener(`keydown`, n)
            e.addEventListener(`change`, n)
          }
        }
      })
      .catch(() => {
        if (!l) {
          h(true)
        }
      })
    return () => {
      l = true
      a.current()
      w.current = () => {}
      let e = r.current
      if (e) {
        let t = e.getPositions()
        s.current = {
          key: u,
          pos: Object.fromEntries(
            Object.entries(t).map(([e, t]) => [
              e,
              {
                x: t.x - y.points[e].x,
                y: t.y - y.points[e].y,
              },
            ]),
          ),
        }
        e.destroy()
        r.current = null
      }
    }
  }, [v, t, y, E, D, f, S.paths, S.totals, e.length, mobile])
  return (
    <section className="topo31 scene32" aria-label={topologyLabels.connections}>
      <div className="geoBar31 tools32">
        <div className="counts32">
          <div>
            <strong>{e.filter((node) => node.online === true).length}</strong>
            <span>{geoLabels.delivery}</span>
          </div>
          <div>
            <strong>{S.totals[255]}</strong>
            <span>{geoLabels.viaGateway}</span>
          </div>
          <div>
            <strong>{S.totals[cellularRoute]}</strong>
            <span>{geoLabels.viaRadio}</span>
          </div>
        </div>
        <div className="topoControls31">
          <ChoiceList items={b} value={c} onSelect={(e) => O(e, true)} disabled={!T} />
          <WorkspaceButton
            variant="outline"
            size="sm"
            disabled={!T}
            onClick={D}
            aria-label={topologyLabels.fit}
          >
            <ExpandIcon data-icon="inline-start" />
            <span>{topologyLabels.fit}</span>
          </WorkspaceButton>
          <WorkspaceButton
            variant="outline"
            size="sm"
            disabled={!T}
            onClick={A}
            aria-label={topologyLabels.reset}
          >
            <RotateCcwIcon data-icon="inline-start" />
            <span>{topologyLabels.reset}</span>
          </WorkspaceButton>
        </div>
      </div>
      <div className="topoPlane31" data-dark={t}>
        <div className="key32">
          <h2>{topologyLabels.connections}</h2>
          <div className="topoLegend31">
            <span>{networkText.common.lora}</span>
            <span>{networkText.common.nbiot}</span>
            <span title={topologyLabels.oldRoute}>{geoLabels.historic}</span>
          </div>
        </div>
        <div className="topoViewport31">
          <div className="review-map" ref={n} role="group" tabIndex={0} aria-label={liveLabels.topologyMap} />
          {(m || !e.length) && (
            <Empty>
              <EmptyHeader>
                <EmptyTitle>{m ? topologyLabels.loadError : topologyLabels.empty}</EmptyTitle>
              </EmptyHeader>
            </Empty>
          )}
        </div>
        <div className="routeFoot32" aria-live="polite">
          {C ? (
            <motion.div
              className="chain32"
              initial={
                !reducedMotion() && {
                  opacity: 0,
                  y: 4,
                }
              }
              animate={{
                opacity: 1,
                y: 0,
              }}
              transition={{
                duration: 0.18,
              }}
              key={c}
            >
              <RouteIcon aria-hidden />
              <div className="stops32">
                {C.map((e, t) => (
                  <React.Fragment key={e.id}>
                    {t > 0 && <ChevronRightIcon aria-hidden />}
                    <span>{e.label}</span>
                  </React.Fragment>
                ))}
                {C.length === 1 && (
                  <span>
                    {S.totals[c] == null
                      ? geoLabels.noRoute
                      : [S.totals[c], ` `, S.totals[c] === 1 ? geoLabels.single : geoLabels.many]}
                  </span>
                )}
              </div>
              <WorkspaceButton
                size="icon-sm"
                variant="ghost"
                aria-label={geoLabels.dismiss}
                onClick={() => {
                  k()
                  n.current?.focus({
                    preventScroll: true,
                  })
                }}
              >
                <XIcon />
              </WorkspaceButton>
            </motion.div>
          ) : (
            <div className="chain32 muted32">
              <RouteIcon aria-hidden />
              {geoLabels.inspect}
            </div>
          )}
        </div>
        <p className="sr-only" role="status">
          {u}
        </p>
      </div>
    </section>
  )
}
export { NetworkTopology }
