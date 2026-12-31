import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ArrowUpRightIcon, MoonIcon, SunIcon } from 'lucide-react'
import '@/index.css'
import { HeaderBrand } from '@/components/navigation-header'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/button-variants'
import { Field, FieldLabel } from '@/components/ui/field'
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { localizedCatalog } from '@/lib/locale'
import admin from '@/review/admin-copy.catalog'
import es from './es.json'

declare const __GUI_IMAGES__: string
const t = localizedCatalog({ es })
const { reference: copy } = t
const screens = [
  ...Object.entries(copy.pages),
  ...admin.pages.map(({ id, title }) => [id, title]),
  ...Object.entries(copy.scenes),
].map(([value, label]) => ({ value, label }))
const widths = Object.entries(copy.widths).reverse().map(([value, label]) => ({ value, label }))

function Guide() {
  return <main className="mx-auto max-w-3xl px-4 py-8 sm:px-8 sm:py-12">
    <h1 className="text-3xl font-semibold tracking-tight">{t.rules}</h1>
    <nav aria-label={copy.topics} className="mt-5 flex flex-wrap gap-x-5 gap-y-2 border-b pb-6">
      {copy.topicsList.map(({ id, title }) => <a key={id} href={'#' + id}
        className="text-sm font-medium underline-offset-4 hover:underline">{title}</a>)}
    </nav>
    {copy.topicsList.map(({ id, title, rows }) => <section id={id} key={id} className="scroll-mt-16 border-b py-7">
      <h2 className="text-xl font-semibold tracking-tight">{title}</h2>
      <dl className="mt-5 grid gap-4">
        {rows.map(([what, how]) => <div key={what} className="grid gap-1 sm:grid-cols-[10rem_1fr] sm:gap-6">
          <dt className="text-sm font-medium leading-6">{what}</dt>
          <dd className="text-pretty text-sm leading-6 text-muted-foreground">{how}</dd>
        </div>)}
      </dl>
      <a href={'catalog.html#' + id} className={buttonVariants({ variant: 'link', className: 'mt-3 px-0' })}>
        {copy.example}<ArrowUpRightIcon aria-hidden="true" />
      </a>
    </section>)}
  </main>
}

function Choice({ id, label, value, options, onSelect }: {
  id: string
  label: string
  value: string
  options: typeof screens
  onSelect: (v: string) => void
}) {
  return <Field className="min-w-0">
    <FieldLabel htmlFor={id}>{label}</FieldLabel>
    <Select value={value} items={options} onValueChange={v => { if (v) onSelect(v) }}>
      <SelectTrigger id={id} className="w-full"><SelectValue /></SelectTrigger>
      <SelectContent alignItemWithTrigger={false}>
        <SelectGroup>{options.map(item => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}</SelectGroup>
      </SelectContent>
    </Select>
  </Field>
}

function selectedScreen() {
  return screens.find(item => '#' + item.value === location.hash) ?? screens[0]
}

function Views() {
  const [screen, setScreen] = useState(selectedScreen)
  const [width, setWidth] = useState(() => innerWidth < 600 ? '390' : innerWidth < 1100 ? '918' : '1420')
  useEffect(() => {
    const update = () => setScreen(selectedScreen())
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])
  const key = screen.value
  const scene = key.startsWith('install-') ? key.replace('install-', 'install-' + width + '-') :
    width + (width === '320' || width === '918' ? '-dark-' : '-light-') + key
  const path = __GUI_IMAGES__ + '/' + scene + '.png'
  return <main className="mx-auto grid max-w-7xl gap-6 px-4 py-8 sm:px-8 sm:py-10">
    <h1 className="text-3xl font-semibold tracking-tight">{t.views}</h1>
    <div className="grid min-w-0 items-end gap-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] lg:grid-cols-[minmax(0,24rem)_minmax(0,18rem)_auto]">
      <Choice id="screen" label={copy.screen} value={key} options={screens} onSelect={v => { location.hash = v }} />
      <Choice id="width" label={copy.format} value={width} options={widths} onSelect={setWidth} />
      <a className={buttonVariants({ variant: 'outline', className: 'w-fit lg:justify-self-end' })} href={path} target="_blank" rel="noopener">
        {copy.original}<ArrowUpRightIcon aria-hidden="true" />
      </a>
    </div>
    <figure className="min-w-0">
      <img key={path} src={path} alt={screen.label} width={Number(width)} className="mx-auto h-auto max-w-full rounded-xl border" />
    </figure>
  </main>
}

export function Reference() {
  const [dark, setDark] = useState(() => matchMedia('(prefers-color-scheme: dark)').matches)
  useEffect(() => { document.documentElement.classList.toggle('dark', dark) }, [dark])
  const guide = location.pathname.endsWith('/rules.html')
  const link = buttonVariants({ variant: 'ghost', size: 'sm' })
  return <>
    <header className="sticky top-0 z-30 border-b bg-background">
      <div className="mx-auto flex min-h-16 max-w-7xl items-center justify-between gap-2 px-4 sm:px-8">
        <div className="min-w-0 flex-1 max-sm:[&_img]:w-full max-sm:[&_img]:max-w-32"><HeaderBrand dark={dark} /></div>
        <nav className="flex shrink-0 items-center gap-1">
          <a className={link} href="catalog.html">{copy.catalog}</a>
          <a className={link} href={guide ? 'views.html' : 'rules.html'}>{guide ? t.views : t.rules}</a>
          <Button size="icon" variant="ghost" onClick={() => setDark(!dark)} aria-label={dark ? t.light : t.dark}>
            {dark ? <SunIcon /> : <MoonIcon />}
          </Button>
        </nav>
      </div>
    </header>
    {guide ? <Guide /> : <Views />}
  </>
}
createRoot(document.getElementById('root')!).render(<Reference />)
