import { useSyncExternalStore } from 'react'
export type ThemePreference = 'light' | 'dark' | 'system'
const styleOptions = {
  font: ['geist', 'system', 'inter', 'plex', 'atkinson', 'manrope', 'dmSans', 'instrumentSans'],
  accent: ['default', 'graphite', 'steel', 'coal', 'titanium'],
  size: ['small', 'standard', 'large', 'extraLarge'],
  density: ['compact', 'standard', 'comfortable'],
} as const
export type StylePreference = { [Option in keyof typeof styleOptions]: (typeof styleOptions)[Option][number] }
const styleKey = 'modulinkr-style'
export const originalStyle: StylePreference = { font: 'geist', accent: 'default', size: 'standard', density: 'standard' }
export function validStyleOption<Option extends keyof StylePreference>(
  option: Option,
  value: unknown,
): value is StylePreference[Option] {
  return (styleOptions[option] as readonly unknown[]).includes(value)
}

function stylePreference() {
  try { return localStorage.getItem(styleKey) ?? '' } catch { return '' }
}

function decodeStyle(value: string): StylePreference {
  const [font, accent, size, density] = value.split(':')
  return {
    font: validStyleOption('font', font) ? font : originalStyle.font,
    accent: validStyleOption('accent', accent) ? accent : originalStyle.accent,
    size: validStyleOption('size', size) ? size : originalStyle.size,
    density: validStyleOption('density', density) ? density : originalStyle.density,
  }
}

export function currentStyle() { return decodeStyle(stylePreference()) }

export function saveStylePreference(value: StylePreference) {
  try { localStorage.setItem(styleKey, [value.font, value.accent, value.size, value.density].join(':')) } catch { return false }
  window.dispatchEvent(new Event(changed))
  return true
}
const changed = 'modulinkr:appearance'
const themeKey = 'modulinkr-theme'
const darkScheme = '(prefers-color-scheme: dark)'

export function themePreference(): ThemePreference {
  try {
    const value = localStorage.getItem(themeKey)
    if (value === 'light' || value === 'dark') return value
  } catch { /* La preferencia del sistema también funciona sin almacenamiento local. */ }
  return 'system'
}

export function resolvedTheme() {
  const preference = themePreference()
  if (preference !== 'system') return preference
  return matchMedia(darkScheme).matches ? 'dark' : 'light'
}

export function applyTheme(theme: 'dark' | 'light') {
  const root = document.documentElement
  root.classList.toggle('dark', theme === 'dark')
  root.style.colorScheme = theme
  root.dataset.theme = theme
}

function subscribe(listener: () => void) {
  const media = matchMedia(darkScheme)
  window.addEventListener(changed, listener); window.addEventListener('storage', listener); media.addEventListener('change', listener)
  return () => { window.removeEventListener(changed, listener); window.removeEventListener('storage', listener); media.removeEventListener('change', listener) }
}
export function setThemePreference(value: ThemePreference) {
  try { localStorage.setItem(themeKey, value) } catch { return false }
  window.dispatchEvent(new Event(changed))
  return true
}

export function useAppearance() {
  const theme = useSyncExternalStore(subscribe, themePreference)
  const resolved = useSyncExternalStore(subscribe, resolvedTheme)
  const style = decodeStyle(useSyncExternalStore(subscribe, stylePreference))
  return { theme, resolved, style, setTheme: setThemePreference }
}
