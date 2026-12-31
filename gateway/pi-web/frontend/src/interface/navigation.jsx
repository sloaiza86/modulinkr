import * as React from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { workspaceLabels, navigationItems } from './view/labels.js'
import { WorkspaceButton } from './view/controls.jsx'
import { movement } from './view/protocols.js'
import { OverviewTooltip } from './view/feedback.jsx'
import { ServiceIcon } from './view/overview.jsx'
import { WorkspaceContext } from './view/context.js'
import { ProductBrand } from './view/nodes.jsx'
import * as navigationViews from './view/navigation-index.js'
import { useInbox } from './inbox'
function DesktopNavigation({ collapsed: e, choose: n, page: r }) {
  const unread47 = useInbox().unread
  let { dark: a } = React.useContext(WorkspaceContext),
    [o, s] = React.useState(-1),
    c = useReducedMotion()
  return (
    <aside className="rail" aria-label={workspaceLabels.routes}>
      <div className="word">
        <ProductBrand collapsed={e} dark={a} />
      </div>
      <nav onMouseLeave={() => s(-1)}>
        {navigationItems.map((t, i) => {
          let a = (
            <WorkspaceButton
              variant="ghost"
              aria-label={i === 5 && unread47 ? t + ' (' + unread47 + ')' : t}
              aria-current={i === r ? `page` : void 0}
              onMouseEnter={() => s(i)}
              onFocus={() => s(i)}
              onBlur={() => s(-1)}
              onClick={() => n(i)}
              className={`navline slot` + i}
              key={t}
            >
              {o === i && i !== r && (
                <motion.span
                  layoutId="hover"
                  className="hoverPad"
                  transition={
                    c
                      ? {
                          duration: 0,
                        }
                      : movement
                  }
                />
              )}
              {i === 5 ? <navigationViews.ArrivalBell48 /> : <ServiceIcon n={i} />}
              <span className="navtext">{t}</span>
            </WorkspaceButton>
          )
          return e ? (
            <OverviewTooltip label={t} side="right" key={t}>
              {a}
            </OverviewTooltip>
          ) : (
            a
          )
        })}
      </nav>
    </aside>
  )
}
export { DesktopNavigation }
