import { useLayoutEffect, useRef, useState } from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { Badge } from '@/components/ui/badge'
import { Menu, Moon, PanelLeftCloseIcon, PanelLeftOpenIcon, Sun, Volume2, VolumeX } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useAppearance } from '@/lib/appearance'
import copy from '@/locales/interface.catalog'
import messages from '@/locales/messages.catalog'
import { useMuted, toggleSound } from '@/hooks/use-arrival-sound'

export function WorkspaceActions() {
  const { resolved, setTheme } = useAppearance()
  const silent = useMuted()
  const dark = resolved === 'dark'
  const switchTheme = () => setTheme(dark ? 'light' : 'dark')
  return <div className="workspace-actions">
    <Button size="icon" variant="outline" aria-label={silent ? copy.audioOn : copy.audioOff} onClick={toggleSound}>
      {silent ? <VolumeX /> : <Volume2 />}
    </Button>
    <Button size="icon" variant="outline" aria-label={dark ? messages.review.light : messages.review.dark}
      onClick={() => {
        if (document.startViewTransition && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
          document.startViewTransition(switchTheme)
        } else switchTheme()
      }}>
      {dark ? <Sun /> : <Moon />}
    </Button>
  </div>
}

export function DesktopMenuTrigger({ open, toggle }: { open: boolean; toggle: () => void }) {
  const label = open ? messages.common.collapseSidebar : messages.common.expandSidebar
  return <Tooltip>
    <TooltipTrigger render={<Button variant="ghost" size="icon" className="workspace-menu tool shrink"
      aria-label={label} aria-expanded={open} onClick={toggle} />}>
      <span className="swap" key={String(!open)}>{open ? <PanelLeftCloseIcon /> : <PanelLeftOpenIcon />}</span>
    </TooltipTrigger>
    <TooltipContent>{label}</TooltipContent>
  </Tooltip>
}

export function MobileMenuTrigger({ expanded, toggle }: { expanded: boolean; toggle: () => void }) {
  return <Button variant="ghost" size="icon" className="workspace-menu mobile-menu37"
    aria-label={messages.common.openMenu} aria-expanded={expanded} onClick={toggle}>
    <Menu size={22} />
  </Button>
}

function BellCount({ count }: { count: number }) {
  const [values, setValues] = useState({ previous: count, current: count })
  const reduced = useReducedMotion()
  if (values.current !== count) setValues({ previous: values.current, current: count })
  const previous = values.previous
  if (!count) return null
  const digits = (n: number) => n > 99 ? messages.network.mobile.maxCount : String(n)
  const value = digits(count), old = digits(previous)
  const rising = !reduced && count > previous
  return <Badge className="bellCount47" aria-hidden>
    {Array.from(value).map((digit, index) => {
      const place = value.length - index - 1
      const change = rising && previous > 0 && digit !== old[old.length - 1 - place]
      return <span key={place} className="place47">
        <motion.span key={digit} initial={change ? { y: '88%', opacity: 0 } : false} animate={{ y: 0, opacity: 1 }}
          transition={{ duration: .24, ease: [.22,.72,.24,1] }}>{digit}</motion.span>
      </span>
    })}
  </Badge>
}

export function ArrivalBell({ count, loading }: { count: number, loading: boolean }) {
  const last = useRef<number | null>(null)
  const bell = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    if (loading) return
    const before = last.current
    last.current = count
    if (before === null || before >= count) return
    const root = bell.current
    if (!root || matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const icon = root.querySelector('svg')
    const movement = icon?.animate([0,17,-13,9,-5,2,0].map(angle => ({
      transform: 'rotate(' + angle + 'deg)', transformOrigin: '50% 11%', easing: 'cubic-bezier(.36,.03,.35,1)'
    })),800)
    const clapper = icon?.querySelector('.bellClapper')?.animate([0,-2.4,1.9,-1.3,.7,0].map((x,i) => ({
      transform: 'translateX(' + x + 'px)', stroke: i > 0 && i < 5 ? '#fbbd01' : 'currentColor',
      strokeWidth: i > 0 && i < 5 ? '2.65' : '1.8', easing: 'ease-in-out'
    })),{duration:745,delay:48})
    const echoes = Array.from(root.querySelectorAll('.arrival-waves path'), (path, i) => {
      const direction = i === 0 ? -1 : 1
      return path.animate([
        { opacity:0, strokeDashoffset:1, transform:'translateX(0)' },
        { offset:.36, opacity:.83, strokeDashoffset:0, transform:'translateX(' + direction + 'px)' },
        { opacity:0, strokeDashoffset:0, transform:'translateX(' + direction * 2.7 + 'px)' },
      ], {duration:590,delay:45})
    })
    const badge = count > 1
      ? root.querySelector('.bellCount47')?.animate([{scale:1},{scale:1.16,offset:.4},{scale:1}],320)
      : root.querySelector('.bellCount47')?.animate([{scale:.62,opacity:0},{scale:1,opacity:1}],{duration:200,easing:'cubic-bezier(.15,.55,.31,1)'})
    return () => { for (const effect of [movement,clapper,...echoes,badge]) effect?.cancel() }
  },[count,loading])
  return <span ref={bell} className="arrival-bell" aria-hidden>
    <svg className="navsymbol navSign symbol5 lucide lucide-bell" width="24" height="24" viewBox="0 0 24 24"
      fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path className="bellClapper" d="M10.268 21a2 2 0 0 0 3.464 0" />
      <path d="M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326" />
    </svg>
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" className="arrival-waves">
      <path pathLength={1} d="M3.3 4.3Q.8 7 .9 10.4" /><path pathLength={1} d="M21.6 6.5Q23.6 9 23.2 12.4" />
    </svg>
    <BellCount count={count} />
  </span>
}
