import type { Locale } from '@/lib/locale'
import es from '../locales/help.es.json'
import en from '../locales/help.en.json'
import ca from '../locales/help.ca.json'
import valencian from '../locales/help.ca-valencia.json'
import eu from '../locales/help.eu.json'
import gl from '../locales/help.gl.json'
import aranese from '../locales/help.oc-aranes.json'

export const helpCopy: Record<Locale, typeof es> = {
  es, en, ca, 'ca-valencia': valencian, eu, gl, 'oc-aranes': aranese,
}
