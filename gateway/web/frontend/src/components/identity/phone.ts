import { activeLocale } from '../../lib/locale.ts'
// Normalización y catálogo de países del Phone Input de Vibra, adaptados a la GUI.
import {
  AsYouType,
  getCountries,
  getCountryCallingCode,
  parsePhoneNumberFromString,
  type CountryCode,
  type PhoneNumber,
} from "libphonenumber-js/min"

export type { CountryCode }

export type PhoneValue = string

export type CountryOption = { code: CountryCode; name: string; callingCode: string }

function parse(text: string, country: CountryCode): PhoneNumber | undefined {
  const parsed = parsePhoneNumberFromString(text, { defaultCountry: country })
  if (parsed?.isPossible()) return parsed
  const compact = text.replace(/[\s().-]/g, "")
  if (!compact.startsWith("00")) return undefined
  const abroad = parsePhoneNumberFromString(`+${compact.slice(2)}`)
  return abroad?.isPossible() ? abroad : undefined
}

export function toE164(text: string, country: CountryCode): PhoneValue | null {
  return parse(text, country)?.number ?? null
}

export function formatAsYouType(text: string, country: CountryCode): string {
  return new AsYouType(country).input(text)
}

export function fromE164(value: PhoneValue): { country?: CountryCode; national: string } {
  const parsed = parsePhoneNumberFromString(value)
  if (!parsed) return { national: value }
  return { country: parsed.country ?? parsed.getPossibleCountries()[0], national: parsed.formatNational() }
}

export function formatPhone(value: PhoneValue): string {
  return parsePhoneNumberFromString(value)?.formatInternational() ?? value
}

const optionsByLocale = new Map<string, CountryOption[]>()

export function countryOptions(locale: string = activeLocale): CountryOption[] {
  let options = optionsByLocale.get(locale)
  if (!options) {
    const names = new Intl.DisplayNames([locale], { type: "region" })
    options = getCountries()
      .map((code) => ({ code, name: names.of(code) ?? code, callingCode: getCountryCallingCode(code) }))
      .sort((a, b) => a.name.localeCompare(b.name, locale))
    optionsByLocale.set(locale, options)
  }
  return options.slice()
}
