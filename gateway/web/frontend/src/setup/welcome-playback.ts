import landscape from '@/assets/welcome/sevilla-v4-landscape.mp4'
import portrait from '@/assets/welcome/sevilla-v4-portrait.mp4'
import { orientation } from './welcome-geometry'
import { welcomeScene } from './welcome-scene'

const clips = { landscape, portrait }
const layout = () => orientation(window.innerWidth, window.innerHeight)
export const selectedClip = () => clips[layout()]
export const reduceMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)')

export type Playback = { started: Promise<void>; finished: Promise<void>; stop: () => void }

// Se llama directamente desde el botón para conservar el gesto que permite reproducir sonido en Safari.
export function playWelcome(stage: HTMLElement, installer: HTMLElement, origin: HTMLImageElement): Playback {
  const film = stage.querySelector('video')!
  const bleed = stage.querySelector('canvas')!
  const skip = stage.querySelector<HTMLButtonElement>('.welcome-skip')!
  const motion = reduceMotion()
  const controller = new AbortController()
  const { signal } = controller
  let started!: () => void, finish!: () => void
  const playback = {
    started: new Promise<void>(resolve => { started = resolve }),
    finished: new Promise<void>(resolve => { finish = resolve }),
    stop,
  }
  const overflow = document.documentElement.style.overflow
  let source = layout(), waiting = false, last = 0
  let timer = 0, stall = 0, frame = 0, animation = 0
  let scene: ReturnType<typeof welcomeScene>
  function stop() {
    if (signal.aborted) return
    controller.abort()
    clearTimeout(timer)
    clearTimeout(stall)
    if (frame) film.cancelVideoFrameCallback?.(frame)
    if (animation) cancelAnimationFrame(animation)
    if (last > 35.5) {
      document.documentElement.dataset.welcomeLanded = 'true'
      window.setTimeout(() => { delete document.documentElement.dataset.welcomeLanded }, 550)
    }
    film.pause()
    film.removeAttribute('src')
    film.load()
    origin.style.removeProperty('clip-path')
    installer.style.removeProperty('visibility')
    installer.inert = false
    document.documentElement.style.overflow = overflow
    started()
    finish()
  }
  function guard() {
    clearTimeout(stall)
    if (!signal.aborted) stall = window.setTimeout(stop, 8000)
  }
  function paint(time: number) {
    if (signal.aborted || waiting) return
    try {
      last = time
      if (time > 0.75) installer.style.visibility = 'hidden'
      scene.paint(time)
    } catch { stop() }
  }
  function tick() {
    if (signal.aborted) return
    if (typeof film.requestVideoFrameCallback === 'function') {
      frame = film.requestVideoFrameCallback((_, metadata) => { paint(metadata.mediaTime); tick() })
    } else {
      animation = requestAnimationFrame(() => { paint(film.currentTime); tick() })
    }
  }
  function play() {
    void film.play().catch(() => { if (!waiting) stop() })
    guard()
  }
  async function change(attempt = 0) {
    const next = layout()
    if (signal.aborted || waiting || next === source || last >= 32.92) return
    // El visor puede estar reiniciando HTTPS. Se mantiene la pista actual hasta poder abrir la otra.
    try {
      const probe = await fetch(clips[next], { headers: { Range: 'bytes=0-1' }, signal })
      void probe.body?.cancel()
      if (!probe.ok) throw new Error('welcome_clip_unavailable')
    } catch {
      if (!signal.aborted && next === layout() && attempt < 4) {
        timer = window.setTimeout(() => void change(attempt + 1), 800 * 2 ** attempt)
      }
      return
    }
    if (signal.aborted || waiting || next !== layout() || next === source || last >= 32.92) return
    const position = film.currentTime
    waiting = true
    try {
      film.pause()
      film.style.visibility = 'hidden'
      bleed.hidden = false
      scene.freezeBackdrop()
      source = next
      film.addEventListener('loadedmetadata', () => {
        film.addEventListener('seeked', () => {
          waiting = false
          film.style.removeProperty('visibility')
          scene.fit(source)
          paint(position)
          if (signal.aborted) return
          play()
          if (layout() !== source) resize()
        }, { once: true, signal })
        film.currentTime = position
      }, { once: true, signal })
      film.src = clips[source]
      guard()
    } catch { stop() }
  }
  function resize() {
    clearTimeout(timer)
    if (!waiting) { scene.fit(source); paint(last) }
    if (layout() !== source) timer = window.setTimeout(change, 160)
  }
  try {
    installer.inert = true
    document.documentElement.style.overflow = 'hidden'
    scene = welcomeScene(stage, origin, source)
    
    skip.focus({ preventScroll: true })
    skip.addEventListener('click', stop, { signal })
    window.addEventListener('keydown', event => { if (event.key === 'Escape') stop() }, { signal })
    window.addEventListener('resize', resize, { signal })
    window.visualViewport?.addEventListener('resize', resize, { signal })
    motion.addEventListener('change', () => { if (motion.matches) stop() }, { signal })
    film.addEventListener('error', stop, { signal })
    film.addEventListener('ended', stop, { signal })
    film.addEventListener('playing', started, { once: true, signal })
    film.addEventListener('timeupdate', guard, { signal })
    if (film.getAttribute('src') !== clips[source] || film.error) film.src = clips[source]
    paint(0)
    if (!signal.aborted) { play(); tick() }
  } catch { stop() }
  return playback
}
