import { ChartNoAxesCombinedIcon, CircleQuestionMarkIcon, LayoutDashboardIcon, LogOutIcon, MapPinnedIcon, NetworkIcon, Settings2Icon, SquareTerminalIcon } from 'lucide-react'
import messages from '@/locales/messages.catalog'
import map from '@/locales/node-map.catalog'
import modbus from '@/locales/modbus-console.catalog'

const t = messages.network
export const routes = [
  ['overview', t.overview, LayoutDashboardIcon],
  ['topology', t.topology, NetworkIcon],
  ['locations', map.title, MapPinnedIcon],
  ['visualization', t.visualization, ChartNoAxesCombinedIcon],
  ['modbus', modbus.title, SquareTerminalIcon],
  ['notifications', t.notifications, null],
  ['settings', t.settings, Settings2Icon],
  ['help', t.help, CircleQuestionMarkIcon],
  ['logout', t.signOut, LogOutIcon],
] as const
export type NavigationDestination = typeof routes[number][0]
