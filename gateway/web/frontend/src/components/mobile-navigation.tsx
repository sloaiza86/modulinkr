import { useRef, type ReactNode } from 'react'
import { Menu } from 'lucide-react'
import { routes, type NavigationDestination } from './navigation-items'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from '@/components/ui/sheet'
import { ArrivalBell } from '@/components/workspace-actions'
import { brandLogo } from '@/lib/brand'
import messages from '@/locales/messages.catalog'
import './mobile-navigation.css'

const t = messages.network

function returnToMenu() {
  const triggers = document.querySelectorAll<HTMLButtonElement>('.mobile-menu37')
  return Array.from(triggers).find(button => button.getClientRects().length > 0) ?? false
}

// Se conserva la agrupación de MobileMenu37 de la entrega E. El estado de apertura
// pertenece al visor para que el teclado y el pulsador de cabecera sigan coordinados.
export function MobileMenu({ withTrigger = false, open, onOpenChange, active, dark, unread, loading, choose }: {
  withTrigger?: boolean
  open: boolean
  onOpenChange: (open: boolean) => void
  active: string
  dark: boolean
  unread: number
  loading: boolean
  choose: (destination: NavigationDestination) => void
}) {
  const leaving = useRef(false)
  const item = (index: number) => {
    const [destination, label, Icon] = routes[index]
    const accessible = !Icon && unread ? label + ' (' + unread + ')' : label
    return <Button variant="ghost" key={destination} aria-current={destination === active ? 'page' : undefined}
      aria-label={accessible} onClick={() => {
        leaving.current = true
        onOpenChange(false)
        choose(destination)
      }}>
      {Icon ? <Icon className={'navsymbol navSign symbol' + index} /> : <ArrivalBell count={unread} loading={loading} />}
      <span>{label}</span>
    </Button>
  }
  return <Sheet open={open} onOpenChange={onOpenChange} onOpenChangeComplete={visible => { if (!visible) leaving.current = false }}>
    {withTrigger && <SheetTrigger render={<Button size="icon" variant="ghost" className="mobile-menu37" aria-label={t.mobile.menu} />}>
      <Menu size={22} />
    </SheetTrigger>}
    <SheetContent side="left" className="menuSheet37" aria-describedby={undefined}
      finalFocus={() => leaving.current ? false : returnToMenu()}>
      <SheetHeader><SheetTitle aria-label={messages.common.navigation}>
        <img className="mobile-signature38" alt={messages.login.brand} src={brandLogo(dark)} width={158} height={27.497} />
      </SheetTitle></SheetHeader>
      <nav aria-label={messages.common.navigation}>
        <div className="nav-grid37">{[0,1,2,3].map(item)}</div>
        <div className="nav-rows37">{[4,5,6].map(item)}</div>
        <div className="nav-rows37 nav-end37">{[7,8].map(item)}</div>
      </nav>
    </SheetContent>
  </Sheet>
}

export function InboxSheet({ open, onOpenChange, children, mobile, restoreFocus }: {
  mobile: boolean
  restoreFocus?: () => HTMLElement | false | undefined
  open: boolean
  onOpenChange: (open: boolean) => void
  children: ReactNode
}) {
  const heading = useRef<HTMLHeadingElement>(null)
  return <Sheet open={open} onOpenChange={onOpenChange}>
    <SheetContent className="inboxSheet37" side={mobile ? 'bottom' : 'right'} aria-describedby={undefined}
      initialFocus={() => heading.current} finalFocus={() => restoreFocus?.() ?? returnToMenu()}>
      <SheetHeader><SheetTitle ref={heading} tabIndex={-1}>{t.notifications}</SheetTitle></SheetHeader>
      {children}
    </SheetContent>
  </Sheet>
}
