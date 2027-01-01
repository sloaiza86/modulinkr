import { useEffect, useState } from 'react'
import { PanelLeftCloseIcon, PanelLeftOpenIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { SidebarHeader } from '@/components/ui/sidebar'
import { useSidebar } from '@/components/ui/sidebar-context'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { brandLogo } from '@/lib/brand'
import messages from '@/locales/messages.catalog'

export function HeaderBrand({ dark }: { dark: boolean }) {
  return <img src={brandLogo(dark)} alt={messages.login.brand} width={1471} height={256}
    className="h-14 w-auto max-w-40 object-contain object-left" />
}

export function MobileNavigationTrigger() {
  const { openMobile, toggleSidebar } = useSidebar()
  return <Button variant="ghost" size="icon" className="size-11" aria-label={messages.common.openMenu}
    aria-expanded={openMobile} onClick={toggleSidebar}><PanelLeftOpenIcon aria-hidden="true" /></Button>
}

function RailSignature({ dark, expanded }: { dark: boolean; expanded: boolean }) {
  return <span className="sidebar-signature">
    <img src={brandLogo(dark)} alt={expanded ? messages.login.brand : ''} width={1471} height={256} />
  </span>
}

export function NavigationHeader({ dark, expanded, mobile = false, onToggle }: {
  dark: boolean
  expanded: boolean
  mobile?: boolean
  onToggle: () => void
}) {
  const [pointerOver, setPointerOver] = useState(false)
  const showRestore = pointerOver && !expanded && !mobile
  useEffect(() => {
    if (!pointerOver) return
    const reset = () => setPointerOver(false)
    window.addEventListener('blur', reset)
    document.addEventListener('visibilitychange', reset)
    return () => {
      window.removeEventListener('blur', reset)
      document.removeEventListener('visibilitychange', reset)
    }
  }, [pointerOver])
  const label = mobile ? messages.common.closeMenu
    : expanded ? messages.common.collapseSidebar : messages.common.expandSidebar
  return <SidebarHeader data-restore={showRestore || undefined} data-rail={mobile ? undefined : expanded ? 'expanded' : 'collapsed'}
    className="relative h-16 shrink-0 flex-row items-center justify-between overflow-hidden px-2 py-1">
    {mobile ? <HeaderBrand dark={dark} /> : <RailSignature dark={dark} expanded={expanded} />}
    <Tooltip>
      <TooltipTrigger render={<Button variant="ghost" size="icon" className="size-11"
        aria-label={label} aria-expanded={expanded}
        onPointerEnter={event => {
          if (!expanded && !mobile && event.pointerType !== 'touch') setPointerOver(true)
        }}
        onPointerLeave={() => setPointerOver(false)}
        onPointerCancel={() => setPointerOver(false)}
        onClick={() => { setPointerOver(false); onToggle() }} />}>
        {mobile ? <XIcon aria-hidden="true" /> : expanded ? <PanelLeftCloseIcon aria-hidden="true" />
          : <PanelLeftOpenIcon aria-hidden="true" className={showRestore ? undefined : "hidden"} />}
      </TooltipTrigger>
      <TooltipContent side="right" hidden={mobile}>{label}</TooltipContent>
    </Tooltip>
  </SidebarHeader>
}
