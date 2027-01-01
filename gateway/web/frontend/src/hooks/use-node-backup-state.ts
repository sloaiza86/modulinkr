import { useEffect, useState } from 'react'
import { nodeBackupStatus, type NodeBackupState, type NodeRecovery } from '@/lib/node-backup'

export function useNodeBackupState(active: boolean) {
  const [backup, setBackup] = useState<NodeBackupState | null>(null)
  const [recovery, setRecovery] = useState<NodeRecovery | null>(null)

  useEffect(() => {
    if (!active) return
    const pending = backup?.state === 'pending' ? backup : null
    const enrollment = recovery?.state === 'waiting' ? recovery : null
    const nodeId = enrollment?.nodeId ?? pending?.nodeId ?? 0
    if (!nodeId) return
    let disposed = false
    let delay = 3000
    let timer: ReturnType<typeof setTimeout>

    async function check() {
      try {
        const status = await nodeBackupStatus(nodeId)
        if (disposed) return
        if (pending?.nodeId === nodeId) {
          const conflict = status.pending && ['conflict', 'failed'].includes(status.pending.state)
          const captured = !status.pending && status.confirmed?.device_uid === pending.deviceUid
          if (conflict || captured) {
            setBackup(value => value === pending ? { ...pending, state: conflict ? 'conflict' : 'match' } : value)
          }
        }
        const registration = status.recovery_enrollment
        if (enrollment && status.server_available && registration?.state === 'enrolled'
            && registration.device_uid === enrollment.deviceUid) {
          setRecovery(value => value === enrollment ? { ...enrollment, state: 'enrolled' } : value)
        }
      } catch {
        // Una consulta fallida no invalida los acuses anteriores.
      }
      if (!disposed) {
        delay = Math.min(30000, delay * 2)
        timer = setTimeout(check, delay)
      }
    }

    timer = setTimeout(check, delay)
    return () => { disposed = true; clearTimeout(timer) }
  }, [active, backup, recovery])

  return { backup, setBackup, recovery, setRecovery }
}
