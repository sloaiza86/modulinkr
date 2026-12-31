import { Toast as ToastPrimitive } from '@base-ui/react/toast'
import { ArrowUpRight as ArrowUpRightIcon } from 'lucide-react'
import { toast } from '@/components/ui/toast-manager'
import { useNodeControls } from '../node-controls'
import { noData } from '@/lib/system-readings'
import * as React from 'react'
import { CurrentNodeContext, WorkspaceContext, useCurrentNode } from './context.js'
import { ControlledWrites } from './writes.jsx'
import { DeviceReadings, EquipmentDetail } from './details.jsx'
import { workspaceLabels, overviewLabels } from './labels.js'
import { EquipmentTelemetry } from './overview.jsx'
import { iconData, artwork, networkFilters } from './protocols.js'
import { SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue, SelectRoot } from './forms.jsx'
import { playCue } from './audio.js'
function LiveNode({ node, children }) {
  const { page } = React.useContext(WorkspaceContext)
  const value = useNodeControls(node, ToastPrimitive.useToastManager(), toast, page === 0)
  return <CurrentNodeContext.Provider value={value}>{children}</CurrentNodeContext.Provider>
}
function NodeCard({ n: e, edit: t, ix: n = e - 2 }) {
  const r = useCurrentNode()
  const { network } = React.useContext(WorkspaceContext)
  const i = r.sensors
  const actions = r.snapshot.data?.actions ?? []
  const f = network.nodes[n]
  const c = f.name
  const l = f.lastReadingSeconds
  const p = (
    <div className="openDetail" title={overviewLabels.details.replace(`{name}`, c)}>
      <EquipmentDetail
        equipment={f}
        readings={i}
        diagnostics={f.diagnostics}
        editing={t}
        capturedAt={network.reference}
      />
      <ArrowUpRightIcon />
    </div>
  )
  return (
    <div
      className={
        `station` +
        (actions.length || r.snapshot.phase !== 'ready' || r.snapshot.data?.unavailable ? `` : ` single`) +
        (i.length ? `` : ` onlyOutputs`)
      }
      data-reads={i.length}
      data-writes={actions.length}
    >
      <div className="stationHead">
        <EquipmentTelemetry ix={n} n={e} detail={p} />
      </div>
      <div className="node-sections">
        {i.length ? (
          <DeviceReadings
            readings={i}
            name={c}
            capturedAt={network.reference}
            lastReadingSeconds={l}
            editing={t}
          />
        ) : (
          <p className="outputLabel">
            {!actions.length
              ? noData
              : actions.every((action) => action.kind === 'switch')
                ? networkFilters.digitalOutputsOnly
                : networkFilters.outputsOnly}
          </p>
        )}
        <ControlledWrites name={c} editing={t} />
      </div>
    </div>
  )
}
function ProductBrand({ collapsed: e, dark: t }) {
  let n = iconData(artwork.logos[t ? 0 : 2], 158, 27.497)
  return (
    <span className="brand30" data-fold={e ? `closed` : `open`} role="img" aria-label={workspaceLabels.app}>
      <img src={n} alt="" width="158" height="27.497" className="fixed30" />
      <img src={n} alt="" width="158" height="27.497" className="name30" />
    </span>
  )
}
function FilterOption() {
  return null
}
function InlineSelection({ children: e, className: t = ``, value: n, onChange: r, ...i }) {
  let a = React.Children.toArray(e).map((e) => {
    let t = React.Children.toArray(e.props.children).join(``)
    return {
      label: t,
      value: e.props.value ?? t,
    }
  })
  return (
    <SelectRoot
      items={a}
      value={n}
      onValueChange={(e) => {
        if (e !== null && e !== n) {
          r({
            target: {
              value: e,
            },
          })
          playCue(`tap`)
        }
      }}
    >
      <SelectTrigger {...i} className={`picker6 ` + t}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent
        align="start"
        side="bottom"
        sideOffset={6}
        alignItemWithTrigger={false}
        className="anchored6 min-w-0"
      >
        <SelectGroup>
          {a.map((e) => (
            <SelectItem value={e.value} key={e.value}>
              {e.label}
            </SelectItem>
          ))}
        </SelectGroup>
      </SelectContent>
    </SelectRoot>
  )
}
export { FilterOption, InlineSelection, LiveNode, NodeCard, ProductBrand }
