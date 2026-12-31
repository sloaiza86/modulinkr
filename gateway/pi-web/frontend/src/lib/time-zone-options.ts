export function timeZoneOptions(current?: string) {
  return [...new Set([
    'UTC',
    Intl.DateTimeFormat().resolvedOptions().timeZone,
    ...Intl.supportedValuesOf('timeZone'),
    ...(current ? [current] : []),
  ])].map(zone => ({ value: zone, label: zone }))
}
