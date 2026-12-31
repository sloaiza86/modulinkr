import type { ComponentProps } from 'react'
import { ArrowLeftIcon, ArrowRightIcon, ArrowUpRightIcon, CheckCheckIcon, MailOpenIcon, BellIcon, BookmarkIcon, CalendarDaysIcon, CalendarIcon, ChartNoAxesCombinedIcon, CheckIcon, ChevronDownIcon, ChevronRightIcon, CircleQuestionMarkIcon, CopyIcon, DownloadIcon, EllipsisIcon, ExpandIcon, EyeIcon, FileUpIcon, HistoryIcon, InfoIcon, LayoutDashboardIcon, LayoutGridIcon, ListFilterIcon, LogOutIcon, MapPinIcon, NetworkIcon, PanelLeftCloseIcon, PanelLeftIcon, PanelLeftOpenIcon, PencilIcon, PlayIcon, PlusIcon, RotateCcwIcon, SearchIcon, SettingsIcon, SparklesIcon, SquareTerminalIcon, Trash2Icon, TriangleAlertIcon, UploadIcon, XIcon, ArrowDownLeftIcon, CircleCheckIcon, ClockIcon, MenuIcon, MinusIcon, MoonIcon, RotateCcwClockIcon, SendIcon, SquarePenIcon, SunIcon, Volume2Icon, VolumeXIcon } from 'lucide-react'
import { Alert, AlertTitle } from '@/components/ui/alert'
import { AlertDialogFooter, AlertDialogHeader, alertDialogSurface } from '@/components/ui/alert-dialog'
import { Badge } from '@/components/ui/badge'
import { GaugeToneLabel } from '@/components/dashboardblocks/gauge'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Combobox, ComboboxInput } from '@/components/ui/combobox'
import { DialogFooter, DialogHeader, dialogSurface } from '@/components/ui/dialog'
import { Field, FieldDescription, FieldError, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { ReviewSearch } from '@/review/review-search'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Select, SelectTrigger, SelectValue } from '@/components/ui/select'
import { SidebarMenuButton, SidebarProvider } from '@/components/ui/sidebar'
import { Spinner } from '@/components/ui/spinner'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { ToastIcon } from '@/components/ui/toast'
import { toastSurface } from '@/components/ui/toast-manager'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { tooltipSurface } from '@/components/ui/tooltip-surface'
import { StatusInfoIcon } from '@/components/status-symbols'
import { WorkspaceLoading } from '@/components/ui/workspace-loading'
import loraConnected from '@/assets/network/lora-connected.png'
import modbusOffline from '@/assets/network/modbus-offline.png'
import { TechnologyStatus } from '@/components/network/network-icons'
import { NumberInput } from '@/components/vibra/number-input'
import { NodeConfigurationSteps } from '@/review/node-configuration-steps'
import { ReviewLoading } from '@/review/review-state'
import demoQr from '../../tests/fixtures/totp-qr.base64?raw'
import progressLight from '@/assets/welcome/setup-progress-light.svg'
import progressDark from '@/assets/welcome/setup-progress-dark.svg'
import { brandLogo } from '@/lib/brand'
import { brandSymbol as symbol } from '@/lib/brand'
import institutions from '@/assets/us-posgrado.png'
import { cn } from '@/lib/utils'
import es from './es.json'

// Se usan las imágenes y marcas de ProtocolIndicator y TechnologyStatus.
function LoRaIncomingIcon() {
  return <>
    <img className="technology-image technology-lora" src={loraConnected} width={100 / 3} height={32} alt="" />
    <span aria-hidden="true" className="technology-secondary absolute right-0 top-0.5 flex items-center"><ArrowDownLeftIcon data-icon="inline-end" /></span>
  </>
}

function ModbusWaitingIcon() {
  return <>
    <img className="technology-image technology-modbus" src={modbusOffline} width={188 / 3} height={32} alt="" />
    <span aria-hidden="true" className="technology-secondary absolute right-0 top-0.5 flex items-center"><CircleQuestionMarkIcon data-icon="inline-end" /></span>
  </>
}

