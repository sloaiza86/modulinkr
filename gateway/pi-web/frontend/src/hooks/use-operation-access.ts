import { createContext, useContext } from 'react'

export type Access = { unavailable?: boolean; canManage?: boolean; permissions?: string[] }
export const Operations = createContext<Access | null>(null)

export function useOperationAccess() {
  const account = useContext(Operations)
  const has = (key: string) => account?.canManage === true || account?.permissions?.includes(key) === true
  const read = has('readings.view')
  return { checking: account === null, unavailable: account?.unavailable, read, exportData: read && has('data.export'), diagnostics: has('diagnostics.view'), write: read && has('controls.write'), confirm: has('notifications.confirm') }
}
