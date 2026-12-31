import master from '@/assets/welcome/Q0.svg?raw'
import timeline from '@/assets/welcome/sevilla-v4-timeline.json'
import { clamp, ease, frameBounds, logoPoint, mix, smooth, symbol, type Orientation } from './welcome-geometry'

const vector = 'http://www.w3.org/2000/svg'
const transform = (x: number, y: number, scale: number) => 'translate3d(' + x + 'px,' + y + 'px,0) scale(' + scale + ')'
const dark = () => document.documentElement.classList.contains('dark')
function emblem(ink: string) {
  const svg = document.importNode(new DOMParser().parseFromString(master, 'image/svg+xml').documentElement, true) as unknown as SVGSVGElement
  svg.removeAttribute('aria-labelledby')
  svg.querySelector('title')?.remove()
  for (const item of svg.querySelectorAll('path[fill="#FAF9F5"]')) item.setAttribute('fill', ink)
  return svg
}

// El perfil de la onda se obtiene del contorno amarillo de Q0 con un desplazamiento normal.
// Los vértices se unen con arcos de radio constante para conservar la esquina redondeada de Eco.
function wavefront(path: SVGPathElement) {
  const count = 128
  const length = path.getTotalLength()
  const points = Array.from({ length: count }, (_, i) => path.getPointAtLength(length * i / count))
  const edges = points.map((a, i) => {
    const b = points[(i + 1) % count]
    const len = Math.hypot(a.x - b.x, a.y - b.y)
    return { x: (a.y - b.y) / len, y: (b.x - a.x) / len }
  })
  return (radius: number, scale: number) => {
    const r = Math.max(.02, radius)
    let d = ''
    for (let i = 0; i < count; ++i) {
      const p = points[i], a = edges[(i + count - 1) % count], b = edges[i]
      const x = (p.x - 100.5) * scale, y = (p.y - 48) * scale
      if (i === 0 || Math.abs(a.x - b.x) + Math.abs(a.y - b.y) > .0001) {
        d += (i ? 'L' : 'M') + (x + a.x * r) + ' ' + (y + a.y * r)
        d += 'A' + r + ' ' + r + ' 0 0 0 ' + (x + b.x * r) + ' ' + (y + b.y * r)
      }
    }
    return d + 'Z'
  }
}

