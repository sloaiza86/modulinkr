import { formatMeasurement } from '@/lib/measurement'
import copy from '@/review/admin-copy.catalog.ts'
import type { ReactNode } from 'react'
import { motion, useReducedMotion } from 'framer-motion'

export type TransferProgress = { received: number; total: number }

export function VelocityToastContent({ children, progress }: { children: ReactNode; progress?: TransferProgress | null }) {
  const reduced = useReducedMotion()
  const value = progress && progress.total > 0 ? Math.max(0, Math.min(100, progress.received / progress.total * 100)) : null
  return <motion.div className="relative overflow-hidden rounded-2xl"
    initial={reduced ? false : { opacity: 0, y: 22, scale: 0.94 }}
    animate={{ opacity: 1, y: 0, scale: 1 }}
    transition={reduced ? { duration: 0 } : { type: 'spring', stiffness: 380, damping: 30, mass: 0.5 }}>
    {children}
    {value !== null && <div role="progressbar" aria-label={copy.configurationRead.progressLabel} aria-valuenow={value} aria-valuetext={formatMeasurement(String(Math.round(value)), '%')} aria-valuemin={0} aria-valuemax={100} className="absolute inset-x-0 bottom-0 h-0.5 overflow-hidden bg-border">
      <motion.div className="h-full bg-foreground" initial={false} animate={{ width: `${value}%` }} transition={{ duration: reduced ? 0 : 0.2 }} />
    </div>}
  </motion.div>
}
