import ca from '@/locales/backup.ca.json'
import valencia from '@/locales/backup.ca-valencia.json'
import en from '@/locales/backup.en.json'
import es from '@/locales/backup.es.json'
import eu from '@/locales/backup.eu.json'
import gl from '@/locales/backup.gl.json'
import aranese from '@/locales/backup.oc-aranes.json'
import type { Locale } from './setup-client'
import { localizedCatalog } from '../lib/locale.ts'

export type BackupCopy = typeof es

const caValencia = { ...ca, ...valencia, errors: { ...ca.errors, ...valencia.errors } }
const catalogs = { es, en, ca, 'ca-valencia': caValencia, eu, gl, 'oc-aranes': aranese }

export function getBackupCopy(locale: Locale): BackupCopy {
  return localizedCatalog(catalogs, locale)
}
