export function displayUnit(unit: string): string {
  return unit === 'C' ? '°C' : unit === '%RH' ? '% HR' : unit
}

export function displayActionName(name: string, modbusFunction: unknown): string {
  const suffix = modbusFunction === 'write_single_register' ? '06' : modbusFunction === 'write_multiple_registers' ? '10' : null
  return suffix && name.endsWith(` (${suffix})`) ? name.slice(0, -5) : name
}

export function validUnitLabel(unit: string): boolean {
  const bytes = new TextEncoder().encode(unit)
  return bytes.length <= 8 && Array.from(unit).every(character => character.codePointAt(0)! >= 32 && character.codePointAt(0)! !== 127) && new TextDecoder().decode(bytes) === unit
}
