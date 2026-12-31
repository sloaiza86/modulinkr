import {
  ArrowUpRight as ArrowUpRightIcon,
  CircleCheck as CircleCheckIcon,
  Clock3 as Clock3Icon,
  Database as DatabaseIcon,
  Maximize2 as Maximize2Icon,
  Server as ServerIcon,
  TriangleAlert as TriangleAlertIcon,
} from 'lucide-react'
import { useIndicatorTrend, nodeTimes, linkState } from '../network'
import { formatMeasurement, measurementLocale } from '@/lib/measurement'
import * as React from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { ResponsiveContainer, Tooltip, CartesianGrid, XAxis, YAxis, AreaChart } from 'recharts'
import { settingsRoutes, workspaceLabels, overviewLabels } from './labels.js'
import { panelTransition, navigationIcons, artwork } from './protocols.js'
import { ProtocolIndicator, WorkspaceButton } from './controls.jsx'
import { HeaderButton } from './toolbar.jsx'
import { WorkspaceContext } from './context.js'
import { AnimatedBands, HostResourceMetric } from './availability.jsx'
import { equipmentPercentAxis, equipmentTrace } from '@/lib/equipment-trace'
import { EquipmentLine, EquipmentTooltip, HistoryStatus } from './trends.jsx'
import { playCue } from './audio.js'
import { availabilityMinimum } from '@/lib/system-readings'
import { availabilityCritical, availabilityObjective, coverageCritical } from '@/lib/metric-levels'
import { resourceThresholds } from './series.js'
const hourMilliseconds = 36e5
const intervalHours = [1, 24, 168, 720]
const formatResource = (e) =>
  e == null
    ? workspaceLabels.gap
    : new Intl.NumberFormat(measurementLocale, {
        maximumFractionDigits: 2,
      }).format(e)
function EquipmentIcon({ type: e }) {
  return (
    <span className={`identity logo` + e} aria-hidden>
      {e === 1 ? (
        <ServerIcon />
      ) : e === 0 ? (
        <img src={artwork.glyphs[1][0]} alt="" />
      ) : (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M6 8V2.4" stroke="var(--gold)" strokeWidth="2.4" />
          {e === 3 && <path d="M18 8V2.4" stroke="var(--gold)" strokeWidth="2.4" />}
          <rect x="5.6" y="7.9" width="12.8" height="13.5" rx="2.6" />
          <path d="M9.3 12.1h5.4M9.3 16.8h.1" />
          {e === 3 && <path d="M13.0 16.8h.1" stroke="var(--gold)" />}
        </svg>
      )}
    </span>
  )
}
function ServiceIcon({ n: e }) {
  let Element = navigationIcons[e]
  return e === 5 ? (
    <svg
      className="navsymbol navSign symbol5 lucide lucide-bell"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path className="bellClapper" d="M10.268 21a2 2 0 0 0 3.464 0" />
      <path d="M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326" />
    </svg>
  ) : (
    <Element className={`navsymbol navSign symbol` + e} />
  )
}
function HostStatus({ equipment }) {
  const server = equipment.host === 'server'
  return (
    <div
      data-count={equipment.technologies.length}
      className="marks"
      role="group"
      aria-label={workspaceLabels.mark}
    >
      {equipment.technologies.map((link) => (
        <ProtocolIndicator {...link} key={link.technology} />
      ))}
      {server && (
        <span className="up" data-state={String(equipment.online)}>
          <i />
          {linkState(equipment.online)}
        </span>
      )}
    </div>
  )
}
function SeverityBadge({ item: e, full: t = false }) {
  let Element = e.level === `normal` ? CircleCheckIcon : TriangleAlertIcon
  let r = overviewLabels.metricLevels[e.level]
  return (
    <span title={r} className={`state ` + e.level}>
      <Element size={15} />
      <span className={t ? `` : `sr-only`}>{r}</span>
    </span>
  )
}
function ReadingQuantity({ value: e }) {
  let t = e.split(/[\s\u00a0]/)
  return (
    <React.Fragment>
      {t[0]}
      <small>{t.slice(1).join(` `)}</small>
    </React.Fragment>
  )
}
const readingTime = (e, t = false) =>
  new Intl.DateTimeFormat(measurementLocale, {
    ...(t
      ? {
          day: `2-digit`,
          month: `short`,
        }
      : {}),
    hour: `2-digit`,
    minute: `2-digit`,
  }).format(e)
const relativeReadingTime = (e, t, reference) =>
  e === 0
    ? workspaceLabels.now
    : t > 1
      ? new Date(reference + e * hourMilliseconds).toLocaleDateString(measurementLocale, {
          day: `numeric`,
          month: `short`,
        })
      : readingTime(reference + e * hourMilliseconds)
