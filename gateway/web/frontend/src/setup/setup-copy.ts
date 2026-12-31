import es from '@/locales/setup.es.json'
import en from '@/locales/setup.en.json'
import ca from '@/locales/setup.ca.json'
import valencian from '@/locales/setup.ca-valencia.json'
import eu from '@/locales/setup.eu.json'
import gl from '@/locales/setup.gl.json'
import aranese from '@/locales/setup.oc-aranes.json'
import type { Locale } from './setup-client'

export type SetupCopy = typeof es

export const setupCopy: Record<Locale, SetupCopy> = {
  es, en, ca, 'ca-valencia': valencian, eu, gl, 'oc-aranes': aranese,
}

export function restoreSetupError(code: string, locale: Locale) {
  const copy = setupCopy[locale]
  if (code === 'setup_radio_band_mismatch') return copy.radio.restoreMismatch
  if (code === 'setup_radio_confirmation_required') return copy.radio.restoreRequired
  if (code === 'setup_radio_required' || code === 'setup_radio_unconfirmed'
      || code === 'setup_gateway_certificate_unavailable' || code === 'setup_closed'
      || code === 'setup_host_unverified') return copy.errors[code]
  return undefined
}
