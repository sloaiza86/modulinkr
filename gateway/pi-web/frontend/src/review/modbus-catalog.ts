import copy from './modbus-catalog.catalog.ts'
import { format, message, type Preview } from './modbus-assistant-model.ts'
import { operationConfig, type Operation } from './settings-model.ts'

export type Kind = 'read' | 'write'
export type List = Kind | 'pending'
export type Proof = {source:string; location:string}
export type Control = {kind:keyof typeof copy.styles; min?:number; max?:number; step?:number; value?:number;
  labels?:string[]; options?:{label:string;value:number}[]; advanced?:boolean; confirm?:boolean; read_ids?:string[]; description?:string}
export type Row = {key:string; kind: Kind; id:string; name:string; description:string; function:string; address:number; reference?:string;
  count:number; type?:string; byte_order?:string; scale?:number; offset?:number; unit?:string; unit_note?:string; evidence:Proof[];
  issue:string|null; ui?:Control; ui_reason?:string; review_state?:'added'|'updated'|'confirmed'}
export type Pending = {name:string; reason:string; missing_fields:string[]; evidence:Proof[]; issue?:string}
export type DeviceSettings = {read_mode?:'individual'|'grouped'; inter_read_ms?:number}
export type DeviceField = keyof DeviceSettings
export type Catalog = {device:DeviceSettings & {model:string;manufacturer?:string;variant?:string;evidence?:Proof[]}; sources:Record<string,string>; entries:Row[]; pending:Pending[];
  revision:number; review_pending?:number}
export type State = {id:string; status:'queued'|'running'|'ready'|'failed'|'cancelled'; draft_id:string; device_key:string; started:number;
  milestones?: Array<{code: string; domain?: string}>
  revision:number; is_review?:boolean; error:string|null; activity:{code:string;details:Record<string,string|number>}|null}
export type Selection = {preview:Preview; unavailable:Record<string,string>; descriptions:Record<string,string>
  existing_writes:Record<string,{id:string;ui?:Control}>; feedback:Record<string,string[]>; control_issues:Record<string,string>}
export const functions:Record<string,string> = {read_coils:'01',read_discrete_inputs:'02',read_holding_registers:'03',read_input_registers:'04',
  write_single_coil:'05',write_single_register:'06',write_multiple_coils:'0F',write_multiple_registers:'10'}
export const endpoint = (id:string) => '/api/ai/catalogs/' + encodeURIComponent(id)
export const issueText = (code:string) => (copy.issues as Record<string,string>)[code] ?? message(new Error(code))
export const pageSize = 12
export const operationCount=(kind:Kind,n:number)=>n===1?(kind==='read'?copy.oneRead:copy.oneWrite):format(kind==='read'?copy.readCount:copy.writeCount,{n})

