import {
  Check as CheckIcon,
  ChevronLeft as ChevronLeftIcon,
  ChevronRight as ChevronRightIcon,
  LayoutGrid as LayoutGridIcon,
  Moon as MoonIcon,
  PanelLeftClose as PanelLeftCloseIcon,
  PanelLeftOpen as PanelLeftOpenIcon,
  RotateCcw as RotateCcwIcon,
  Sun as SunIcon,
} from 'lucide-react'
import * as React from 'react'
import { settingsRoutes, workspaceLabels, overviewLabels, navigationItems } from './view/labels.js'
import { WorkspaceButton } from './view/controls.jsx'
import { artwork } from './view/protocols.js'
import { WorkspaceContext } from './view/context.js'
import * as navigationViews from './view/navigation-index.js'
import { HeaderButton, SoundToggle } from './view/toolbar.jsx'
function WorkspaceHeading({
  collapsed: e,
  toggle: t,
  dark: n,
  tint: r,
  edit: i,
  flip: a,
  canArrange,
  reset: o,
  choose: c,
  page: l,
}) {
  let { system: f, exit6: p, section36 } = React.useContext(WorkspaceContext)
  return (
    <header className="head">
      <navigationViews.MobileMenu37 choose={c} page={l} />
      <HeaderButton label={e ? workspaceLabels.expand : workspaceLabels.collapse} kind="shrink" expanded={!e} action={t}>
        <span className="swap" key={String(e)}>
          {e ? <PanelLeftOpenIcon /> : <PanelLeftCloseIcon />}
        </span>
      </HeaderButton>
      <img className="mobileBrand" src={artwork.logos[1]} alt={workspaceLabels.app} />
      <React.Fragment>
        {section36 ? (
          <navigationViews.SettingsPath37 section={section36} choose={c} />
        ) : f ? (
          <div className="path6" data-section36={section36}>
            <WorkspaceButton className="goBack6" variant="ghost" onClick={section36 ? () => c(6) : p}>
              <ChevronLeftIcon />
              {navigationItems[section36 ? 6 : 0]}
            </WorkspaceButton>
            <ChevronRightIcon size={17} />
            <h1 tabIndex={-1}>
              {!section36 || section36 === 'system'
                ? settingsRoutes.system
                : settingsRoutes.route[section36 === 'mqtt' ? 1 : 0]}
            </h1>
          </div>
        ) : (
          <h1>{navigationItems[l]}</h1>
        )}
      </React.Fragment>
      <div className="toptools">
        {i && (
          <HeaderButton label={workspaceLabels.reset} kind="restore" action={o}>
            <RotateCcwIcon />
          </HeaderButton>
        )}
        {l === 0 && canArrange && (
          <WorkspaceButton
            variant="ghost"
            onClick={a}
            className={`arrange ` + (i ? `ok` : ``)}
            aria-label={i ? overviewLabels.done : overviewLabels.organize}
            aria-pressed={i}
          >
            <span className="swap" key={String(i)}>
              {i ? <CheckIcon /> : <LayoutGridIcon />}
            </span>
            <span>{i ? workspaceLabels.exit : overviewLabels.organize}</span>
          </WorkspaceButton>
        )}
        <SoundToggle />
        <HeaderButton label={n ? workspaceLabels.day : workspaceLabels.night} action={r}>
          <span className="swap" key={String(n)}>
            {n ? <SunIcon /> : <MoonIcon />}
          </span>
        </HeaderButton>
      </div>
    </header>
  )
}
export { WorkspaceHeading }
