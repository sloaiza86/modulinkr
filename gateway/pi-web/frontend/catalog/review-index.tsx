import { useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/button-variants'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Field, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { localizedCatalog } from '@/lib/locale'
import es from './es.json'
import { ControlPreview, type PreviewData } from './control-preview'

const { instances: labels, messages, sections } = localizedCatalog({es})
type Locale = keyof typeof messages.locales
type Control = {
  id: string; sample: PreviewData; file: string; line: number; name: string; variant?: string; size?: string; target?: keyof typeof sections
  usage?: string; pending?: string; failure?: string; label?: string
}
type Message = {
  id: string; text: string; kind: 'copy' | 'sample' | 'data' | 'optional'
}
declare const __GUI_REVIEW__: { instances: Control[]; messages: Record<Locale, Message[]> }
const { instances, messages: texts } = __GUI_REVIEW__
const pageSize = 6
const normalize = (text: string) => text.normalize('NFD').replace(/\p{M}/gu,'').toLowerCase()
const result = (entry: Control | Message) => 'file' in entry ? entry.name : entry.kind
const source = (entry: Control | Message) => 'file' in entry ? entry.file + ' · ' + entry.line : entry.id
const display = (value: string) => value.startsWith('{') ? labels.dynamic : value

function Entry({ item, locale }: {item: Message | Control; locale: Locale}) {
  const control = 'file' in item
  const lines = control ? [[labels.wait,item.pending],[labels.failure,item.failure]] : []
  return <Card className="min-w-0 gap-3 [overflow-wrap:anywhere]">
    <CardHeader className="flex flex-col items-start gap-2">
      <div className="flex w-full flex-wrap items-center justify-between gap-2">
        <span className="text-xs text-muted-foreground">{source(item)}</span>
        {!control && <Badge variant="secondary">{messages[item.kind]}</Badge>}
      </div>
      <CardTitle lang={control ? 'es' : locale}>{control ? item.name + (item.label ? ' · ' + item.label : '') : item.text || messages.empty}</CardTitle>
    </CardHeader>
    {control && <CardContent className="grid gap-3 text-sm">
      <ControlPreview id={item.id} kind={item.name} sample={item.sample} />
      {item.usage && <p>{item.usage}</p>}
      {item.variant && <p className="text-muted-foreground">{labels.variant} · {display(item.variant)}
        {item.size && <> · {labels.size} · {display(item.size)}</>}</p>}
      <dl className="grid gap-2">
        {lines.map(([label,value]) => value && <div key={label} className="grid gap-0.5 sm:grid-cols-[10rem_minmax(0,1fr)]">
          <dt className="font-medium">{label}</dt><dd className="text-muted-foreground">{value}</dd>
        </div>)}
      </dl>
      {item.target && <a className={buttonVariants({variant:'link',className:'justify-self-start p-0'})}
        href={'#'+item.target}>{labels.example} · {sections[item.target]}</a>}
    </CardContent>}
  </Card>
}

export function ReviewIndex({mode}: {mode:'messages' | 'instances'}) {
  const [query, setQuery] = useState('')
  const [locale, setLocale] = useState<Locale>('es')
  const [filter, setFilter] = useState('all')
  const [page, setPage] = useState(0)
  const controls = mode === 'instances'
  const list = controls ? instances : texts[locale]
  const word = normalize(query.trim())
  const filtered = list.filter(entry => (filter === 'all' || result(entry) === filter) && (!word ||
    normalize('file' in entry ? [entry.name,source(entry),entry.sample.labels.join(" "),entry.usage,entry.variant].join(' ') : entry.id+' '+entry.text).includes(word)))
  const start = page * pageSize
  const end = Math.min(start + pageSize, filtered.length)
  const options = controls ? Object.fromEntries([...new Set(instances.map(entry => entry.name))].sort().map(key => [key,key])) :
    {copy:messages.copy,data:messages.data,sample:messages.sample,optional:messages.optional}
  const choice = (id: string, label: string, values: Record<string,string>, value: string, update: (v:string) => void) =>
    <Field>
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      <Select items={Object.entries(values).map(([v,text]) => ({value:v,label:text}))} value={value}
        onValueChange={v => {if (v) {setPage(0); update(v)}}}>
        <SelectTrigger id={id} className="w-full"><SelectValue /></SelectTrigger>
        <SelectContent alignItemWithTrigger={false}><SelectGroup>
          {Object.entries(values).map(([v,text]) => <SelectItem key={v} value={v}>{text}</SelectItem>)}
        </SelectGroup></SelectContent>
      </Select>
    </Field>
  const move = (next:number) => {
    setPage(next)
    document.getElementById(mode+'-list')?.focus()
  }
  return <div className="grid min-w-0 gap-4">
    <div className="grid items-end gap-3 sm:grid-cols-2 lg:grid-cols-[minmax(0,1fr)_auto_auto]">
      <Field className="sm:col-span-2 lg:col-span-1">
        <FieldLabel htmlFor={mode+'-search'}>{controls ? labels.search : messages.search}</FieldLabel>
        <Input type="search" id={mode+'-search'} value={query} onChange={event => {setPage(0);setQuery(event.target.value)}} />
      </Field>
      {!controls && choice(mode+'-locale',messages.language,messages.locales,locale,v => setLocale(v as Locale))}
      {choice(mode+'-result',controls ? labels.component : messages.kind,{all:labels.all,...options},filter,setFilter)}
    </div>
    <div className="scroll-mt-36 text-sm text-muted-foreground" tabIndex={-1} id={mode+'-list'} role="status">
      {filtered.length ? labels.range.replace('{start}',String(start+1)).replace('{end}',String(end)).replace('{total}',String(filtered.length)) : labels.empty}
    </div>
    {!filtered.length && <Button variant="outline" className="justify-self-start" onClick={() => {setQuery(''); setFilter('all'); setPage(0)}}>{labels.clear}</Button>}
    {filtered.slice(start,end).map(item => <Entry key={item.id} item={item} locale={locale} />)}
    {filtered.length > pageSize && <div className="flex flex-wrap justify-end gap-2">
      <Button variant="outline" disabled={!page} onClick={() => move(page-1)}>{labels.previous}</Button>
      <Button variant="outline" disabled={end === filtered.length} onClick={() => move(page+1)}>{labels.next}</Button>
    </div>}
  </div>
}
