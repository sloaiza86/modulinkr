import { Volume2 as Volume2Icon, VolumeX as VolumeXIcon } from 'lucide-react'
import * as React from 'react'
import { WorkspaceButton } from './controls.jsx'
import { OverviewTooltip } from './feedback.jsx'
import { WorkspaceContext } from './context.js'
import { toolbarLabels } from './labels.js'
import { playCue, setAudioEnabled } from './audio.js'
function HeaderButton({ label: e, action: t, children: n, kind: r = ``, expanded }) {
  return (
    <OverviewTooltip label={e}>
      <WorkspaceButton size="icon" aria-label={e} aria-expanded={expanded} variant="ghost" className={`tool ` + r} onClick={t}>
        {n}
      </WorkspaceButton>
    </OverviewTooltip>
  )
}
function SoundToggle() {
  let { audible: e, sound: t } = React.useContext(WorkspaceContext)
  function n() {
    setAudioEnabled(!e)
    if (e) {
      t(false)
    } else {
      t(true)
      playCue(`on`)
    }
  }
  return (
    <HeaderButton label={e ? toolbarLabels.mute : toolbarLabels.unmute} kind="audioKey" action={n}>
      <span className="swap" key={String(e)}>
        {e ? <Volume2Icon /> : <VolumeXIcon />}
      </span>
    </HeaderButton>
  )
}
export { HeaderButton, SoundToggle }
