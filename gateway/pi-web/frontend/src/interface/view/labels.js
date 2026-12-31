import adminFieldLabels from '@/review/admin-fields.catalog'
import assistantLabels from '@/review/lirki.catalog'
import networkCopy from '@/review/review-copy.catalog'
import locationLabels from '@/locales/node-map.catalog'
import modbusConsoleText from '@/locales/modbus-console.catalog'
import interfaceCopy from '@/locales/interface.catalog'
import { sectionTitles } from '../settings/directory'
import settingsCopy from '@/review/admin-copy.catalog'
import interfaceMessages from '@/locales/messages.catalog'
const fieldMessages = adminFieldLabels
var networkText = networkCopy
const assistantText = assistantLabels
const visualLabels = networkText.visualization
const nodeLocationLabels = locationLabels
const geoLabels = interfaceCopy.geo
const overviewLabels = interfaceMessages.network
const workspaceLabels = {
  nav: [
    overviewLabels.overview,
    overviewLabels.topology,
    locationLabels.title,
    overviewLabels.visualization,
    modbusConsoleText.title,
    overviewLabels.notifications,
    overviewLabels.settings,
    overviewLabels.help,
    overviewLabels.signOut,
  ],
  mini: [
    overviewLabels.mobile.home,
    overviewLabels.mobile.topology,
    overviewLabels.mobile.map,
    overviewLabels.mobile.history,
    overviewLabels.mobile.alerts,
    overviewLabels.mobile.menu,
  ],
  server: interfaceCopy.services.server,
  collapse: interfaceMessages.common.collapseSidebar,
  expand: interfaceCopy.expandRail,
  night: interfaceCopy.darkMode,
  day: interfaceCopy.lightMode,
  bot: assistantLabels.name,
  when: ['now-1h', 'now-24h', 'now-7d', 'now-30d'].map((key) => overviewLabels.historyPeriod.presets[key]),
  now: overviewLabels.now,
  history: interfaceCopy.indicatorHistory,
  move: interfaceCopy.navigation.move,
  up: interfaceCopy.fleet.up,
  down: interfaceCopy.fleet.down,
  exit: interfaceCopy.finishLayout,
  order: interfaceCopy.navigation.order,
  more: overviewLabels.mobile.menu,
  gap: overviewLabels.noHistory,
  reset: interfaceCopy.resetLayout,
  routes: interfaceMessages.common.navigation,
  app: interfaceMessages.login.brand,
  mark: overviewLabels.detailsDescription,
}
const navigationItems = [...workspaceLabels.nav]
const settingsRoutes = {
  route: [settingsCopy.pages[3].title, settingsCopy.pages[8].title],
  system: settingsCopy.system.sections,
  oneDay: interfaceCopy.oneDay,
  pick: interfaceCopy.selectIndicator,
  linked: interfaceCopy.navigation.linked,
}
const toolbarLabels = {
  nodes: overviewLabels.nodes,
  placeholder: interfaceCopy.fleet.search,
  clear: interfaceCopy.fleet.clear,
  prev: interfaceCopy.fleet.previous,
  next: interfaceCopy.fleet.next,
  all: interfaceCopy.navigation.all,
  none: interfaceCopy.fleet.empty,
  pending: interfaceCopy.navigation.pending,
  ready: interfaceCopy.navigation.ready,
  mute: interfaceCopy.muteSounds,
  unmute: interfaceCopy.enableSounds,
  first: interfaceCopy.fleet.first,
  last: interfaceCopy.fleet.last,
}
const names44 = sectionTitles
export {
  visualLabels,
  nodeLocationLabels,
  settingsRoutes,
  assistantText,
  workspaceLabels,
  networkText,
  geoLabels,
  names44,
  overviewLabels,
  fieldMessages,
  navigationItems,
  toolbarLabels,
}
