import { Badge } from "@/components/ui/badge";
import { activeLocale } from '../lib/locale.ts'
import { openNotificationNode } from "@/lib/workspace-navigation";
import * as React from 'react'
import { useAppearance } from '@/lib/appearance'
import { Card } from '@/components/ui/card'
import './notifications.css'
import { toast } from "@/components/ui/toast-manager";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from "@/components/ui/alert-dialog";
import type { useNotifications } from "@/hooks/use-notifications";
import { TriangleAlert, CircleQuestionMark, CircleCheck, InfoIcon, ChevronRight, ChevronDown, SearchX, Inbox, MailOpen, ArrowUpRight, Trash2, CheckCheck } from 'lucide-react'
import copy from "./admin-copy.catalog.ts";
import { Collapsible, CollapsibleTrigger, CollapsibleContent } from "@/components/ui/collapsible";
import { Button } from "@/components/ui/button";
import { ItemGroup } from '@/components/ui/item'
import { ReviewSearch } from "./review-search";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Alert, AlertTitle, AlertDescription } from "@/components/ui/alert";

type Notice = Omit<typeof copy.examples[number], 'evolution'> & {
  evolution: { at: number | string; message: string }[]
}
type InboxActions = ReturnType<typeof useNotifications>['remote']

// Se conserva la composición de InboxBody37. El origen proporciona los avisos,
// los permisos y las operaciones de lectura y eliminación.
export function NotificationsPlus({ data, sessionOnly, scenario, remote, canConfirm, onSettings }: {
  data: Notice[]
  sessionOnly: string[]
  scenario: string
  remote: InboxActions
  canConfirm: boolean
  onSettings: (page: string) => void
}) {
  const t = copy.notification
  const dark = useAppearance().resolved === 'dark'
  const { unread, read, hasOlder } = remote
  const unavailable = !canConfirm || scenario === 'offline' || remote.busy
  const canClear = !unavailable && read > 0 && scenario !== 'storage'
  const root = React.useRef<HTMLDivElement>(null)
  const [wide,setWide]=React.useState(false)
  const [selected,select]=React.useState('')
  const [query,setQuery]=React.useState('')
  const [filter,setFilter]=React.useState('all')
  const [confirm,setConfirm]=React.useState(false)

  React.useLayoutEffect(() => {
    const element = root.current
    if (!element) return
    const update = () => setWide(element.clientWidth >= 790)
    update()
    const observer = new ResizeObserver(update)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  const search=query.trim().toLocaleLowerCase(activeLocale)
  const visible=data.filter(item=>(filter==='all'||!item.read)&&[item.title,item.detail,item.target].join(' ').toLocaleLowerCase(activeLocale).includes(search))
    .sort((a,b)=>Number(b.active)-Number(a.active)||(a.active&&b.active?Number(b.severity==='critical')-Number(a.severity==='critical'):0))
  const current=visible.find(i=>i.id===selected)??(wide?visible[0]:null)

  const tab = () => root.current?.querySelector<HTMLButtonElement>('[role="tab"][aria-selected="true"]') ?? false
  const focusTab = () => requestAnimationFrame(() => { const trigger = tab(); if (trigger) trigger.focus() })
  const report = (title: string, type: 'error' | 'success' | 'warning' = 'success') => toast.add({ type, title })
  const review = async (id?: string) => {
    if (unavailable) return
    try {
      const result = await remote.review(id ? [id] : undefined)
      if (result === 'session') report(id ? t.sessionReviewed : t.sessionAllReviewed, 'warning')
      else report(id ? t.reviewedResult : t.allReviewed)
      if (filter === 'pending' || !id) focusTab()
      else requestAnimationFrame(() => root.current?.querySelector<HTMLButtonElement>('[data-chosen="true"]')?.focus({ preventScroll: true }))
    } catch { report(t.ackError, 'error') }
  }
  const removeRead = async () => {
    if (!canClear) return
    try {
      if (await remote.clearRead()) report(t.cleared)
      else report(t.clearError, 'error')
    } catch { report(t.clearError, 'error') }
    finally { setConfirm(false) }
  }
  const loadMore = async () => {
    try { await remote.older() }
    catch { report(t.olderError, 'error') }
  }
  const goTo = (destination: string) => onSettings(openNotificationNode(destination) ? 'network' : destination)
  const readLabel = (i: Notice) => sessionOnly.includes(i.id) ? t.sessionOnly : i.read ? t.acked : t.pending
  const status = (i: Notice) => {
    const uncertain = i.active && (!i.observable || scenario === 'offline')
    const aiWarning = i.destination === 'ai' && i.severity === 'warning'
    const state=uncertain?t.uncertain:i.active?t.active:aiWarning?t.warning:i.severity==='recovery'?t.recovered:t.information
    const tone = uncertain?'secondary':i.active || aiWarning?i.severity==='critical'?'destructive':'warning':i.severity==='recovery'?'success':'secondary'
    const Icon = uncertain ? CircleQuestionMark : i.severity === 'recovery' ? CircleCheck : i.severity === 'info' ? InfoIcon : TriangleAlert
    return { tone, state, Icon } as const
  }
  const stamp = (i: Notice) => t.timeLabel.replace('{date}',i.at).replace('{age}',i.age)
  const summary = (i: Notice) => {
    const {state,tone,Icon}=status(i)
    const Chevron = wide ? ChevronRight : ChevronDown
    return <>
      <span className="ntIcon36" data-tone={tone}><Icon aria-hidden size={19} strokeWidth={1.85}/></span>
      <span className="ntText36">
        <span className="ntMeta36"><span>{i.target}</span><time title={i.at} aria-label={stamp(i)}>{i.age}</time></span>
        <span className="ntHeading36"><span>{i.title}</span><span className="reserve37" aria-hidden="true">{i.title}</span></span>
        <span className="ntLine36">
          <Badge wrap variant={tone}>{state}</Badge>
          <span className="ntRead36">{readLabel(i)}</span>
        </span>
      </span>
      <Chevron aria-hidden className="ntChevron36" size={16}/>
    </>
  }
  const details = (i: Notice) => {
    const {tone,state,Icon}=status(i)
    return <section className="ntDetail36" key={i.id} aria-label={t.details}>
      {wide&&<>
        <div className="ntHeader36">
          <span className="ntIcon36" data-tone={tone}><Icon aria-hidden size={21}/></span>
          <div><strong>{i.target}</strong><time aria-label={stamp(i)}>{i.at}</time></div>
          <Badge variant={tone} wrap>{state}</Badge>
        </div>
        <h2>{i.title}</h2>
      </>}
      <p>{i.detail}</p>
      {i.evolution.length > 1 && <ol aria-label={t.evolution}>
        {i.evolution.map(({at, message}, index) => <li key={index}>
          <time>{typeof at === 'number' ? new Date(at * 1000).toLocaleString(activeLocale) : at}</time>
          <span>{message}</span>
        </li>)}
      </ol>}
      <div className="ntDetailActions36">
        <Button type="button" className="ntLink36" size="sm" variant="outline" onClick={()=>goTo(i.destination)}>{i.link}<ArrowUpRight aria-hidden size={16}/></Button>
        {canConfirm && !i.read?<Button busy={remote.reviewing(i.id)} disabled={unavailable} type="button" className="ntAck36" size="sm" onClick={()=>review(i.id)}><MailOpen aria-hidden size={15}/>{t.ack}</Button>:i.read &&
        <span className="ntRead36"><MailOpen aria-hidden size={15}/>{readLabel(i)}</span>}
      </div>
    </section>
  }
  const showEmpty=()=> <div className="ntEmpty36" role="status">
    {search ? <SearchX aria-hidden size={29}/> : <Inbox aria-hidden size={29}/>}
    <strong>{search?t.emptySearch:filter==='pending'?t.emptyPending:t.empty}</strong>
    <p>{search||filter!=='all'?t.filteredHelp:remote.active?t.activeRemaining:t.emptyHelp}</p>
    {(search||filter!=='all')&&<Button variant="outline" size="sm" onClick={()=>{setFilter('all');setQuery('');focusTab()}}>{t.resetFilters}</Button>}
  </div>
  return <div ref={root} className="notifications36" data-wide={wide} data-theme={dark?'dark':'light'}>
    {scenario === 'offline' && <Alert><CircleQuestionMark /><AlertTitle>{t.offline}</AlertTitle><AlertDescription>{t.offlineHelp}</AlertDescription></Alert>}
    {scenario === 'storage' && <Alert variant="destructive"><TriangleAlert /><AlertTitle>{t.storageError}</AlertTitle><AlertDescription>{t.storageHelp}</AlertDescription></Alert>}
    <Card className="ntCard36">
      <Tabs value={filter} onValueChange={value=>setFilter(String(value))} className="ntTabs36">
        <div className="ntTool36" data-notification-controls="">
          <TabsList aria-label={t.filterLabel} variant="line" className="ntFilter36">
            <TabsTrigger value="all">{t.all}<span>{unread+read}</span></TabsTrigger>
            <TabsTrigger value="pending">{t.pending}<span>{unread}</span></TabsTrigger>
          </TabsList>
          <div className="ntSearch36"><ReviewSearch id="notification-search" label={t.searchLabel} value={query} onValueChange={setQuery}/></div>
          {canConfirm && <div className="ntBulk36">
            <Button type="button" variant="outline" size="sm" busy={remote.reviewing()} disabled={!unread || unavailable} onClick={()=>review()}><CheckCheck aria-hidden size={16}/>{t.ackAll}</Button>
            <AlertDialog open={confirm} onOpenChange={setConfirm}>
              <AlertDialogTrigger disabled={!canClear} render={<Button type="button" variant="outline" size="sm"/>}><Trash2 aria-hidden size={15}/>{t.clearRead}</AlertDialogTrigger>
              <AlertDialogContent forceBackdrop className="max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] overflow-y-auto" finalFocus={tab}>
                <AlertDialogHeader><AlertDialogTitle>{t.clearTitle}</AlertDialogTitle><AlertDialogDescription>{t.clearDetail}</AlertDialogDescription></AlertDialogHeader>
                <AlertDialogFooter><AlertDialogCancel>{copy.actions.cancel}</AlertDialogCancel><AlertDialogAction variant="destructive" busy={remote.action === 'clear'} disabled={!canClear} onClick={removeRead}>{t.clearConfirm}</AlertDialogAction></AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          </div>}
        </div>
        {['all','pending'].map(value=><TabsContent value={value} key={value} className="ntContent36" data-notification-events="">
          {value===filter&&<div className="ntBody36" data-detail={wide&&!!current}>
            <div className="ntList36">
              {visible.length?<ItemGroup className="ntGroup36">{visible.map(i=>{
                const chosen=i.id===current?.id
                const row=<Button type="button" className="ntRow36" variant="ghost" data-read={i.read} data-chosen={chosen}/>
                return wide?<div key={i.id} role="listitem">{React.cloneElement(row,{onClick:()=>select(i.id),'aria-pressed':chosen},summary(i))}</div>:
                  <Collapsible role="listitem" key={i.id} open={chosen} onOpenChange={open=>select(open?i.id:'')}>
                    <CollapsibleTrigger render={row}>{summary(i)}</CollapsibleTrigger>
                    <CollapsibleContent>{details(i)}</CollapsibleContent>
                  </Collapsible>
              })}</ItemGroup>:showEmpty()}
              {hasOlder&&<div className="ntMore36"><Button variant="ghost" size="sm" busy={remote.action === 'older'} disabled={remote.busy || scenario === 'offline'} onClick={loadMore}>{t.older}<ChevronDown aria-hidden size={15}/></Button></div>}
            </div>
            {wide&&current&&<div className="ntPreview36">{details(current)}</div>}
          </div>}
        </TabsContent>)}
      </Tabs>
    </Card>
    {data.length>0&&<p className="ntHint36"><InfoIcon aria-hidden size={14}/>{t.help}</p>}
  </div>
}
