import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ReadingHistoryState } from './reading-history-state'

type MotionKey = string | number
const MotionContext = createContext<(key: MotionKey) => boolean>(() => false)
const seriesSelector = '.recharts-area, .recharts-line'

export function ChartMotionScope({ children }: { children: ReactNode }) {
  const [isRangeChange] = useState(() => {
    let key: MotionKey | undefined
    let rangeChange = false
    return (next: MotionKey) => {
      if (key !== next) {
        rangeChange = key !== undefined
        key = next
      }
      return rangeChange
    }
  })
  return <MotionContext.Provider value={isRangeChange}>{children}</MotionContext.Provider>
}

function useChartMotion(element: HTMLDivElement | null, motionKey: MotionKey, ready: boolean, series: boolean) {
  const isRangeChange = useContext(MotionContext)
  const previousAnimations = useRef(new WeakMap<Element, MotionKey>())

  useLayoutEffect(() => {
    if (!ready || !element) return
    const played = previousAnimations.current
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
    const animations: { animation: Animation; layer: Element }[] = []
    const reveal = () => {
      const layers = series ? element.querySelectorAll(seriesSelector) : [element]
      for (const layer of layers) {
        if (played.get(layer) === motionKey || (series && !layer.querySelector('path[d], circle'))) continue
        played.set(layer, motionKey)
        const rangeChange = isRangeChange(motionKey)
        if (reduced.matches || typeof layer.animate !== 'function') continue

        const animation = layer.animate(
          [
            {
              clipPath: rangeChange ? 'inset(-8px -8px -8px 95%)' : 'inset(-8px 100% -8px -8px)',
              opacity: rangeChange ? .5 : .6,
            },
            { clipPath: 'inset(-8px -8px -8px -8px)', opacity: 1 },
          ],
          { duration: rangeChange ? 450 : 600, easing: 'cubic-bezier(.16, 1, .3, 1)' },
        )
        animations.push({ animation, layer })
      }
    }
    const observer = series ? new MutationObserver(reveal) : null
    observer?.observe(element, { childList: true, subtree: true, attributes: true, attributeFilter: ['d'] })
    reveal()
    const reduceMotion = ({ matches }: MediaQueryListEvent) => {
      if (matches) animations.forEach(({ animation }) => animation.cancel())
    }
    reduced.addEventListener('change', reduceMotion)
    return () => {
      observer?.disconnect()
      reduced.removeEventListener('change', reduceMotion)
      for (const { animation, layer } of animations) {
        if (animation.playState !== 'finished' && !reduced.matches) played.delete(layer)
        animation.cancel()
      }
    }
  }, [element, isRangeChange, motionKey, ready, series])
}

export function HistoryBarMotion({ children, motionKey }: { children: ReactNode; motionKey: MotionKey }) {
  const [element, setElement] = useState<HTMLDivElement | null>(null)
  useChartMotion(element, motionKey, true, false)
  return <div ref={setElement}>{children}</div>
}

export function ChartReadyFrame({ children, motionKey, compact = false }: { children: ReactNode; motionKey: MotionKey; compact?: boolean }) {
  const [element,setElement] = useState<HTMLDivElement | null>(null)
  const [ready,setReady] = useState(false)
  useEffect(() => {
    if (!element) return
    const inspect = () => {
      const surface = element.querySelector<SVGSVGElement>('.recharts-wrapper > svg.recharts-surface')
      const frame = element.getBoundingClientRect()
      const width = Number(surface?.getAttribute('width'))
      const height = Number(surface?.getAttribute('height'))
      setReady(!!surface && frame.width > 0 && frame.height > 0 && height > 0 && Math.abs(width-frame.width) < 2)
    }
    const resize = new ResizeObserver(inspect)
    const mutations = new MutationObserver(inspect)
    resize.observe(element)
    mutations.observe(element,{childList:true,subtree:true,attributes:true,attributeFilter:['width','height']})
    inspect()
    return () => { resize.disconnect(); mutations.disconnect() }
  },[element])
  useChartMotion(element, motionKey, ready, true)
  return <div ref={setElement} className="relative flex h-full min-h-0 w-full min-w-0 flex-1 flex-col" aria-busy={!ready} data-chart-ready={ready}>
    <div className="flex min-h-0 w-full grow flex-col" style={{visibility:ready?'visible':'hidden'}} aria-hidden={!ready}>{children}</div>
    {!ready && !compact && <div className="absolute inset-0"><ReadingHistoryState state="loading" /></div>}
  </div>
}
