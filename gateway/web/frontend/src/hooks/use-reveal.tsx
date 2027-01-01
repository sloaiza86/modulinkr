import { useInView } from '@/hooks/use-in-view'
import { type RefObject, useEffect, useState } from 'react'

/** La animación comienza después de entrar en pantalla; sin animación se muestra el valor final desde el inicio. */
function useReveal<T extends HTMLElement = HTMLDivElement>(animated: boolean) {
  const { isInView, ref } = useInView({ threshold: 0.3 })
  const [revealed, setRevealed] = useState(!animated)

  useEffect(() => {
    if (!animated || !isInView) return
    const frame = requestAnimationFrame(() => setRevealed(true))
    return () => cancelAnimationFrame(frame)
  }, [animated, isInView])

  return { ref: ref as RefObject<T>, revealed }
}

export { useReveal }
