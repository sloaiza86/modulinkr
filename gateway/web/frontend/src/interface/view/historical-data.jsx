import { useOperationAccess } from '@/hooks/use-operation-access'
import {
  BookmarkCheck as BookmarkCheckIcon,
  Bookmark as BookmarkIcon,
  ChevronDown as ChevronDownIcon,
  ChevronRight as ChevronRightIcon,
  Download as DownloadIcon,
  ListFilter as ListFilterIcon,
  Save as SaveIcon,
  Trash as TrashIcon,
} from 'lucide-react'
import { historySelectionColors, historyUnitLabel } from '@/review/history-model'
import interfaceCopy from '@/locales/interface.catalog'
import { useHistoryCatalog, useHistorySeries, useSavedViews, initialSelection } from '../history'
import * as React from 'react'
import { visualLabels, networkText } from './labels.js'
import {
  settingsLabels,
  deviceLabels,
  humidityLabel,
  messages,
  resolveDateLocale,
  isWriteRecord,
} from './formatting.js'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Field,
  FieldLabel,
  ToggleGroup,
  ToggleGroupItem,
  WorkspaceButton,
  WorkspaceCard,
  WorkspaceInput,
} from './controls.jsx'
import {
  WorkspaceCollapsible,
  WorkspaceCollapsibleContent,
  WorkspaceCollapsibleTrigger,
} from './activity.jsx'
import { LoadingPanel } from '@/components/ui/workspace-loading'
import { Checkbox, FailurePanel, Sheet } from './settings-tools.jsx'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  PickerField,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from './overlays.jsx'
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  WorkspaceAlertDialog,
  WorkspaceAlertDialogAction,
  WorkspaceAlertDialogCancel,
  WorkspaceAlertDialogContent,
  WorkspaceAlertDialogDescription,
  WorkspaceAlertDialogFooter,
  WorkspaceAlertDialogHeader,
  WorkspaceAlertDialogTitle,
} from './feedback.jsx'
import { periodRange } from './periods.js'
import { HistoryStatus, PeriodSelector, TransitionProvider } from './trends.jsx'
import { WriteTable } from './write-history.jsx'
import { HistoryPlot } from './history-chart.jsx'
import { HistoryPeriod } from './period.jsx'
import { WorkspaceContext } from './context.js'
const navigationLabels = interfaceCopy.navigation
const historyLabels = networkText.visualization
const networkLabels = messages.network
const historyDateFormat = resolveDateLocale({
  day: `numeric`,
  month: `short`,
  year: `numeric`,
  hour: `2-digit`,
  minute: `2-digit`,
})
const normalizeSearch = (e) =>
  String(e)
    .normalize(`NFD`)
    .replace(/\p{Diacritic}/gu, ``)
    .toLowerCase()