export function matches(row:Row | Pending, query:string) {
  const fold = (s:string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase()
  const search = fold(query.trim())
  const fields = 'address' in row ? [row.name,row.id,row.description,String(row.address),'0x'+row.address.toString(16),row.unit ?? ''] : [row.name,row.reason,...row.missing_fields]
  return fields.some(field => fold(field).includes(search))
}
export function activityText(state:State|null) {
  const activity = state?.activity
  if (state?.is_review) {
    if (!activity || activity.code==='sending_name' || activity.code==='sending_pdf') return copy.sendingReview
    if (activity.code==='processing') return copy.reviewing
    if (activity.code==='receiving') return copy.receivingReview
  }
  if (!activity) return copy.sending
  if (activity.code === 'opening') return format(copy.opening,activity.details)
  return ({sending_name:copy.sending_name,sending_pdf:copy.sending_pdf,processing:copy.processing,searching:copy.searching,receiving:copy.receiving} as Record<string,string>)[activity.code] ?? copy.processing
}

export type Choices = {selected:string[]; update_presentations:string[]; device_fields:DeviceField[]; controls:Record<string,Control>}
export const emptyChoices = ():Choices => ({selected:[], update_presentations:[], device_fields:[], controls:{}})

export function toggleEntry(choices:Choices, key:string, existing:boolean):Choices {
  const remove=choices.selected.includes(key)
  return {...choices, selected:remove ? choices.selected.filter(id=>id!==key) : [...choices.selected,key],
    update_presentations:!remove && existing ? [...choices.update_presentations,key] : choices.update_presentations.filter(id=>id!==key)}
}

export function previewChanges(choices:Choices, inspect:string[]) {
  const keys=new Set([...choices.selected,...inspect])
  return {...choices, inspect, controls:Object.fromEntries(Object.entries(choices.controls).filter(([key])=>keys.has(key)))}
}

export function canReview(preview:Preview) {
  return !!(preview.additions.length || preview.updates?.length || Object.keys(preview.device_changes ?? {}).length)
    && !preview.issues.length && !preview.conflicts.length && !preview.skipped_existing.length
}

export function editedControl(operation:Operation, linked:boolean):Control {
  const ui=operationConfig({...operation,readIds:linked?operation.readIds:[]}).ui as Control
  const kind=ui.kind ?? (operation.family==='coils'?'switch':'number')
  const result:Control={kind}
  if(ui.description) result.description=ui.description
  if(ui.confirm!==undefined) result.confirm=ui.confirm
  if(ui.advanced!==undefined) result.advanced=ui.advanced
  if(ui.read_ids) result.read_ids=ui.read_ids
  if(kind==='number') {
    for(const k of ['min','max','step'] as const) if(ui[k]!==undefined) result[k]=ui[k]
  } else if(kind==='select') result.options=ui.options?.map(({label,value})=>({label,value}))
  else if(kind==='action' && ui.value!==undefined) result.value=ui.value
  else if(kind==='switch' && ui.labels) result.labels=ui.labels
  return result
}

type Destination = DeviceSettings & {slave_id:number;writes:Record<string,unknown>[]}

function rowSignature(row:Row) {
  return JSON.stringify([row.kind,row.id,row.function,row.address,row.count,row.type,row.byte_order,row.unit,
    row.scale,row.offset,row.ui,row.issue,row.description])
}

function writeSignatures(target?:Destination) {
  return target?.writes.map(op=>JSON.stringify([op.id,op.function,op.address,op.count,op.type,op.byte_order,
    op.scale,op.offset,op.unit,op.ui])).sort()
}

export function rememberChoices(choices:Choices,catalog:Catalog,target?:Destination) {
  const keys=new Set([...choices.selected,...Object.keys(choices.controls)])
  const signatures=Object.fromEntries(catalog.entries.filter(row=>keys.has(row.key)).map(row=>[row.key,rowSignature(row)]))
  return {...choices,signatures,writes:writeSignatures(target),slave:target?.slave_id,
    device:{read_mode:catalog.device.read_mode,inter_read_ms:catalog.device.inter_read_ms}}
}

export function restoreChoices(stored:ReturnType<typeof rememberChoices>|string[], catalog:Catalog,target?:Destination):Choices {
  if(Array.isArray(stored)) return {...emptyChoices(),selected:catalog.entries.filter(r=>stored.includes(r.key)).map(r=>r.key)}
  if (stored.slave!==target?.slave_id) return emptyChoices()
  const matching=new Set(catalog.entries.filter(row=>stored.signatures[row.key]===rowSignature(row)).map(row=>row.key))
  const sameWrites=JSON.stringify(stored.writes)===JSON.stringify(writeSignatures(target))
  const keys=new Set(catalog.entries.map(row=>row.key))
  const selected=stored.selected.filter(key=>keys.has(key) &&
    (!stored.update_presentations.includes(key) || sameWrites && matching.has(key)))
  const device_fields=stored.device_fields.filter(k=>catalog.device.evidence?.length && catalog.device[k]!==undefined &&
    stored.device[k]===catalog.device[k] && catalog.device[k]!==target?.[k])
  return {selected,device_fields,update_presentations:stored.update_presentations.filter(key=>selected.includes(key)),
    controls:Object.fromEntries(Object.entries(stored.controls).filter(([key])=>matching.has(key)))}
}
