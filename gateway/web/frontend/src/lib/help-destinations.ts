export function workspaceTab(section: string, search = location.search) {
  const params = new URLSearchParams(search)
  const screen = params.get('screen')
  const current = screen === 'settings' ? params.get('section') : screen
  return current === section ? params.get('tab') : null
}

type Step = { intent: string | null; stage: string; activation: string; failed: boolean; hasCode: boolean
  checked: boolean; mode: string; hasAddress: boolean }

export function setupChapter(step: Step) {
  if (step.failed) return 12
  if (!step.intent) return 1
  if (step.stage === 'gateway') return step.hasCode ? 4 : 3
  if (step.stage === 'heltec' || step.stage === 'radio') return 4
  if (step.intent === 'restore') return 2
  if (step.stage === 'server') {
    if (step.checked) return 8
    if (step.mode === 'existing') return 6
    return step.hasAddress ? 7 : 5
  }
  if (step.stage === 'account') return 9
  if (step.activation === 'credentials' || step.activation === 'factor' || step.activation === 'recovery') return 10
  return 11
}

// Los identificadores internos se mantienen en los siete idiomas.
export function setupTopic(step: Step) {
  const chapter = setupChapter(step)
  if (chapter === 4 && step.stage === 'heltec') return '4.6'
  if (chapter === 4 && step.stage === 'radio') return '4.7'
  return chapter + '.0'
}

const screenTopics = new Map([
  ['overview', '2.0'], ['topology', '3.0'], ['locations', '3.0'], ['modbus', '8.2'],
  ['visualization', '10.0'], ['notifications', '11.0'],
])

const settingsTopics = new Map([
  ['wifi', '4.0'], ['ethernet', '4.0'], ['proxy', '4.0'],
  ['server', '5.0'], ['system', '5.0'], ['mqtt', '5.0'], ['database', '5.0'],
  ['nodes', '6.0'], ['mesh', '7.0'], ['ai', '8.3'], ['alarms', '11.0'], ['smtp', '11.0'],
  ['bacnet', '12.1'], ['external-mqtt', '12.2'], ['external-database', '12.3'], ['external-mcp', '12.4'],
  ['users', '13.0'], ['certificates', '14.0'],
  ['appearance', '15.0'], ['account', '15.0'], ['timezone', '15.0'], ['about', '15.0'],
  ['updates', '16.0'], ['firmware', '16.0'], ['radio', '16.0'], ['backups', '17.0'],
  ['diagnostic', '18.0'], ['logs', '18.0'], ['quarantine', '18.0'],
])

export function manualTopic(screen: string, page: string, group: string | null) {
  if (screen !== 'settings') return screenTopics.get(screen)
  if (page === 'home' && group === 'integrations') return '12.0'
  return settingsTopics.get(page)
}
