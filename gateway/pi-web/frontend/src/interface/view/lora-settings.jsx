import { LoadingPanel } from '@/components/ui/workspace-loading'
import {
  CalendarClock as CalendarClockIcon,
  Check as CheckIcon,
  LockKeyhole as LockKeyholeIcon,
  RadioTower as RadioTowerIcon,
  Save as SaveIcon,
  TriangleAlert as TriangleAlertIcon,
  Workflow as WorkflowIcon,
} from 'lucide-react'
import { useRadioNetwork } from '../settings/radio-network'
import interfaceCopy from '@/locales/interface.catalog'
import { activeLocale as viewerLocale } from '@/lib/locale'
import { sectionTitles } from '../settings/directory'
import * as React from 'react'
import { settingsLabels } from './formatting.js'
import { AdminField, DataTable, FieldHelpContext } from './settings-tools.jsx'
import { FilterOption, InlineSelection } from './nodes.jsx'
import { fieldMessages, toolbarLabels } from './labels.js'
import { NodeSearch, Pager } from './fleet.jsx'
import { hostLabels } from './protocols.js'
import { EquipmentIcon } from './overview.jsx'
import { WorkspaceButton, WorkspaceCard } from './controls.jsx'
import { Spinner } from '@/components/ui/spinner'
import { activeNodes, settingsViews } from './settings-registry.js'
import { Alert, AlertDescription } from './feedback.jsx'
import { validateNetworkFields } from './form-validation.js'
import { requestAudioContext, playCue } from './audio.js'
function MigrationList({ rows, pending41, active41, copy41 }) {
  const e = rows.length
  let [t, n] = React.useState(0)
  let [r, i] = React.useState(``)
  let [a, o] = React.useState(0)
  let area41 = React.useRef(null)
  let s = pending41
  let query = r.trim().toLocaleLowerCase(viewerLocale)
  let l = rows.filter(
    (node) =>
      (!query ||
        String(node.id).includes(query) ||
        node.name.toLocaleLowerCase(viewerLocale).includes(query)) &&
      (a === 0 || node.confirmed === (a === 1)),
  )
  if (t && t >= l.length) n(Math.max(0, 6 * Math.floor((l.length - 1) / 6)))
  React.useLayoutEffect(() => {
    if (area41.current) area41.current.style.minHeight = ''
  }, [a, r])
  return (
    <div ref={area41} className="fleet41" data-pending41={a === 2}>
      <div className="fleetHeading">
        <InlineSelection
          aria-label={settingsLabels.status}
          value={a}
          onChange={(e) => {
            o(+e.target.value)
            n(0)
          }}
        >
          {[
            toolbarLabels.all + ` · ` + e,
            (active41 ? copy41.found : toolbarLabels.ready) + ` · ` + (e - s),
            toolbarLabels.pending + ` · ` + s,
          ].map((e, t) => (
            <FilterOption value={t} key={t}>
              {e}
            </FilterOption>
          ))}
        </InlineSelection>
        <NodeSearch
          value={r}
          change={(e) => {
            i(e)
            n(0)
          }}
        />
        <Pager count={l.length} start={l.length ? t : 0} limit={6} set={n} thin />
      </div>
      {l.length ? (
        <DataTable
          label={settingsLabels.mesh.progress}
          rows={l.slice(t, t + 6).map((node) => [node.name, node.label, node.id, node.confirmed])}
          rowKey={(e) => String(e[2])}
          columns={[
            {
              key: `name`,
              label: settingsLabels.firmware.node,
              primary: true,
              render: (e) => e[0],
            },
            {
              key: `status`,
              label: settingsLabels.status,
              render: (e) => <span className={e[3] ? 'good' : 'wait'}>{e[1]}</span>,
            },
          ]}
        />
      ) : (
        <p role="status">{a === 2 && s === 0 ? copy41.noPending : toolbarLabels.none}</p>
      )}
    </div>
  )
}
const radioGroups = [
  [0, [`r-region`, `r-freq`, `r-bw`, `r-sf`], RadioTowerIcon],
  [1, [`r-netid`, `r-ttl`], WorkflowIcon],
  [2, [`r-sec`, `r-seckey`], LockKeyholeIcon],
]
function RadioNetworkDiagram({ base: t, changed, busy, rev, aim }) {
  const count = activeNodes.length
  const label = count === 1 ? hostLabels[2] : toolbarLabels.nodes
  const l =
    t['r-region'] +
    ' · ' +
    new Intl.NumberFormat(viewerLocale, {
      maximumFractionDigits: 6,
    }).format(Number(t[`r-freq`]) / 1e6) +
    ` MHz`
  return (
    <div className={['compactFlow', 'aim-' + (aim || 'rest'), busy && 'test', changed && 'dirty'].filter(Boolean).join(' ')}>
      <div className="rootDevice">
        <EquipmentIcon type={0} />{hostLabels[0]}<small>{l}</small>
      </div>
      <div className="connector direct6" aria-hidden="true">
        <span><i className="flowDot23" key={[busy, rev].join('-')} /></span>
      </div>
      <div className="targetDevice">
        <EquipmentIcon type={2} /><b className="countRoll" key={count}>{count}</b>{' '}{label.toLocaleLowerCase(viewerLocale)}
      </div>
    </div>
  )
}
function RadioAction({
  kind: e,
  label: t,
  icon: Element,
  action: r,
  waiting: i,
  complete: a,
  busy: o,
  preview: s,
}) {
  return (
    <WorkspaceButton
      className={`actionKey ` + e + (a ? ` completed` : ``)}
      onPointerEnter={() => s(e)}
      onPointerLeave={() => s(``)}
      onFocus={() => s(e)}
      onBlur={() => s(``)}
      onClick={r}
      disabled={!!o}
      aria-busy={!!i}
    >
      <span className="actIcon" key={i ? `pending` : a ? `ok` : `idle`}>
        {i ? <Spinner /> : a ? <CheckIcon /> : <Element />}
      </span>
      <span>{t}</span>
    </WorkspaceButton>
  )
}
function NetworkSettings({ visible39, mark39, resetMesh39 }) {
  const mesh = useRadioNetwork(activeNodes)
  const { base: i, values: o, active: f, busy: m, completed: g, scheduled: scheduled41, changed: w } = mesh
  const [c, l] = React.useState({})
  const [u, d] = React.useState(null)
  const [v, y] = React.useState(0)
  const [b, S] = React.useState('')
  const T = settingsLabels.mesh
  const copy41 = interfaceCopy.radioNetwork
  const panel41 = React.useRef(null)
  const actions41 = React.useRef(null)
  const C = fieldMessages.sections['cfg-red-lora']
  const pending41 = mesh.pending
  const state41 = mesh.phase
  React.useLayoutEffect(() => {
    if (!visible39) return
    mark39(!f && w.length > 0)
    return () => mark39(false)
  }, [visible39, mark39, w.length, f])
  React.useImperativeHandle(
    resetMesh39,
    () =>
      !visible39
        ? null
        : () => {
            mesh.reset()
            l({})
          },
    [visible39, mesh],
  )
  function D(name, value) {
    l((previous) => ({
      ...previous,
      [name]: undefined,
    }))
    mesh.edit(name, value)
  }
  function O() {
    let e = validateNetworkFields(o, fieldMessages.fields, C, settingsLabels.validation)
    for (const name of C) {
      if (fieldMessages.fields[name].type === 'number' && String(o[name] ?? '').trim() === '')
        e[name] = settingsLabels.validation.required
    }
    if (o['r-sec'] && !/^[0-9a-f]{32}$/i.test(o['r-seckey'] || ''))
      e['r-seckey'] = fieldMessages.fields['f-seckey'].placeholder
    l(e)
    let t = Object.keys(e)[0]
    if (t) {
      document.getElementById(`admin-` + t)?.focus()
    }
    return !t
  }
  const operations41 = scheduled41
    ? [
        ['continue', T.continue, copy41.continue],
        ['abort', T.abort, copy41.abort],
      ]
    : mesh.switched
      ? [
          ['rescue', T.rescue],
          ['close', copy41.finish, pending41 ? copy41.close : copy41.finished],
        ]
      : []
  function operation41(id, title, detail) {
    if (id === 'rescue') {
      if (pending41) k(id)
      return
    }
    d({
      title,
      confirm: title,
      detail,
      danger: id === 'abort',
      execute: () => k(id),
    })
  }
  function showPanel41() {
    const node = panel41.current
    if (!node || !node.getClientRects().length) return
    node.querySelector('h3').focus({
      preventScroll: true,
    })
    node.scrollIntoView({
      block: window.innerWidth <= 760 ? 'start' : 'nearest',
      behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
    })
  }
  React.useLayoutEffect(() => {
    if (!scheduled41 || g !== 'plan') return
    const frame = requestAnimationFrame(showPanel41)
    return () => cancelAnimationFrame(frame)
  }, [scheduled41, g])
  async function k(id) {
    if (m || mesh.blocked) return
    requestAudioContext()
    y((rev) => rev + 1)
    const ok = await mesh.submit(id)
    playCue(ok ? 'success' : 'error')
    y((rev) => rev + 1)
    if (ok && ['close', 'abort'].includes(id))
      requestAnimationFrame(() => actions41.current?.querySelector('button')?.focus())
  }
  function renderPanel41() {
    const el = React.createElement
    return el(
      WorkspaceCard,
      {
        className: 'progressJob',
        ref: panel41,
      },
      el(
        'h3',
        {
          tabIndex: -1,
        },
        T.progress,
      ),
      el(
        'p',
        {
          className: 'stage41',
          role: 'status',
        },
        state41,
      ),
      el(MigrationList, {
        rows: mesh.rows,
        pending41,
        active41: !scheduled41,
        copy41,
      }),
      el(
        'div',
        {
          className: 'phaseActions41',
        },
        operations41.map(([id, label, description], index) =>
          el(
            WorkspaceButton,
            {
              key: index,
              disabled: mesh.blocked || (id === 'rescue' && !mesh.canRescue),
              variant: index === 0 ? 'default' : 'outline',
              'data-mesh41': id,
              'aria-busy': id === m,
              onClick: () => operation41(id, label, description),
            },
            label,
          ),
        ),
      ),
    )
  }
  function j(id, label) {
    if (!mesh.blocked && O()) operation41(id, label, T.warning)
  }
  const M = [
    ['local', T.local, SaveIcon],
    ['plan', T.schedule, CalendarClockIcon],
  ]
  const fields = [copy41.radio, copy41.routing, copy41.security]
  if (mesh.loading) return <LoadingPanel />
  if (!mesh.validSource) return <p role="alert">{mesh.warning}</p>
  return (
    <div className="settingsWrap mesh39 meshActions41">
      <WorkspaceCard className="settingsPaper mesh">
        <div className="formHead">
          <div className="formTitle">{[<h2 key="h2-1">{sectionTitles.mesh}</h2>]}</div>
          <RadioNetworkDiagram
            base={i}
            changed={!f && !!w.length}
            busy={m}
            rev={v}
            aim={m || b}
            key={visible39 ? 'active' : 'idle'}
          />
        </div>
        <div className="formRight">
          <div className="formFields">
            <div className="fieldsHead">
              <h3>{T.parameters}</h3>
              <span className="snapshot" role="status" key={w.length}>
                <i />
                {scheduled41
                  ? copy41.planned
                  : mesh.rescuing
                    ? copy41.searching
                    : w.length
                      ? copy41.changes + ' · ' + w.length
                      : copy41.normal}
              </span>
            </div>
            <FieldHelpContext.Provider value={c}>
              {radioGroups.map(([t, n, Element]) => (
                <section className={`fieldset group` + t} key={t}>
                  <h4>
                    <Element />
                    {fields[t]}
                  </h4>
                  <div className="options">
                    {n.map((t) => (
                      <div className={`entry key-` + t + (o[t] === i[t] ? `` : ` modified`)} key={t}>
                        {[
                          <AdminField
                            name={t}
                            values={
                              t === 'r-seckey' && o[t] === i[t]
                                ? {
                                    ...o,
                                    [t]: '',
                                  }
                                : o
                            }
                            set={D}
                            disabled={!!m || !!f || !mesh.writable}
                            key="AdminField-1"
                          />,
                        ]}
                      </div>
                    ))}
                  </div>
                </section>
              ))}
            </FieldHelpContext.Provider>
          </div>
          <Alert className="formWarn">
            <TriangleAlertIcon />
            <AlertDescription>{mesh.warning}</AlertDescription>
          </Alert>
        </div>
        {mesh.writable && (
          <div className="formActions" ref={actions41}>
            <span aria-hidden />
            {M.map(([e, t, n]) => (
              <RadioAction
                kind={e}
                label={t}
                icon={n}
                waiting={m === e}
                complete={g === e}
                action={() => j(e, t)}
                busy={mesh.blocked || !!f || !w.length}
                preview={S}
                key={e}
              />
            ))}
          </div>
        )}
      </WorkspaceCard>
      {f && renderPanel41()}
      <settingsViews.AdminConfirmation confirmation={u} close={() => d(null)} />
    </div>
  )
}
export { NetworkSettings }
