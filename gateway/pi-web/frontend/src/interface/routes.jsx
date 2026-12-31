import * as React from 'react'
import { settingsViews } from './view/settings-registry.js'
import { settingsLabels } from './view/formatting.js'
import { names44 } from './view/labels.js'
import { locationItem } from './view/protocols.js'
import { EquipmentIcon } from './view/overview.jsx'
import { WorkspaceContext } from './view/context.js'
import * as navigationViews from './view/navigation-index.js'
import { NetworkTopology } from './view/topology.jsx'
import { NodeMapWorkspace } from './view/node-map.jsx'
import { HistoricalData } from './view/historical-data.jsx'
import { ModbusConsole } from './view/modbus-console.jsx'
function NetworkPage39({ kind, qty, dark, choose, onDirty, systemHost, onSystemHost }) {
  React.useLayoutEffect(() => {
    if (!['timezone', 'appearance', 'users', 'account', 'about'].includes(kind)) return
    const section = document.querySelector('.network39[data-section39=' + kind + ']')
    if (!section) return
    section.dataset.pref46 = ''
    return () => {
      delete section.dataset.pref46
    }
  }, [kind])
  const Page =
    settingsViews[
      {
        nodes: 'Nodes39',
        firmware: 'Firmware39',
        radio: 'Radio39',
        wifi: 'Network43',
        ethernet: 'Network43',
        proxy: 'Services43',
        server: 'Services43',
        mqtt: 'Services43',
        database: 'Services43',
        certificates: 'Certificates43',
        smtp: 'Services43',
        ai: 'Assistant43',
        bacnet: 'Integration44',
        'external-mqtt': 'Integration44',
        'external-mcp': 'Integration44',
        'external-database': 'Database45',
        updates: 'Health45',
        system: 'Health45',
        maintenance: 'Health45',
        alarms: 'Events45',
        quarantine: 'Events45',
        backups: 'Backups45',
        logs: 'Trace45',
        diagnostic: 'Trace45',
        account: 'Account46',
        users: 'Users46',
        about: 'About46',
        timezone: 'Preferences46',
        appearance: 'Preferences46',
      }[kind]
    ]
  const go = React.useCallback((id) => choose(6, id), [choose])
  React.useLayoutEffect(() => () => onDirty(false), [onDirty])
  const label = names44[kind] || settingsLabels.pages.find((p) => p.id === kind).title
  return (
    <section className="network39" data-section39={kind} aria-label={label}>
      <h2 className="mobileHeading39">{label}</h2>
      {Page ? (
        <settingsViews.Status52 kind={kind} key={kind}>
          <Page
            kind={kind}
            qty={qty}
            dark={dark}
            go={go}
            onDirty={onDirty}
            {...(kind === 'system'
              ? {
                  systemHost,
                  onSystemHost,
                }
              : {})}
          />
        </settingsViews.Status52>
      ) : null}
    </section>
  )
}
import { useGeography } from './geography'
import { LoadingPanel } from '@/components/ui/workspace-loading'
import { exchangeScope } from './exchange-session'
import { useSession } from './session'
import { useOperationAccess } from '@/hooks/use-operation-access'
import { ReadingAccess } from '@/hooks/operation-access'
function RouteContent({ page: e, dark: t, qty: n, initial: r, systemHost, onSystemHost }) {
  const permissions = useOperationAccess()
  const nav36 = React.useContext(WorkspaceContext)
  const { account } = useSession()
  const scope = exchangeScope(nav36.network.deployment, account?.actorId)
  const i = React.useMemo(
    () => nav36.network.nodes.map((node) => locationItem(node, t)),
    [nav36.network.nodes, t],
  )
  const geo = useGeography(e, permissions.read, i)
  if ((e === 1 || e === 2) && permissions.read) {
    if (geo.error) return <p role="alert">{geo.error}</p>
    if (geo.loading) return <LoadingPanel />
  }
  if (!permissions.read && e >= 1 && e <= 4) return <ReadingAccess />
  if (e === 6) {
    if (
      [
        'nodes',
        'firmware',
        'radio',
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
      ].includes(r)
    ) {
      return (
        <NetworkPage39
          key={r}
          kind={r}
          qty={n}
          dark={t}
          choose={nav36.choose}
          onDirty={nav36.onDirty39}
          systemHost={systemHost}
          onSystemHost={onSystemHost}
        />
      )
    }
    if (r === 'mesh' || r === 'mqtt') return null
    return (
      <navigationViews.SettingsPlus
        standaloneServer={r === 'server'}
        Glyph={EquipmentIcon}
        nodes={i}
        dark={t}
        focusSection={r}
        onSection={(id) => nav36.choose(6, id)}
      />
    )
  }
  return e === 3 ? (
    <HistoricalData nodes={i} dark={t} initial={r} />
  ) : e === 4 ? (
    <ModbusConsole scope={scope} dark={t} key={scope} />
  ) : (
    <div className={`geo31 plus32 ` + (e === 1 ? `route32` : `place32`)} key={n}>
      {e === 1 ? (
        <NetworkTopology nodes={i} graph={geo.graph} gateway={nav36.network.gateway.name} dark={t} />
      ) : (
        <NodeMapWorkspace nodes={geo.points} Glyph={EquipmentIcon} />
      )}
    </div>
  )
}
export { RouteContent }
