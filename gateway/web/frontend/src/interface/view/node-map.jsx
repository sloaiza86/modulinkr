import { Expand as ExpandIcon, Minus as MinusIcon, Plus as PlusIcon } from 'lucide-react'
import * as React from 'react'
import mapModuleUrl from 'maplibre-gl/dist/maplibre-gl.mjs?url'
import mapWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import { AnimatePresence } from 'framer-motion'
import { cn } from 'cn'
import { Spinner } from '@/components/ui/spinner'
import { nodeLocationLabels, geoLabels } from './labels.js'
import { domRenderer } from './context.js'
import { TooltipContent, TooltipTrigger, WorkspaceButton, WorkspaceTooltip } from './controls.jsx'
import { hasLocation, formatMapReading, nodeBounds, nodeTypeIndex, nodeTitle } from './protocols.js'
import { Empty, EmptyHeader, EmptyTitle } from './feedback.jsx'
import { WorkspaceBadge } from './forms.jsx'
import { ChoiceList } from './combobox.jsx'
import * as navigationViews from './navigation-index.js'
const MapContext = React.createContext(null)
function useNodeMap() {
  let e = React.useContext(MapContext)
  if (!e) throw Error(`useMap must be used within a Map component`)
  return e
}
function useMapLib() {
  let { mapLib: e } = useNodeMap()
  if (!e) throw Error(`useMapLib must be used within a Map component`)
  return e
}
let mapModule = null
function loadMapModule() {
  return (mapModule ??= import(/* @vite-ignore */ mapModuleUrl)
    .then((lib) => {
      lib.setWorkerUrl(mapWorkerUrl)
      return lib
    })
    .catch((e) => {
      throw ((mapModule = null), e)
    }))
}
const mapThemes = {
  dark: `https://tiles.openfreemap.org/styles/liberty`,
  light: `https://tiles.openfreemap.org/styles/liberty`,
}
const emptyMapStyle = {
  version: 8,
  sources: {},
  layers: [
    {
      id: `background`,
      type: `background`,
      paint: {
        'background-color': `rgba(0, 0, 0, 0)`,
      },
    },
  ],
}
const globeStyle = {
  ...emptyMapStyle,
  projection: {
    type: `globe`,
  },
  layers: [
    {
      id: `background`,
      type: `background`,
      paint: {
        'background-color': `rgba(128, 128, 128, 0.12)`,
      },
    },
  ],
}
function currentDocumentTheme() {
  if (typeof document === 'undefined') return null
  let e = document.documentElement
  if (e.classList.contains(`dark`)) return `dark`
  if (e.classList.contains(`light`)) return `light`
  let t = e.dataset.theme
  return t === `dark` || t === `light` ? t : null
}
function preferredTheme() {
  return typeof window === 'undefined'
    ? `light`
    : window.matchMedia(`(prefers-color-scheme: dark)`).matches
      ? `dark`
      : `light`
}
function useMapTheme(e) {
  let [t, n] = React.useState(() => currentDocumentTheme() ?? preferredTheme())
  React.useEffect(() => {
    if (e) return
    let t = new MutationObserver(() => {
      let e = currentDocumentTheme()
      if (e) {
        n(e)
      }
    })
    t.observe(document.documentElement, {
      attributes: true,
      attributeFilter: [`class`, `data-theme`],
    })
    let r = window.matchMedia(`(prefers-color-scheme: dark)`)
    let i = (e) => {
      if (!currentDocumentTheme()) {
        n(e.matches ? `dark` : `light`)
      }
    }
    r.addEventListener(`change`, i)
    return () => {
      t.disconnect()
      r.removeEventListener(`change`, i)
    }
  }, [e])
  return e ?? t
}
function MapLoader() {
  return (
    <div className="absolute inset-0 flex items-center justify-center bg-background">
      <Spinner aria-label={nodeLocationLabels.mapLoading} />
    </div>
  )
}
function mapCamera(e) {
  let t = e.getCenter()
  return {
    center: [t.lng, t.lat],
    zoom: e.getZoom(),
    bearing: e.getBearing(),
    pitch: e.getPitch(),
  }
}
const MapCanvas = React.forwardRef(function (
  {
    children: e,
    className: t,
    theme: n,
    styles: r,
    blank: i = false,
    projection: a,
    viewport: o,
    onViewportChange: s,
    loading: c = false,
    onError: l,
    ...u
  },
  d,
) {
  let f = React.useRef(null)
  let [p, m] = React.useState(null)
  let [h, g] = React.useState(null)
  let [_, v] = React.useState(false)
  let [y, b] = React.useState(null)
  let S = React.useRef(null)
  let C = React.useRef(false)
  let w = useMapTheme(n)
  let T = o !== void 0 && s !== void 0
  let E = a?.type === `globe` ? globeStyle : emptyMapStyle
  let D = r?.[w] ?? (i && !r ? E : mapThemes[w])
  let O = typeof D == `string` ? D : JSON.stringify(D)
  let k = y === O
  let A = React.useEffectEvent(() => ({
    props: u,
    viewport: o,
    style: D,
    styleKey: O,
  }))
  let j = React.useEffectEvent(() => l?.())
  let M = React.useEffectEvent((e) => {
    if (!C.current) {
      s?.(mapCamera(e))
    }
  })
  React.useImperativeHandle(d, () => h, [h])
  React.useEffect(() => {
    let e = false
    let t
    loadMapModule()
      .then((n) => {
        if (e || !f.current) return
        let { props: r, viewport: i, style: a, styleKey: o } = A()
        S.current = o
        let s = new n.Map({
          container: f.current,
          style: a,
          renderWorldCopies: false,
          attributionControl: {
            compact: true,
          },
          ...r,
          ...i,
        })
        if (((t = s), !s.painter)) throw new n.GPUInitializationError({}, null)
        s.on(`error`, (t) => {
          if (!e && !t.tile && !s.isStyleLoaded() && !s.getStyle()?.layers?.length) {
            j()
          }
        })
        s.on(`load`, () => {
          if (!e) {
            v(true)
          }
        })
        s.on(`style.load`, () => {
          if (!e) {
            b(S.current)
          }
        })
        s.on(`move`, () => {
          if (!e) {
            M(s)
          }
        })
        let c = new ResizeObserver(() => {
          if (!e) {
            s.resize()
          }
        })
        c.observe(f.current)
        s.once(`remove`, () => c.disconnect())
        m(n)
        g(s)
      })
      .catch((t) => {
        if (!e) {
          g(() => {
            throw t
          })
        }
      })
    return () => {
      e = true
      if (t) {
        t.remove()
        v(false)
        b(null)
        g(null)
      }
    }
  }, [])
  React.useEffect(() => {
    if (!h || !T || !o || h.isMoving()) return
    let e = mapCamera(h)
    let t = {
      center: o.center ?? e.center,
      zoom: o.zoom ?? e.zoom,
      bearing: o.bearing ?? e.bearing,
      pitch: o.pitch ?? e.pitch,
    }
    if (
      t.center[0] !== e.center[0] ||
      t.center[1] !== e.center[1] ||
      t.zoom !== e.zoom ||
      t.bearing !== e.bearing ||
      t.pitch !== e.pitch
    ) {
      C.current = true
      h.jumpTo(t)
      C.current = false
    }
  }, [h, T, o])
  React.useEffect(() => {
    if (h && S.current !== O) {
      S.current = O
      h.setStyle(D, {
        diff: false,
      })
    }
  }, [h, D, O])
  React.useEffect(() => {
    if (h && k && a) {
      h.setProjection(a)
    }
  }, [h, k, a])
  let N = React.useMemo(
    () => ({
      map: h,
      mapLib: p,
      isLoaded: _ && k,
      resolvedTheme: w,
    }),
    [h, p, _, k, w],
  )
  return (
    <MapContext.Provider value={N}>
      <div ref={f} className={cn(`relative h-full w-full`, t)}>
        {(!_ || c) && <MapLoader />}
        {h && e}
      </div>
    </MapContext.Provider>
  )
})
const MarkerContext = React.createContext(null)
function useMarker() {
  let e = React.useContext(MarkerContext)
  if (!e) throw Error(`Marker components must be used within MapMarker`)
  return e
}
function MapMarker({
  longitude: e,
  latitude: t,
  children: n,
  onClick: r,
  onMouseEnter: i,
  onMouseLeave: a,
  onDragStart: o,
  onDrag: s,
  onDragEnd: c,
  draggable: l = false,
  ...u
}) {
  let { map: d } = useNodeMap()
  let { Marker: f } = useMapLib()
  let [p] = React.useState(() =>
    new f({
      ...u,
      element: document.createElement(`div`),
      draggable: l,
    }).setLngLat([e, t]),
  )
  let m = React.useEffectEvent((e) => r?.(e))
  let h = React.useEffectEvent((e) => i?.(e))
  let g = React.useEffectEvent((e) => a?.(e))
  let _ = React.useEffectEvent(() => o?.(p.getLngLat()))
  let v = React.useEffectEvent(() => s?.(p.getLngLat()))
  let y = React.useEffectEvent(() => c?.(p.getLngLat()))
  React.useEffect(() => {
    if (!d) return
    let e = p.getElement()
    e.addEventListener(`click`, m)
    e.addEventListener(`mouseenter`, h)
    e.addEventListener(`mouseleave`, g)
    p.on(`dragstart`, _)
    p.on(`drag`, v)
    p.on(`dragend`, y)
    p.addTo(d)
    return () => {
      e.removeEventListener(`click`, m)
      e.removeEventListener(`mouseenter`, h)
      e.removeEventListener(`mouseleave`, g)
      p.off(`dragstart`, _)
      p.off(`drag`, v)
      p.off(`dragend`, y)
      p.remove()
    }
  }, [d, p])
  let { offset: b, rotation: S, rotationAlignment: C, pitchAlignment: w } = u
  React.useEffect(() => {
    let n = p.getLngLat()
    if (n.lng !== e || n.lat !== t) {
      p.setLngLat([e, t])
    }
    if (p.isDraggable() !== l) {
      p.setDraggable(l)
    }
    let r = p.getOffset()
    let i = b ?? [0, 0]
    let [a, o] = Array.isArray(i) ? i : [i.x, i.y]
    if (r.x !== a || r.y !== o) {
      p.setOffset(i)
    }
    if (p.getRotation() !== (S ?? 0)) {
      p.setRotation(S ?? 0)
    }
    if (p.getRotationAlignment() !== (C ?? `auto`)) {
      p.setRotationAlignment(C ?? `auto`)
    }
    if (p.getPitchAlignment() !== (w ?? `auto`)) {
      p.setPitchAlignment(w ?? `auto`)
    }
  }, [p, e, t, l, b, S, C, w])
  return (
    <MarkerContext.Provider
      value={{
        marker: p,
        map: d,
      }}
    >
      {n}
    </MarkerContext.Provider>
  )
}
function MarkerBody({ children: e, className: t }) {
  let { marker: n } = useMarker()
  return domRenderer.createPortal(<div className={cn(`relative cursor-pointer`, t)}>{e}</div>, n.getElement())
}
const controlCorners = {
  'top-left': `top-2 left-2`,
  'top-right': `top-2 right-2`,
  'bottom-left': `bottom-2 left-2`,
  'bottom-right': `bottom-10 right-2`,
}
function MapControlGroup({ children: e }) {
  return (
    <div
      className={`border-border bg-background [&>button:not(:last-child)]:border-border flex flex-col overflow-hidden rounded-md border shadow-sm [&>button:not(:last-child)]:border-b`}
    >
      {e}
    </div>
  )
}
function MapControl({ onClick: e, label: t, children: n, disabled: r = false }) {
  return (
    <WorkspaceButton variant="ghost" size="icon" onClick={e} aria-label={t} disabled={r}>
      {n}
    </WorkspaceButton>
  )
}
function ZoomControls({ position: e = `bottom-right`, className: t }) {
  let { map: n } = useNodeMap()
  return (
    <div className={cn(`absolute flex flex-col gap-1.5`, controlCorners[e], t)}>
      <MapControlGroup>
        <MapControl
          onClick={() =>
            n?.zoomTo(n.getZoom() + 1, {
              duration: 0,
            })
          }
          label={nodeLocationLabels.zoomIn}
        >
          <PlusIcon />
        </MapControl>
        <MapControl
          onClick={() =>
            n?.zoomTo(n.getZoom() - 1, {
              duration: 0,
            })
          }
          label={nodeLocationLabels.zoomOut}
        >
          <MinusIcon />
        </MapControl>
      </MapControlGroup>
    </div>
  )
}
const nodeMapThemes = {
  light: `https://tiles.openfreemap.org/styles/liberty`,
  dark: `https://tiles.openfreemap.org/styles/liberty`,
}
const prefersReducedMotion = () => (matchMedia(`(prefers-reduced-motion: reduce)`).matches ? 0 : 340)
const mapSearchOption = (e) =>
  nodeLocationLabels.searchOption
    .replace(`{name}`, nodeTitle(e))
    .replace(`{type}`, nodeTypeIndex(e) === 3 ? nodeLocationLabels.supernode : nodeLocationLabels.node)
    .replace(`{id}`, e.id)
