import { activeLocale, localizedCatalog, type Locale } from '@/lib/locale'
import { BackupRequestError, type BackupAccess } from '@/lib/backup-api'
import settingsCa from '@/locales/backup-settings.ca.json'
import settingsValencia from '@/locales/backup-settings.ca-valencia.json'
import settingsEn from '@/locales/backup-settings.en.json'
import settingsEs from '@/locales/backup-settings.es.json'
import settingsEu from '@/locales/backup-settings.eu.json'
import settingsGl from '@/locales/backup-settings.gl.json'
import settingsAranese from '@/locales/backup-settings.oc-aranes.json'
import { getBackupCopy } from '@/setup/backup-copy'

const settingsCaValencia = { ...settingsCa, ...settingsValencia, errors: { ...settingsCa.errors, ...settingsValencia.errors } }

export const copy = getBackupCopy(activeLocale)
export function backupSettingsLabels(locale: Locale = activeLocale) {
  return localizedCatalog({
    es: settingsEs, en: settingsEn, ca: settingsCa, 'ca-valencia': settingsCaValencia, eu: settingsEu, gl: settingsGl, 'oc-aranes': settingsAranese,
  }, locale)
}
export const labels = backupSettingsLabels()

export function backupError(value: unknown, access?: BackupAccess, locale: Locale = activeLocale) {
  const settings = backupSettingsLabels(locale)
  const backup = getBackupCopy(locale)
  if (value instanceof BackupRequestError && value.status === 401 && access === 'session') return settings.sessionExpired
  const code = value instanceof Error ? value.message : ''
  const errors: Record<string, string> = { ...backup.errors, ...settings.errors }
  const sourceErrors = ['server_backup_signer_untrusted', 'server_backup_signature_invalid', 'server_backup_source_untrusted']
  const known = sourceErrors.includes(code) ? 'backup_source_untrusted' : code
  return Object.hasOwn(errors, known) ? errors[known] : backup.unknownError
}
