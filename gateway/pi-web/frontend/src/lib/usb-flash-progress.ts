export type UsbFlashProgress = { phase: 'preparing' | 'writing' | 'verifying' | 'restoring' | 'completed' | 'failed' | 'boot_unconfirmed' | 'blocked'; percent?: number; error?: string }
export function flashPercentage(sizes: number[], index: number, written: number, total: number): number | undefined {
  if (!Number.isInteger(index) || index < 0 || index >= sizes.length || !Number.isFinite(written) || !Number.isFinite(total) || total <= 0) return undefined
  const sum = sizes.reduce((a,b) => a+b,0)
  if (sum <= 0) return undefined
  const complete = sizes.slice(0,index).reduce((a,b) => a+b,0) + sizes[index] * Math.min(1,Math.max(0,written/total))
  return Math.min(100,Math.floor(complete * 100 / sum))
}
