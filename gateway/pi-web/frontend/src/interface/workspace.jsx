import {
  ArrowDown as ArrowDownIcon,
  ArrowUp as ArrowUpIcon,
  GripVertical as GripVerticalIcon,
} from 'lucide-react'
import { toast } from '@/components/ui/toast-manager'
import { AnimatePresence, MotionConfig, motion, useReducedMotion } from 'framer-motion'
import { bindNetwork, settingsViews } from './view/settings-registry.js'
import { settingsLabels } from './view/formatting.js'
import { workspaceLabels } from './view/labels.js'
import { TooltipProvider, WorkspaceButton, WorkspaceCard } from './view/controls.jsx'
import { movement, hostLabels } from './view/protocols.js'
import { HostCard } from './view/overview.jsx'
import { WorkspaceContext, NoticeContext } from './view/context.js'
import * as navigationViews from './view/navigation-index.js'
import { playCue } from './view/audio.js'
import { AssistantLauncher, NetworkFleet } from './view/fleet.jsx'
import { NetworkSettings } from './view/lora-settings.jsx'
import { DesktopNavigation } from './navigation.jsx'
import { WorkspaceHeading } from './heading.jsx'
import { RouteContent } from './routes.jsx'
const sections39 = [
  'nodes',
  'radio',
  'mesh',
  'wifi',
  'ethernet',
  'proxy',
  'server',
  'mqtt',
  'database',
  'certificates',
  'smtp',
  'ai',
  'bacnet',
  'external-mqtt',
  'external-mcp',
  'external-database',
  'updates',
  'system',
  'maintenance',
  'alarms',
  'quarantine',
  'backups',
  'logs',
  'diagnostic',
  'account',
  'users',
  'about',
  'timezone',
  'appearance',
]
import * as React from 'react'
import { useNetworkOrder } from '@/hooks/use-network-order'
import messages from '@/locales/messages.catalog'
import { soundEnabled } from './sound'
import { NotificationProvider } from './notifications'
import { openNotificationNode } from '@/lib/workspace-navigation'
import { settingsDestinationPath } from '@/lib/workspace-api'
import { NetworkContext } from './session'
import { ConnectionProvider, SessionProvider } from './session-provider'
import { useOperationAccess } from '@/hooks/use-operation-access'
import { ReadingAccess } from '@/hooks/operation-access'
import { useNetwork } from './network'
import { Manual } from './access/help/manual.jsx'
import { manualTopic } from '@/lib/help-destinations'
import { routes, updateRoute, sectionFromUrl, pageFromUrl, equipmentFromUrl } from './destinations'
import { workspaceNavigationEvent } from '@/lib/workspace-navigation'
function WorkspaceRoot() {
  const access = useOperationAccess()
  const network = useNetwork(access.read)
  const fleet = network.nodes
  const quantity = fleet.length
  bindNetwork(fleet)
  const first37 =
      pageFromUrl() === 5 || new URLSearchParams(location.search).get('panel') === 'notifications',
    [inbox37, show37] = React.useState(first37),
    [leave39, setLeave39] = React.useState(null),
    dirty39 = React.useRef(false),
    resetMesh39 = React.useRef(null),
    mark39 = React.useCallback((value) => {
      dirty39.current = !!value
    }, [])
  function protect39(change) {
    const held = document.querySelector('[data-lock44]')
    if (held) {
      held.querySelector('#issued-secret')?.focus()
      return true
    }
    if (!dirty39.current) return false
    setLeave39({
      title: settingsLabels.unsaved,
      detail: settingsLabels.leaveMessage,
      confirm: settingsLabels.leave,
      danger: true,
      execute: () => {
        dirty39.current = false
        resetMesh39.current?.()
        change()
      },
    })
    return true
  }
  let [section, setSection] = React.useState(() => sectionFromUrl(sections39)),
    [overviewMounted, keepOverview] = React.useState(() => first37 || pageFromUrl() === 0),
    [page, setActivePage] = React.useState(() => (first37 ? 0 : pageFromUrl())),
    [indices, setIndices] = React.useState([0, 0]),
    [audible, setAudible] = React.useState(soundEnabled),
    [chatOpen, setChatOpen] = React.useState(() => new URLSearchParams(location.search).get('chat') === '1')
  const layout = useNetworkOrder(network.deployment, fleet)
  const { order, sort, positions, setPositions, editing, cancel } = layout
  React.useEffect(() => {
    let e = new MutationObserver((e) => {
      let t = e.find((e) => e.target.matches(`[role=switch]`) && e.target.closest(`.node-controls`))?.target
      if (t) {
        playCue(t.getAttribute(`aria-checked`) === `true` ? `on` : `off`)
      }
    })
    e.observe(document.body, {
      subtree: true,
      attributes: true,
      attributeFilter: [`aria-checked`],
    })
    return () => e.disconnect()
  }, [])
  React.useEffect(() => {
    if (location.hash.includes(`nodos`)) {
      setTimeout(
        () =>
          document.getElementById(`fleettop`)?.scrollIntoView({
            block: `start`,
          }),
        500,
      )
    }
  }, [])
  let [dark, setDark] = React.useState(() => window.appearance46?.dark46() ?? false),
    [collapsed, setCollapsed] = React.useState(innerWidth < 1230),
    [picked, setPicked] = React.useState(null),
    reduceMotion = useReducedMotion(),
    dragged = React.useRef(null)
  const changeTheme = React.useCallback(
    (e, newMode) => {
      playCue(`theme`)
      const active = typeof newMode === 'boolean' ? newMode : !dark
      if (typeof newMode !== 'boolean') window.appearance46?.change46(active ? 'dark' : 'light')
      let t = () => {
        document.documentElement.classList.toggle(`dark`, active)
        setDark(active)
      }
      if (!document.startViewTransition || reduceMotion) {
        t()
        return
      }
      let n = e.currentTarget.getBoundingClientRect()
      document.documentElement.style.setProperty(`--beam-x`, n.left + n.width / 2 + `px`)
      document.documentElement.style.setProperty(`--beam-y`, n.top + n.height / 2 + `px`)
      document.startViewTransition(t)
    },
    [dark, reduceMotion],
  )
  React.useLayoutEffect(() => {
    document.documentElement.classList.toggle(`dark`, dark)
    document.documentElement.style.colorScheme = dark ? 'dark' : 'light'
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    return window.appearance46?.listen(dark, (el, val) =>
      changeTheme(
        {
          currentTarget: el,
        },
        val,
      ),
    )
  }, [dark, changeTheme])
  React.useEffect(() => {
    let narrow = window.innerWidth < 1230
    function syncRailWidth() {
      const next = window.innerWidth < 1230
      if (next === narrow) return
      narrow = next
      setCollapsed(next)
    }
    window.addEventListener(`resize`, syncRailWidth)
    return () => window.removeEventListener(`resize`, syncRailWidth)
  }, [])
  const [systemHost, setSystemHost] = React.useState(() =>
    history.state?.fromOverview ? equipmentFromUrl() : null,
  )
  // Los menús y diálogos se montan fuera de la vista. Se comparte su contexto sin recorrer el documento al medir cada texto.
  React.useLayoutEffect(() => {
    const root = document.documentElement
    const body = document.body
    const current = page === 6 && typeof section === 'string' ? section : ''
    root.dataset.workspace = body.dataset.workspace = ''
    root.dataset.mode = 'dashboard'
    root.dataset.page = routes[page]
    root.dataset.section = body.dataset.section = current
    root.toggleAttribute('data-chat-open', chatOpen)
    return () => {
      for (const key of ['workspace', 'mode', 'page', 'section', 'chatOpen']) delete root.dataset[key]
      delete body.dataset.workspace
      delete body.dataset.section
    }
  }, [page, section, chatOpen])
  const returnRoute = React.useRef(null)
  const [historyView, refreshHistoryView] = React.useReducer((value) => value + 1, 0)
  const historyOwner = React.useRef(null)
  React.useLayoutEffect(() => {
    if (!network.ready) return
    if (historyOwner.current !== null && historyOwner.current !== network.deployment) refreshHistoryView()
    historyOwner.current = network.deployment
  }, [network.ready, network.deployment])
  const setPage = React.useCallback((next) => {
    if (next === 0) keepOverview(true)
    setActivePage(next)
  }, [])
  const cancelOrdering = React.useEffectEvent(() => cancel())
  React.useEffect(() => {
    function route() {
      const next = pageFromUrl()
      const panel = next === 5
      const origin = history.state?.fromOverview && equipmentFromUrl()
      show37(panel || new URLSearchParams(location.search).get('panel') === 'notifications')
      cancelOrdering()
      setPicked(null)
      setPage(panel ? 0 : next)
      setSection(sectionFromUrl(sections39))
      setSystemHost(origin || null)
      if (next === 3) refreshHistoryView()
      if (next === 0 && returnRoute.current) {
        const point = returnRoute.current
        returnRoute.current = null
        requestAnimationFrame(() => {
          window.scrollTo({
            top: point.top,
            behavior: 'instant',
          })
          point.target?.focus({
            preventScroll: true,
          })
        })
      } else
        window.scrollTo({
          top: 0,
          behavior: 'instant',
        })
    }
    window.addEventListener(workspaceNavigationEvent, route)
    window.addEventListener('popstate', route)
    return () => {
      window.removeEventListener(workspaceNavigationEvent, route)
      window.removeEventListener('popstate', route)
    }
  }, [setPage])
  function exitSystem() {
    if (history.state?.fromOverview) history.back()
    else navigate(0)
  }
  function openSystem(index, target) {
    const host = index === 1 ? 'server' : 'gateway'
    returnRoute.current = {
      target,
      top: window.scrollY,
    }
    setSystemHost(host)
    setSection('system')
    setPage(6)
    updateRoute(6, 'system', host, true)
    window.scrollTo({
      top: 0,
      behavior: `instant`,
    })
    requestAnimationFrame(() =>
      document.querySelector(`.path6 h1`)?.focus({
        preventScroll: true,
      }),
    )
  }
  if (!access.read && editing) {
    cancel()
    setPicked(null)
  }
  function toggleEditing() {
    if (!editing) layout.start()
    else if (!layout.finish())
      toast.add({
        type: 'error',
        title: messages.network.storageError,
      })
    setPicked(null)
  }
  function navigate(e, n = null) {
    if (routes[e] && e !== 5 && protect39(() => navigate(e, n))) return
    if (e === 7 && !n && page !== 7) {
      const group = new URLSearchParams(location.search).get('group')
      n =
        manualTopic(
          systemHost ? 'settings' : routes[page],
          systemHost ? 'system' : section || 'home',
          group,
        ) ?? null
    }
    if (e === 6 && typeof n === 'string') {
      if (n === 'network') return navigate(0)
      if (openNotificationNode(n)) return
      if (n === 'firmware' || n.startsWith('firmware:')) {
        history.pushState(null, '', settingsDestinationPath(n))
        window.dispatchEvent(new Event(workspaceNavigationEvent))
        return
      }
    }
    if (e === 8 || e === 9) {
      location.assign(e === 8 ? '/logout' : '/setup')
      return
    }
    if (e === 5) {
      playCue('tap')
      show37(true)
      const url = new URL(location.href)
      url.searchParams.set('panel', 'notifications')
      history.replaceState(history.state, '', url)
      return
    }
    if (routes[e]) {
      if (systemHost && e === 0 && history.state?.fromOverview) {
        exitSystem()
        return
      }
      setSystemHost(null)
      returnRoute.current = null
      if (page !== e) playCue('tap')
      if (e === 3) refreshHistoryView()
      updateRoute(e, n)
      if (e === 6 && n === 'updates' && section === n) window.dispatchEvent(new Event(workspaceNavigationEvent))
      setSection(e === 3 || e === 6 || e === 7 ? n : null)
      setPage(e)
      cancel()
      window.scrollTo({
        top: 0,
        behavior: reduceMotion || [1, 2, 3, 4].includes(e) ? `instant` : `smooth`,
      })
    }
  }
  function moveHost(host, target) {
    if (target < 0 || target >= positions.length) return
    const next = positions.filter((index) => index !== host)
    next.splice(target, 0, host)
    setPositions(next)
  }
  React.useEffect(() => {
    let e = (e) => {
      if (e.key !== 'Escape' || !editing) return
      if (picked === null) cancelOrdering()
      else setPicked(null)
    }
    document.addEventListener(`keydown`, e)
    return () => document.removeEventListener(`keydown`, e)
  }, [editing, picked])
  return (
    <MotionConfig reducedMotion="user">
      <TooltipProvider delay={200}>
        <NetworkContext.Provider value={network}>
          <NotificationProvider ring={playCue}>
            <WorkspaceContext.Provider
              value={{
                section36:
                  page === 6 &&
                  !systemHost &&
                  [
                    'nodes',
                    'radio',
                    'mesh',
                    'system',
                    'wifi',
                    'ethernet',
                    'proxy',
                    'server',
                    'mqtt',
                    'database',
                    'certificates',
                    'smtp',
                    'ai',
                    'bacnet',
                    'external-mqtt',
                    'external-mcp',
                    'external-database',
                    'updates',
                    'system',
                    'maintenance',
                    'alarms',
                    'quarantine',
                    'backups',
                    'logs',
                    'diagnostic',
                    'account',
                    'users',
                    'about',
                    'timezone',
                    'appearance',
                  ].includes(section)
                    ? section
                    : null,
                onDirty39: mark39,
                openSystem,
                page: page,
                choose: navigate,
                indices: indices,
                setIndices: setIndices,
                qty: quantity,
                network,
                fleet: fleet,
                audible: audible,
                sound: setAudible,
                askLirki: chatOpen,
                setLirki: setChatOpen,
                dark: dark,
                theme: changeTheme,
                system: systemHost,
                exit6: exitSystem,
              }}
            >
              <NoticeContext.Provider value>
                <div className="trial v3 fresh">
                  <settingsViews.AdminConfirmation confirmation={leave39} close={() => setLeave39(null)} />
                  <navigationViews.Inbox37
                    visible={inbox37}
                    setVisible={(state) => {
                      show37(state)
                      if (!state) {
                        const url = new URL(location.href)
                        url.searchParams.delete('panel')
                        if (pageFromUrl() === 5) url.searchParams.set('screen', routes[page])
                        history.replaceState(history.state, '', url)
                      }
                    }}
                    choose={navigate}
                    fleet={fleet}
                    dark={dark}
                  />
                  <div
                    className={
                      `workspace mobileE37 ` +
                      (collapsed ? `compact ` : ``) +
                      (editing ? `editing ` : ``) +
                      (dark ? `night` : ``)
                    }
                  >
                    <DesktopNavigation
                      collapsed={collapsed}
                      choose={navigate}
                      page={page}
                      toggle={() => setCollapsed(!collapsed)}
                    />
                    <main className="canvas">
                      <div className="frame">
                        <WorkspaceHeading
                          page={page}
                          collapsed={collapsed}
                          dark={dark}
                          canArrange={access.read}
                          flip={toggleEditing}
                          edit={editing}
                          choose={navigate}
                          toggle={() => setCollapsed(!collapsed)}
                          tint={changeTheme}
                          reset={layout.reset}
                        />
                        {access.read && (
                          <AnimatePresence>
                            {editing && (
                              <motion.div
                                className="orderNote"
                                initial={{
                                  opacity: 0,
                                  height: 0,
                                }}
                                animate={{
                                  opacity: 1,
                                  height: `auto`,
                                }}
                                exit={{
                                  opacity: 0,
                                  height: 0,
                                }}
                              >
                                <span>{workspaceLabels.order}</span>
                              </motion.div>
                            )}
                          </AnimatePresence>
                        )}
                        {page === 7 && !systemHost && <Manual key={section || 0} topic={section} />}
                        <ConnectionProvider page={page === 6 && !systemHost ? section || 'home' : ''}>
                          {(systemHost || [1, 2, 3, 4, 6].includes(page)) && (
                            <RouteContent
                              key={page === 3 ? 'history-' + historyView : page}
                              initial={systemHost ? 'system' : section}
                              page={systemHost ? 6 : page}
                              dark={dark}
                              qty={quantity}
                              systemHost={systemHost || undefined}
                              onSystemHost={
                                systemHost
                                  ? (value) => {
                                      setSystemHost(value)
                                      updateRoute(6, 'system', value)
                                    }
                                  : undefined
                              }
                            />
                          )}
                          <div hidden={page !== 6 || !!systemHost || section !== 'mesh'}>
                            {page === 6 && !systemHost && section === 'mesh' && (
                              <settingsViews.Status52 kind="mesh">
                                <NetworkSettings
                                  page37={0}
                                  visible39={page === 6 && !systemHost && section === 'mesh'}
                                  mark39={mark39}
                                  resetMesh39={resetMesh39}
                                />
                              </settingsViews.Status52>
                            )}
                          </div>
                        </ConnectionProvider>
                        {page === 0 && !access.read && <ReadingAccess />}
                        {access.read && (overviewMounted || page === 0) && (
                          <div hidden={page !== 0}>
                            <div className="board equipment-grid">
                              {positions.map((e, t) => (
                                <motion.article
                                  layout={editing && !reduceMotion ? `position` : false}
                                  transition={{
                                    layout: movement,
                                  }}
                                  data-pos={t}
                                  data-unit={e}
                                  id={`device` + e}
                                  className={`unit unit` + e + (picked === e ? ` picked` : ``)}
                                  aria-label={hostLabels[e]}
                                  onDragOver={(e) => {
                                    if (editing) {
                                      e.preventDefault()
                                    }
                                  }}
                                  onDrop={(e) => {
                                    e.preventDefault()
                                    if (dragged.current !== null) {
                                      moveHost(dragged.current, t)
                                      setPicked(null)
                                      dragged.current = null
                                    }
                                  }}
                                  key={e}
                                >
                                  <WorkspaceCard className="shell">
                                    {editing && (
                                      <div
                                        className="movebar"
                                        draggable
                                        onDragStart={(t) => {
                                          dragged.current = e
                                          t.dataTransfer.setData(`text/plain`, String(e))
                                          setPicked(e)
                                        }}
                                        onDragEnd={() => {
                                          setPicked(null)
                                          dragged.current = null
                                        }}
                                      >
                                        <WorkspaceButton
                                          variant="ghost"
                                          className="handle"
                                          aria-label={workspaceLabels.move + ` · ` + hostLabels[e]}
                                          aria-pressed={picked === e}
                                          onClick={() => setPicked(picked === e ? null : e)}
                                          onKeyDown={(n) => {
                                            if (picked === e && n.key.startsWith(`Arrow`)) {
                                              n.preventDefault()
                                              moveHost(
                                                e,
                                                t + ([`ArrowLeft`, `ArrowUp`].includes(n.key) ? -1 : 1),
                                              )
                                            }
                                          }}
                                        >
                                          <GripVerticalIcon />
                                          {hostLabels[e]}
                                        </WorkspaceButton>
                                        <WorkspaceButton
                                          variant="ghost"
                                          aria-label={workspaceLabels.up + ` · ` + hostLabels[e]}
                                          disabled={t === 0}
                                          onClick={() => moveHost(e, t - 1)}
                                        >
                                          <ArrowUpIcon />
                                        </WorkspaceButton>
                                        <WorkspaceButton
                                          variant="ghost"
                                          aria-label={workspaceLabels.down + ` · ` + hostLabels[e]}
                                          disabled={t === 1}
                                          onClick={() => moveHost(e, t + 1)}
                                        >
                                          <ArrowDownIcon />
                                        </WorkspaceButton>
                                      </div>
                                    )}
                                    <div className="interior" inert={editing}>
                                      <HostCard n={e} />
                                    </div>
                                  </WorkspaceCard>
                                </motion.article>
                              ))}
                            </div>
                            <NetworkFleet
                              ord={order}
                              sort={sort}
                              edit={editing}
                              key={
                                network.deployment +
                                ':' +
                                fleet.map((node) => node.deviceUid ?? node.id).join(',')
                              }
                            />
                          </div>
                        )}
                      </div>
                    </main>
                  </div>
                  <AssistantLauncher />
                </div>
              </NoticeContext.Provider>
            </WorkspaceContext.Provider>
          </NotificationProvider>
        </NetworkContext.Provider>
      </TooltipProvider>
    </MotionConfig>
  )
}
function Application() {
  return (
    <SessionProvider>
      <WorkspaceRoot />
    </SessionProvider>
  )
}
export { Application }
