import { activeLocale, isLocale, type Locale } from './locale.ts'
import messages from '../locales/messages.catalog.ts'

// Algunos navegadores omiten el euskera, el gallego o el aranés. Se conserva la coma decimal.
export const measurementLocale = Intl.NumberFormat.supportedLocalesOf(activeLocale).length ? activeLocale : 'ca'

// El patrón de CLDR depende del idioma de la pantalla aunque el navegador use otro para la cifra.
function percentParts(value: string, locale: Locale, qualifier = '') {
  if (locale === 'eu') {
    const sign = value.match(/^[+−-]/)?.[0] ?? ''
    return { prefix: sign + '%\u00a0', value: value.slice(sign.length), suffix: qualifier }
  }
  const gap = locale === 'en' ? '' : locale === 'oc-aranes' ? '\u202f' : '\u00a0'
  return { prefix: '', value, suffix: gap + '%' + qualifier }
}

// Base UI calcula el porcentaje a partir de los límites de la barra y ya entrega la cifra redondeada.
export function localizedPercentText(text: string, locale: Intl.LocalesArgument = activeLocale) {
  if (!isLocale(locale) || !text.includes('%')) return text
  const parts = percentParts(text.replace('%', '').trim(), locale)
  return parts.prefix + parts.value + parts.suffix
}

const humidity = (unit: string) => unit === '%RH' || unit === '% HR'

export function unitLabel(unit: string) {
  return humidity(unit) ? '% ' + messages.network.relativeHumiditySymbol : unit
}

// La lectura ya está expresada en puntos de la escala de 0 a 100. Se respeta su precisión.
export function measurementParts(value: string, unit: string) {
  const relative = humidity(unit)
  if (unit !== '%' && !relative) return { prefix: '', value, suffix: unit ? '\u00a0' + unit : '' }
  const qualifier = relative ? '\u00a0' + messages.network.relativeHumiditySymbol : ''
  return percentParts(value, activeLocale, qualifier)
}

export function formatMeasurement(value: string, unit: string) {
  const parts = measurementParts(value, unit)
  return parts.prefix + parts.value + parts.suffix
}