// Se conserva el trazado de EquipmentIcon para el nodo sin importar la vista de Resumen.
function NodeMarkerIcon() {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M6 8V2.4" stroke="var(--gold)" strokeWidth="2.4" />
    <rect x="5.6" y="7.9" width="12.8" height="13.5" rx="2.6" />
    <path d="M9.3 12.1h5.4M9.3 16.8h.1" />
  </svg>
}

const icons = { ArrowLeftIcon, ArrowRightIcon, ArrowUpRightIcon, CheckCheckIcon, MailOpenIcon, BellIcon, BookmarkIcon, CalendarDaysIcon, CalendarIcon, ChartNoAxesCombinedIcon, CheckIcon, ChevronDownIcon, ChevronRightIcon, CircleQuestionMarkIcon, CopyIcon, DownloadIcon, EllipsisIcon, ExpandIcon, EyeIcon, FileUpIcon, HistoryIcon, InfoIcon, LayoutDashboardIcon, LayoutGridIcon, ListFilterIcon, LogOutIcon, MapPinIcon, NetworkIcon, PanelLeftCloseIcon, PanelLeftIcon, PanelLeftOpenIcon, PencilIcon, PlayIcon, PlusIcon, RotateCcwIcon, SearchIcon, SettingsIcon, SparklesIcon, SquareTerminalIcon, Trash2Icon, TriangleAlertIcon, UploadIcon, XIcon, ArrowDownLeftIcon, CircleCheckIcon, ClockIcon, MenuIcon, MinusIcon, MoonIcon, RotateCcwClockIcon, SendIcon, SquarePenIcon, SunIcon, Volume2Icon, VolumeXIcon, LoRaIncomingIcon, ModbusWaitingIcon, NodeMarkerIcon }
type Action = ComponentProps<typeof Button>
type Mark = ComponentProps<typeof Badge>
export type PreviewData = {
  labels: string[]
  size?: Action['size']
  variants?: string[]
  input?: string
  icon?: keyof typeof icons
  icons?: (keyof typeof icons)[]
  tone?: string
  danger?: boolean
  showValue?: boolean
}
const t = es.instances.previewLabels
const actions = ['Button', 'AlertDialogAction', 'AlertDialogCancel', 'AdminOperation']
const groups = ['TabsList', 'TabsTrigger', 'SettingsTabsList', 'SettingsCategoryList']
const wrap = 'h-auto min-h-8 max-w-full whitespace-normal py-1 [overflow-wrap:anywhere]'

function ActionStates({ sample }: { sample: PreviewData }) {
  const { labels, size = 'default', variants = ['default'] } = sample
  return <div className="flex min-w-0 flex-wrap items-center gap-2">
    {Array.from({ length: Math.max(labels.length, variants.length) }, (_, index) => {
      const label = labels[index] ?? labels[0]
      const name = sample.icons?.[index] ?? sample.icon
      const Icon = name && icons[name]
      const compact = size?.startsWith('icon')
      const protocol = Icon === LoRaIncomingIcon || Icon === ModbusWaitingIcon
      const pending = label.endsWith('…')
      const variant = (variants[index] ?? variants[0]) as Action['variant']
      return <Button key={index} data-example-variant={variant} data-example-size={size}
        type="button" disabled={pending} variant={variant} size={size} aria-label={label}
        className={protocol ? 'technology-slot relative h-10 w-auto min-w-10 px-1' : compact ? undefined : 'max-w-full whitespace-normal [overflow-wrap:anywhere] [height:auto] min-h-[var(--example-height)] py-1'}
        style={{ '--example-height': size === 'comfortable' ? 'var(--control-height-comfortable)' : size === 'xs' ? '1.5rem' : size === 'sm' ? '1.75rem' : '2rem' } as React.CSSProperties}>
        {pending ? <Spinner data-icon="inline-start" /> : Icon && <Icon data-icon={compact ? undefined : 'inline-start'} />}
        {(!compact || sample.showValue) && label}
      </Button>
    })}
  </div>
}