function TrendLine({ item: e, p: t = 1, tiny: n = false, shade: r = `var(--aqua)`, expanded: i = false }) {
  const referenceTime = e.reference
  let o = e.unit ?? (e.id === `online` ? `` : `%`)
  let s = e.trend
  let c = n ? 58 : i ? 246 : 133
  const online = e.id === 'online'
  const stepped = online || e.id === 'availability'
  const [width, setWidth] = React.useState(320)
  const data = React.useMemo(() => equipmentTrace(s, Math.max(1, width - 63), true, stepped), [s, width, stepped])
  const axis = React.useMemo(() => {
    if (!online) return equipmentPercentAxis(s, e.id === 'dutyCycle' ? e.maximum : undefined)
    const maximum = Math.max(1, e.fleet?.length ?? 0, ...s.map(point => point.value ?? 0))
    const step = Math.ceil(maximum / 4)
    const ticks = Array.from({ length: Math.ceil(maximum / step) + 1 }, (_, index) => index * step)
    return { ticks, domain: [0, ticks.at(-1)] }
  }, [s, online, e.id, e.fleet, e.maximum])
  let w =
    intervalHours[t] === 24
      ? [-24, -18, -12, -6, 0]
      : [0, 0.25, 0.5, 0.75, 1].map((e) => (e - 1) * intervalHours[t])
  return (
    <div
      className={`plot ` + (n ? `spark` : `story`)}
      style={{
        height: c,
        '--inkplot': r,
      }}
      role="img"
      aria-label={e.label + ` · ` + workspaceLabels.when[t]}
    >
      <div className="reveal" key={e.id + t}>
        <ResponsiveContainer width="100%" height="100%" minWidth={0} debounce={0} onResize={setWidth}>
          <AreaChart
            data={data}
            margin={
              n
                ? {
                    left: 2,
                    right: 3,
                    top: 4,
                    bottom: 0,
                  }
                : {
                    top: 12,
                    right: 22,
                    left: 1,
                    bottom: 0,
                  }
            }
          >
            {!n && <CartesianGrid pointerEvents="none" vertical={false} stroke="var(--grid)" strokeDasharray="3 4" />}
            <XAxis
              hide={n}
              dataKey="h"
              padding={{ right: 4 }}
              type="number"
              ticks={w}
              domain={[-intervalHours[t], 0]}
              tickFormatter={(e) => relativeReadingTime(e, t, referenceTime)}
              tick={{
                fill: `var(--mut)`,
                fontSize: 11,
              }}
              axisLine={false}
              tickLine={false}
              height={26}
              minTickGap={15}
              tickMargin={7}
            />
            <YAxis
              hide={n}
              {...axis}
              width={e.id === `pressure` ? 55 : 40}
              tick={{
                fill: `var(--mut)`,
                fontSize: 11,
              }}
              tickLine={false}
              axisLine={false}
              tickCount={4}
              tickFormatter={(e) => formatMeasurement(formatResource(e), o === `%` ? `%` : ``)}
            />
            {!n && (
              <Tooltip
                isAnimationActive={false}
                cursor={{
                  stroke: `var(--mut)`,
                  strokeDasharray: `3 4`,
                }}
                content={<EquipmentTooltip unit={o} />}
              />
            )}
            <EquipmentLine points={data} stepped={stepped} color={r} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}
function EquipmentTelemetry({ n: e, detail: t, ix: r }) {
  const { openSystem, network } = React.useContext(WorkspaceContext)
  const o = e >= 2
  const equipment = o ? network.nodes[r] : network.equipment[e]
  return (
    <React.Fragment>
      <div className="topline" data-host-header={o || t ? undefined : ""}>
        <div className="persona">
          <EquipmentIcon type={e} />
          <div>
            <h2>{equipment.name}</h2>
            {o ? (
              <span className="subtext">{equipment.subtitle}</span>
            ) : (
              <div className="health" data-state={equipment.services[0].state}>
                <i />
                {equipment.services.map((item) => item.value).join(' · ')}
              </div>
            )}
          </div>
        </div>
        <HostStatus equipment={equipment} />
        {t || (
          <HeaderButton
            label={overviewLabels.details.replace(`{name}`, equipment.name)}
            kind="detail"
            action={(event) => openSystem(e, event.currentTarget)}
          >
            <ArrowUpRightIcon />
          </HeaderButton>
        )}
      </div>
      {o && (
        <div className="times">
          {[overviewLabels.lastReading, overviewLabels.lastSeen].map((t, n) => (
            <span key={t}>
              {t}
              {` `}
              <b>{nodeTimes(equipment, network.reference)[n]}</b>
            </span>
          ))}
        </div>
      )}
    </React.Fragment>
  )
}
function IndicatorGauge({ item: e, small: t = false }) {
  const n = e.id === 'availability' || e.id === 'coverage' ? availabilityMinimum : 0
  let r = resourceBands(e)
  return (
    <div className={`dial ` + (t ? `miniDial` : ``)}>
      <AnimatedBands
        label={e.label}
        bands={r}
        min={n}
        value={Math.max(e.value ?? n, n)}
        valueText={e.description}
        max={e.maximum}
        sweep={270}
        thickness={t ? 13 : 11}
        fillStyle="gradient-marker"
        color={e.level === 'critical' ? 'var(--gauge-critical)' : e.level === 'warning' ? 'var(--alert)' : 'var(--trace)'}
        animated={!useReducedMotion()}
      />
      {t && (e.level === 'warning' || e.level === 'critical') && <TriangleAlertIcon className="thresholdIcon" aria-hidden="true" />}
      {!t && (
        <b>
          <ReadingQuantity value={e.display} />
        </b>
      )}
    </div>
  )
}
function HostIndicator({ item: e, n: t }) {
  const { network, page } = React.useContext(WorkspaceContext)
  const host = network.equipment[t]
  const trend = useIndicatorTrend(host.host, e.id, network.reference, network.deployment, network.ready && page === 0)
  const samples = trend.data ?? []
  const observed = samples.some((point) => point.value != null)
  return (
    <div className={`stage ` + e.level} key={e.id}>
      <div className="lineCap">
        <div className="keyline">
          <span>{e.label}</span>
          <b>
            <ReadingQuantity value={e.display} />
          </b>
        </div>
        <div className="plotActions">
          <SeverityBadge item={e} full />
          <span className="hist" title={workspaceLabels.history}>
            <span>{settingsRoutes.oneDay}</span>
            <Maximize2Icon size={15} />
            <HostResourceMetric {...e} hostName={host.name} host={host.host} reference={network.reference} />
          </span>
        </div>
      </div>
      {observed ? (
        <TrendLine
          item={{
            ...e,
            reference: network.reference,
            fleet: network.nodes,
            trend: samples,
          }}
          shade="var(--trace)"
        />
      ) : (
        <div
          className="plot story"
          style={{
            height: 133,
          }}
        >
          <HistoryStatus
            state={
              trend.error
                ? 'error'
                : trend.loading || (!network.ready && !network.error)
                  ? 'loading'
                  : 'empty'
            }
          />
        </div>
      )}
    </div>
  )
}
function IndicatorDetails({ item: e, n: t, on: n, go: r }) {
  let o = useReducedMotion()
  return (
    <WorkspaceButton
      variant="ghost"
      data-kpi={e.id}
      className={`keybtn ` + e.level}
      aria-pressed={n}
      onClick={r}
    >
      {n && (
        <motion.span className="slab" layoutId={o ? void 0 : `on` + t + `-3`} transition={panelTransition} />
      )}
      <IndicatorGauge small item={e} />
      <span className="ktext">
        <span>{e.label}</span>
        <small>{e.details}</small>
      </span>
      <b className="amount">
        <ReadingQuantity value={e.display} />
      </b>
      <SeverityBadge item={e} />
    </WorkspaceButton>
  )
}
function HostCard({ n: e }) {
  let { indices: n, setIndices: r, network: i } = React.useContext(WorkspaceContext)
  let equipment = i.equipment[e]
  let a = equipment.indicators
  let o = a[n[e]] ?? a[0]
  function s(id) {
    if (id === o.id) return
    playCue('tap')
    r((previous) =>
      previous.map((selected, index) => (e === index ? a.findIndex((item) => item.id === id) : selected)),
    )
  }
  return (
    <React.Fragment>
      {e === 0 && (
        <style>{`
          @media (max-width: 767px), (pointer: coarse) {
            [data-host-header] button.tool.detail { position: relative; }
            [data-host-header] button.tool.detail::after,
            .metricsPane .hist > button::after {
              content: ""; position: absolute; inset: 50% 0 auto;
              transform: translateY(-50%); height: max(45px, 100%);
            }
            .metricsPane .stage > .lineCap { padding-block: 2px 5px; }
          }
        `}</style>
      )}
      <EquipmentTelemetry n={e} />
      <div className="metricsPane">
        <HostIndicator n={e} item={o} />
        <div className="readkeys" role="group" aria-label={equipment.name + ` · ` + settingsRoutes.pick}>
          {a.map((n) => (
            <IndicatorDetails n={e} item={n} on={o.id === n.id} go={() => s(n.id)} key={n.id} />
          ))}
          {e === 1 && (
            <div className="storage">
              {i.storage.map((e, t) => (
                <span key={e.key}>
                  {t ? <Clock3Icon /> : <DatabaseIcon />}
                  {e.label}
                  <b>{e.value}</b>
                </span>
              ))}
            </div>
          )}
        </div>
      </div>
    </React.Fragment>
  )
}
function resourceBands(e) {
  let t = resourceThresholds[e.id]
  let n = [`positive`, `caution`, `critical`]
  const r = t
    ? [0, t.warning, t.critical, e.maximum]
    : e.id === 'availability'
      ? [availabilityMinimum, availabilityCritical, availabilityObjective, 100]
      : e.id === 'coverage' ? [availabilityMinimum, coverageCritical, 100, 100] : []
  if (!t) n.reverse()
  return r.slice(1).map((e, t) => ({
    from: r[t],
    to: e,
    tone: n[t],
    label:
      overviewLabels.metricLevels[
        {
          positive: `normal`,
          caution: `warning`,
          critical: `critical`,
        }[n[t]]
      ],
  }))
}
export { EquipmentIcon, EquipmentTelemetry, HostCard, ServiceIcon }
