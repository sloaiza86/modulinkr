type StatusTone = 'good' | 'warning' | 'bad' | 'info' | 'neutral'

const statusToneClasses: Record<StatusTone, string> = {
  bad: 'text-destructive',
  good: 'text-status-success',
  info: 'text-status-info',
  neutral: 'text-muted-foreground',
  warning: 'text-status-warning',
}

export { statusToneClasses }
export type { StatusTone }
