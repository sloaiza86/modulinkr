import { createContext } from 'react'
export const AdminChoicesContext = createContext<Record<string, { value: string; label: string }[]>>({})
