import { useState, type Ref } from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipTrigger, TooltipContent } from '@/components/ui/tooltip'
import { ArrivalBell } from '@/components/workspace-actions'
import { brandLogo } from '@/lib/brand'
import messages from '@/locales/messages.catalog'
import { routes, type NavigationDestination } from './navigation-items'
import './desktop-navigation.css'

// Uvt de la V52 superpone dos recortes de la misma firma. Solo se anima el nombre.
function Signature({ collapsed, dark }: { collapsed: boolean; dark: boolean }) {
  const logo = brandLogo(dark)
  return <span className="brand30" data-fold={collapsed ? 'closed' : 'open'} role="img" aria-label={messages.login.brand}>
    <img src={logo} alt="" width={158} height={27.497} className="fixed30" />
    <img src={logo} alt="" width={158} height={27.497} className="name30" />
  </span>
}

const hoverTransition = { type: 'spring', stiffness: 355, damping: 34, mass: 1 } as const

// Wvt de la V52. La bandeja se abre sobre el destino activo y devuelve el foco a su campana.
export function DesktopNavigation({ collapsed, dark, active, choose, unread, loading, bell, inboxOpen, live }: {
  collapsed: boolean
  dark: boolean
  active: string
  choose: (destination: NavigationDestination) => void
  unread: number
  loading: boolean
  bell: Ref<HTMLButtonElement>
  inboxOpen: boolean
  live: boolean
}) {
  const [hovered, setHovered] = useState(-1)
  const reduced = useReducedMotion()
  return <aside className="rail" data-slot="sidebar" data-state={collapsed ? 'collapsed' : 'expanded'} aria-label={messages.common.navigation}>
    <div className="word"><Signature collapsed={collapsed} dark={dark} /></div>
    <nav onMouseLeave={() => setHovered(-1)}>
      {routes.map(([destination, label, Icon], index) => {
        const selected = destination === active
        const button = <Button variant="ghost" key={destination} data-sidebar="menu-button"
          aria-label={!Icon && unread ? label + ' (' + unread + ')' : label}
          aria-current={selected ? 'page' : undefined}
          disabled={!live && destination !== 'overview' && destination !== 'help'}
          ref={!Icon ? bell : undefined}
          aria-expanded={!Icon ? inboxOpen : undefined}
          aria-haspopup={!Icon ? 'dialog' : undefined}
          onMouseEnter={() => setHovered(index)} onFocus={() => setHovered(index)} onBlur={() => setHovered(-1)}
          onClick={() => choose(destination)} className={'navline slot' + index}>
          {hovered === index && !selected && <motion.span layoutId="hover" className="hoverPad"
            transition={reduced ? { duration: 0 } : hoverTransition} />}
          {Icon ? <Icon className={'navsymbol navSign symbol' + index} /> : <ArrivalBell count={unread} loading={loading} />}
          <span className="navtext">{label}</span>
        </Button>
        return collapsed ? <Tooltip key={destination}>
          <TooltipTrigger render={button} />
          <TooltipContent side="right">{label}</TooltipContent>
        </Tooltip> : button
      })}
    </nav>
  </aside>
}
