export function firmwareVersionLabel(version: string | null): string | null {
  const match = version?.trim().match(/^(\d+)\.(\d+)\.(\d+)(?:[-+][0-9A-Za-z.+-]+)?$/)
  return match ? match.slice(1).map(Number).join('.') : null
}

export function isNewerFirmware(candidate?: string, baseline?: string): boolean {
  const left = firmwareVersionLabel(candidate ?? null)
  const right = firmwareVersionLabel(baseline ?? null)
  return !!left && !!right && left.localeCompare(right, undefined, { numeric: true }) > 0
}

export function versionWithoutBuild(version: string): string {
  return version.replace(/\+[0-9A-Za-z.-]+$/, '')
}

export function hideFirmwareBuildInLog(line: string): string {
  return line.replace(/\b(?:v)?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?\+[0-9A-Za-z]+(?:[.-][0-9A-Za-z]+)*/g, versionWithoutBuild)
}
