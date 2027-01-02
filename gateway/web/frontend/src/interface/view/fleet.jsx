import {
  ArrowDown as ArrowDownIcon,
  ArrowUp as ArrowUpIcon,
  ChevronLeft as ChevronLeftIcon,
  ChevronRight as ChevronRightIcon,
  ChevronsLeft as ChevronsLeftIcon,
  ChevronsRight as ChevronsRightIcon,
  Search as SearchIcon,
  X as XIcon,
} from 'lucide-react'
import { useChatStorage } from '../chat-context'
import interfaceCopy from '@/locales/interface.catalog'
import { matchesNode } from '../node-filter'
import interfaceMessages from '@/locales/messages.catalog'
import * as React from 'react'
import { motion } from 'framer-motion'
import { WorkspaceButton, WorkspaceCard, WorkspaceInput } from './controls.jsx'
import { workspaceLabels, navigationItems, nodeLocationLabels, toolbarLabels } from './labels.js'
import { settingsViews } from './settings-registry.js'
import { settingsLabels } from './formatting.js'
import { LauncherPosition } from './launcher.jsx'
import { WorkspaceContext } from './context.js'
import { movement, networkFilters } from './protocols.js'
import { FilterOption, InlineSelection, LiveNode, NodeCard } from './nodes.jsx'
function Pager({ count: e, start: t, limit: n, set: r, thin: i = false }) {
  let a = Math.floor(t / n)
  let o = Math.max(1, Math.ceil(e / n))
  let s = (o - 1) * n
  return (
    <div className="stepper">
      {!i && (
        <WorkspaceButton
          variant="ghost"
          aria-label={toolbarLabels.first}
          disabled={a === 0}
          onClick={() => r(0)}
        >
          <ChevronsLeftIcon />
        </WorkspaceButton>
      )}
      <WorkspaceButton
        variant="ghost"
        aria-label={toolbarLabels.prev}
        disabled={a === 0}
        onClick={() => r(Math.max(0, t - n))}
      >
        <ChevronLeftIcon />
      </WorkspaceButton>
      <span aria-live="polite">
        {interfaceCopy.fleet.range
          .replace('{range}', e > 1 ? `${t + 1}–${Math.min(e, t + n)}` : String(e))
          .replace('{total}', String(e))}
      </span>
      <WorkspaceButton
        variant="ghost"
        aria-label={toolbarLabels.next}
        disabled={a + 1 >= o}
        onClick={() => r(t + n)}
      >
        <ChevronRightIcon />
      </WorkspaceButton>
      {!i && (
        <WorkspaceButton
          variant="ghost"
          aria-label={toolbarLabels.last}
          disabled={a + 1 >= o}
          onClick={() => r(s)}
        >
          <ChevronsRightIcon />
        </WorkspaceButton>
      )}
    </div>
  )
}
function AssistantLauncher() {
  const { askLirki: open, setLirki: setOpen, choose, page, section36 } = React.useContext(WorkspaceContext)
  const close = () => {
    setOpen(false)
    requestAnimationFrame(() =>
      document.querySelector('.lirki-tab,button.lirki')?.focus({
        preventScroll: true,
      }),
    )
  }
  const { chatKey, storage, position, savePosition } = useChatStorage()
  const title = section36
    ? settingsLabels.pages.find((p) => p.id === section36)?.title || navigationItems[page]
    : navigationItems[page]
  return (
    <React.Fragment>
      {!open && (
        <LauncherPosition
          open={() => setOpen(true)}
          top={88}
          key={'launcher:' + chatKey}
          storage={storage}
          position={position}
          savePosition={savePosition}
        />
      )}
      <settingsViews.Chat47
        open={open}
        close={close}
        choose={choose}
        page={page}
        section={section36}
        title={title}
        key={chatKey}
      />
    </React.Fragment>
  )
}
function NodeSearch({ value: e, change: t }) {
  return (
    <div className="nodeSearch">
      <SearchIcon />
      <WorkspaceInput
        value={e}
        aria-label={toolbarLabels.placeholder}
        placeholder={toolbarLabels.placeholder}
        onChange={(e) => t(e.target.value)}
      />
      {e && (
        <WorkspaceButton variant="ghost" aria-label={toolbarLabels.clear} onClick={() => t(``)}>
          <XIcon />
        </WorkspaceButton>
      )}
    </div>
  )
}
function NetworkFleet({ edit: e, ord: t, sort: n }) {
  let { qty: r, network } = React.useContext(WorkspaceContext)
  let [a, o] = React.useState(0)
  let [s, c] = React.useState(``)
  let [l, u] = React.useState([])
  let d =
    t.length === r
      ? t
      : Array.from(
          {
            length: r,
          },
          (e, t) => t,
        )
  let [f, p] = React.useState(0)
  let m = d.filter((index) => matchesNode(network.nodes[index], s, f))
  let h = m.slice(a, a + 4)
  if (h.some((index) => !l.includes(index))) u([...new Set([...l, ...h])])
  let g = d.filter((e) => l.includes(e) || h.includes(e))
  function _(e) {
    o(e)
    document.getElementById(`fleettop`)?.scrollIntoView({
      block: `start`,
    })
  }
  function v(e, t) {
    let i = d.indexOf(e)
    let o = i + t
    if (o < 0 || o >= r) return
    let s = [...d]
    ;[s[i], s[o]] = [s[o], s[i]]
    n(s)
    if (o < a || o >= a + 4) {
      _(Math.floor(o / 4) * 4)
    }
  }
  return (
    <React.Fragment>
      <div className="fleetHeading" id="fleettop">
        <h2>
          {toolbarLabels.nodes}
          {` `}
          <b className="countRoll" key={r}>
            {r}
          </b>
        </h2>
        <InlineSelection
          className="profile min-w-max"
          aria-label={networkFilters.scope}
          value={f}
          onChange={(e) => {
            p(+e.target.value)
            o(0)
          }}
        >
          {networkFilters.kinds.map((e, t) => (
            <FilterOption value={t} key={t}>
              {e}
            </FilterOption>
          ))}
        </InlineSelection>
        <NodeSearch
          value={s}
          change={(e) => {
            c(e)
            o(0)
          }}
        />
        <Pager count={m.length} start={a} limit={4} set={_} />
      </div>
      {!m.length && (
        <p role="status" className="nothing">
          {network.error || (r === 0 && network.catalogStatus === 'error')
            ? interfaceMessages.network.communication.nodeQueryError
            : !network.ready || (r === 0 && network.catalogStatus === 'loading')
              ? interfaceMessages.bench.loading
              : r === 0
                ? nodeLocationLabels.empty
                : toolbarLabels.none}
        </p>
      )}
      <div className="board equipment-grid units">
        {g.map((t) => {
          const node = network.nodes[t]
          const n = node.kind === 'supernode' ? 3 : 2
          const a = node.name
          const o = h.includes(t)
          return (
            <LiveNode node={node} key={JSON.stringify([node.deviceUid, node.origin])}>
              {o && (
                <motion.article
                  layout={e ? `position` : false}
                  transition={movement}
                  className={`unit unit` + n}
                  id={`device` + (node.origin + 1)}
                  aria-label={a}
                >
                  <WorkspaceCard className="shell">
                    {e && (
                      <div className="movebar">
                        <span>{a}</span>
                        <WorkspaceButton
                          variant="ghost"
                          aria-label={workspaceLabels.up + ` · ` + a}
                          disabled={!!s || !!f || d.indexOf(t) === 0}
                          onClick={() => v(t, -1)}
                        >
                          <ArrowUpIcon />
                        </WorkspaceButton>
                        <WorkspaceButton
                          variant="ghost"
                          aria-label={workspaceLabels.down + ` · ` + a}
                          disabled={!!s || !!f || d.indexOf(t) === r - 1}
                          onClick={() => v(t, 1)}
                        >
                          <ArrowDownIcon />
                        </WorkspaceButton>
                      </div>
                    )}
                    <div className="interior" inert={e}>
                      <NodeCard n={n} ix={t} edit={e} wrap={false} />
                    </div>
                  </WorkspaceCard>
                </motion.article>
              )}
            </LiveNode>
          )
        })}
      </div>
      {m.length > 4 && (
        <div className="endPages">
          <Pager count={m.length} start={a} limit={4} set={_} />
        </div>
      )}
    </React.Fragment>
  )
}
export { AssistantLauncher, NetworkFleet, NodeSearch, Pager }