function PreviewBody({ id, kind, sample }: { id: string; kind: string; sample: PreviewData }) {
  const { labels, variants, icon } = sample
  const label = labels[0]
  const Icon = icon && icons[icon]
  if (actions.includes(kind)) return <ActionStates sample={sample} />
  if (kind === 'SidebarMenuButton') return <SidebarProvider className="min-h-0">
    <SidebarMenuButton>{Icon && <Icon />}<span>{label}</span></SidebarMenuButton>
  </SidebarProvider>
  if (kind === 'button') {
    if (id.includes('/number-input.')) return <NumberInput value="1" onValueChange={() => {}} />
    if (id.includes('/node-configuration-steps.')) return <NodeConfigurationSteps labels={[label]} current={0} onSelect={() => {}} />
    if (id.includes('/sidebar.')) return <SidebarProvider className="min-h-0"><SidebarMenuButton><PanelLeftIcon />{label}</SidebarMenuButton></SidebarProvider>
    return <Button variant="ghost" className={wrap}><NetworkIcon />{label}<ChevronRightIcon /></Button>
  }
  if (groups.includes(kind)) return <Tabs defaultValue="0" className="min-w-0">
    <TabsList className="h-auto max-w-full flex-wrap">{labels.map((value, i) =>
      <TabsTrigger key={i} value={String(i)} className={wrap}>{value}</TabsTrigger>)}</TabsList>
  </Tabs>
  if (kind === 'ToggleGroup' || kind === 'ToggleGroupItem') return <ToggleGroup variant="outline" spacing={0} value={['0']} className="max-w-full flex-wrap">
    {labels.map((value,i) => <ToggleGroupItem key={i} value={String(i)} className={wrap}>{value}</ToggleGroupItem>)}
  </ToggleGroup>
  if (kind === 'Input') return <Input aria-label={label} type={sample.input} readOnly defaultValue={sample.input === 'search' ? '' : label} placeholder={label} />
  if (kind === 'Textarea') return <Textarea aria-label={label} readOnly defaultValue={label} />
  if (kind === 'SelectTrigger') return <Select value={label}><SelectTrigger className="w-full"><SelectValue /></SelectTrigger></Select>
  if (kind === 'ComboboxInput') return <Combobox><ComboboxInput className="me-1 min-w-0" placeholder={label} triggerLabel={t.select} /></Combobox>
  if (kind === 'Checkbox' || kind === 'Switch') {
    const Choice = kind === 'Checkbox' ? Checkbox : Switch
    return <Field orientation="horizontal"><Choice defaultChecked /><FieldLabel>{label}</FieldLabel></Field>
  }
  if (kind === 'FieldDescription') return <FieldDescription>{label}</FieldDescription>
  if (kind === 'FieldError') return <FieldError>{label}</FieldError>
  if (kind === 'Badge') {
    const tones = ['positive','caution','critical','neutral'] as const
    return <div className="flex flex-wrap gap-2">{labels.map((value,i) =>
      <Badge key={i} wrap variant={variants?.[i] as Mark['variant']}>
        {id.startsWith('components/network/gateway-metrics.tsx#')
          ? <GaugeToneLabel tone={tones[i]} label={value} className="text-xs whitespace-normal" />
          : value}
      </Badge>)}</div>
  }
  if (kind === 'Alert') {
    const error = variants?.[0] === 'destructive'
    return <Alert variant={error ? 'destructive' : 'default'}>{error ? <TriangleAlertIcon /> : <InfoIcon />}<AlertTitle>{label}</AlertTitle></Alert>
  }
  if (kind === 'toast') return <div className={cn(toastSurface, 'flex max-w-sm items-center gap-2 p-3')}>
    <ToastIcon type={sample.tone} /><span className="min-w-0 flex-1">{label}</span><XIcon className="size-4" />
  </div>
  if (kind === 'Tooltip') return <span className={cn(tooltipSurface, 'max-w-full justify-self-start')}>{label}</span>
  if (kind === 'Popover') return <Popover><PopoverTrigger render={<Button className={wrap} variant="outline" />}>{label}<ChevronDownIcon /></PopoverTrigger></Popover>
  if (kind === 'InfoIcon' || kind === 'Info') {
    const Symbol = id.startsWith('components/status-symbols.') || id.startsWith('review/settings-review.') ? StatusInfoIcon : InfoIcon
    return <span className="flex items-start gap-2"><Symbol className="mt-0.5 size-4 shrink-0 text-muted-foreground" />{label}</span>
  }
  if (kind === 'ArrowLeftIcon') return <Button variant="ghost"><ArrowLeftIcon data-icon="inline-start" />{label}</Button>
  if (kind === 'ReviewLoading') return <ReviewLoading label={label} />
  if (kind === 'WorkspaceLoading') return <div className="[&_.workspace-loading]:min-h-0"><WorkspaceLoading /></div>
  if (kind === 'img') {
    if (id === 'interface/settings/About46.jsx#img.1') return <img alt={label} className="size-14 object-contain" src={symbol} />
    if (id === 'interface/settings/About46.jsx#img.2') return <img alt={label} className="w-56 max-w-full" src={institutions} />
    if (id.startsWith('setup/setup-workspace.')) return <div className="w-32 max-w-full">
      <img alt="" className="block dark:hidden" src={progressLight} />
      <img alt="" className="hidden dark:block" src={progressDark} />
    </div>
    if (label === 'QR') return <img alt="" className="size-28" src={'data:image/png;base64,' + demoQr.trim()} />
    if (id.includes('network-icons')) return <TechnologyStatus technology={label === 'LoRa' ? 'lora' : 'nbiot'} state="connected" />
    const crop = id.includes('navigation-header') && id.endsWith('.2')
    const header = id.includes('navigation-header') || id.includes('wifi-recovery')
    return <div className={crop ? 'w-[38px] overflow-hidden' : 'max-w-full'}>
      {[false,true].map(dark => <img key={String(dark)} alt="" src={brandLogo(dark)}
        className={cn(dark ? 'hidden dark:block' : 'block dark:hidden', crop ? 'h-11 max-w-none' : header ? 'h-14' : 'h-24', 'w-auto object-contain')} />)}
    </div>
  }
  if (kind.includes('Dialog')) {
    const critical = kind.startsWith('Alert')
    const Header = critical ? AlertDialogHeader : DialogHeader
    const Footer = critical ? AlertDialogFooter : DialogFooter
    return <div className={cn(critical ? alertDialogSurface : dialogSurface, 'static z-auto translate-x-0 translate-y-0 max-w-sm')}>
      {!kind.endsWith('Footer') && <Header><span className="font-medium">{label}</span></Header>}
      <Footer className="flex-wrap"><Button variant="outline">{critical ? t.cancel : t.close}</Button>
        {critical && <Button variant={sample.danger ? 'destructive' : 'default'}>{t.confirm}</Button>}</Footer>
    </div>
  }
  if (['CardHeader','AdminSection','CardAction'].includes(kind)) return <Card size="sm">
    <CardHeader className="flex flex-wrap items-center justify-between gap-2"><CardTitle>{label}</CardTitle>
      {kind === 'CardAction' && <CardAction className="max-w-full self-center">
        {sample.input === 'search'
          ? <ReviewSearch id={'sample-'+id} label={labels[1]} value="" onValueChange={() => {}} />
          : variants?.[0] === 'outline'
            ? <Button variant="outline" size="sm">{labels[1]}</Button>
            : <Badge wrap variant={variants?.[0] as Mark['variant']}>{labels[1]}</Badge>}
      </CardAction>}</CardHeader>
  </Card>
  throw new Error('Missing component preview for ' + id)
}

// Las muestras no montan portales, no capturan el foco ni envían operaciones al Gateway.
export function ControlPreview(props: { id: string; kind: string; sample: PreviewData }) {
  return <div inert aria-hidden="true" data-preview-id={props.id} data-preview-kind={props.kind} className="grid min-w-0 gap-2">
    <PreviewBody {...props} />
  </div>
}