function HistoryPicker({
  pending,
  items: e,
  ids: t,
  select: n,
  query: r,
  search: i,
  mode: a,
  group: o,
  filter: s,
  toggle: c,
  mobile: l = false,
}) {
  let u = React.useId()
  let d = React.useMemo(() => new Set(t), [t])
  let f = normalizeSearch(r.trim())
  let p = React.useMemo(
    () =>
      deviceLabels(
        e.filter((e) =>
          s && !d.has(e.id)
            ? false
            : !f ||
              normalizeSearch(
                [
                  e.node,
                  e.device,
                  e.name,
                  historyUnitLabel(e, interfaceCopy.geo),
                  isWriteRecord(e.id) ? settingsLabels.node.writes : historyLabels.measures,
                ].join(` `),
              ).includes(f),
        ),
        a === `name`,
      ),
    [e, s, d, f, a],
  )
  return (
    <React.Fragment>
      <div className="search34">
        <PickerField id={u + `search`} label={historyLabels.search} value={r} onValueChange={i} />
        <ToggleGroup
          spacing={0}
          value={[a]}
          onValueChange={(e) => e[0] && o(e[0])}
          aria-label={historyLabels.group}
        >
          <ToggleGroupItem value="node">{historyLabels.byNode}</ToggleGroupItem>
          <ToggleGroupItem value="name">{historyLabels.byMeasure}</ToggleGroupItem>
        </ToggleGroup>
        <Field orientation="horizontal">
          <Checkbox id={u + `only`} checked={s} onCheckedChange={c} />
          <FieldLabel htmlFor={u + `only`}>{historyLabels.onlySelected}</FieldLabel>
        </Field>
      </div>
      <div data-measure-list className="choices34">
        {pending ? <LoadingPanel /> : !p.length && <p>{historyLabels.noMatch}</p>}
        {!pending && p.map(({ key: e, title: t, devices: r }, i) => {
          let o = r.flatMap((e) => e.entries).filter((e) => d.has(e.id)).length
          return (
            <WorkspaceCollapsible
              defaultOpen={!!o || i === 0 || !!f || s}
              key={a + `:` + e + `:` + !!f + `:` + s}
            >
              <WorkspaceCollapsibleTrigger render={<WorkspaceButton variant="ghost" size="sm" />}>
                <ChevronRightIcon aria-hidden />
                <span>{t}</span>
                {!!o && <b>{o}</b>}
              </WorkspaceCollapsibleTrigger>
              <WorkspaceCollapsibleContent>
                {r.map(({ id: e, device: r, entries: i }) => (
                  <div data-history-device={r} key={e}>
                    {r && <div className="device34">{r}</div>}
                    {[false, true].map((e) => {
                      let o = i.filter((t) => isWriteRecord(t.id) === e)
                      let s = e ? settingsLabels.node.writes : historyLabels.measures
                      return o.length ? (
                        <fieldset key={s}>
                          <legend>{s}</legend>
                          {o.map((e) => {
                            let i = u + e.id
                            return (
                              <Field orientation="horizontal" key={e.id}>
                                <Checkbox
                                  id={i}
                                  checked={d.has(e.id)}
                                  onCheckedChange={(t) =>
                                    n((n) => (t ? [...n, e.id] : n.filter((t) => t !== e.id)))
                                  }
                                />
                                <FieldLabel htmlFor={i}>
                                  <span className="sr-only">
                                    {[t, r, s].filter(Boolean).join(` · `)}
                                    {` `}
                                  </span>
                                  <span>{a === `node` ? e.name : e.node}</span>
                                  {e.unit && <small>{humidityLabel(historyUnitLabel(e, interfaceCopy.geo))}</small>}
                                </FieldLabel>
                              </Field>
                            )
                          })}
                        </fieldset>
                      ) : null
                    })}
                  </div>
                ))}
              </WorkspaceCollapsibleContent>
            </WorkspaceCollapsible>
          )
        })}
      </div>
      <div className="clear34">
        <WorkspaceButton variant="ghost" size="sm" disabled={!t.length} onClick={() => n([])}>
          {historyLabels.clearSelection}
        </WorkspaceButton>
        {l && <SheetClose render={<WorkspaceButton size="sm" />}>{historyLabels.selectionDone}</SheetClose>}
      </div>
    </React.Fragment>
  )
}
function HistoricalData({ initial: n }) {
  const { network, askLirki } = React.useContext(WorkspaceContext)
  const results = React.useRef(null)
  React.useLayoutEffect(() => {
    const panel = results.current
    if (!panel || askLirki) return
    // Se reserva solo el espacio horizontal que ocupa Lirki, sin mover el gráfico al arrastrarlo.
    const measure = () => {
      const launcher = document.querySelector('[data-lirki-toggle]')
      if (!launcher) return
      const inset = panel.getBoundingClientRect().right - launcher.getBoundingClientRect().left
      panel.style.setProperty('--history-inset', Math.max(0, inset) + 'px')
    }
    const observer = new ResizeObserver(measure)
    observer.observe(panel)
    window.addEventListener('resize', measure)
    measure()
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [askLirki])
  const { views: _, save: saveViews, canSave } = useSavedViews(network.deployment)
  const [s, c] = React.useState(() =>
    n?.period?.start == null ? periodRange('now-24h', Date.now()) : n.period,
  )
  const { items: r, catalog, options } = useHistoryCatalog(s)
  const [selection, a] = React.useState(() =>
    n?.node != null || n?.channel != null || n?.channels?.length ? null : [],
  )
  const i = React.useMemo(() => {
    if (selection !== null) return selection
    if (!catalog.data && !n?.channels?.length) return []
    return initialSelection(r, catalog.data ?? [], n)
  }, [selection, r, catalog.data, n])
  if (selection === null && catalog.data && options.data) a(i)
  const [previousColors, setColors] = React.useState(() => new Map())
  const colors = historySelectionColors(i.filter(id => !isWriteRecord(id)), previousColors)
  if (colors !== previousColors) setColors(colors)
  const { exportData } = useOperationAccess()
  const { history, samples: N, timeline, download, exportFailed, exporting } = useHistorySeries(i, s)
  const P = timeline.data ?? []
  const failed = catalog.error || history.error
  const loading = history.loading
  let [l, u] = React.useState(``)
  let [d, f] = React.useState(`node`)
  let [p, m] = React.useState(false)
  let [h, g] = React.useState(false)
  let [y, b] = React.useState(``)
  let [S, C] = React.useState(``)
  let [w, T] = React.useState(``)
  let [E, D] = React.useState(``)
  let O = React.useId()
  let k = React.useMemo(() => {
    let e = new Set(i)
    return r.filter((t) => e.has(t.id))
  }, [r, i])
  let A = React.useMemo(() => k.filter((e) => !isWriteRecord(e.id)), [k])
  let j = React.useMemo(() => k.filter((e) => isWriteRecord(e.id)), [k])
  let F = A.some((item) => N[item.id]?.some((point) => point.value != null))
  let I = (i.length === 1 ? historyLabels.oneSelected : historyLabels.selected).replace(
    `{count}`,
    String(i.length),
  )
  let L = {
    pending: (catalog.loading && !catalog.data) || (options.loading && !options.data),
    items: r,
    ids: i,
    select: (update) => a((current) => (typeof update === 'function' ? update(current ?? i) : update)),
    query: l,
    search: u,
    mode: d,
    group: f,
    filter: p,
    toggle: m,
  }
  function R(e = false) {
    let t = w.trim()
    if (!e && (!t || _.some((e) => normalizeSearch(e.name) === normalizeSearch(t)))) {
      D(navigationLabels.replacement)
      return
    }
    let n = Date.now().toString(36)
    let r = e
      ? _.filter((e) => e.id !== y)
      : [
          ..._,
          {
            id: n,
            name: t,
            ids: i,
            period: s,
          },
        ]
    try {
      saveViews(r)
      b(e ? `` : n)
      C(``)
      D(``)
    } catch {
      D(e ? navigationLabels.removeError : navigationLabels.saveError)
    }
  }
  let z = _.find((e) => e.id === y)?.name
  const B = React.useCallback(
    (view) => {
      a(initialSelection(r, catalog.data ?? [], { channels: view.ids }))
      c(view.period.preset === 'custom' ? view.period : periodRange(view.period.preset, Date.now()))
      b(view.id)
      u('')
      m(false)
    },
    [r, catalog.data],
  )
  let V = F || P.length > 0
  return (
    <section className="history34" aria-label={historyLabels.title}>
      <WorkspaceCard className="tool34">
        <div className="time34">
          <strong>
            {s.preset === `custom` ? historyLabels.custom : networkLabels.historyPeriod.presets[s.preset]}
          </strong>
          <span>{historyDateFormat.formatRange(s.start, s.end)}</span>
        </div>
        <div className="range34">
          <PeriodSelector period={s} onChange={c} />
        </div>
        <div className="tools34">
          <Sheet open={h} onOpenChange={g}>
            <SheetTrigger render={<WorkspaceButton variant="outline" size="sm" className="open34" />}>
              <ListFilterIcon data-icon="inline-start" />
              {historyLabels.measuresCount.replace(`{count}`, String(i.length))}
            </SheetTrigger>
            <SheetContent side="right" className="sheet34">
              <SheetHeader>
                <SheetTitle>{historyLabels.selectionTitle}</SheetTitle>
                <SheetDescription>{I}</SheetDescription>
              </SheetHeader>
              <HistoryPicker {...L} mobile />
            </SheetContent>
          </Sheet>
          <div className="calendar34">
            <HistoryPeriod period={s} onChange={c} />
          </div>
          <DropdownMenu>
            <DropdownMenuTrigger
              render={<WorkspaceButton variant="outline" size="sm" aria-label={historyLabels.savedViews} />}
            >
              {z ? <BookmarkCheckIcon /> : <BookmarkIcon />}
              <span>{historyLabels.savedViews}</span>
              <ChevronDownIcon />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuGroup>
                <DropdownMenuLabel>{historyLabels.savedViews}</DropdownMenuLabel>
                {_.length ? (
                  _.map((e) => (
                    <DropdownMenuItem onClick={() => B(e)} key={e.id}>
                      {e.id === y && <BookmarkCheckIcon />}
                      {e.name}
                    </DropdownMenuItem>
                  ))
                ) : (
                  <DropdownMenuItem disabled>{historyLabels.noViews}</DropdownMenuItem>
                )}
              </DropdownMenuGroup>
              <DropdownMenuSeparator />
              <DropdownMenuGroup>
                <DropdownMenuItem
                  disabled={!i.length || !canSave}
                  onClick={() => {
                    D(``)
                    T(``)
                    C(`save`)
                  }}
                >
                  <SaveIcon />
                  {historyLabels.saveView}
                </DropdownMenuItem>
                {y && (
                  <DropdownMenuItem
                    onClick={() => {
                      D(``)
                      C(`delete`)
                    }}
                  >
                    <TrashIcon />
                    {historyLabels.deleteView}
                  </DropdownMenuItem>
                )}
              </DropdownMenuGroup>
            </DropdownMenuContent>
          </DropdownMenu>
          {exportData && (!j.length || A.length > 0) && (
            <WorkspaceButton
              size="sm"
              variant="outline"
              disabled={!F || exporting}
              className="download34"
              aria-label={j.length ? historyLabels.readingsCsv : historyLabels.download}
              onClick={download}
            >
              <DownloadIcon />
              <span>{j.length ? historyLabels.readingsCsv : historyLabels.download}</span>
            </WorkspaceButton>
          )}
        </div>
      </WorkspaceCard>
      <div className="body34">
        <div ref={results} className="results34" data-export-failed={exportFailed || undefined}>
          {exportFailed && (
            <FailurePanel
              title={visualLabels.writeHistory.exportError}
              description={visualLabels.writeHistory.retryHelp}
              onRetry={download}
            />
          )}
          {options.error && (
            <FailurePanel
              title={visualLabels.writeHistory.error}
              description={visualLabels.writeHistory.retryHelp}
              onRetry={options.refresh}
            />
          )}
          <TransitionProvider>
            {failed || loading ? (
              <WorkspaceCard className="none34">
                <HistoryStatus state={failed ? 'error' : 'loading'} />
              </WorkspaceCard>
            ) : V ? (
              <HistoryPlot
                selected={A}
                writes={P}
                samples={N}
                period={s}
                colors={colors}
                axisWidth={74}
                independentSources={A.some((e) => e.channel < 0)}
                key={A.map((e) => e.id).join(`-`)}
              />
            ) : A.length || !j.length ? (
              <WorkspaceCard className="none34">
                <Empty>
                  <EmptyHeader>
                    <EmptyTitle>
                      {i.length ? historyLabels.noSamples : historyLabels.selectMeasure}
                    </EmptyTitle>
                    <EmptyDescription>
                      {i.length ? historyLabels.noSamplesHelp : historyLabels.selectHelp}
                    </EmptyDescription>
                  </EmptyHeader>
                  {!i.length && (
                    <WorkspaceButton className="open34" onClick={() => g(true)}>
                      {historyLabels.chooseMeasures}
                    </WorkspaceButton>
                  )}
                </Empty>
              </WorkspaceCard>
            ) : null}
          </TransitionProvider>
          {!!j.length && (
            <div className="orders34">
              <WriteTable page={timeline} key={j.map((e) => e.id).join(`/`) + s.start + s.end} />
            </div>
          )}
        </div>
        <WorkspaceCard className="filters34">
          <div className="filterTitle34">
            <h2>{historyLabels.selectionTitle}</h2>
            <span aria-label={I}>{i.length}</span>
          </div>
          <HistoryPicker {...L} />
        </WorkspaceCard>
      </div>
      <Dialog open={S === `save`} onOpenChange={(e) => !e && C(``)}>
        <DialogContent className="saveView47">
          <DialogHeader>
            <DialogTitle>{historyLabels.saveView}</DialogTitle>
            <DialogDescription>{historyLabels.saveDialogHelp}</DialogDescription>
          </DialogHeader>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              R()
            }}
          >
            <Field>
              <FieldLabel htmlFor={O}>{historyLabels.viewName}</FieldLabel>
              <WorkspaceInput
                id={O}
                value={w}
                onChange={(e) => {
                  T(e.target.value)
                  D(``)
                }}
                autoFocus
                maxLength={96}
              />
              {E && <p role="alert">{E}</p>}
            </Field>
            <DialogFooter className="mt-4">
              <WorkspaceButton variant="outline" type="button" onClick={() => C(``)}>
                {networkText.common.cancel}
              </WorkspaceButton>
              <WorkspaceButton type="submit" disabled={!w.trim()}>
                {[<SaveIcon data-icon="inline-start" aria-hidden key="SaveIcon-1" />, historyLabels.save]}
              </WorkspaceButton>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
      <WorkspaceAlertDialog open={S === `delete`} onOpenChange={(e) => !e && C(``)}>
        <WorkspaceAlertDialogContent>
          <WorkspaceAlertDialogHeader>
            <WorkspaceAlertDialogTitle>
              {historyLabels.delete}
              {` · `}
              {z}
            </WorkspaceAlertDialogTitle>
            <WorkspaceAlertDialogDescription>
              {historyLabels.deleteDialogHelp}
            </WorkspaceAlertDialogDescription>
          </WorkspaceAlertDialogHeader>
          {E && <p role="alert">{E}</p>}
          <WorkspaceAlertDialogFooter>
            <WorkspaceAlertDialogCancel>{networkText.common.cancel}</WorkspaceAlertDialogCancel>
            <WorkspaceAlertDialogAction
              variant="destructive"
              onClick={(e) => {
                e.preventDefault()
                R(true)
              }}
            >
              {historyLabels.delete}
            </WorkspaceAlertDialogAction>
          </WorkspaceAlertDialogFooter>
        </WorkspaceAlertDialogContent>
      </WorkspaceAlertDialog>
    </section>
  )
}
export { HistoricalData }
