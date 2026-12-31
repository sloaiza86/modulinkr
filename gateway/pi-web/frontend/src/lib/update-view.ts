import { firmwareAttemptDestination } from './firmware-attempts.ts'

export function updateDestination(search: string, access: { nodes: boolean; radio: boolean; read: boolean }) {
  const params = new URLSearchParams(search)
  const tab = params.get('tab')
  if (tab === 'radio' && access.radio) return { tab }
  if (!access.nodes) return null
  const attempt = firmwareAttemptDestination(`firmware:${params.get('firmwareChannel')}:${params.get('attempt')}`)
  if (attempt && access.read) return { tab: attempt.channel === 'usb' ? 'usb' : 'history', attempt: attempt.id }
  const campaign = params.get('campaign')
  if (campaign && /^[0-9a-f]{32}$/.test(campaign) && access.read) return { tab: 'history', campaign }
  if (tab === 'usb' || tab === 'mesh' || tab === 'history' || params.get('section') === 'firmware') {
    return { tab: !access.read ? 'usb' : tab === 'usb' || tab === 'mesh' ? tab : 'history' }
  }
  return null
}

type Campaign = { state: string; targets: { state: string }[]; schedule?: { active_window?: unknown } }
export function campaignProgress(campaign: Campaign) {
  const total = campaign.targets.length
  const count = (state: string) => campaign.targets.filter(target => target.state === state).length
  const done = count('confirmed')
  const active = campaign.state === 'scheduled' || campaign.state === 'paused'
  return { total, done, waiting: count('waiting_connection'), active,
    running: campaign.state === 'scheduled' && !!campaign.schedule?.active_window,
    percent: total ? Math.floor(100 * done / total) : 0 }
}