function MapEmptyState() {
  return (
    <Empty role="status" className="h-full">
      <EmptyHeader>
        <EmptyTitle>{nodeLocationLabels.mapError}</EmptyTitle>
      </EmptyHeader>
    </Empty>
  )
}
var MapErrorBoundary = class extends React.Component {
  state = {
    failed: false,
  }
  static getDerivedStateFromError() {
    return {
      failed: true,
    }
  }
  render() {
    return this.state.failed ? <MapEmptyState /> : this.props.children
  }
}
function mapPadding(e, t) {
  let n = Math.floor(Math.min(78, Math.max(28, t * 0.13)))
  let r = Math.floor(Math.min(Math.max(28, e * 0.12), 113))
  return {
    top: n,
    bottom: Math.min(n + 14, Math.floor(t * 0.25)),
    left: r,
    right: e < 380 ? Math.min(76, Math.ceil(e * 0.26)) : r,
  }
}
const mapCanvas = document.createElement(`canvas`).getContext(`2d`)
function measureMarker(e, t, n) {
  let r = (e, t) =>
    e ? (mapCanvas ? ((mapCanvas.font = t), mapCanvas.measureText(e).width) : e.length * 8) : 0
  let i = r(e, `650 ` + (t ? 11.5 : 12) + `px "Manrope Variable", sans-serif`)
  let a = r(t, `600 ` + (n ? 12 : 14) + `px "Geist Variable", sans-serif`)
  return Math.min(174, Math.ceil(Math.max(i, a)) + 2)
}
function layoutMarkers(e, t, n) {
  let { clientWidth: r, clientHeight: i } = e.getContainer()
  let a = t.map((t) => ({
    ...e.project([t.longitude, t.latitude]),
    node: t,
  }))
  let o = []
  let s = t.length > 14 ? Math.min(87, Math.max(61, r * 0.075)) : r < 580 ? 41 : 46
  for (let e of a) {
    let t = e.node
    let r = o.find(
      (r) =>
        r.node.id !== n &&
        t.id !== n &&
        (Math.hypot(r.x - e.x, r.y - e.y) < s || Math.max(Math.abs(r.x - e.x), Math.abs(r.y - e.y)) < 47),
    )
    if (r) {
      r.members.push(t)
    } else {
      o.push({
        ...e,
        members: [t],
      })
    }
  }
  let c = o.map((e) => ({
    x: e.x - 22,
    y: e.y - 22,
    right: e.x + 22,
    bottom: e.y + 22,
  }))
  c.push({
    x: r - 68,
    y: 0,
    right: r,
    bottom: 119,
  })
  let l = (e, t) => e.x < t.right + 6 && e.right + 6 > t.x && e.y < t.bottom + 5 && e.bottom + 5 > t.y
  let u = r <= 520 && e.getZoom() < 14.2
  let d = o
    .filter((e) => e.members.length === 1 && i > 255)
    .map((e) => {
      let n = e.node
      let a = t.length > 14 ? nodeTitle(n) : nodeTitle(n).split(` · `)[0]
      let s = n.readings.length ? formatMapReading(n.readings[0]) : ``
      let d = []
      for (let t of u && s ? [``] : s ? [a, ``] : [a]) {
        let n = measureMarker(t, s, !t)
        let a = 14 + n
        for (let s of [`right`, `left`]) {
          let u = {
            x: e.x - 22 - (s === `left` ? a : 0),
            right: e.x + 22 + (s === `right` ? a : 0),
            y: e.y - 22,
            bottom: e.y + 22,
          }
          if (!(
            u.x < 6 ||
            u.right > r - 6 ||
            u.y < 6 ||
            u.bottom > i - 25 ||
            c.some((t, n) => o[n] !== e && l(u, t))
          )) {
            d.push({
              box: u,
              side: s,
              text: t,
              width: n,
            })
          }
        }
      }
      return {
        g: e,
        choices: d,
        priority: d.filter((e) => e.text).length || 3,
      }
    })
  let f = []
  for (let { g: e, choices: t } of d.sort((e, t) => e.priority - t.priority)) {
    let n = t.find((e) => !f.some((t) => l(e.box, t)))
    if (n) {
      f.push(n.box)
      e.side = n.side
      e.width = n.width
      e.text = n.text
    }
  }
  return o
}
function NodeMap({
  nodes: e,
  Glyph: Element,
  selected: n,
  setSelected: r,
  command: i,
  onFault: a,
  saveRef: o,
}) {
  let { map: s, isLoaded: c } = useNodeMap()
  let u = React.useRef(-1)
  let [d, f] = React.useState([])
  let p = React.useRef(n)
  React.useLayoutEffect(() => {
    p.current = n
  }, [n])
  let m = React.useCallback(() => {
    if (!s) return
    let t = layoutMarkers(s, e, p.current)
    f((e) =>
      e.length === t.length &&
      e.every(
        (e, n) =>
          e.side === t[n].side &&
          e.width === t[n].width &&
          e.text === t[n].text &&
          e.node === t[n].node &&
          e.members.map((e) => e.id).join(`-`) === t[n].members.map((e) => e.id).join(`-`),
      )
        ? e
        : t,
    )
  }, [s, e])
  const resizeMap = React.useEffectEvent(() => {
    const { clientWidth, clientHeight } = s.getContainer()
    if (!p.current && clientWidth && clientHeight) {
      s.fitBounds(nodeBounds(e), {
        padding: mapPadding(clientWidth, clientHeight),
        duration: 0,
        maxZoom: 15,
      })
    }
    m()
  })
  React.useEffect(() => {
    if (!s) return
    // La primera notificación encuadra el mapa. Renovar el observador en cada consulta repetiría el ajuste.
    const observer = new ResizeObserver(() => resizeMap())
    observer.observe(s.getContainer())
    return () => observer.disconnect()
  }, [s])
  React.useEffect(() => {
    if (!s) return
    let t = (e) => {
      if (!e.tile && !s.getStyle()?.layers?.length) {
        a(true)
      }
    }
    let n = () => r(null)
    s.on(`error`, t)
    s.on(`moveend`, m)
    s.on(`zoomend`, m)
    s.on(`click`, n)
    m()
    return () => {
      s.off(`error`, t)
      s.off(`click`, n)
      s.off(`moveend`, m)
      s.off(`zoomend`, m)
    }
  }, [s, e, m, a, r])
  React.useEffect(() => {
    if (s && c && u.current !== i.serial && ((u.current = i.serial), i.serial !== 0)) {
      if (i.node) {
        let t = s.getContainer().clientWidth
        let n = s.getContainer().clientHeight
        let r =
          t < 665 && t < n * 1.6 ? [0, -Math.min(67, n * 0.2)] : t < 850 ? [Math.round(t * 0.22), 0] : [0, 0]
        s.easeTo({
          center: [i.node.longitude, i.node.latitude],
          offset: r,
          zoom: Math.max(s.getZoom(), e.length > 14 ? 15 : 14),
          duration: prefersReducedMotion(),
        })
      } else {
        let t = s.getContainer()
        s.fitBounds(nodeBounds(e), {
          padding: mapPadding(t.clientWidth, t.clientHeight),
          duration: prefersReducedMotion(),
          maxZoom: 15,
        })
      }
    }
  }, [s, c, i, e])
  React.useEffect(() => {
    let e = true
    document.fonts.ready.then(() => {
      if (e) {
        m()
      }
    })
    return () => {
      e = false
    }
  }, [m])
  function h(e) {
    let t = nodeBounds(e.members)
    let n = s.getContainer()
    r(null)
    s.fitBounds(t, {
      padding: mapPadding(n.clientWidth, n.clientHeight),
      duration: prefersReducedMotion(),
      maxZoom: 17,
    })
  }
  return (
    <React.Fragment>
      {d.map((e) => {
        let i = e.node
        let a = e.members.length
        let s = n === i.id
        let c = a > 1 ? geoLabels.grouped.replace(`{n}`, a) : mapSearchOption(i)
        let l = a === 1 && e.side ? i.readings[0] : null
        return (
          <MapMarker longitude={i.longitude} latitude={i.latitude} key={i.id}>
            <MarkerBody className="pinHost32">
              <WorkspaceTooltip disabled={s}>
                <TooltipTrigger
                  render={
                    <WorkspaceButton
                      variant="ghost"
                      size="icon"
                      className={
                        a > 1
                          ? `cluster32`
                          : `mark32` + (e.side ? ` labeled33` : ``) + (e.side === `left` ? ` west33` : ``)
                      }
                      data-members={a}
                      data-unitid={i.id}
                      aria-label={c}
                      aria-current={s ? `true` : void 0}
                      onClick={(t) => {
                        t.stopPropagation()
                        if (a > 1) {
                          h(e)
                        } else {
                          o.current = t.currentTarget
                          r(s ? null : i.id)
                        }
                      }}
                    />
                  }
                >
                  {a > 1 ? (
                    <span>{a}</span>
                  ) : (
                    <React.Fragment>
                      <Element type={nodeTypeIndex(i)} />
                      {e.side && (
                        <span
                          className={`name32` + (e.text ? `` : ` brief32`)}
                          style={{
                            width: e.width,
                          }}
                        >
                          {e.text && <span>{e.text}</span>}
                          {l && <b>{formatMapReading(l)}</b>}
                        </span>
                      )}
                    </React.Fragment>
                  )}
                </TooltipTrigger>
                <TooltipContent>{c}</TooltipContent>
              </WorkspaceTooltip>
            </MarkerBody>
          </MapMarker>
        )
      })}
    </React.Fragment>
  )
}
function NodeMapWorkspace({ nodes: e, Glyph: Element }) {
  let n = React.useMemo(
    () =>
      e.filter(hasLocation).map((e) => ({
        ...e,
      })),
    [e],
  )
  let [r, i] = React.useState(null)
  let [a, o] = React.useState(false)
  let [s, c] = React.useState({
    serial: 0,
    node: null,
  })
  let l = React.useRef(null)
  let u = React.useRef(null)
  let [, f] = React.useState(false)
  let [, m] = React.useState(false)
  let [, g] = React.useState(`100%`)
  let _ = n.find((e) => e.id === r)
  let v = React.useCallback(
    (e) => {
      if (e && l.current) {
        let t = n.find((t) => t.id === e)
        if (t) {
          let e = l.current
          let n = e.project([t.longitude, t.latitude])
          f(n.x < e.getContainer().clientWidth * 0.5)
          let r = e.getContainer().clientHeight
          let i = n.y > r * 0.5
          m(i)
          g(
            `calc(` +
              Math.max(50, Math.min(100, ((i ? n.y : r - n.y) * 100) / r)) +
              `% - ` +
              (i ? 38 : 61) +
              `px)`,
          )
        }
      }
      i(e)
    },
    [n],
  )
  let y = React.useCallback(() => {
    i(null)
    if (u.current?.isConnected) {
      u.current.focus({
        preventScroll: true,
      })
    }
  }, [])
  React.useEffect(() => {
    let e = (e) => {
      if (
        e.key === `Escape` &&
        r &&
        !Array.from(document.querySelectorAll(`[role=listbox],[role=dialog]`)).some(
          (el) =>
            el.getClientRects().length &&
            !el.closest('[hidden],[data-closed],[aria-hidden=true]') &&
            getComputedStyle(el).visibility !== 'hidden',
        )
      ) {
        y()
      }
    }
    window.addEventListener(`keydown`, e)
    return () => window.removeEventListener(`keydown`, e)
  }, [r, y])
  React.useEffect(() => {
    if (!a) return
    let e = setTimeout(() => o(false), 3e4)
    return () => clearTimeout(e)
  }, [a])
  let b = (e) => {
    let t = n.find((t) => t.device_uid === e)
    if (t) {
      if (innerWidth < 761) {
        requestAnimationFrame(() => {
          let e = document.querySelector(`.plus32`)
          if (!e) return
          let t = e.getBoundingClientRect()
          let n = innerWidth < 540 ? 88 : 4
          if ((innerHeight >= 511 || innerWidth <= innerHeight) && t.top < n) {
            window.scrollBy({
              top: t.top - n - 3,
              behavior: `instant`,
            })
          }
        })
      }
      u.current = document.querySelector(`.plus32 .geoActions31 button`)
      f(false)
      m(false)
      g(`100%`)
      i(t.id)
      c((e) => ({
        serial: e.serial + 1,
        node: t,
      }))
    }
  }
  let S = n.filter((e) => nodeTypeIndex(e) === 3).length
  let C = e.map((e) => ({
    value: e.device_uid,
    label: mapSearchOption(e),
    disabled: !hasLocation(e),
    content: (
      <React.Fragment>
        <span className="miniMap31">
          <Element type={nodeTypeIndex(e)} />
        </span>
        <span className="flex min-w-0 flex-1 flex-col whitespace-normal break-words">
          <span>{nodeTitle(e)}</span>
          <span className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-muted-foreground">{e.detail}</span>
            <WorkspaceBadge wrap variant="secondary">
              {nodeLocationLabels.statuses[e.status]}
            </WorkspaceBadge>
          </span>
        </span>
      </React.Fragment>
    ),
  }))
  return (
    <section className="map31 scene32" aria-label={nodeLocationLabels.title}>
      <div className="geoBar31 tools32">
        <div className="counts32">
          <div>
            <strong>{n.length}</strong>
            <span>{geoLabels.view}</span>
          </div>
          <div>
            <strong>{n.length - S}</strong>
            <span>{geoLabels.standard}</span>
          </div>
          <div>
            <strong>{S}</strong>
            <span>{geoLabels.dual}</span>
          </div>
        </div>
        <div className="geoActions31">
          <ChoiceList items={C} value={_?.device_uid ?? null} onSelect={b} />
          <WorkspaceButton
            size="sm"
            variant="outline"
            disabled={!n.length}
            onClick={() => {
              i(null)
              c((e) => ({
                serial: e.serial + 1,
                node: null,
              }))
            }}
          >
            <ExpandIcon data-icon="inline-start" />
            {nodeLocationLabels.fit}
          </WorkspaceButton>
        </div>
      </div>
      <div
        className="node-location-map min-h-0 flex-1 relative overflow-hidden"
        aria-label={nodeLocationLabels.description}
      >
        {n.length ? (
          a ? (
            <MapEmptyState />
          ) : (
            <MapErrorBoundary>
              <MapCanvas
                ref={l}
                styles={nodeMapThemes}
                onError={() => o(true)}
                bounds={nodeBounds(n)}
                fitBoundsOptions={{
                  padding: 30,
                  maxZoom: 15,
                  duration: 0,
                }}
                attributionControl={{
                  compact: false,
                }}
                locale={{
                  'Map.Title': nodeLocationLabels.title,
                }}
                dragRotate={false}
                pitchWithRotate={false}
                touchPitch={false}
              >
                <NodeMap
                  nodes={n}
                  Glyph={Element}
                  selected={r}
                  setSelected={v}
                  command={s}
                  onFault={o}
                  saveRef={u}
                />
                <ZoomControls position="top-right" className="zoom31" />
              </MapCanvas>
            </MapErrorBoundary>
          )
        ) : (
          <Empty>
            <EmptyHeader>
              <EmptyTitle>{nodeLocationLabels.noPositions}</EmptyTitle>
            </EmptyHeader>
          </Empty>
        )}
        <AnimatePresence>
          {_ && <navigationViews.AnchoredMap36 item={_} Glyph={Element} close={y} mapRef={l} key={_.id} />}
        </AnimatePresence>
      </div>
      <p className="sr-only" role="status">
        {_ ? mapSearchOption(_) : ``}
      </p>
    </section>
  )
}
export { NodeMapWorkspace }