export function welcomeScene(stage: HTMLElement, origin: HTMLImageElement, orientation: Orientation) {
  const find = <T extends Element>(selector: string) => stage.querySelector<T>(selector)!
  const destination = find<HTMLElement>('.welcome-login')
  const target = destination.querySelector<HTMLImageElement>('img.access-signature') ?? find<HTMLImageElement>('.welcome-login img')
  const paper = find<HTMLElement>('.welcome-paper')
  const projection = find<HTMLElement>('.welcome-projection')
  const film = find<HTMLVideoElement>('video')
  const bleed = find<HTMLCanvasElement>('canvas')
  const backdrop = bleed.getContext('2d', { alpha: false })
  const logo = find<HTMLElement>('.welcome-symbol')
  const badge = find<HTMLElement>('.welcome-reading')
  const labels = Array.from(badge.querySelectorAll<HTMLElement>('[data-reading]'))
  const stem = find<SVGPathElement>('.welcome-stem')

  const echo = find<SVGGElement>('.welcome-echo')
  const pearl = emblem('#FAF9F5')
  const titanium = emblem('#0A171D')
  logo.replaceChildren(pearl, titanium)
  const yellow = pearl.querySelector<SVGPathElement>('path[fill="#FBBD01"]')!
  const contour = wavefront(yellow)
  const pulses = ['#FBBD01', '#FAF9F5', '#85949B'].map(color => {
    const line = document.createElementNS(vector, 'path')
    line.setAttribute('stroke', color)
    echo.append(line)
    return line
  })
  const form = destination.querySelector<HTMLElement>('.access-form')
  const notice = destination.querySelector<HTMLElement>('[role=status]')
  if (form) form.style.animation = 'none'
  const anchor = (box: DOMRect) => 'inset(0 0 0 ' + logoPoint(box).scale * 256 + 'px)'
  let start = logoPoint(origin.getBoundingClientRect())
  let width = stage.clientWidth, height = stage.clientHeight
  let track = timeline.layouts[orientation]
  let frame = frameBounds(width, height, track)
  let current = -1, lastBleed = -1
  if (start.y < 0 || start.y > height || !start.scale) {
    start = { x: width / 2, y: height / 2, scale: Math.min(width / 740, height / 1080) }
  }

  function fit(layout: Orientation) {
    width = stage.clientWidth
    height = stage.clientHeight
    track = timeline.layouts[layout]
    frame = frameBounds(width, height, track)
    Object.assign(film.style, { width: frame.width + 'px', height: frame.height + 'px', top: frame.y + 'px', left: frame.x + 'px' })
    bleed.hidden = !frame.borders
    const direction = frame.width < width - 0.5 ? 90 : 180
    film.style.maskImage = frame.borders ? `linear-gradient(${direction}deg,transparent 0%,black 7%,black 93%,transparent 100%)` : 'none'
    lastBleed = -1
  }
  function coordinates(values: number[], index = 0) {
    return [frame.x + frame.width * values[index], frame.y + frame.height * values[index + 1]]
  }
  function captions(time: number) {
    const sample = Math.round(time * timeline.fps)
    const index = timeline.measurements.findIndex(q => sample >= q.from + 15 && sample < q.until)
    if (index !== current) {
      current = index
      badge.hidden = index < 0
      labels.forEach((element, position) => { element.hidden = position !== index })
      if (index < 0) stem.style.opacity = '0'
    }
    if (index < 0) return
    const points = track.readings[index]
    const n = sample - timeline.measurements[index].from, age = n / timeline.fps
    const [x, y] = coordinates(points[n]), [ax, ay] = coordinates(points[66])
    const w = badge.offsetWidth, h = badge.offsetHeight
    const open = smooth(0.25, 0.45, age), fold = ease(2.05, 2.2, age)
    const side = index === 2 ? 1 : -1
    const top = Math.max(14, h * 0.6), margin = Math.max(12, width * 0.024)
    const horizontal = !frame.vertical && width > 1.3 * height && width > 700
    const cx = clamp(ax + (x - ax) * 0.12 + (horizontal ? side * (w / 2 + frame.scale * 81) : 0), margin + w / 2, width - margin - w / 2)
    const clearance = Math.max(h * 1.6, 109 * frame.scale)
    let cy = ay + (y - ay) * 0.12 - (horizontal ? clearance : Math.max(clearance, height * 0.141))
    if (cy < top + h / 2 && !horizontal) cy = ay + Math.max(clearance, height * 0.15)
    cy = clamp(cy, top + h / 2, height - h / 2 - top)
    const appear = (0.82 + 0.18 * open) * (1 - fold)
    const bx = mix(x, cx, appear), by = mix(y, cy, appear)
    const scale = (0.86 + 0.14 * open) * (1 - 0.78 * fold)
    const opacity = open * (1 - smooth(2.05, 2.19, age))
    badge.style.transform = transform(bx - w / 2, by - h / 2, scale)
    badge.style.opacity = String(opacity)
    const reach = (w - h) * 0.5 * scale
    stem.setAttribute('d', `M${x} ${y} L${bx + clamp(x - bx, -reach, reach)} ${by}`)
    stem.style.opacity = String(0.8 * opacity)
  }
  function place(x: number, y: number, scale: number, opacity: number) {
    logo.style.transform = transform(x - symbol.x * scale, y - symbol.y * scale, scale)
    logo.style.opacity = String(opacity)
  }

  function rings(x: number, y: number, k: number, age: number, span: number, extent: number, power = 1) {
    echo.setAttribute('transform', 'translate(' + x + ' ' + y + ')')
    pulses.forEach((line, i) => {
      const d = (age - i * .086) / span
      const fade = smooth(0, .08, d) * (1 - smooth(.4, 1, d))
      line.style.opacity = String(fade * (i === 2 ? .5 : .9) * power)
      if (fade <= 0) return
      line.setAttribute('d', contour(2 + extent * d * (.42 + .58 * d), k))
      line.setAttribute('stroke-width', String(Math.max(1, Math.min(3, k * 1.53)) * (1 - .38 * d)))
    })
  }
  function freezeBackdrop(edgesOnly = false) {
    if (!backdrop || film.readyState < 2) return
    const w = film.videoWidth, h = film.videoHeight
    if (!edgesOnly) {
      backdrop.drawImage(film, 0, 0, 72, 72)
      return
    }
    // Solo se prolongan los extremos. Así no se duplican los cinco símbolos en pantallas anchas.
    if (frame.width < width - .5) {
      backdrop.drawImage(film, 0, 0, w * .045, h, 0, 0, 36, 72)
      backdrop.drawImage(film, w * .955, 0, w * .045, h, 36, 0, 36, 72)
    } else {
      backdrop.drawImage(film, 0, 0, w, h * .045, 0, 0, 72, 36)
      backdrop.drawImage(film, 0, h * .955, w, h * .045, 0, 36, 72, 36)
    }
  }
  function paint(time: number) {
    const entry = time < 2.45
    const reveal = time >= timeline.release
    const horn = time >= 28.1 && time < 29.72
    const darkMode = dark()
    const diagonal = Math.hypot(width, height)
    const show = smooth(34.15, 35.18, time)
    const settled = time >= 35.51
    const centerX = width / 2, centerY = height / 2
    const visibleMark = (entry && time < 1.89) || (reveal && !settled)
    const light = !darkMode
    projection.style.opacity = time >= 34.15 ? '0' : String(smooth(.04, .63, time))
    paper.style.opacity = String(smooth(.04, .53, time) * (1 - show))
    paper.style.background = 'var(--background)'
    projection.style.maskImage = 'none'
    logo.hidden = !visibleMark
    echo.style.display = 'none'
    if (frame.borders && Math.abs(time - lastBleed) > 0.08 && time < 34.15) {
      freezeBackdrop(true)
      lastBleed = time
    }
    captions(time)
    if (entry) {
      if (time < .76) {
        const box = origin.getBoundingClientRect()
        origin.style.clipPath = anchor(box)
        if (box.width > 0 && box.y + box.height >= 0 && box.y <= height) start = logoPoint(box)
      }
      const u = ease(.015, .88, time)
      const size = Math.min(height / 1080, width / 854)
      const k = mix(start.scale, size * (1.72 + .08 * smooth(.57, 1.71, time)), u)
      const x = mix(start.x, centerX, u), y = mix(start.y, centerY, u)
      const ax = x - 27.5 * k, ay = y - 80 * k
      const reach = 1.07 * diagonal * ease(.29, 1.32, time)
      const layer = 'circle(' + reach + 'px at ' + ax + 'px ' + ay + 'px)'
      projection.style.clipPath = time < 1.4 ? layer : 'none'
      titanium.style.display = light ? '' : 'none'
      titanium.style.clipPath = 'none'
      pearl.style.clipPath = light ? 'circle(' + reach / k + 'px at 100.5px 48px)' : 'none'
      if (logo.firstElementChild !== titanium) logo.replaceChildren(titanium, pearl)
      place(x, y, k, 1 - smooth(1.09, 1.81, time))
      yellow.style.filter = 'drop-shadow(0 0 ' + 8 * smooth(.46, .97, time) + 'px #fbbd0177)'
      if (time > .55) {
        echo.style.display = ''
        rings(ax, ay, k, time - .56, 1.63, diagonal * .80)
      }
    } else {
      projection.style.clipPath = 'none'
    }
    if (horn) {
      const b = track.bell
      const row = b.points[clamp(Math.round(time * timeline.fps) - b.from, 0, b.points.length - 1)]
      const [x, y] = coordinates(row)
      echo.style.display = ''
      rings(x, y, .21 * frame.scale, time - 28.12, 1.38, .56 * diagonal, .91)
    }
    destination.style.visibility = time < 34.11 ? 'hidden' : 'visible'
    if (!reveal) return
    const endBox = target.getBoundingClientRect()
    const end = logoPoint(endBox)
    const u = ease(timeline.travel[0], timeline.travel[1], time)
    const k = mix(track.logoScale * frame.scale, end.scale, u)
    const x = mix(centerX, end.x, u) - width * .015 * u * (1 - u) * 4
    const y = mix(centerY, end.y, u)
    place(x, y, k, settled ? 0 : 1)
    if (logo.firstElementChild !== pearl) logo.replaceChildren(pearl, titanium)
    pearl.style.clipPath = 'none'
    titanium.style.display = light ? '' : 'none'
    const flash = Math.exp(-(((time - 33.065) / .145) ** 2))
    yellow.style.filter = flash > .01 ? 'drop-shadow(0 0 ' + 9 * flash + 'px #FBBD01)' : ''
    const ax = x - 27.5 * k, ay = y - 80 * k
    if (time < 34.15) {
      const reach = diagonal * ease(33.34, 34.15, time)
      if (reach > 0) projection.style.maskImage = 'radial-gradient(circle at ' + ax + 'px ' + ay + 'px, transparent ' + Math.max(0, reach - 1) + 'px, black ' + (reach + 1) + 'px)'
      titanium.style.clipPath = 'circle(' + reach / k + 'px at 100.5px 48px)'
      echo.style.display = ''
      rings(ax, ay, k, time - 32.935, 1.03, k * 176, .82)
    } else {
      titanium.style.clipPath = 'none'
    }
    target.style.clipPath = settled ? 'none' : anchor(endBox)
    target.style.opacity = String(smooth(35.06, 35.5, time))
    for (const item of [form, notice]) if (item) item.style.opacity = String(smooth(35.12, 35.69, time))
  }
  fit(orientation)
  return { paint, fit, freezeBackdrop }
}
