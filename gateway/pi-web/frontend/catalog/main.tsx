import { useEffect, useRef, useState, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { cn } from '@/lib/utils'
import { ArrowLeftIcon, BellIcon, CheckIcon, EyeIcon, EyeOffIcon, InfoIcon, MoonIcon, SunIcon, TriangleAlertIcon } from 'lucide-react'
import './interactions.css'
import '@fontsource-variable/manrope'
import { SystemSummary } from '@/components/network/system-summary'
import { ServerMetrics } from '@/components/network/server-metrics'
import { demoServer } from '@/lib/server-status'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from '@/components/ui/alert-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/button-variants'
import { Card, CardAction, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverHeader, PopoverTitle, PopoverTrigger } from '@/components/ui/popover'
import { Progress } from '@/components/ui/progress'
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { DesktopNavigation } from '@/components/desktop-navigation'
import { routes } from '@/components/navigation-items'
import { Spinner } from '@/components/ui/spinner'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { Toaster } from '@/components/ui/toast'
import { toast, createToastManager, type ToastPresentation } from '@/components/ui/toast-manager'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { WorkspaceLoading } from '@/components/ui/workspace-loading'
import { NumberInput } from '@/components/vibra/number-input'
import { InformationTip } from '@/components/information-tip'
import { ControlDescription } from '@/components/network/control-description'
import { ControlNotice } from '@/components/network/control-notice'
import { NumericControlInput } from '@/components/network/numeric-control-input'
import { parseNumeric } from '@/lib/number-input'
import { InboxSheet, MobileMenu } from '@/components/mobile-navigation'
import { DesktopMenuTrigger, MobileMenuTrigger } from '@/components/workspace-actions'
import mapCopy from '@/locales/node-map.catalog'
import modbusCopy from '@/locales/modbus-console.catalog'
import { HeaderBrand } from '@/components/navigation-header'
import { TechnologyStatus } from '@/components/network/network-icons'
import { brandLogo } from '@/lib/brand'
import { newPasswordIssue } from '@/lib/account-password'
import { localizedCatalog } from '@/lib/locale'
import messages from '@/locales/messages.catalog'
import setup from '@/locales/setup.es.json'
import admin from '@/review/admin-copy.catalog'
import proxy from '@/review/proxy-copy.catalog'
import campaign from '@/review/firmware-campaign-copy.catalog'
import { NotificationsReview } from '@/review/notification-sample'
import { ReviewLoading, ReviewNotice } from '@/review/review-state'
import { SetupRequestError } from '@/setup/setup-client'
import { SudoAuthorizationDialog } from '@/setup/sudo-authorization-dialog'
import es from './es.json'
import { ReviewIndex } from './review-index'

const t = localizedCatalog({ es })
const { sections, actions, brand, status, forms, layers, loading } = t
const notice = admin.notification
const sample = (title: string) => toast.add({ type: 'info', title })
const row = 'flex flex-wrap items-center gap-2'
const pair = 'grid min-w-0 items-start gap-6 lg:grid-cols-2'
const small = 'text-sm leading-5 text-muted-foreground text-pretty'
type SectionId = keyof typeof sections

function Section({ id, children }: { id: SectionId; children: ReactNode }) {
  return <section id={id} aria-labelledby={id + '-title'} className="grid min-w-0 scroll-mt-32 gap-6 border-t py-8 md:scroll-mt-[4.25rem]">
    <div className="grid gap-1">
      <h2 id={id + '-title'} className="text-xl font-semibold tracking-tight">{sections[id]}</h2>
      <p className={small + ' max-w-[72ch]'}>{t[id].lead}</p>
    </div>
    {children}
  </section>
}

function Example({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return <div className="grid min-w-0 content-start gap-2">
    <h3 className="text-sm font-semibold">{title}</h3>
    {children}
    {hint && <p className={small}>{hint}</p>}
  </div>
}

function Discard() {
  const [open, setOpen] = useState(false)
  return <AlertDialog open={open} onOpenChange={setOpen}>
    <AlertDialogTrigger render={<Button variant="outline" />}>{actions.discard}</AlertDialogTrigger>
    <AlertDialogContent>
      <AlertDialogHeader>
        <AlertDialogTitle>{actions.discardTitle}</AlertDialogTitle>
        <AlertDialogDescription>{actions.discardHelp}</AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogCancel>{messages.common.cancel}</AlertDialogCancel>
        <AlertDialogAction variant="destructive" onClick={() => { setOpen(false); sample(actions.discarded) }}>{actions.discard}</AlertDialogAction>
      </AlertDialogFooter>
    </AlertDialogContent>
  </AlertDialog>
}

function SizeSample({ label, size }: { label: string; size: 'xs' | 'sm' | 'default' | 'lg' | 'comfortable' }) {
  const element = useRef<HTMLButtonElement>(null)
  const [height, setHeight] = useState(0)
  useEffect(() => {
    const button = element.current!
    const observer = new ResizeObserver(() => setHeight(Math.round(button.getBoundingClientRect().height)))
    observer.observe(button)
    return () => observer.disconnect()
  }, [])
  return <div className="grid justify-items-center gap-2">
    <Button ref={element} size={size} variant="outline" onClick={() => sample(label)}>{label}</Button>
    <span className="text-xs text-muted-foreground tabular-nums">{height} px</span>
  </div>
}

function Actions() {
  const [visible, setVisible] = useState(false)
  const showLabel = visible ? actions.hide : actions.show
  const examples = [
    [actions.main, actions.mainHelp, <Button key="main" onClick={() => toast.add({ type: 'success', title: actions.sampleSaved })}>{proxy.save}</Button>],
    [actions.secondary, actions.secondaryHelp, <Button key="secondary" variant="outline" onClick={() => sample(actions.sampleResult)}>{proxy.test}</Button>],
    [actions.risk, actions.riskHelp, <Button key="risk" variant="destructive" onClick={() => sample(actions.discarded)}>{actions.discard}</Button>],
    [actions.cancel, actions.cancelHelp, <><Button variant="outline" onClick={() => sample(actions.sampleCancel)}>{messages.common.cancel}</Button><Button variant="outline" onClick={() => sample(actions.returned)}>{actions.previous}</Button></>],
    [actions.nav, actions.navHelp, <a key="nav" className={buttonVariants({ variant: "ghost" })} data-slot="button" href="#comparison"><ArrowLeftIcon data-icon="inline-start" />{actions.back}</a>],
    [actions.alt, actions.altHelp, <a key="alt" className={buttonVariants({ variant: "link" })} data-slot="button" href="#account">{forms.account}</a>],
    [actions.compact, actions.compactHelp, <Tooltip key="compact"><TooltipTrigger render={<Button aria-label={showLabel} variant="ghost" size="icon" onClick={() => setVisible(!visible)} />}>{visible ? <EyeOffIcon /> : <EyeIcon />}</TooltipTrigger><TooltipContent>{showLabel}</TooltipContent></Tooltip>],
    [actions.busy, actions.busyHelp, <><Button aria-busy="true" disabled><Spinner />{proxy.saving}</Button><Button disabled>{proxy.save}</Button></>],
  ] as const
  const sizes = [['xs', actions.small], ['sm', actions.short], ['default', actions.base], ['lg', actions.large], ['comfortable', actions.comfortable]] as const
  return <Section id="actions">
    <div className="divide-y border-y">
      {examples.map(([name, hint, control]) =>
        <div key={name} className="grid items-center gap-x-6 gap-y-2 py-4 sm:grid-cols-[minmax(0,1fr)_16rem]">
          <div className="grid gap-1"><h3 className="text-sm font-medium">{name}</h3><p className={small}>{hint}</p></div>
          <div className={row}>{control}{name === actions.compact && <span className={small} role="status">{visible ? actions.visible : actions.hidden}</span>}</div>
        </div>)}
    </div>
    <Example title={actions.sizes} hint={actions.sizeHelp}>
      <div className="flex flex-wrap items-center gap-5 py-2">{sizes.map(([size, label]) => <SizeSample key={size} label={label} size={size} />)}</div>
    </Example>
  </Section>
}

function PanelDemo({ dark }: { dark: boolean }) {
  const [expanded, setExpanded] = useState(true)
  const [selected, setSelected] = useState('overview')
  const [inbox, setInbox] = useState(false)
  const bell = useRef<HTMLButtonElement>(null)
  const [items, setItems] = useState(() => admin.examples)
  const [sessionOnly, setSessionOnly] = useState<string[]>([])
  return <Example title={brand.live} hint={brand.liveHelp}>
    <div data-panel="live" data-navigation="workspace" className={cn("workspace overflow-hidden rounded-xl border", !expanded && "compact")}>
      <DesktopNavigation dark={dark} collapsed={!expanded} unread={items.filter(item => !item.read).length}
        live loading={false} bell={bell} inboxOpen={inbox} active={selected} choose={destination => {
          if (destination === 'notifications') setInbox(true)
          else setSelected(destination === 'logout' ? 'overview' : destination)
        }} />
      <div className="flex min-w-0 flex-wrap content-start items-center gap-2 bg-background p-3">
        <DesktopMenuTrigger open={expanded} toggle={() => setExpanded(!expanded)} />
        <span className="min-w-0 break-words" role="status">{routes.find(([key]) => key === selected)?.[1]}</span>
      </div>
      <InboxSheet mobile={false} open={inbox} onOpenChange={setInbox} restoreFocus={() => bell.current ?? false}>
        <NotificationsReview items={items} setItems={setItems} sessionOnly={sessionOnly} setSessionOnly={setSessionOnly}
          scenario="normal" onSettings={() => {setInbox(false); setSelected('settings')}} />
      </InboxSheet>
    </div>
  </Example>
}

function MobileDemo({ dark }: { dark: boolean }) {
  const [open, setOpen] = useState(false)
  const [screen, setScreen] = useState('overview')
  const [items, setItems] = useState(() => admin.examples.filter(item => item.destination === 'database').slice(0, 1).map(item => ({ ...item, read: false })))
  const [sessionOnly, setSessionOnly] = useState<string[]>([])
  const [inbox, setInbox] = useState(false)
  const labels: Record<string, string> = {
    overview: messages.network.overview, topology: messages.network.topology, locations: mapCopy.title,
    visualization: messages.network.visualization, settings: messages.network.settings,
    modbus: modbusCopy.title, notifications: messages.network.notifications, help: messages.network.help,
  }
  return <Example title={brand.mobile} hint={brand.mobileHelp}>
    <div data-panel="mobile" className="flex min-h-48 w-full max-w-sm flex-col justify-between overflow-hidden rounded-xl border bg-background">
      <div className="flex min-h-14 items-center gap-2 border-b px-4 font-medium">
        <MobileMenuTrigger expanded={open} toggle={() => setOpen(!open)} />
        <span role="status">{labels[screen]}</span>
      </div>
      <MobileMenu open={open} onOpenChange={setOpen} active={screen} dark={dark} loading={false}
        unread={items.filter(item => !item.read).length} choose={destination => {
          if (destination === 'notifications') setInbox(true)
          else setScreen(destination === 'logout' ? 'overview' : destination)
        }} />
      <InboxSheet mobile open={inbox} onOpenChange={setInbox}>
        <NotificationsReview items={items} setItems={setItems} sessionOnly={sessionOnly} setSessionOnly={setSessionOnly}
          scenario="normal" onSettings={() => {setInbox(false); setScreen('settings')}} />
      </InboxSheet>
    </div>
  </Example>
}

function Brand({ dark }: { dark: boolean }) {
  const versions = [[brand.rail, 158], [brand.mobileSetup, 152], [brand.desktopSetup, 160],
    [brand.mobileAccess, 148], [brand.desktopAccess, 178], [brand.recovery, 185]] as const
  return <Section id="brand">
    <div className="grid gap-6 lg:grid-cols-2">
      <PanelDemo dark={dark} />
      <MobileDemo dark={dark} />
    </div>
    <Example title={brand.scale} hint={brand.where}>
      <p className={small}>{brand.scaleHelp}</p>
      <dl className="divide-y border-y">{versions.map(([label, w]) => {
        // El original T1 mide 1471 × 256 y las letras ocupan de y=34 a y=216.
        const h = Math.round(w * 256 / 1471)
        const visible = Math.round(w * 182 / 1471)
        return <div key={label} className="grid items-center gap-3 py-4 sm:grid-cols-2">
          <dt className="text-sm font-medium">{label}<span className={'mt-1 block font-normal tabular-nums ' + small}>{w} × {h} px · {brand.letters.replace('{height}', String(visible))}</span></dt>
          <dd><img src={brandLogo(dark)} alt={messages.login.brand} width={w} height={h} className="h-auto max-w-full" /></dd>
        </div>
      })}</dl>
    </Example>
  </Section>
}

function Status() {
  const campaignExampleVersion = '0.0.144'
  const [port, setPort] = useState('0')
  const invalid = !/^\d+$/.test(port) || Number(port) < 1 || Number(port) > 65535
  return <Section id="status">
    <div className={pair}>
      <Card><CardHeader><CardTitle>{status.serviceName}</CardTitle><CardAction><Badge variant="success">{status.running}</Badge></CardAction></CardHeader>
        <CardContent className={small}>{status.serviceTip}</CardContent></Card>
      <Example title={status.resources}>
        <div className={row + ' justify-between'}><span>{status.mqtt}</span><Badge variant="success">{status.online}</Badge></div>
        <div className={row + ' justify-between'}><span>{proxy.services.server}</span><Badge variant="destructive">{status.offline}</Badge></div>
      </Example>
      <Example title={status.target} hint={status.targetHelp}>
        <div className={row + ' justify-between'}><span>{status.node}</span><Badge wrap variant="success">{campaign.online}</Badge></div>
        <p className={small}>{campaign.nodeVersions.lastKnown}: {campaignExampleVersion}</p>
        <p className={small}>{campaign.direct}</p>
      </Example>
      <Example title={status.equipment} hint={status.equipmentTip}>
        <div className={row}><span>{status.node}</span>
          <TechnologyStatus technology="lora" state="connected" />
          <TechnologyStatus technology="mqtt" state="warning" />
          <TechnologyStatus technology="nbiot" state="unknown" />
        </div>
      </Example>
      <Example title={status.connectionTest}>
        <div className={row + ' justify-between'}><span>{proxy.services.proxy}</span><Badge variant="success">{proxy.available}</Badge></div>
        <div className={row + ' justify-between'}><span>{proxy.services.identity}</span><Badge variant="destructive">{proxy.unavailable}</Badge></div>
      </Example>
      <Example title={status.color}><div className={row}>
        <Badge variant="warning">{status.pending}</Badge><Badge variant="secondary">{status.unconfigured}</Badge>
        <Badge variant="outline">{status.unconfirmed}</Badge><Badge variant="secondary">{status.noData}</Badge>
      </div></Example>
      <Example title={status.help}><div className={row}>
        <span>{status.availability}</span>
        <InformationTip label={status.helpOpen} description={status.helpBody} trigger={<Button size="icon" variant="ghost" />}><InfoIcon /></InformationTip>
        <span className="font-medium tabular-nums">{status.metric}</span>
      </div></Example>
    </div>
    <Example title={status.systemOverview} hint={status.systemOverviewHelp}>
      <div className="equipment-content"><ServerMetrics status={demoServer} editing={false} live={false} /></div>
    </Example>
    <div className={pair}>
      <Example title={status.systemHealth} hint={status.systemHealthHelp}>
        <SystemSummary status={demoServer} />
      </Example>
      <Example title={status.systemIssue} hint={status.systemIssueHelp}>
        <dl className="grid gap-3">
          <div className="grid min-w-0 gap-1">
            <dt className="text-sm font-medium">{admin.system.gateway}</dt>
            <dd><SystemSummary status={{ services: [['communications', 'down'], ['web', 'unknown']] }} /></dd>
          </div>
          <div className="grid min-w-0 gap-1">
            <dt className="text-sm font-medium">{admin.system.cloud}</dt>
            <dd><SystemSummary status={{ services: [['mqtt', 'down'], ['consumer', 'down'], ['proxy', 'unknown']] }} /></dd>
          </div>
        </dl>
      </Example>
    </div>
    <Example title={status.required}>
      <Field data-invalid={invalid || undefined} className="max-w-sm">
        <FieldLabel htmlFor="example-port">{proxy.port}</FieldLabel>
        <Input className="w-24" id="example-port" inputMode="numeric" value={port} aria-invalid={invalid}
          aria-describedby="port-help" onChange={event => setPort(event.target.value)} />
        {invalid ? <FieldError id="port-help">{status.invalid}</FieldError> : <FieldDescription id="port-help">{status.portHelp}</FieldDescription>}
      </Field>
    </Example>
  </Section>
}

function SetpointExample() {
  const [value, setValue] = useState('24')
  const [checked, setChecked] = useState(false)
  const [open, setOpen] = useState(false)
  const [invalid, setInvalid] = useState(false)
  const label = messages.network
  return <form className="flex items-start gap-2" onSubmit={event => {
    event.preventDefault()
    const n = parseNumeric(value)
    const valid = n !== null && n >= 0 && n <= 60 && Number.isInteger(2 * n)
    setInvalid(!valid)
    setChecked(valid)
    setOpen(false)
  }}>
    <Field data-invalid={invalid || undefined} className="min-w-0 max-w-48">
      <FieldLabel htmlFor="example-setpoint" className="sr-only">{label.setpoint}</FieldLabel>
      <Tooltip open={open && !invalid} onOpenChange={setOpen}>
        <TooltipTrigger closeOnClick={false} render={<NumericControlInput id="example-setpoint" unit={t.pointer.unit} min={0} max={60}
          step={0.5} value={value} aria-invalid={invalid} aria-describedby={invalid ? 'example-setpoint-error' : undefined}
          onFocus={() => setOpen(true)} onBlur={() => setOpen(false)}
          onValueChange={next => { setValue(next); setInvalid(false); setChecked(false) }} />} />
        <TooltipContent>{label.valueRange}</TooltipContent>
      </Tooltip>
      {invalid && <FieldError id="example-setpoint-error">{label.invalidNumber}</FieldError>}
      {checked && <FieldDescription role="status">{t.pointer.valid}</FieldDescription>}
    </Field>
    <Button type="submit" variant="outline">{t.layers.test}</Button>
  </form>
}

function PointerExamples() {
  const copy = t.pointer
  const examples = [
    ['default', proxy.save], ['outline', messages.common.cancel], ['destructive', admin.actions.remove],
    ['link', t.instances.previewLabels.more],
  ] as const
  const states = [['rest', copy.rest], ['hover', copy.hover], ['focus', copy.focus]] as const
  return <Section id="pointer">
    <Example title={copy.compare} hint={copy.compareHelp}>
      <div className="grid grid-cols-3 gap-x-2 gap-y-3 border-y py-4">
        {states.map(([key, text]) => <div key={key} className="text-center text-xs font-medium text-muted-foreground">{text}</div>)}
        {examples.flatMap(([variant, label]) => states.map(([state]) =>
          <div key={variant + state} inert className="flex min-w-0 justify-center">
            <Button type="button" variant={variant} data-preview-state={state}>{label}</Button>
          </div>))}
      </div>
    </Example>
    <div className="grid gap-1">
      <h3 className="text-base font-medium">{copy.live}</h3>
      <p className={small}>{copy.instructions}</p>
    </div>
    <div className="divide-y border-y">
      {[
        [copy.metric, copy.metricHelp, <div key="metric" className={row}>
          <span>{status.availability}</span>
          <ControlDescription size="icon-sm" label={status.availability} description={status.helpBody} />
          <span className="tabular-nums">{status.metric}</span>
        </div>],
        [copy.signal, copy.signalHelp, <div key="signal" className={row}>
          <span>{status.node}</span>
          <TechnologyStatus technology="lora" state="connected" mode="incoming" label={messages.network.communication.loraIncoming} />
        </div>],
        [copy.order, copy.orderHelp, <div key="order" className={row}>
          <span>{messages.network.setpoint}</span>
          <ControlNotice issue="unverified" label={messages.network.setpoint} />
        </div>],
        [copy.field, copy.fieldHelp, <SetpointExample key="setpoint" />],
        [copy.read, copy.readHelp, <Alert key="read"><InfoIcon aria-hidden="true" /><AlertTitle>{loading.permission}</AlertTitle>
          <AlertDescription>{loading.permissionBody}</AlertDescription></Alert>],
      ].map(([title, hint, example]) => <div key={String(title)} className="grid min-w-0 items-center gap-x-6 gap-y-2 py-4 lg:grid-cols-2">
        <div className="grid gap-1"><h4 className="text-sm font-medium">{title}</h4>
          <p className={small}>{hint}</p></div>
        <div className="min-w-0">{example}</div>
      </div>)}
    </div>
    <div className="grid gap-1"><p className={small}>{copy.data}</p>
      <div className={row + ' gap-x-5'}>
        {([['actions', copy.compact], ['brand', copy.navigation], ['status', copy.forms]] as const).map(([id, label]) =>
          <a key={id} href={'#' + id} className={buttonVariants({ variant: 'link', className: 'px-0' })}>{label}</a>)}
      </div>
    </div>
  </Section>
}

function PasswordExample() {
  const [issue, setIssue] = useState<string>()
  const [verified, setVerified] = useState(false)
  const access = messages.access
  return <form id="account" className="grid scroll-mt-36 gap-4" onChange={() => { setIssue(undefined); setVerified(false) }}
    onSubmit={event => {
      event.preventDefault()
      const fields = new FormData(event.currentTarget)
      const error = newPasswordIssue(String(fields.get('candidate')), String(fields.get('confirmation')))
      setIssue(error === 'required' ? forms.required : error === 'mismatch' ? access.passwordMismatch :
        error ? access[error] : undefined)
      setVerified(!error)
      if (!error) event.currentTarget.reset()
    }}>
    <Example title={forms.account}><p className={small}>{forms.pwHelp}</p></Example>
    <div className={pair}>
      {(['candidate', 'confirmation'] as const).map((id, i) => <Field key={id}>
        <FieldLabel htmlFor={id}>{i ? access.confirmPassword : access.newPassword}</FieldLabel>
        <Input required type="password" autoComplete="new-password" id={id} name={id} aria-describedby="account-rules account-result" />
      </Field>)}
    </div>
    <FieldDescription id="account-rules">{issue ? null : access.passwordRequirements}</FieldDescription>
    <div className={row}>
      <Button variant="outline" type="submit">{forms.check}</Button>
      <div id="account-result" aria-live="polite">
        {issue && <FieldError>{issue}</FieldError>}{verified && <span className="text-status-success">{forms.pwOK}</span>}
      </div>
    </div>
  </form>
}

function Forms() {
  const [auto, setAuto] = useState(true)
  const [mode, setMode] = useState('manual')
  const [auth, setAuth] = useState(false)
  const [amount, setAmount] = useState('7')
  const frequencies = forms.frequencies.map((label, index) => ({ value: String(index), label }))
  return <Section id="forms">
    <Example title={forms.switchTitle}>
      <Field orientation="horizontal" className="min-h-11">
        <Switch id="auto" checked={auto} onCheckedChange={value => {
          setAuto(value); sample(value ? forms.activated : forms.deactivated)
        }} /><FieldLabel htmlFor="auto">{forms.auto}</FieldLabel>
      </Field>
    </Example>
    <div className={pair}>
      <Field><FieldLabel htmlFor="frequency">{forms.frequency}</FieldLabel>
        <Select items={frequencies} defaultValue="0"><SelectTrigger id="frequency"><SelectValue /></SelectTrigger>
          <SelectContent><SelectGroup>{frequencies.map(f => <SelectItem key={f.value} value={f.value}>{f.label}</SelectItem>)}</SelectGroup></SelectContent>
        </Select>
      </Field>
      <Field><FieldLabel htmlFor="retention">{forms.amount}</FieldLabel>
        <div className="w-36"><NumberInput id="retention" min={1} max={100} value={amount} onValueChange={setAmount} /></div>
      </Field>
    </div>
    <Card>
      <CardHeader><CardTitle>{forms.proxyTitle}</CardTitle></CardHeader>
      <CardContent>
        <form className="grid gap-5" onSubmit={event => {event.preventDefault(); toast.add({ type: 'success', title: proxy.saved })}}>
          <FieldGroup className="@container/proxy gap-5">
            <Field><FieldLabel>{proxy.mode}</FieldLabel>
              <ToggleGroup aria-label={proxy.mode} variant="outline" spacing={0} value={[mode]} className="max-w-full"
                onValueChange={values => { if (values.length) setMode(values[0]) }}>
                <ToggleGroupItem value="direct" className="whitespace-normal">{proxy.direct}</ToggleGroupItem>
                <ToggleGroupItem value="manual" className="whitespace-normal">{proxy.manual}</ToggleGroupItem>
              </ToggleGroup>
            </Field>
            {mode === 'manual' && <>
              <div className="grid gap-4 @xs/proxy:grid-cols-[minmax(0,1fr)_6.5rem]">
                <Field><FieldLabel htmlFor="host">{proxy.host}</FieldLabel><Input id="host" required defaultValue="proxy.example.com" /></Field>
                <Field><FieldLabel htmlFor="port">{proxy.port}</FieldLabel><Input id="port" type="number" min={1} max={65535} required defaultValue={8080} /></Field>
              </div>
              <Field orientation="horizontal"><Checkbox id="auth" checked={auth} onCheckedChange={setAuth} /><FieldLabel htmlFor="auth">{proxy.credentials}</FieldLabel></Field>
              {auth && <div className={pair}>
                <Field><FieldLabel htmlFor="user">{proxy.username}</FieldLabel><Input required autoComplete="off" id="user" /></Field>
                <Field><FieldLabel htmlFor="credential">{proxy.password}</FieldLabel><Input autoComplete="new-password" id="credential" type="password" required /></Field>
              </div>}
              <Field><FieldLabel htmlFor="bypass">{proxy.bypass}</FieldLabel><Textarea rows={2} id="bypass" aria-describedby="bypass-help" />
                <FieldDescription id="bypass-help">{proxy.bypassHelp}</FieldDescription>
              </Field>
            </>}
          </FieldGroup>
          <div className={row + ' justify-end border-t pt-4'}>
            <Button type="button" variant="outline" onClick={() => sample(actions.sampleResult)}>{proxy.test}</Button>
            <Button type="submit">{proxy.save}</Button>
          </div>
        </form>
      </CardContent>
    </Card>
    <PasswordExample />
    <p className={small}>{forms.pwHint}</p>
  </Section>
}

function TransferDemo() {
  const [open, setOpen] = useState(false)
  const [value, setValue] = useState(0)
  useEffect(() => {
    if (!open || value >= 100) return
    const id = window.setTimeout(() => setValue(value + 10), 280)
    return () => clearTimeout(id)
  }, [open, value])
  return <Dialog open={open} onOpenChange={next => {
    if (!next && value < 100) return
    if (next) setValue(0)
    setOpen(next)
  }}>
    <DialogTrigger render={<Button variant="outline" />}>{layers.start}</DialogTrigger>
    <DialogContent showCloseButton={false}>
      <DialogHeader>
        <DialogTitle>{value === 100 ? layers.complete : layers.transfer}</DialogTitle>
        <DialogDescription>{layers.progressHelpText}</DialogDescription>
      </DialogHeader>
      <Progress value={value} aria-label={layers.progressLabel}>{value}%</Progress>
      <DialogFooter><Button disabled={value < 100} onClick={() => setOpen(false)}>{messages.common.close}</Button></DialogFooter>
    </DialogContent>
  </Dialog>
}

function AccountDialog() {
  const [code, setCode] = useState('')
  const close = () => setCode('')
  return <>
    <Button variant="outline" onClick={() => setCode(String(Math.floor(Math.random() * 9000) + 1000))}>
      {setup.sudoAuthorization.title}
    </Button>
    {code && <SudoAuthorizationDialog copy={setup} demoPassword={code} demoHelp={es.demoHelp} onCancel={close}
      onContinue={async value => {
        await new Promise(resolve => setTimeout(resolve, 800))
        if (value !== code) throw new SetupRequestError('setup_sudo_password_invalid')
        close()
        sample(layers.authDone)
      }} />}
  </>
}

function Layers() {
  const [editing, setEditing] = useState(false)
  const edit = useRef<HTMLButtonElement>(null)
  return <Section id="layers">
    <div className={pair}>
      <Example title={layers.brief} hint={layers.briefHelp}>
        <Popover>
          <PopoverTrigger render={<Button className="justify-self-start" variant="outline" />}>{layers.note}</PopoverTrigger>
          <PopoverContent className="max-w-[calc(100vw-2rem)]">
            <PopoverHeader><PopoverTitle>{layers.noteTitle}</PopoverTitle></PopoverHeader>
            <p>{layers.noteBody}</p>
          </PopoverContent>
        </Popover>
      </Example>
      <Example title={layers.task} hint={layers.taskHelp}><div><AccountDialog /></div></Example>
      <Example title={layers.loss} hint={layers.lossHelp}><div><Discard /></div></Example>
      <Example title={layers.progress} hint={layers.progressHelp}><div><TransferDemo /></div></Example>
    </div>
    <div id="comparison" className="grid scroll-mt-36 gap-3 border-t pt-5">
      <Example title={layers.comparison} hint={layers.workHelp}>
        {editing ? <div className="grid gap-3">
          <Button autoFocus className="justify-self-start" variant="ghost" onClick={() => {
            setEditing(false); requestAnimationFrame(() => edit.current?.focus())
          }}><ArrowLeftIcon data-icon="inline-start" />{actions.back}</Button>
          <Field><FieldLabel htmlFor="profile">{layers.profileName}</FieldLabel>
            <Input id="profile" defaultValue={layers.profile} readOnly /></Field>
        </div> : <div className={row + ' justify-between'}><span>{layers.profile}</span>
          <Button ref={edit} variant="outline" onClick={() => setEditing(true)}>{layers.edit}</Button></div>}
      </Example>
    </div>
  </Section>
}

type ToastKind = keyof typeof t.toasts
function ToastExample({ type }: { type: ToastKind }) {
  const [container, setContainer] = useState<HTMLDivElement | null>(null)
  const [manager] = useState(() => createToastManager<ToastPresentation>())
  const [label, title, description] = t.toasts[type]
  const payload = { type, title, description: type === 'error' ? description : undefined }
  useEffect(() => {
    if (container) manager.add({ type, title, timeout: 0, description: type === 'error' ? description : undefined })
  }, [container, description, manager, title, type])
  function show() {
    const id = toast.add({ ...payload, timeout: type === 'loading' ? 0 : 4000 })
    if (type === 'loading') window.setTimeout(() => {
      toast.update(id, { type: 'info', title: t.toasts.info[1], timeout: 4000 })
    }, 1700)
  }
  return <div className="grid items-center gap-3 border-t py-5 lg:grid-cols-[minmax(0,1fr)_minmax(17rem,24rem)]">
    <div className="grid gap-1">
      <div className={row}><h4 className="font-medium">{label}</h4>
        <Button size="sm" variant="outline" onClick={show} aria-label={layers.test + ' · ' + label}>{layers.test}</Button></div>
      <p className={small}>{description}</p>
    </div>
    <div aria-hidden="true" inert className="[&_[data-slot=toast-viewport]]:static [&_[data-slot=toast]]:relative [&_[data-slot=toast]]:z-auto">
      <div ref={setContainer} />
      {container && <Toaster container={container} toastManager={manager} />}
    </div>
  </div>
}

function Feedback() {
  const initial = () => admin.examples.filter(item => item.destination === 'database').map(item => ({ ...item, read: false }))
  const [items, setItems] = useState(initial)
  const [sessionOnly, setSessionOnly] = useState<string[]>([])
  const [open, setOpen] = useState(false)
  const unread = items.filter(item => !item.read).length
  return <Section id="feedback">
    <Example title={t.feedback.inbox} hint={t.feedback.tip}>
      <div className={row}>
        <Popover open={open} onOpenChange={setOpen}>
          <PopoverTrigger render={<Button variant="outline" />}><BellIcon />{admin.notifications}
            {unread > 0 && <Badge variant="secondary">{unread}</Badge>}</PopoverTrigger>
          <PopoverContent align="start" className="max-h-[min(32rem,calc(100dvh-3rem),var(--available-height))] w-[min(26rem,calc(100vw-2rem))] p-4">
            <PopoverHeader><PopoverTitle>{admin.notifications}</PopoverTitle></PopoverHeader>
            <NotificationsReview items={items} setItems={setItems} sessionOnly={sessionOnly} setSessionOnly={setSessionOnly}
              scenario="normal" onSettings={() => {setOpen(false); sample(status.resources)}} />
          </PopoverContent>
        </Popover>
        <Button variant="ghost" onClick={() => {setItems(initial()); setSessionOnly([])}}>{t.feedback.reset}</Button>
      </div>
    </Example>
    <Example title={layers.banner}>
      <p className={small}>{layers.bannerHelp}</p>
      <div>{(Object.keys(t.toasts) as ToastKind[]).map(type => <ToastExample key={type} type={type} />)}</div>
    </Example>
  </Section>
}

function Waiting() {
  const [failed, setFailed] = useState(true)
  return <Section id="loading">
    <div className={pair}>
      <Example title={loading.initial}>
        <div className="grid min-h-48 items-center [&_.workspace-loading]:min-h-0"><WorkspaceLoading /></div>
      </Example>
      <Example title={loading.partial}><ReviewLoading label={loading.fetch} /></Example>
      <Example title={loading.phase}><div className={row}><Spinner />{loading.working}</div></Example>
      <Example title={loading.known}><Progress aria-label={loading.transfer} value={65}>{loading.percent}</Progress></Example>
    </div>
    <Example title={loading.empty}><Empty className="border"><EmptyHeader><EmptyTitle>{notice.empty}</EmptyTitle>
      <EmptyDescription>{notice.emptyHelp}</EmptyDescription></EmptyHeader></Empty></Example>
    <Example title={loading.error}>
      {failed ? <ReviewNotice title={loading.retryTitle} description={loading.retryHelp} onRetry={() => setFailed(false)} />
        : <div className={row} role="status"><CheckIcon className="size-4 text-status-success" /><span>{loading.restored}</span>
          <Button variant="outline" onClick={() => setFailed(true)}>{loading.again}</Button></div>}
    </Example>
    <div className={pair}>
      <Alert><InfoIcon /><AlertTitle>{loading.permission}</AlertTitle><AlertDescription>{loading.permissionBody}</AlertDescription></Alert>
      <Alert><TriangleAlertIcon /><AlertTitle>{loading.stale}</AlertTitle><AlertDescription>{loading.staleBody}</AlertDescription></Alert>
    </div>
  </Section>
}

function Spacing() {
  const s = t.spacing
  const examples = [[s.label, '4 / 8', 8], [s.buttons, '8 / 12', 12], [s.cardInset, '12', 12], [s.fields, '16 / 20', 20], [s.group, '24', 24]] as const
  return <Section id="spacing">
    <div className={pair}>
      <dl className="divide-y">{examples.map(([label, amount, gap]) => <div key={label} className={row + ' justify-between py-3'}>
        <dt>{label}</dt>
        <dd className={row + ' tabular-nums'}><span>{amount} px</span>
          <span className="flex w-10 items-center" aria-hidden="true" style={{ gap }}>
            <span className="h-5 w-1 bg-foreground" /><span className="h-5 w-1 bg-foreground" />
          </span>
        </dd>
      </div>)}</dl>
      <Example title={s.form} hint={s.margin}>
        <FieldGroup className="gap-4">
          <Field><FieldLabel htmlFor="name">{s.name}</FieldLabel><Input id="name" autoComplete="off" /></Field>
          <Field><FieldLabel htmlFor="email">{s.email}</FieldLabel><Input id="email" type="email" autoComplete="off" /></Field>
          <div className={row + ' justify-end'}>
            <Button variant="outline" onClick={() => sample(actions.sampleCancel)}>{messages.common.cancel}</Button>
            <Button onClick={() => sample(actions.sampleSaved)}>{proxy.save}</Button>
          </div>
        </FieldGroup>
      </Example>
    </div>
    {import.meta.env.CATALOG_REPORT && <a className={buttonVariants({ variant: 'link', className: 'w-fit px-0' })} href="views.html#overview">{s.openOverview}</a>}
  </Section>
}

export function Catalog() {
  const [dark, setDark] = useState(() => matchMedia('(prefers-color-scheme: dark)').matches)
  const [section, setSection] = useState<SectionId>('actions')
  const ids = Object.keys(sections) as SectionId[]
  useEffect(() => { document.documentElement.classList.toggle('dark', dark) }, [dark])
  useEffect(() => {
    const nodes = Array.from(document.querySelectorAll('main section'))
    const update = () => {
      const bottom = window.scrollY + innerHeight >= document.documentElement.scrollHeight - 2
      const current = bottom ? nodes.at(-1) : nodes.filter(node => node.getBoundingClientRect().top <= 148).at(-1)
      setSection((current?.id as SectionId) || 'actions')
    }
    const target = document.getElementById(location.hash.slice(1))
    if (target) target.scrollIntoView()
    update()
    window.addEventListener('scroll', update, { passive: true })
    return () => window.removeEventListener('scroll', update)
  }, [])
  return <TooltipProvider delay={250}>
    <Toaster label={layers.banner}>
      <header className="sticky top-0 z-30 border-b bg-background">
        <div className="mx-auto flex min-h-16 max-w-7xl items-center justify-between gap-2 px-4 sm:px-8">
          <div className="min-w-0 flex-1 max-sm:[&_img]:w-full max-sm:[&_img]:max-w-32"><HeaderBrand dark={dark} /></div>
          <div className="flex shrink-0 items-center gap-1">
            {import.meta.env.CATALOG_REPORT && <>
              <a className={buttonVariants({ variant: "ghost", size: "sm" })} data-slot="button" href="views.html">{t.views}</a>
              <a className={buttonVariants({ variant: "ghost", size: "sm" })} data-slot="button" href="rules.html">{t.rules}</a>
            </>}
            <Button size="icon" variant="ghost" onClick={() => setDark(!dark)} aria-label={dark ? t.light : t.dark}>
              {dark ? <SunIcon /> : <MoonIcon />}
            </Button>
          </div>
        </div>
      </header>
      <div className="mx-auto grid max-w-7xl items-start gap-6 px-4 pb-14 pt-6 sm:px-8 md:grid-cols-[12rem_minmax(0,1fr)] md:gap-10 md:pt-10 xl:gap-16">
        <nav aria-label={t.nav} className="sticky top-16 z-20 -mx-4 grid gap-1 bg-background px-4 py-2 sm:-mx-8 sm:px-8 md:top-24 md:mx-0 md:max-h-[calc(100dvh-7rem)] md:overflow-y-auto md:p-0">
          <div className="hidden gap-1 md:grid">
            {ids.map(id => <a key={id} href={'#' + id} data-slot="button"
              aria-current={section === id ? 'location' : undefined}
              className={buttonVariants({ variant: section === id ? 'secondary' : 'ghost', className: 'justify-start' })}>{sections[id]}</a>)}
          </div>
          <div className="md:hidden">
            <Select value={section} items={ids.map(id => ({ label: sections[id], value: id }))}
              onValueChange={value => { if (value) location.hash = value }}>
              <SelectTrigger aria-label={t.nav} className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent alignItemWithTrigger={false}><SelectGroup>{ids.map(id =>
                <SelectItem key={id} value={id}>{sections[id]}</SelectItem>)}</SelectGroup></SelectContent>
            </Select>
          </div>
        </nav>
        <main className="min-w-0 text-sm">
          <div className="mb-5 grid gap-2"><h1 className="text-3xl font-semibold tracking-tight text-balance">{t.title}</h1>
            <p className="max-w-[67ch] text-base text-pretty text-muted-foreground">{t.intro}</p></div>
          <Actions />
          <Brand dark={dark} />
          <Status />
          <PointerExamples />
          <Forms />
          <Layers />
          <Feedback />
          <Waiting />
          <Spacing />
          <Section id="instances"><ReviewIndex mode="instances" /></Section>
          <Section id="messages"><ReviewIndex mode="messages" /></Section>
          {import.meta.env.CATALOG_REPORT && <footer className={row + ' border-t pt-4'}>
            <a className={buttonVariants({ variant: "outline" })} data-slot="button" href="rules.html">{t.spacing.read}</a>
            <a className={buttonVariants({ variant: "ghost" })} data-slot="button" href="views.html">{t.views}</a>
          </footer>}
        </main>
      </div>
    </Toaster>
  </TooltipProvider>
}

createRoot(document.getElementById('root')!).render(<Catalog />)
