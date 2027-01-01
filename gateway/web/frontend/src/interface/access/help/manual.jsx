import { LoadingPanel } from '@/components/ui/workspace-loading';
import { lazy, Suspense, useLayoutEffect, useRef, useState } from 'react'
import { activeLocale } from '@/lib/locale'
import { helpCopy } from '@/help/help-copy'
import './manual.css'

const HelpReader = lazy(() => import('./reader.jsx'))

export function Manual({ topic }) {
  const panel = useRef(null)
  const [mobile, setMobile] = useState(null)
  useLayoutEffect(() => {
    const element = panel.current
    const resize = () => {
      // El lector conserva las dimensiones enteras de su área de lectura original.
      const left = element.getBoundingClientRect().left
      element.style.setProperty('--manual-offset', (Math.round(left) - left) + 'px')
      element.style.setProperty('--manual-width', element.clientWidth + 'px')
      setMobile(element.clientWidth < 768)
    }
    const observer = new ResizeObserver(resize)
    resize()
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  return <section ref={panel} className="book47" aria-label={helpCopy[activeLocale].manual}>
    <div className="reader47">
      <Suspense fallback={<LoadingPanel label={helpCopy[activeLocale].loading} />}>
        {mobile !== null && <HelpReader book="manual" locale={activeLocale} topic={topic} mobile={mobile}/>}
      </Suspense>
    </div>
  </section>
}
