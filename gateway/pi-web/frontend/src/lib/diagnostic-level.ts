export type DiagnosticLevel = 'error' | 'warning' | 'info' | 'debug'
const ansiSequence = new RegExp(String.fromCharCode(27) + String.raw`\[[0-9;]*m`, 'g')

export function diagnosticLevel(line: string): DiagnosticLevel | null {
  const text = line.replace(ansiSequence, '').replace(/^\s*up=\d+\.\d+s\s+/, '')
  const full = text.match(/^\s*(?:(?:\d{4}-\d{2}-\d{2}[T ])?\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?\s+)?\[?(DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL)\]?(?:[\s:]|$)/i)?.[1]?.toUpperCase()
  const compact = text.match(/^\s*([DIWE])\s+\(\d+\)\s+/)?.[1] ?? text.match(/^\s*\[\s*\d+\s*\]\s*\[([DIWE])\]/)?.[1]
  const level = full ?? compact
  return level === 'ERROR' || level === 'CRITICAL' || level === 'E' ? 'error' : level === 'WARNING' || level === 'WARN' || level === 'W' ? 'warning' : level === 'INFO' || level === 'I' ? 'info' : level === 'DEBUG' || level === 'D' ? 'debug' : null
}

export function diagnosticParts(line: string) {
  const level = diagnosticLevel(line)
  const match = level ? line.match(/\b(DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL)(?=[\s:\]])/i) ?? line.match(/^\s*([DIWE])\s+\(\d+\)/) ?? line.match(/^\s*\[\s*\d+\s*\]\s*\[([DIWE])\]/) : null
  if (!level || !match) return { level: null, prefix: '', marker: '', message: line }
  const start = match.index! + match[0].lastIndexOf(match[1])
  return { level, prefix: line.slice(0, start), marker: match[1], message: line.slice(start + match[1].length) }
}

export function journalDiagnosticLevel(priority: number, message: string): DiagnosticLevel | null {
  const explicit = diagnosticLevel(message)
  if (explicit) return explicit
  if (!Number.isInteger(priority) || priority < 0 || priority > 7) return null
  return priority <= 3 ? 'error' : priority === 4 ? 'warning' : priority === 7 ? 'debug' : 'info'
}
