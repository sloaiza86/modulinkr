import {
  ArrowDown as ArrowDownIcon,
  ArrowUp as ArrowUpIcon,
  ChevronsDownUp as ChevronsDownUpIcon,
} from 'lucide-react'
import * as React from 'react'
import { LirkiMark, TooltipContent, TooltipTrigger, WorkspaceButton, WorkspaceTooltip } from './controls.jsx'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from './overlays.jsx'
import { assistantText } from './labels.js'
import { useChatViewport } from '../chat-context'
import { clampProgress } from './series.js'

function LauncherPosition({ top: e, open: n, storage, position, savePosition }) {
  const area = useChatViewport()
  const [drag, setDrag] = React.useState(null)
  const saved = React.useMemo(() => {
    try {
      const e = storage && localStorage.getItem(storage)
      if (e && Number.isFinite(Number(e))) return clampProgress(Number(e))
    } catch {}
    return 1
  }, [storage])
  const i = drag ?? position ?? saved
  const [viewport] = React.useState(() => matchMedia('(max-width:760px)'))
  const [mobile, setMobile] = React.useState(viewport.matches)
  let [o, s] = React.useState(false)
  let [c, l] = React.useState(false)
  let u = React.useRef(null)
  let d = React.useRef(false)
  const end = area.top + area.height - (mobile ? 58 : 80)
  const start = Math.max(area.top, Math.min(end, area.top + (mobile ? 8 : e + 16)))
  const f = Math.max(0, end - start)
  const p = start + i * f
  function m(e) {
    let t = Math.abs((e - 0.5) * f) <= 12 ? 0.5 : clampProgress(e)
    savePosition(t)
  }
  function h() {
    let e = u.current
    if (e) {
      window.clearTimeout(e.timer)
      u.current = null
      setDrag(null)
      d.current = true
      l(false)
    }
  }
  React.useEffect(() => {
    let e = (e) => {
      if (e.key === `Escape`) {
        h()
      }
    }
    const updateLayout = () => {
      h()
      d.current = false
      s(false)
      setMobile(viewport.matches)
    }
    viewport.addEventListener('change', updateLayout)
    window.addEventListener(`keydown`, e)
    window.addEventListener(`blur`, h)
    return () => {
      if (u.current) {
        window.clearTimeout(u.current.timer)
      }
      viewport.removeEventListener('change', updateLayout)
      window.removeEventListener(`keydown`, e)
      window.removeEventListener(`blur`, h)
    }
  }, [viewport])
  function g(e) {
    if (!e.isPrimary || e.button !== 0 || o) return
    d.current = false
    let t = e.pointerId
    setDrag(i)
    e.currentTarget.setPointerCapture(t)
    let n = mobile ? undefined : window.setTimeout(() => {
      if (u.current?.id === t) {
        u.current.held = true
        d.current = true
        l(true)
      }
    }, 350)
    u.current = {
      id: t,
      timer: n,
      offset: e.clientY - e.currentTarget.getBoundingClientRect().top,
      origin: e.clientY,
      held: false,
    }
  }
  let _ = (t) => clampProgress((t.clientY - (u.current?.offset ?? 0) - start) / Math.max(1, f))
  const button = <WorkspaceButton type="button" variant="outline" aria-label={assistantText.ask} />
  const launcher = (
    <WorkspaceTooltip disabled={c || o}>
      <TooltipTrigger
        render={<DropdownMenuTrigger render={button} />}
        data-lirki-toggle=""
        className="lirki-tab"
        data-moving={c || void 0}
        style={{
          ...(mobile ? { '--launcher-y': p + 'px' } : { top: p }),
          right: `calc(${area.right + (mobile ? 6 : 0)}px + env(safe-area-inset-right, 0px))`,
        }}
        onPointerDown={g}
        onPointerMove={(e) => {
          const press = u.current
          if (mobile && press?.id === e.pointerId && !press.held && Math.abs(e.clientY - press.origin) >= 6) {
            press.held = true
            d.current = true
            l(true)
          }
          if (u.current?.id === e.pointerId && u.current.held) {
            setDrag(_(e))
          }
        }}
        onPointerUp={(e) => {
          let t = u.current
          if (t && e.pointerId === t.id) {
            window.clearTimeout(t.timer)
            if (t.held) {
              m(_(e))
            }
            u.current = null
            setDrag(null)
            l(false)
          }
        }}
        onPointerCancel={h}
        onLostPointerCapture={h}
        onClick={(e) => {
          if ((!e.detail || !d.current) && !o) {
            n()
          }
          d.current = false
        }}
        onContextMenu={(e) => {
          e.preventDefault()
          if (!u.current?.held) {
            s(true)
          }
        }}
        onKeyDown={(e) => {
          if (e.key === `ContextMenu` || (e.shiftKey && e.key === `F10`) || e.key === `ArrowDown`) {
            e.preventDefault()
            s(true)
          }
        }}
      >
        <LirkiMark className="size-6" active={c} />
        <span>{assistantText.name}</span>
      </TooltipTrigger>
      <TooltipContent side="left">{assistantText.ask}</TooltipContent>
    </WorkspaceTooltip>
  )
  return (
    <DropdownMenu
      open={o}
      onOpenChange={(e) => {
        if (!e) {
          s(false)
        }
      }}
    >
      {launcher}
      <DropdownMenuContent side="left" align="center">
        <DropdownMenuGroup>
          <DropdownMenuLabel>{assistantText.position}</DropdownMenuLabel>
          <DropdownMenuItem disabled={i === 0} onClick={() => m(i - 0.125)}>
            <ArrowUpIcon />
            {assistantText.up}
          </DropdownMenuItem>
          <DropdownMenuItem disabled={i === 0.5} onClick={() => m(0.5)}>
            <ChevronsDownUpIcon />
            {assistantText.center}
          </DropdownMenuItem>
          <DropdownMenuItem disabled={i === 1} onClick={() => m(i + 0.125)}>
            <ArrowDownIcon />
            {assistantText.down}
          </DropdownMenuItem>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
export { LauncherPosition }
