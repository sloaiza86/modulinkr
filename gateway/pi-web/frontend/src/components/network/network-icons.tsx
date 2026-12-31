import type { ComponentProps } from 'react'
import { ArrowDownLeftIcon, ArrowRightIcon, CircleMinusIcon, ForwardIcon, TriangleAlertIcon } from 'lucide-react'
import { StatusQuestionMarkIcon } from '@/components/status-symbols'
import paths from '@/assets/network/equipment-paths.json'
import loraConnected from '@/assets/network/lora-connected.png'
import loraWarning from '@/assets/network/lora-warning.png'
import loraOffline from '@/assets/network/lora-offline.png'
import mqttConnected from '@/assets/network/mqtt-connected.png'
import mqttWarning from '@/assets/network/mqtt-warning.png'
import mqttOffline from '@/assets/network/mqtt-offline.png'
import nbiotConnected from '@/assets/network/nbiot-connected.png'
import nbiotWarning from '@/assets/network/nbiot-warning.png'
import nbiotOffline from '@/assets/network/nbiot-offline.png'
import modbusConnected from '@/assets/network/modbus-connected.png'
import modbusWarning from '@/assets/network/modbus-warning.png'
import modbusOffline from '@/assets/network/modbus-offline.png'
import { StatusTooltip } from '@/components/network/status-tooltip'
import { cn } from '@/lib/utils'
import messages from '@/locales/messages.catalog.ts'

import type { ConnectionState, EquipmentKind, Technology, TechnologySignal } from '@/lib/network-status'
const dualPath = 'M9,2A1,1 0 0,0 8,3C8,8.67 8,14.33 8,20C8,21.11 8.89,22 10,22H15C16.11,22 17,21.11 17,20V9C17,7.89 16.11,7 15,7H10V3A1,1 0 0,0 9,2M10,9H15V13H10V9ZM16,2A1,1 0 0,0 15,3V9H17V3A1,1 0 0,0 16,2Z'
export function EquipmentIcon({ kind, ...props }: ComponentProps<'svg'> & { kind: EquipmentKind }) {
  if (kind !== 'gateway') {
    return <svg viewBox="0 0 24 24" stroke="currentColor" fill="none" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>
      <path d="M5 8V2" stroke="#fbbd01" />
      {kind === 'supernode' && <path d="M19 8V2" stroke="#fbbd01" />}
      <rect x="5" y="7.5" width="14" height="14" rx="3" />
      <path d="M9 12h6M9 17h.1" />
      {kind === 'supernode' && <path d="M13 17h.1" stroke="#fbbd01" />}
    </svg>
  }
  return <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" {...props}><path d={kind === 'gateway' ? paths['router-wireless'] : kind === 'supernode' ? dualPath : paths['radio-handheld']} /></svg>
}
const technologies = {
  lora: { name: 'LoRa', sources: { unknown: loraOffline, connected: loraConnected, warning: loraWarning, offline: loraOffline } },
  mqtt: { name: 'MQTT', sources: { unknown: mqttOffline, connected: mqttConnected, warning: mqttWarning, offline: mqttOffline } },
  nbiot: { name: 'NB-IoT', sources: { unknown: nbiotOffline, connected: nbiotConnected, warning: nbiotWarning, offline: nbiotOffline } },
  modbus: { name: 'Modbus', sources: { unknown: modbusOffline, connected: modbusConnected, warning: modbusWarning, offline: modbusOffline } },
}
const states = { unknown: messages.bench.noData, connected: messages.network.statusConnected, warning: messages.network.statusWarning, offline: messages.network.statusOffline }
export function TechnologyStatus({ technology, state, detail, mode, signal, label: suppliedLabel, passive = false }: { passive?: boolean; technology: Technology; state: ConnectionState; detail?: string; label?: string; mode?: 'relay' | 'outgoing' | 'incoming'; signal?: TechnologySignal }) {
  const item = technologies[technology]
  const label = suppliedLabel ?? `${item.name}: ${states[state]}${detail ? `. ${detail}` : ''}`
  const incident = state === 'warning' || state === 'offline'
  const mark = signal ?? (incident ? 'incident' : state === 'unknown' ? 'missing' : mode)
  const Marker = mark === 'disabled' && technology === 'mqtt' ? CircleMinusIcon : mark === 'disabled' || mark === 'unconfirmed' || mark === 'missing' ? StatusQuestionMarkIcon : incident ? TriangleAlertIcon : mode === 'incoming' ? ArrowDownLeftIcon : ForwardIcon
  return (
    <StatusTooltip passive={passive} label={label} className={`technology-slot technology-state-${state} relative h-10 w-auto min-w-10 px-1`}>
      <img className={`technology-image technology-${technology}`} src={item.sources[state]} width={technology === 'lora' ? 100 / 3 : technology === 'modbus' ? 188 / 3 : technology === 'nbiot' ? 172 / 3 : 94 / 3} height={32} alt="" />
      <span aria-hidden="true" data-technology-marker={mark ?? 'none'} className={cn('technology-secondary absolute right-0 flex items-center', mark === 'outgoing' ? '-top-1' : 'top-0.5', !mark && 'invisible')}>
        {mark === 'outgoing' ? <><ArrowRightIcon data-icon="inline-end" /><span className="technology-cellular-mark"><span className="technology-cellular-crop"><img src={nbiotConnected} alt="" /></span></span></> : <Marker data-icon="inline-end" />}
      </span>
    </StatusTooltip>
  )
}
