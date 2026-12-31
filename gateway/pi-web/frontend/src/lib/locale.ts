export type Locale = 'es' | 'en' | 'ca' | 'ca-valencia' | 'eu' | 'gl' | 'oc-aranes'

export const defaultLocale = 'es'
export const languages = ['es', 'en', 'ca', 'ca-valencia', 'eu', 'gl', 'oc-aranes'] as const
export const isLocale = (value: unknown): value is Locale => languages.some(language => language === value)

const requested = typeof document === 'undefined' ? defaultLocale : document.documentElement.lang
export let activeLocale: Locale = isLocale(requested) ? requested : defaultLocale
let workspace: Record<string, unknown> = {}

// Se carga un único idioma antes de evaluar los módulos que crean mensajes y formatos.
export async function loadWorkspaceLocale(locale: Locale = activeLocale) {
  workspace = locale === defaultLocale ? {} : (await import(`../locales/workspace/${locale}.json`, { with: { type: 'json' } })).default
}

// Una descarga fallida no debe impedir el acceso al Gateway.
export async function initializeLocale() {
  try {
    await loadWorkspaceLocale()
  } catch (error) {
    console.error('workspace_locale_unavailable', activeLocale, error)
    activeLocale = defaultLocale
    await loadWorkspaceLocale(defaultLocale)
  }
}

export function workspaceCatalog<T>(section: string, base: T): T {
  return completeTranslation(base, workspace[section]) as T
}

type Translation<T> = T extends readonly unknown[] | ((...args: never[]) => unknown) ? T
  : T extends object ? { [Key in keyof T]?: Translation<T[Key]> } : T

// Las listas contienen identificadores y opciones ordenadas. Se traducen como una unidad.
function completeTranslation(base: unknown, translation: unknown): unknown {
  if (translation == null || translation === base) return base
  if (!base || typeof base !== 'object' || Array.isArray(base) || typeof translation !== 'object') return translation
  const entries = translation as Record<string, unknown>
  return Object.fromEntries(Object.entries(base).map(([key, value]) => [
    key, completeTranslation(value, Object.hasOwn(entries, key) ? entries[key] : undefined),
  ]))
}

export function localizedCatalog<Catalog>(
  catalogs: { es: Catalog } & Partial<Record<Exclude<Locale, 'es'>, Translation<NoInfer<Catalog>>>>,
  locale: Locale = activeLocale,
): Catalog {
  return completeTranslation(catalogs[defaultLocale], catalogs[locale]) as Catalog
}

// Algunos navegadores solo incluyen los nombres de mes de una parte de los idiomas del visor.
export function localizedDateFormat(options: Intl.DateTimeFormatOptions) {
  if (Intl.DateTimeFormat.supportedLocalesOf(activeLocale).length) {
    return new Intl.DateTimeFormat(activeLocale, options)
  }

  const { dateStyle, timeStyle, ...numeric } = options
  if (dateStyle) {
    numeric.year = 'numeric'
    numeric.month = '2-digit'
    numeric.day = '2-digit'
  } else if (numeric.month) {
    numeric.month = '2-digit'
  }
  if (timeStyle) {
    numeric.hour = '2-digit'
    numeric.minute = '2-digit'
    if (timeStyle !== 'short') numeric.second = '2-digit'
  }
  return new Intl.DateTimeFormat(activeLocale, numeric)
}

const numberRules = new Map<Locale, Intl.PluralRules>()

// Los catálogos actuales distinguen la forma singular del resto de cantidades.
export function usesSingular(count: number, locale: Locale = activeLocale): boolean {
  let rules = numberRules.get(locale)
  if (!rules) {
    rules = new Intl.PluralRules(locale)
    numberRules.set(locale, rules)
  }
  return rules.select(count) === 'one'
}
